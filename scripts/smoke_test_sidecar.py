#!/usr/bin/env python3
"""Cross-platform smoke test for the frozen MARBLES Python sidecar binary."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request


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
            "rustc was not found in PATH; pass --binary or install Rust to detect the target triple."
        ) from exc

    for line in result.stdout.splitlines():
        if line.startswith("host:"):
            triple = line.split(":", 1)[1].strip()
            if triple:
                return triple
    raise RuntimeError("Could not parse `host:` target triple from `rustc -vV` output.")


def resolve_default_binary() -> Path:
    """Resolve src-tauri/binaries/backend-<triple>[.exe] for the current host."""
    root = Path(__file__).resolve().parent.parent
    triple = detect_rust_target_triple()
    ext = ".exe" if ("windows" in triple.lower() or sys.platform == "win32") else ""
    return root / "src-tauri" / "binaries" / f"backend-{triple}{ext}"


def _read_stream(stream, target_queue: queue.Queue[str | None] | None, sink: list[str] | None) -> None:
    """Read lines from a subprocess pipe into a queue and/or list until EOF."""
    try:
        for line in iter(stream.readline, ""):
            if sink is not None:
                sink.append(line.rstrip("\r\n"))
            if target_queue is not None:
                target_queue.put(line)
    finally:
        if target_queue is not None:
            target_queue.put(None)
        stream.close()


def _wait_for_port(
    stdout_queue: queue.Queue[str | None],
    proc: subprocess.Popen[str],
    timeout_seconds: float = 30.0,
) -> int:
    """Wait for the sidecar to emit `PORT:<port>` on stdout."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"Timed out after {timeout_seconds:.0f}s waiting for sidecar PORT:<port> output."
            )
        try:
            line = stdout_queue.get(timeout=min(0.5, remaining))
        except queue.Empty:
            if proc.poll() is not None:
                raise RuntimeError(
                    f"Sidecar exited prematurely with code {proc.returncode} before reporting PORT."
                )
            continue

        if line is None:
            raise RuntimeError(
                f"Sidecar stdout closed (exit code={proc.poll()}) before reporting PORT."
            )

        stripped = line.strip()
        if stripped.startswith("PORT:"):
            port_str = stripped.removeprefix("PORT:").strip()
            port = int(port_str)
            if not (1 <= port <= 65535):
                raise ValueError(f"Invalid sidecar port reported: {port}")
            return port


def _request_json(
    url: str,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict[str, object]]:
    """Perform an HTTP GET and return (status, lowercased_headers, parsed_json)."""
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw_body = resp.read().decode("utf-8")
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.status, resp_headers, json.loads(raw_body)


def run_smoke_test(binary_path: Path) -> None:
    """Spawn the frozen sidecar binary, verify HTTP/CORS/auth endpoints, and test stdin EOF exit."""
    if not binary_path.is_file():
        raise FileNotFoundError(
            f"Sidecar binary not found at {binary_path}. Run `npm run build:sidecar` first."
        )

    print(f"Testing sidecar binary: {binary_path}", flush=True)
    proc = subprocess.Popen(
        [str(binary_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    stdout_queue: queue.Queue[str | None] = queue.Queue()
    stderr_lines: list[str] = []

    assert proc.stdout is not None
    assert proc.stderr is not None
    assert proc.stdin is not None

    stdout_thread = threading.Thread(
        target=_read_stream,
        args=(proc.stdout, stdout_queue, None),
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=_read_stream,
        args=(proc.stderr, None, stderr_lines),
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()

    failed = False
    try:
        port = _wait_for_port(stdout_queue, proc, timeout_seconds=30.0)
        print(f"PASS: Sidecar reported PORT:{port}", flush=True)

        base_url = f"http://127.0.0.1:{port}"
        origin = "http://tauri.localhost"

        status, resp_headers, health_data = _request_json(
            f"{base_url}/health",
            headers={"Origin": origin},
        )
        assert status == 200, f"Expected 200 from /health, got {status}"
        assert health_data == {"status": "ok", "service": "python-sidecar"}, (
            f"Unexpected /health payload: {health_data}"
        )
        cors_origin = resp_headers.get("access-control-allow-origin")
        assert cors_origin == origin, (
            f"Expected Access-Control-Allow-Origin={origin!r}, got {cors_origin!r}"
        )
        print("PASS: GET /health returned ok with Tauri CORS header", flush=True)

        status, _, config_data = _request_json(f"{base_url}/config/status")
        assert status == 200, f"Expected 200 from /config/status, got {status}"
        assert isinstance(config_data.get("exists"), bool), (
            f"Expected boolean 'exists' in /config/status, got {config_data}"
        )
        config_path = config_data.get("path")
        assert isinstance(config_path, str) and bool(config_path), (
            f"Expected non-empty 'path' in /config/status, got {config_data}"
        )
        print(f"PASS: GET /config/status returned valid payload ({config_path})", flush=True)

        try:
            _request_json(f"{base_url}/sales-reps")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401, f"Expected 401 from /sales-reps, got {exc.code}"
        else:
            raise AssertionError("Expected HTTP 401 from unauthenticated GET /sales-reps")
        print("PASS: GET /sales-reps rejected unauthenticated call with HTTP 401", flush=True)

        proc.stdin.close()
        exit_code = proc.wait(timeout=10)
        assert exit_code == 0, (
            f"Expected clean exit code 0 after stdin EOF, got {exit_code}"
        )
        print("PASS: Sidecar exited cleanly (code=0) on stdin EOF", flush=True)
    except Exception:
        failed = True
        raise
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        stdout_thread.join(timeout=1)
        stderr_thread.join(timeout=1)
        if failed and stderr_lines:
            print("--- Sidecar stderr ---", file=sys.stderr)
            for line in stderr_lines:
                print(line, file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--binary",
        type=Path,
        default=None,
        help="Optional explicit path to the frozen sidecar executable.",
    )
    args = parser.parse_args()
    binary_path = args.binary if args.binary is not None else resolve_default_binary()
    run_smoke_test(binary_path)


if __name__ == "__main__":
    main()
