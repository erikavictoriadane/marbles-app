"""Stubbed Salesforce/MARBLES backend operations.

Replace stubbed functions here with real Salesforce API integrations later.
"""

from datetime import datetime
import os
from pathlib import Path
import sys
import time
from typing import Any

STUB_USERNAME = "user"
STUB_PASSWORD = "password"
STUB_SECURITY_TOKEN = "token123"

STUB_SALES_REPS: dict[str, int] = {
    "Joe": 18367284,
    "Tom": 73462894,
    "Mykal": 12345678,
    "Jennifer": 27464048,
}
STUB_SALES_REPS_DELAY_SECONDS = 2.0
STUB_DEFAULT_LEADS = 1024
STUB_REP_LEADS: dict[str, int] = {
    name: STUB_DEFAULT_LEADS for name in STUB_SALES_REPS
}


def authenticate(username: str, password: str, security_token: str) -> bool:
    """Verify Salesforce credentials (stubbed implementation).

    Returns True only when username, password, and security_token match the
    hardcoded stub values. Replace with real Salesforce authentication later.
    """
    return (
        username == STUB_USERNAME
        and password == STUB_PASSWORD
        and security_token == STUB_SECURITY_TOKEN
    )


def retrieve_sales_reps(delay_seconds: float | None = None) -> dict[str, int]:
    """Retrieve Salesforce sales reps mapped to user IDs (stubbed implementation).

    Sleeps briefly to simulate backend latency so the frontend loading screen
    is visible. Resets stubbed lead counts to STUB_DEFAULT_LEADS.
    Replace with real Salesforce API queries later.
    """
    delay = STUB_SALES_REPS_DELAY_SECONDS if delay_seconds is None else delay_seconds
    if delay > 0:
        time.sleep(delay)
    STUB_REP_LEADS.clear()
    STUB_REP_LEADS.update({name: STUB_DEFAULT_LEADS for name in STUB_SALES_REPS})
    return dict(STUB_SALES_REPS)


def get_downloads_dir() -> Path:
    """Resolve the user's Downloads directory across macOS, Windows, and Linux."""
    downloads_dir = Path.home() / "Downloads"

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            # FOLDERID_Downloads: {374DE290-123F-4565-9164-39C4925E467B}
            folder_id = GUID(
                0x374DE290,
                0x123F,
                0x4565,
                (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B),
            )
            path_ptr = ctypes.c_wchar_p()
            shell32 = ctypes.windll.shell32
            ole32 = ctypes.windll.ole32
            hr = shell32.SHGetKnownFolderPath(
                ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr)
            )
            try:
                if hr == 0 and path_ptr.value:
                    downloads_dir = Path(path_ptr.value)
            finally:
                if path_ptr.value is not None:
                    ole32.CoTaskMemFree(path_ptr)
        except Exception:
            downloads_dir = Path.home() / "Downloads"
    elif sys.platform.startswith("linux"):
        env_dir = os.environ.get("XDG_DOWNLOAD_DIR", "").strip().strip('"').strip("'")
        if env_dir:
            downloads_dir = Path(os.path.expandvars(env_dir)).expanduser()
        else:
            user_dirs_file = Path.home() / ".config" / "user-dirs.dirs"
            try:
                if user_dirs_file.is_file():
                    for line in user_dirs_file.read_text(encoding="utf-8").splitlines():
                        stripped = line.strip()
                        if stripped.startswith("XDG_DOWNLOAD_DIR="):
                            raw = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                            if raw:
                                expanded = raw.replace("$HOME", str(Path.home()))
                                downloads_dir = Path(os.path.expandvars(expanded)).expanduser()
                            break
            except OSError:
                downloads_dir = Path.home() / "Downloads"

    downloads_dir.mkdir(parents=True, exist_ok=True)
    return downloads_dir


def _distribute_leads(total_leads: int, weights: list[int]) -> list[int]:
    """Distribute total_leads across weights using the Largest Remainder Method."""
    if not weights or total_leads <= 0:
        return [0] * len(weights)

    total_weight = sum(weights)
    if total_weight <= 0:
        return [0] * len(weights)

    base = [(total_leads * w) // total_weight for w in weights]
    remainders = [(total_leads * w) % total_weight for w in weights]
    leftover = total_leads - sum(base)

    if leftover > 0:
        ranked_indices = sorted(
            range(len(weights)),
            key=lambda i: (-remainders[i], -weights[i], i),
        )
        for idx in ranked_indices[:leftover]:
            base[idx] += 1

    return base


def submit(
    current_owners: list[dict[str, Any]],
    new_owners: list[dict[str, Any]],
    sales_reps: dict[str, int],
    use_custom_weights: bool = False,
) -> dict[str, Any]:
    """Compute a stubbed lead reassignment breakdown without mutating rep totals."""
    sources: list[dict[str, Any]] = []
    for entry in current_owners:
        rep = entry["rep"]
        requested = str(entry["num_leads"])
        available = STUB_REP_LEADS.get(rep, STUB_DEFAULT_LEADS)
        if requested == "*":
            taken = available
        else:
            taken = min(int(requested), available)
        sources.append(
            {
                "rep": rep,
                "user_id": sales_reps[rep],
                "requested": requested,
                "available_before": available,
                "taken": taken,
                "remaining_after": available - taken,
            }
        )

    total_leads = sum(source["taken"] for source in sources)
    effective_weights = [
        int(entry.get("weight", 1)) if use_custom_weights else 1 for entry in new_owners
    ]
    assigned_counts = _distribute_leads(total_leads, effective_weights)

    recipients: list[dict[str, Any]] = []
    for entry, weight, assigned in zip(new_owners, effective_weights, assigned_counts):
        rep = entry["rep"]
        available = STUB_REP_LEADS.get(rep, STUB_DEFAULT_LEADS)
        recipients.append(
            {
                "rep": rep,
                "user_id": sales_reps[rep],
                "weight": weight,
                "available_before": available,
                "assigned": assigned,
                "total_after": available + assigned,
            }
        )

    return {
        "total_leads_distributed": total_leads,
        "use_custom_weights": use_custom_weights,
        "sources": sources,
        "recipients": recipients,
    }


def export_as_csv(plan: dict[str, Any] | None = None) -> Path:
    """Create an empty reassigned_leads_ddmmyyyy.csv file in the Downloads directory."""
    _ = plan
    downloads_dir = get_downloads_dir()
    filename = f"reassigned_leads_{datetime.now().strftime('%d%m%Y')}.csv"
    target = downloads_dir / filename
    target.write_text("", encoding="utf-8")
    return target


def apply(plan: dict[str, Any] | None = None) -> bool:
    """Apply the stubbed lead reassignment plan by updating in-memory lead counts."""
    if plan:
        for source in plan.get("sources", []):
            rep = source.get("rep")
            taken = int(source.get("taken", 0))
            if isinstance(rep, str) and rep:
                current = STUB_REP_LEADS.get(rep, STUB_DEFAULT_LEADS)
                STUB_REP_LEADS[rep] = max(0, current - taken)

        for recipient in plan.get("recipients", []):
            rep = recipient.get("rep")
            assigned = int(recipient.get("assigned", 0))
            if isinstance(rep, str) and rep:
                current = STUB_REP_LEADS.get(rep, STUB_DEFAULT_LEADS)
                STUB_REP_LEADS[rep] = current + assigned

    return True
