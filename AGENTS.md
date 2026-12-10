# AGENTS.md — MARBLES

Cross-platform desktop app built with **Svelte 5 + TypeScript + Tailwind CSS v4** (Vite), **Tauri v2** (`tauri-plugin-shell`), and a **FastAPI + Uvicorn** Python sidecar frozen via **PyInstaller**.

## Directory Structure

```text
/
├── src/                    # Svelte 5 frontend (App.svelte, app.css, main.ts)
├── src-tauri/
│   ├── src/                # Rust shell (lib.rs sidecar lifecycle, main.rs)
│   ├── capabilities/       # Tauri v2 permissions (default.json)
│   ├── binaries/           # PyInstaller sidecar binaries (gitignored except .gitkeep)
│   ├── Cargo.toml
│   └── tauri.conf.json
├── backend/
│   ├── main.py             # Self-contained FastAPI + Uvicorn sidecar
│   ├── pyproject.toml      # uv / Python project config (requires >=3.11,<3.14)
│   ├── requirements.txt    # Fallback for standard venv
│   └── .python-version     # Pins 3.12 for PyInstaller compatibility
├── scripts/
│   └── build_sidecar.py    # Freezes backend/ -> src-tauri/binaries/backend-<triple>
├── package.json
├── vite.config.ts
└── index.html
```

## Sidecar & IPC Contract

- **Python (`backend/main.py`)**: Binds Uvicorn to `127.0.0.1:0`, prints `PORT:<port>` to `stdout` (flushed immediately), serves `GET /health` (`{"status": "ok", "service": "python-sidecar"}`), allows Tauri origins (`http://localhost:1420`, `tauri://localhost`, `http://tauri.localhost`), and exits via `os._exit(0)` if `stdin` hits EOF.
- **Rust (`src-tauri/src/lib.rs`)**: Spawns `backend` sidecar on startup, parses `PORT:<port>`, exposes `get_backend_port` and `exit_app`, and kills the child process on `RunEvent::Exit` and `Drop`.

## Build & Verification

```sh
# 1. Install JS dependencies
npm install

# 2. Build the Python sidecar binary (required before cargo check or tauri dev/build,
#    and after any edits to backend/)
npm run build:sidecar

# 3. Verify frontend & Rust without launching a window
npm run check                                       # svelte-check + TypeScript
npm run build:web                                   # Vite production bundle
cargo check --manifest-path src-tauri/Cargo.toml    # Rust + Tauri config/capabilities

# 4. Run desktop app in dev or production build mode
npm run dev
npm run build
```

## Key Conventions & Gotchas

- **Sidecar binary prerequisite**: `tauri_build::build()` fails if `src-tauri/binaries/backend-<triple>` is missing; always run `npm run build:sidecar` first on a fresh clone.
- **Avoid script recursion**: `tauri.conf.json` hooks invoke `npm run dev:web` / `npm run build:web` (never `dev` or `build`).
- **Python packaging**: Pass the FastAPI `app` object directly to `uvicorn.Config` (not an import string) and keep `multiprocessing.freeze_support()`. `build_sidecar.py` uses `uv` if installed, falling back to `backend/.venv` + `requirements.txt`.
- **UI aesthetic**: Warm stationery / vintage-marbles theme (`#FAF4E8` dot-grid paper, `#FFFDF8` cards, sharp `0px` corners, `2px solid #1F1A17` borders, hard offset shadows, serif + monospace typography).
