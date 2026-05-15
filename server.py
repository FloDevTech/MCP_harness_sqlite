from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Literal, Optional

from fastmcp import FastMCP
from pydantic import BaseModel, Field
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    select,
    update,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker


# -----------------------------------------------------------------------------
# Config
# -----------------------------------------------------------------------------

DATABASE_URL = os.getenv("HARNESS_DB_URL", "sqlite:///./harness_state.sqlite3")

engine_kwargs = {}
if DATABASE_URL.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, future=True, **engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

mcp = FastMCP("harness-sdd-state")


# -----------------------------------------------------------------------------
# Database models
# -----------------------------------------------------------------------------

class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    features: Mapped[list["Feature"]] = relationship(back_populates="project")


class Feature(Base):
    __tablename__ = "features"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending", nullable=False)
    sdd: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    project: Mapped[Project] = relationship(back_populates="features")
    specs: Mapped[list["Spec"]] = relationship(back_populates="feature")
    tasks: Mapped[list["Task"]] = relationship(back_populates="feature")
    progress_events: Mapped[list["ProgressEvent"]] = relationship(back_populates="feature")


class Spec(Base):
    __tablename__ = "specs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    feature_id: Mapped[str] = mapped_column(ForeignKey("features.id"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # requirements, design, tasks, summary
    content: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    feature: Mapped[Feature] = relationship(back_populates="specs")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    feature_id: Mapped[str] = mapped_column(ForeignKey("features.id"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, default="open", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    feature: Mapped[Feature] = relationship(back_populates="tasks")


class ProgressEvent(Base):
    __tablename__ = "progress_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    feature_id: Mapped[str] = mapped_column(ForeignKey("features.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="note", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    feature: Mapped[Feature] = relationship(back_populates="progress_events")


# -----------------------------------------------------------------------------
# Response models
# -----------------------------------------------------------------------------

FeatureStatus = Literal["pending", "in_progress", "blocked", "done", "cancelled"]
TaskStatus = Literal["open", "in_progress", "done", "blocked", "cancelled"]
ProgressStatus = Literal["note", "started", "blocked", "done", "error", "review"]


class FeatureOut(BaseModel):
    id: str
    project_id: str
    title: str
    description: Optional[str] = None
    status: str
    sdd: bool
    priority: int


class TaskOut(BaseModel):
    id: str
    feature_id: str
    title: str
    status: str
    priority: int


class SpecSummaryOut(BaseModel):
    feature_id: str
    summaries: dict[str, str] = Field(default_factory=dict)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def init_db() -> None:
    Base.metadata.create_all(bind=engine)


def compact_feature(feature: Feature) -> dict:
    return FeatureOut(
        id=feature.id,
        project_id=feature.project_id,
        title=feature.title,
        description=feature.description,
        status=feature.status,
        sdd=feature.sdd,
        priority=feature.priority,
    ).model_dump()


def compact_task(task: Task) -> dict:
    return TaskOut(
        id=task.id,
        feature_id=task.feature_id,
        title=task.title,
        status=task.status,
        priority=task.priority,
    ).model_dump()


# -----------------------------------------------------------------------------
# MCP tools requested
# -----------------------------------------------------------------------------

@mcp.tool
def get_current_feature(project_id: str) -> dict:
    """
    Return the next active feature for a project.

    Selection order:
    1. in_progress
    2. pending
    3. lower priority number first
    4. older feature first
    """
    init_db()

    with SessionLocal() as session:
        stmt = (
            select(Feature)
            .where(
                Feature.project_id == project_id,
                Feature.status.in_(["in_progress", "pending"]),
            )
            .order_by(
                Feature.status.desc(),  # pending/in_progress tie is corrected below by priority/created_at
                Feature.priority.asc(),
                Feature.created_at.asc(),
            )
        )

        features = list(session.scalars(stmt).all())

        if not features:
            return {"feature": None}

        # Prefer in_progress over pending explicitly.
        features.sort(
            key=lambda f: (
                0 if f.status == "in_progress" else 1,
                f.priority,
                f.created_at,
            )
        )

        return {"feature": compact_feature(features[0])}


@mcp.tool
def get_feature(feature_id: str) -> dict:
    """Return compact metadata for one feature."""
    init_db()

    with SessionLocal() as session:
        feature = session.get(Feature, feature_id)
        if not feature:
            return {"feature": None}

        return {"feature": compact_feature(feature)}


@mcp.tool
def list_open_tasks(feature_id: str) -> dict:
    """Return only non-final tasks for a feature."""
    init_db()

    with SessionLocal() as session:
        stmt = (
            select(Task)
            .where(
                Task.feature_id == feature_id,
                Task.status.in_(["open", "in_progress", "blocked"]),
            )
            .order_by(Task.priority.asc(), Task.created_at.asc())
        )

        tasks = [compact_task(task) for task in session.scalars(stmt).all()]
        return {"feature_id": feature_id, "tasks": tasks}


@mcp.tool
def get_spec_summary(feature_id: str) -> dict:
    """
    Return compact spec summaries for a feature.

    This intentionally does not return full specs. Store full content in the DB,
    but expose summaries to the agent by default to keep token usage low.
    """
    init_db()

    with SessionLocal() as session:
        stmt = select(Spec).where(Spec.feature_id == feature_id)
        specs = session.scalars(stmt).all()

        summaries: dict[str, str] = {}
        for spec in specs:
            if spec.summary:
                summaries[spec.kind] = spec.summary
            else:
                # Safe fallback. Do not return unlimited content.
                summaries[spec.kind] = spec.content[:1000]

        return SpecSummaryOut(feature_id=feature_id, summaries=summaries).model_dump()


@mcp.tool
def append_progress(
    feature_id: str,
    message: str,
    status: ProgressStatus = "note",
) -> dict:
    """Append a compact progress event for a feature."""
    init_db()

    clean_message = message.strip()
    if not clean_message:
        return {"ok": False, "error": "message cannot be empty"}

    with SessionLocal() as session:
        feature = session.get(Feature, feature_id)
        if not feature:
            return {"ok": False, "error": f"feature not found: {feature_id}"}

        event = ProgressEvent(
            feature_id=feature_id,
            message=clean_message,
            status=status,
        )
        feature.updated_at = utcnow()

        session.add(event)
        session.commit()
        session.refresh(event)

        return {
            "ok": True,
            "progress_event": {
                "id": event.id,
                "feature_id": event.feature_id,
                "status": event.status,
                "message": event.message,
                "created_at": event.created_at.isoformat(),
            },
        }


@mcp.tool
def mark_task_done(task_id: str) -> dict:
    """Mark one task as done."""
    init_db()

    with SessionLocal() as session:
        task = session.get(Task, task_id)
        if not task:
            return {"ok": False, "error": f"task not found: {task_id}"}

        task.status = "done"
        task.updated_at = utcnow()

        feature = session.get(Feature, task.feature_id)
        if feature:
            feature.updated_at = utcnow()

        session.commit()

        return {
            "ok": True,
            "task": compact_task(task),
        }


@mcp.tool
def set_feature_status(feature_id: str, status: FeatureStatus) -> dict:
    """Set feature lifecycle status."""
    init_db()

    with SessionLocal() as session:
        feature = session.get(Feature, feature_id)
        if not feature:
            return {"ok": False, "error": f"feature not found: {feature_id}"}

        feature.status = status
        feature.updated_at = utcnow()
        session.commit()

        return {
            "ok": True,
            "feature": compact_feature(feature),
        }


# -----------------------------------------------------------------------------
# Extra bootstrap tools.
# These are not in your requested list, but they make local testing usable.
# Remove them if you want a stricter production MCP surface.
# -----------------------------------------------------------------------------

@mcp.tool
def create_project(project_id: str, name: str) -> dict:
    """Create a project if it does not exist."""
    init_db()

    with SessionLocal() as session:
        existing = session.get(Project, project_id)
        if existing:
            return {"ok": True, "project": {"id": existing.id, "name": existing.name}, "created": False}

        project = Project(id=project_id, name=name)
        session.add(project)
        session.commit()

        return {"ok": True, "project": {"id": project.id, "name": project.name}, "created": True}


@mcp.tool
def create_feature(
    feature_id: str,
    project_id: str,
    title: str,
    description: Optional[str] = None,
    sdd: bool = False,
    priority: int = 100,
) -> dict:
    """Create a feature for testing or lightweight ingestion."""
    init_db()

    with SessionLocal() as session:
        project = session.get(Project, project_id)
        if not project:
            project = Project(id=project_id, name=project_id)
            session.add(project)

        existing = session.get(Feature, feature_id)
        if existing:
            return {"ok": True, "feature": compact_feature(existing), "created": False}

        feature = Feature(
            id=feature_id,
            project_id=project_id,
            title=title,
            description=description,
            sdd=sdd,
            priority=priority,
        )

        session.add(feature)
        session.commit()

        return {"ok": True, "feature": compact_feature(feature), "created": True}


@mcp.tool
def create_task(
    task_id: str,
    feature_id: str,
    title: str,
    priority: int = 100,
    status: TaskStatus = "open",
) -> dict:
    """Create a task for testing or lightweight ingestion."""
    init_db()

    with SessionLocal() as session:
        feature = session.get(Feature, feature_id)
        if not feature:
            return {"ok": False, "error": f"feature not found: {feature_id}"}

        existing = session.get(Task, task_id)
        if existing:
            return {"ok": True, "task": compact_task(existing), "created": False}

        task = Task(
            id=task_id,
            feature_id=feature_id,
            title=title,
            priority=priority,
            status=status,
        )

        feature.updated_at = utcnow()
        session.add(task)
        session.commit()

        return {"ok": True, "task": compact_task(task), "created": True}


@mcp.tool
def upsert_spec(
    feature_id: str,
    kind: Literal["requirements", "design", "tasks", "summary"],
    content: str,
    summary: Optional[str] = None,
) -> dict:
    """Insert or update a spec. Agents should normally read get_spec_summary instead of full content."""
    init_db()

    clean_content = content.strip()
    if not clean_content:
        return {"ok": False, "error": "content cannot be empty"}

    with SessionLocal() as session:
        feature = session.get(Feature, feature_id)
        if not feature:
            return {"ok": False, "error": f"feature not found: {feature_id}"}

        stmt = select(Spec).where(Spec.feature_id == feature_id, Spec.kind == kind)
        spec = session.scalars(stmt).first()

        if spec:
            spec.content = clean_content
            spec.summary = summary.strip() if summary else None
            spec.updated_at = utcnow()
            created = False
        else:
            spec = Spec(
                feature_id=feature_id,
                kind=kind,
                content=clean_content,
                summary=summary.strip() if summary else None,
            )
            session.add(spec)
            created = True

        feature.updated_at = utcnow()
        session.commit()
        session.refresh(spec)

        return {
            "ok": True,
            "created": created,
            "spec": {
                "id": spec.id,
                "feature_id": spec.feature_id,
                "kind": spec.kind,
                "has_summary": bool(spec.summary),
                "updated_at": spec.updated_at.isoformat(),
            },
        }


if __name__ == "__main__":
    init_db()
    mcp.run()
