# MARBLES
Lead Reassignment Application

Written so that people can stop losing their marbles over this process.

## Development & Build

Cross-platform desktop application built with **Svelte 5 + Tailwind CSS + TypeScript** on the frontend, **Tauri v2** as the desktop shell, and a **FastAPI + Uvicorn** Python sidecar packaged via **PyInstaller**.

### Prerequisites

#### 1. System / OS Build Tools (Tauri v2)

- **macOS**: Install Xcode Command Line Tools (provides `clang`, linker, `git`, and system `python3`):
  ```sh
  xcode-select --install
  ```
- **Windows**:
  - Install [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) and select the **"Desktop development with C++"** workload.
  - Ensure [WebView2](https://developer.microsoft.com/en-us/microsoft-edge/webview2/) is installed (pre-installed on Windows 11 and recent Windows 10).
- **Linux (Debian / Ubuntu)**:
  ```sh
  sudo apt update
  sudo apt install -y libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev python3-venv
  ```
  For Fedora, Arch, or other distros, see the official [Tauri v2 Prerequisites](https://v2.tauri.app/start/prerequisites/) guide.

#### 2. Core Toolchains

- **Git**: Included with Xcode Command Line Tools on macOS; otherwise install from [git-scm.com](https://git-scm.com/) (`winget install Git.Git` on Windows, `sudo apt install git` on Debian/Ubuntu).
- **Node.js (v20+) & npm**: Install the LTS release from [nodejs.org](https://nodejs.org/) (or `brew install node` on macOS, `winget install OpenJS.NodeJS.LTS` on Windows, or via `nvm` / `fnm`). `@tauri-apps/cli` is installed locally by `npm install`—no global Tauri CLI install is required.
- **Rust & Cargo (`rustup`)**: Required to compile `src-tauri/` and by `scripts/build_sidecar.py` (`rustc -vV` detects the host target triple).
  - **macOS / Linux**:
    ```sh
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
    source "$HOME/.cargo/env"
    ```
  - **Windows**: Download and run `rustup-init.exe` from [rustup.rs](https://rustup.rs/) (or run `winget install Rustlang.Rustup`), then open a new terminal.
- **Python & `uv` (recommended)**:
  > **Note:** `npm run build:sidecar` automatically discovers a Python 3.10+ interpreter (`python` / `py -3` / `python3`, avoiding Windows Store alias stubs) or falls back to `uv run --project backend python`.
  - **Recommended (`uv`)**: `scripts/build_sidecar.py` automatically detects `uv`, downloads Python `3.12` (pinned in `backend/.python-version`), syncs `backend/pyproject.toml`, and freezes the sidecar with PyInstaller.
    - **macOS / Linux**:
      ```sh
      curl -LsSf https://astral.sh/uv/install.sh | sh
      ```
      *(or `brew install uv` on macOS)*
    - **Windows (PowerShell)**:
      ```powershell
      powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
      ```
      *(or `winget install --id=astral-sh.uv -e`)*
  - **Fallback (without `uv`)**: `scripts/build_sidecar.py` falls back to `python -m venv` in `backend/.venv` and installs `backend/requirements.txt`. In this mode, your system `python3` / `python` must be **Python 3.11–3.13** (`3.12` recommended; `3.14+` is excluded for PyInstaller compatibility).
    - **macOS**: `brew install python@3.12`
    - **Windows**: `winget install Python.Python.3.12` or install from [python.org](https://www.python.org/downloads/) with **"Add python.exe to PATH"** checked.
    - **Debian / Ubuntu**: Ensure `python3-venv` is installed (included in the `apt` command above).

#### 3. Verify Prerequisites

After restarting your terminal, confirm everything is available on `PATH`:

```sh
node -v             # v20+
npm -v
rustc -vV           # Rust toolchain + host target triple
cargo -V
python3 --version   # or `python --version` on Windows
uv --version        # optional, recommended
```

### Setup & Commands

1. Install frontend and Tauri CLI dependencies:
   ```sh
   npm install
   ```
2. Build the Python sidecar binary (required on a fresh clone before `tauri dev`, `tauri build`, or `cargo check`, and after any edits to `backend/`):
   ```sh
   npm run build:sidecar
   ```
3. Run the desktop application in development mode (uses port `1420` for Vite):
   ```sh
   npm run dev
   ```
4. Build the production desktop bundle (rebuilds the sidecar first, then runs `tauri build`):
   ```sh
   npm run build
   ```

#### Optional Verification Checks & CI

```sh
npm run test:sidecar                                # smoke-test the frozen sidecar binary
npm run check                                       # svelte-check + TypeScript
npm run build:web                                   # Vite production bundle
cargo check --manifest-path src-tauri/Cargo.toml    # Rust + Tauri config/capabilities
```

GitHub Actions (`.github/workflows/build-verify.yml`) automatically runs these checks, tests the frozen sidecar, and builds Windows (`.msi` / `.exe`) and macOS (`.dmg`) installers on pushes to `main`, pull requests, and manual workflow dispatches.

