import multiprocessing
import os
from pathlib import Path
import socket
import sys
import threading

from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from simple_salesforce.exceptions import SalesforceExpiredSession

try:
    from .salesforce import (
        InsufficientEligibleContactsError,
        SalesforceConnectionError,
        SalesforceQueryError,
        apply,
        authenticate,
        clear_salesforce_client,
        export_as_csv,
        get_pending_reassignment_data,
        get_salesforce_client,
        retrieve_sales_reps,
        submit,
    )
except ImportError:
    from salesforce import (
        InsufficientEligibleContactsError,
        SalesforceConnectionError,
        SalesforceQueryError,
        apply,
        authenticate,
        clear_salesforce_client,
        export_as_csv,
        get_pending_reassignment_data,
        get_salesforce_client,
        retrieve_sales_reps,
        submit,
    )

CONFIG_FILENAME = ".marbles.conf"
_submit_progress_lock = threading.Lock()


def _idle_submit_progress() -> dict[str, Any]:
    """Return the default idle progress payload for /reassignment/submit/progress."""
    return {
        "active": False,
        "stage": "idle",
        "percent": 0,
        "message": "",
        "completed_queries": 0,
        "total_queries": 0,
        "contacts_fetched": 0,
        "contacts_total": 0,
    }


app = FastAPI(title="MARBLES Sidecar")
app.state.authenticated = False
app.state.sales_reps = {}
app.state.pending_reassignment = None
app.state.submit_progress = _idle_submit_progress()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:1420",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    """Return service health status for sidecar readiness checks."""
    return {"status": "ok", "service": "python-sidecar"}


def get_config_path() -> Path:
    """Return the cross-platform path to ~/.marbles.conf."""
    return Path.home() / CONFIG_FILENAME


def _format_env_value(value: str) -> str:
    """Format a value safely for .env files, preserving literal characters."""
    needs_quotes = not value or any(ch.isspace() or ch in '#"\'\\$=' for ch in value)
    if not needs_quotes:
        return value
    if "'" not in value:
        return f"'{value}'"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _parse_env_value(raw: str) -> str:
    """Parse a .env value formatted by _format_env_value back to its literal string."""
    stripped = raw.strip()
    if len(stripped) >= 2 and stripped[0] == "'" and stripped[-1] == "'":
        return stripped[1:-1]
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        inner = stripped[1:-1]
        chars: list[str] = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\" and i + 1 < len(inner) and inner[i + 1] in ("\\", '"'):
                chars.append(inner[i + 1])
                i += 2
            else:
                chars.append(ch)
                i += 1
        return "".join(chars)
    return stripped


def load_config(config_path: Path | None = None) -> dict[str, str]:
    """Load key-value pairs from ~/.marbles.conf (or the given path)."""
    target = config_path or get_config_path()
    content = target.read_text(encoding="utf-8")
    parsed: dict[str, str] = {}
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        if "=" not in stripped:
            continue
        key, raw_val = stripped.split("=", 1)
        cleaned_key = key.strip()
        if cleaned_key:
            parsed[cleaned_key] = _parse_env_value(raw_val)
    return parsed


class SalesforceConfigRequest(BaseModel):
    """Payload for saving Salesforce credentials into ~/.marbles.conf."""

    username: str
    password: str
    security_token: str

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Salesforce username is required")
        if "\n" in cleaned or "\r" in cleaned:
            raise ValueError("Salesforce username cannot contain line breaks")
        return cleaned

    @field_validator("password", "security_token")
    @classmethod
    def validate_secret(cls, value: str, info: ValidationInfo) -> str:
        if not value or not value.strip():
            label = (
                "Salesforce password"
                if info.field_name == "password"
                else "Salesforce security token"
            )
            raise ValueError(f"{label} is required")
        if "\n" in value or "\r" in value:
            raise ValueError("Field cannot contain line breaks")
        return value


@app.get("/config/status")
def config_status() -> dict[str, bool | str]:
    """Check whether ~/.marbles.conf exists."""
    config_path = get_config_path()
    return {"exists": config_path.is_file(), "path": str(config_path)}


@app.post("/config")
def save_config(payload: SalesforceConfigRequest) -> dict[str, bool | str]:
    """Write Salesforce credentials to ~/.marbles.conf in .env format."""
    config_path = get_config_path()
    lines = [
        f"SALESFORCE_USERNAME={_format_env_value(payload.username)}",
        f"SALESFORCE_PASSWORD={_format_env_value(payload.password)}",
        f"SALESFORCE_SECURITY_TOKEN={_format_env_value(payload.security_token)}",
    ]
    content = "\n".join(lines) + "\n"

    try:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            fd = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.chmod(config_path, 0o600)
        else:
            config_path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to write {CONFIG_FILENAME}: {exc}",
        ) from exc

    return {"status": "ok", "exists": True, "path": str(config_path)}


@app.post("/authenticate")
def authenticate_config() -> dict[str, bool]:
    """Load credentials from ~/.marbles.conf and verify them via authenticate()."""
    app.state.authenticated = False
    app.state.sales_reps = {}
    app.state.pending_reassignment = None
    clear_salesforce_client()

    try:
        config = load_config()
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"{CONFIG_FILENAME} not found",
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to read {CONFIG_FILENAME}: {exc}",
        ) from exc

    username = config.get("SALESFORCE_USERNAME", "")
    password = config.get("SALESFORCE_PASSWORD", "")
    security_token = config.get("SALESFORCE_SECURITY_TOKEN", "")

    try:
        authenticated = authenticate(
            username=username,
            password=password,
            security_token=security_token,
        )
    except SalesforceConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if not authenticated:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    app.state.authenticated = True
    return {"authenticated": True}


@app.get("/sales-reps")
def get_sales_reps() -> dict[str, list[str]]:
    """Fetch sales reps via retrieve_sales_reps(), store {name: user_id} in app state, and return names."""
    if not getattr(app.state, "authenticated", False) or get_salesforce_client() is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        sales_reps = retrieve_sales_reps()
    except SalesforceExpiredSession as exc:
        app.state.authenticated = False
        app.state.sales_reps = {}
        app.state.pending_reassignment = None
        clear_salesforce_client()
        raise HTTPException(
            status_code=401,
            detail="Salesforce session expired. Please re-authenticate.",
        ) from exc
    except SalesforceConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SalesforceQueryError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    app.state.sales_reps = sales_reps
    app.state.pending_reassignment = None
    return {"sales_reps": list(sales_reps.keys())}


class CurrentOwnerEntry(BaseModel):
    """Source rep entry specifying how many leads to reassign (positive integer or '*')."""

    rep: str
    num_leads: str

    @field_validator("rep")
    @classmethod
    def validate_rep(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Source sales rep is required")
        return cleaned

    @field_validator("num_leads", mode="before")
    @classmethod
    def validate_num_leads(cls, value: Any) -> str:
        cleaned = str(value).strip()
        if cleaned == "*":
            return "*"
        if not cleaned.isdigit():
            raise ValueError("Num Leads must be a positive integer greater than 0 or '*'")
        parsed = int(cleaned)
        if parsed <= 0:
            raise ValueError("Num Leads must be greater than 0")
        return str(parsed)


class NewOwnerEntry(BaseModel):
    """Receiving rep entry specifying optional integer ratio weight (> 0)."""

    rep: str
    weight: int = 1

    @field_validator("rep")
    @classmethod
    def validate_rep(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Receiving sales rep is required")
        return cleaned

    @field_validator("weight")
    @classmethod
    def validate_weight(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Ratio Weight must be an integer greater than 0")
        return value


class ReassignmentSubmitRequest(BaseModel):
    """Payload for calculating a lead reassignment distribution plan."""

    current_owners: list[CurrentOwnerEntry] = Field(min_length=1)
    new_owners: list[NewOwnerEntry] = Field(min_length=1)
    use_custom_weights: bool = False


@app.get("/reassignment/submit/progress")
async def get_submit_progress() -> dict[str, Any]:
    """Return the latest live progress snapshot for an in-flight /reassignment/submit request."""
    if not getattr(app.state, "authenticated", False):
        raise HTTPException(status_code=401, detail="Not authenticated")

    with _submit_progress_lock:
        progress = getattr(app.state, "submit_progress", None)
        return dict(progress) if progress else _idle_submit_progress()


@app.post("/reassignment/submit")
def submit_reassignment(payload: ReassignmentSubmitRequest) -> dict[str, Any]:
    """Validate groups, compute lead distribution via submit(), and store pending plan."""
    if not getattr(app.state, "authenticated", False) or get_salesforce_client() is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    sales_reps: dict[str, str] = getattr(app.state, "sales_reps", {})
    if not sales_reps:
        raise HTTPException(status_code=400, detail="Sales reps have not been loaded yet")

    current_reps: list[str] = []
    seen_current: set[str] = set()
    for entry in payload.current_owners:
        if entry.rep not in sales_reps:
            raise HTTPException(status_code=400, detail=f"Unknown sales rep: {entry.rep}")
        if entry.rep in seen_current:
            raise HTTPException(
                status_code=400,
                detail=f"Duplicate sales rep in current group: {entry.rep}",
            )
        seen_current.add(entry.rep)
        current_reps.append(entry.rep)

    seen_new: set[str] = set()
    for entry in payload.new_owners:
        if entry.rep not in sales_reps:
            raise HTTPException(status_code=400, detail=f"Unknown sales rep: {entry.rep}")
        if entry.rep in seen_new:
            raise HTTPException(
                status_code=400,
                detail=f"Duplicate sales rep in receiving group: {entry.rep}",
            )
        seen_new.add(entry.rep)

    overlap = [rep for rep in current_reps if rep in seen_new]
    if overlap:
        raise HTTPException(
            status_code=400,
            detail=(
                "A sales rep cannot be in both the current and receiving groups: "
                + ", ".join(overlap)
            ),
        )

    def _update_progress(update: dict[str, Any]) -> None:
        with _submit_progress_lock:
            app.state.submit_progress = dict(update)

    with _submit_progress_lock:
        app.state.submit_progress = {
            "active": True,
            "stage": "querying",
            "percent": 2,
            "message": f"Starting Salesforce queries for {len(payload.current_owners)} rep(s)...",
            "completed_queries": 0,
            "total_queries": len(payload.current_owners) * 4,
            "contacts_fetched": 0,
            "contacts_total": 0,
        }

    try:
        plan = submit(
            current_owners=[entry.model_dump() for entry in payload.current_owners],
            new_owners=[entry.model_dump() for entry in payload.new_owners],
            sales_reps=sales_reps,
            use_custom_weights=payload.use_custom_weights,
            progress_cb=_update_progress,
        )
    except SalesforceExpiredSession as exc:
        with _submit_progress_lock:
            app.state.submit_progress = {
                **_idle_submit_progress(),
                "stage": "error",
                "message": "Salesforce session expired.",
            }
        app.state.authenticated = False
        app.state.sales_reps = {}
        app.state.pending_reassignment = None
        clear_salesforce_client()
        raise HTTPException(
            status_code=401,
            detail="Salesforce session expired. Please re-authenticate.",
        ) from exc
    except InsufficientEligibleContactsError as exc:
        with _submit_progress_lock:
            app.state.submit_progress = {
                **_idle_submit_progress(),
                "stage": "error",
                "message": str(exc),
            }
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SalesforceConnectionError as exc:
        with _submit_progress_lock:
            app.state.submit_progress = {
                **_idle_submit_progress(),
                "stage": "error",
                "message": str(exc),
            }
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SalesforceQueryError as exc:
        with _submit_progress_lock:
            app.state.submit_progress = {
                **_idle_submit_progress(),
                "stage": "error",
                "message": str(exc),
            }
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        with _submit_progress_lock:
            app.state.submit_progress = {
                **_idle_submit_progress(),
                "stage": "error",
                "message": str(exc),
            }
        raise

    app.state.pending_reassignment = plan
    return plan


@app.post("/reassignment/export-csv")
def export_reassignment_csv() -> dict[str, bool | int | str]:
    """Export the reassignment plan to Downloads as reassigned_leads_ddmmyyyy.csv."""
    if not getattr(app.state, "authenticated", False):
        raise HTTPException(status_code=401, detail="Not authenticated")

    plan = getattr(app.state, "pending_reassignment", None)
    try:
        output_path = export_as_csv(plan)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to write CSV to Downloads folder: {exc}",
        ) from exc

    pending = get_pending_reassignment_data()
    row_count = len(pending.get("contacts", [])) if pending else 0

    return {
        "exported": True,
        "filename": output_path.name,
        "path": str(output_path),
        "rows": row_count,
    }


@app.post("/reassignment/apply")
def apply_reassignment() -> dict[str, Any]:
    """Apply the pending lead reassignment plan via Salesforce Bulk API and export CSV."""
    if not getattr(app.state, "authenticated", False) or get_salesforce_client() is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    plan = getattr(app.state, "pending_reassignment", None)
    try:
        result = apply(plan)
    except SalesforceExpiredSession as exc:
        app.state.authenticated = False
        app.state.sales_reps = {}
        app.state.pending_reassignment = None
        clear_salesforce_client()
        raise HTTPException(
            status_code=401,
            detail="Salesforce session expired. Please re-authenticate.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SalesforceConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    app.state.pending_reassignment = None
    return result


def _start_stdin_watcher() -> None:
    """Exit immediately if parent closes stdin (zombie-process guard)."""
    if sys.stdin is None:
        return

    def _watch() -> None:
        try:
            stream = getattr(sys.stdin, "buffer", sys.stdin)
            while True:
                chunk = stream.read(1)
                if not chunk:
                    break
        except Exception:
            pass
        os._exit(0)

    thread = threading.Thread(target=_watch, name="stdin-watcher", daemon=True)
    thread.start()


class SidecarServer(uvicorn.Server):
    """Uvicorn server subclass that prints the bound ephemeral port on startup."""

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        for server in self.servers:
            for sock in server.sockets:
                port = sock.getsockname()[1]
                print(f"PORT:{port}", flush=True)
                sys.stdout.flush()
                return


def main() -> None:
    """Start stdin zombie-guard and run Uvicorn on an ephemeral localhost port."""
    _start_stdin_watcher()
    config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=0,
        loop="asyncio",
        http="h11",
        lifespan="on",
        log_level="warning",
    )
    server = SidecarServer(config)
    server.run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
