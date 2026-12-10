# MARBLES
Lead Reassignment Application

Written so that people can stop losing their marbles over this process.

## Development & Build

Cross-platform desktop application built with **Svelte 5 + Tailwind CSS + TypeScript** on the frontend, **Tauri v2** as the desktop shell, and a **FastAPI + Uvicorn** Python sidecar packaged via **PyInstaller**.

### Prerequisites

- **Node.js** (v20+) and **npm**
- **Rust & Cargo** (`rustup`)
- **Python** (3.11–3.13) or [**uv**](https://docs.astral.sh/uv/)

### Setup & Commands

1. Install frontend and Tauri CLI dependencies:
   ```sh
   npm install
   ```
2. Build the Python sidecar binary (required before running `tauri dev` or `tauri build`):
   ```sh
   npm run build:sidecar
   ```
3. Run the desktop application in development mode:
   ```sh
   npm run dev
   ```
4. Build the production desktop bundle (rebuilds the sidecar first, then runs `tauri build`):
   ```sh
   npm run build
   ```

