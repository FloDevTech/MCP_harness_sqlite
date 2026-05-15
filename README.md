# harness-sdd MCP state server

MCP local para guardar y consultar estado de features, specs, tareas y progress usando:

- Python
- FastMCP
- SQLAlchemy
- SQLite local por defecto

La idea principal es:

```text
guardar mucho, recuperar poco
```

El servidor puede almacenar specs completas, progress e histórico, pero las tools principales devuelven respuestas compactas para no disparar el consumo de tokens del agente.

---

## Instalación

```bash
cd mcp_harness_state
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

En Windows PowerShell:

```powershell
cd mcp_harness_state
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
```

---

## Ejecutar manualmente

```bash
python server.py
```

Por defecto crea una base SQLite local:

```text
harness_state.sqlite3
```

Puedes cambiar la ubicación con:

```bash
export HARNESS_DB_URL="sqlite:///./harness_state.sqlite3"
python server.py
```

Con ruta absoluta:

```bash
export HARNESS_DB_URL="sqlite:////ruta/absoluta/harness_state.sqlite3"
python server.py
```

Importante:

```text
server.py apagado    → no hay tools MCP disponibles
SQLite intacto       → el estado queda guardado
server.py arrancado  → las tools vuelven a estar disponibles
```

---

## ¿Tengo que tener server.py corriendo siempre?

No necesariamente.

Mientras el agente necesite usar las tools MCP, el servidor debe estar activo. Pero en modo MCP local normalmente no lo arrancas tú a mano cada vez.

Hay dos formas de uso:

```text
1. stdio/local
   Codex, OpenCode u otro cliente MCP arranca server.py automáticamente.

2. servicio persistente
   Lo dejas corriendo con Docker, systemd, pm2, etc.
```

Para un MVP local, usa `stdio/local`.

Para multiagente, varios proyectos o una base Postgres compartida, usa servicio persistente.

---

## Uso recomendado con Codex

No le digas al agente en el prompt que ejecute `server.py`.

Lo correcto es registrar este servidor en la configuración MCP de Codex. Así Codex lo arranca como subproceso cuando inicia la sesión o cuando necesita conectarse al MCP.

Ejemplo en:

```text
~/.codex/config.toml
```

o dentro del proyecto:

```text
.codex/config.toml
```

Configuración:

```toml
[mcp_servers.harness_state]
command = "python"
args = ["/ruta/absoluta/mcp_harness_state/server.py"]

[mcp_servers.harness_state.env]
HARNESS_DB_URL = "sqlite:////ruta/absoluta/harness_state.sqlite3"
```

Notas:

- Usa rutas absolutas para evitar errores de working directory.
- Si usas `.venv`, puedes apuntar directamente al Python del entorno:

```toml
[mcp_servers.harness_state]
command = "/ruta/absoluta/mcp_harness_state/.venv/bin/python"
args = ["/ruta/absoluta/mcp_harness_state/server.py"]

[mcp_servers.harness_state.env]
HARNESS_DB_URL = "sqlite:////ruta/absoluta/harness_state.sqlite3"
```

En Windows sería algo parecido a:

```toml
[mcp_servers.harness_state]
command = "C:\\ruta\\absoluta\\mcp_harness_state\\.venv\\Scripts\\python.exe"
args = ["C:\\ruta\\absoluta\\mcp_harness_state\\server.py"]

[mcp_servers.harness_state.env]
HARNESS_DB_URL = "sqlite:///C:/ruta/absoluta/harness_state.sqlite3"
```

---

## Uso recomendado con OpenCode

Igual que con Codex: no lo gestiones desde el prompt. Regístralo en la configuración MCP de OpenCode.

Ejemplo en:

```text
opencode.json
```

o:

```text
opencode.jsonc
```

Configuración orientativa:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "harness_state": {
      "type": "local",
      "command": [
        "python",
        "/ruta/absoluta/mcp_harness_state/server.py"
      ],
      "env": {
        "HARNESS_DB_URL": "sqlite:////ruta/absoluta/harness_state.sqlite3"
      }
    }
  }
}
```

Si quieres usar el Python del `.venv`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "harness_state": {
      "type": "local",
      "command": [
        "/ruta/absoluta/mcp_harness_state/.venv/bin/python",
        "/ruta/absoluta/mcp_harness_state/server.py"
      ],
      "env": {
        "HARNESS_DB_URL": "sqlite:////ruta/absoluta/harness_state.sqlite3"
      }
    }
  }
}
```

---

## Qué poner en AGENTS.md

La configuración MCP define cómo arrancar el servidor.

`AGENTS.md` debe explicar cuándo usarlo.

Ejemplo:

```md
# Harness state MCP usage

Antes de implementar una feature, consulta:

- `get_current_feature(project_id)`

Para ver trabajo pendiente:

- `list_open_tasks(feature_id)`

Para entender la feature sin gastar demasiados tokens:

- `get_spec_summary(feature_id)`

No leas specs completas salvo que sea necesario. Usa summaries por defecto.

Después de cada avance significativo:

- `append_progress(feature_id, message, status)`

Cuando completes una tarea:

- `mark_task_done(task_id)`

Cuando cambie el estado de la feature:

- `set_feature_status(feature_id, status)`
```

Regla importante:

```text
config MCP  → cómo arrancar y conectar tools
AGENTS.md   → cuándo y cómo debe usarlas el agente
prompt      → no debería encargarse de arrancar server.py
```

---

## Tools principales

### `get_current_feature(project_id)`

Devuelve la feature activa o pendiente más prioritaria de un proyecto.

Uso:

```text
get_current_feature("my-project")
```

Respuesta compacta:

```json
{
  "feature": {
    "id": "feat-001",
    "project_id": "my-project",
    "title": "Add login endpoint",
    "description": "Implement basic login",
    "status": "pending",
    "sdd": false,
    "priority": 10
  }
}
```

---

### `get_feature(feature_id)`

Devuelve metadata compacta de una feature concreta.

```text
get_feature("feat-001")
```

---

### `list_open_tasks(feature_id)`

Devuelve solo tareas no finalizadas:

- `open`
- `in_progress`
- `blocked`

No devuelve tareas `done` para reducir ruido.

```text
list_open_tasks("feat-001")
```

---

### `get_spec_summary(feature_id)`

Devuelve resúmenes de specs, no specs completas.

```text
get_spec_summary("feat-001")
```

Ejemplo:

```json
{
  "feature_id": "feat-001",
  "summaries": {
    "requirements": "Login con email/password, validación y errores estándar.",
    "design": "Endpoint POST /login, bcrypt y JWT.",
    "tasks": "Crear endpoint, añadir tests, actualizar docs."
  }
}
```

Si una spec no tiene summary, usa un fallback limitado a 1000 caracteres del contenido.

Esto es intencional para evitar meter specs largas en el contexto del modelo.

---

### `append_progress(feature_id, message, status)`

Añade un evento de progreso compacto.

```text
append_progress(
  feature_id="feat-001",
  message="Implemented POST /login with validation and basic tests.",
  status="done"
)
```

Statuses válidos:

```text
note
started
blocked
done
error
review
```

---

### `mark_task_done(task_id)`

Marca una tarea como completada.

```text
mark_task_done("task-001")
```

---

### `set_feature_status(feature_id, status)`

Cambia el estado de una feature.

```text
set_feature_status("feat-001", "in_progress")
```

Statuses válidos:

```text
pending
in_progress
blocked
done
cancelled
```

---

## Tools extra para bootstrap local

Estas tools no son estrictamente necesarias para el harness, pero facilitan pruebas sin cargar datos manualmente.

### `create_project(project_id, name)`

Crea un proyecto si no existe.

```text
create_project("my-project", "My Project")
```

---

### `create_feature(...)`

Crea una feature.

```text
create_feature(
  feature_id="feat-001",
  project_id="my-project",
  title="Add login endpoint",
  description="Implement basic login",
  sdd=false,
  priority=10
)
```

---

### `create_task(...)`

Crea una tarea asociada a una feature.

```text
create_task(
  task_id="task-001",
  feature_id="feat-001",
  title="Create POST /login endpoint",
  priority=10,
  status="open"
)
```

---

### `upsert_spec(...)`

Crea o actualiza una spec asociada a una feature.

“Upsert” significa:

```text
si existe  → update
si no      → insert
```

Ejemplo:

```text
upsert_spec(
  feature_id="feat-001",
  kind="design",
  content="Diseño completo de la feature...",
  summary="Login con bcrypt, JWT y validación estándar."
)
```

Campos:

```text
feature_id  → feature asociada
kind        → requirements, design, tasks o summary
content     → contenido completo
summary     → resumen corto opcional
```

La razón de tener `upsert_spec` es eficiencia:

```text
content  → guarda todo
summary  → recupera poco
```

Después el agente debería usar:

```text
get_spec_summary("feat-001")
```

en vez de leer specs completas.

---

## Política recomendada para `sdd`

Para proyectos pequeños y gasto bajo de tokens:

```json
{
  "feature": "bugfix pequeño, endpoint simple, UI menor",
  "sdd": false
}
```

Para features con más riesgo:

```json
{
  "feature": "auth, permisos, pagos, migraciones, refactor sensible",
  "sdd": true
}
```

Regla práctica:

```text
sdd=false por defecto
sdd=true solo cuando la incertidumbre o el coste de error lo justifique
```

---

## Migración futura a Postgres

El servidor usa SQLAlchemy desde el inicio, así que puedes pasar a Postgres cambiando `HARNESS_DB_URL`.

Ejemplo:

```bash
export HARNESS_DB_URL="postgresql+psycopg://user:password@host:5432/harness"
python server.py
```

Instala driver:

```bash
pip install "psycopg[binary]"
```

Recomendación:

```text
MVP local       → SQLite
multiagente     → Postgres
estado compartido entre máquinas → Postgres
```

---

## Principio de eficiencia de tokens

No importa si el estado vive en SQLite, Postgres, Docker o archivos.

Los tokens aumentan solo cuando contenido entra al contexto del modelo.

Buenas prácticas:

```text
sí:
- consultar feature actual
- consultar tareas abiertas
- consultar summaries
- append de progress compacto

no:
- devolver toda la base
- devolver todo el histórico
- devolver specs completas por defecto
- sincronizar todo en cada turno
```

El diseño de este MCP intenta mantener esa frontera clara.

---

## Flujo típico de agente

```text
1. get_current_feature(project_id)
2. get_spec_summary(feature_id)
3. list_open_tasks(feature_id)
4. implementar cambio
5. mark_task_done(task_id)
6. append_progress(feature_id, "mensaje corto", "done")
7. si no quedan tareas: set_feature_status(feature_id, "done")
```

Para features con `sdd=false`, el agente debería evitar ceremonia extra y trabajar directamente con tareas/progress.

Para features con `sdd=true`, el agente puede apoyarse en specs, requirements, design y tasks.

---

## Nota de producción

Para producción puedes eliminar las tools extra de bootstrap si quieres una superficie MCP más cerrada:

- `create_project`
- `create_feature`
- `create_task`
- `upsert_spec`

También puedes mantener `upsert_spec` si quieres que el agente actualice summaries/specs durante el flujo SDD.
