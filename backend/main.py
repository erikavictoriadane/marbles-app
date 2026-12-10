import multiprocessing
import os
import socket
import sys
import threading

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
