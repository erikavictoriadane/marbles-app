import multiprocessing
import os
from pathlib import Path
import socket
import sys
import threading

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ValidationInfo, field_validator

CONFIG_FILENAME = ".marbles.conf"

app = FastAPI(title="MARBLES Sidecar")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:1420",
        "tauri://localhost",
        "http://tauri.localhost",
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
