#!/usr/bin/env python3
"""Freeze the Python FastAPI backend with PyInstaller and place it in src-tauri/binaries/."""

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path


def detect_rust_target_triple() -> str:
    """Return the Rust host target triple reported by `rustc -vV`."""
    try:
        result = subprocess.run(
            ["rustc", "-vV"],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "rustc was not found in PATH; install Rust so the Tauri target triple can be detected."
        ) from exc

    for line in result.stdout.splitlines():
        if line.startswith("host:"):
            triple = line.split(":", 1)[1].strip()
            if triple:
                return triple
    raise RuntimeError("Could not parse `host:` target triple from `rustc -vV` output.")


def run_command(cmd: list[str], cwd: Path | None = None) -> None:
    """Run a subprocess command and raise immediately on failure."""
    print(f"+ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=True)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    backend_dir = root / "backend"
    binaries_dir = root / "src-tauri" / "binaries"

    triple = detect_rust_target_triple()
    ext = ".exe" if ("windows" in triple.lower() or sys.platform == "win32") else ""
    output_binary = binaries_dir / f"backend-{triple}{ext}"

    pyinstaller_args = [
        "--onefile",
        "--name",
        "backend",
        "--distpath",
        str(backend_dir / "dist"),
        "--workpath",
        str(backend_dir / "build"),
        "--specpath",
        str(backend_dir / "build"),
        "--clean",
        "--noconfirm",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.asyncio",
        "--hidden-import",
        "uvicorn.protocols.http.h11_impl",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--collect-data",
        "certifi",
        str(backend_dir / "main.py"),
    ]

    uv_bin = shutil.which("uv")
    if uv_bin:
        run_command([uv_bin, "sync", "--group", "dev"], cwd=backend_dir)
        run_command(
            [uv_bin, "run", "--project", str(backend_dir), "pyinstaller", *pyinstaller_args],
            cwd=root,
        )
    else:
        venv_dir = backend_dir / ".venv"
        if not venv_dir.exists():
            run_command([sys.executable, "-m", "venv", str(venv_dir)], cwd=backend_dir)
        bin_dir = venv_dir / ("Scripts" if os.name == "nt" else "bin")
        pip_bin = bin_dir / ("pip.exe" if os.name == "nt" else "pip")
        pyinstaller_bin = bin_dir / ("pyinstaller.exe" if os.name == "nt" else "pyinstaller")
        run_command([str(pip_bin), "install", "-r", str(backend_dir / "requirements.txt")], cwd=backend_dir)
        run_command([str(pyinstaller_bin), *pyinstaller_args], cwd=root)

    built_binary = backend_dir / "dist" / f"backend{ext}"
    if not built_binary.exists():
        raise FileNotFoundError(f"Expected PyInstaller output at {built_binary}, but it was not found.")

    binaries_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built_binary, output_binary)
    if os.name != "nt":
        current_mode = output_binary.stat().st_mode
        output_binary.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    size_mb = output_binary.stat().st_size / (1024 * 1024)
    print(f"Built sidecar binary: {output_binary} ({size_mb:.1f} MiB)", flush=True)


if __name__ == "__main__":
    main()
