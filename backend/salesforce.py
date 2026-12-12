"""Salesforce/MARBLES backend operations.

`authenticate()` and `retrieve_sales_reps()` connect to Salesforce via
`simple_salesforce`; remaining operations are stubbed and will be replaced
with real Salesforce integrations.
"""

from datetime import datetime
import os
from pathlib import Path
import sys
from typing import Any

import requests
from simple_salesforce import Salesforce, SalesforceAuthenticationFailed
from simple_salesforce.exceptions import SalesforceError, SalesforceExpiredSession

SALESFORCE_DOMAIN = "login"
SALES_REP_ROLES: tuple[str, ...] = (
    "WebMD Agent 1 - Sales",
    "Manager - Sales",
)


class SalesforceConnectionError(RuntimeError):
    """Raised when the Salesforce login endpoint cannot be reached."""


class SalesforceQueryError(RuntimeError):
    """Raised when a Salesforce SOQL query fails."""


_sf_client: Salesforce | None = None

STUB_DEFAULT_LEADS = 1024
STUB_REP_LEADS: dict[str, int] = {}


def get_salesforce_client() -> Salesforce | None:
    """Return the active authenticated Salesforce client, if any."""
    return _sf_client


def clear_salesforce_client() -> None:
    """Clear any cached Salesforce client."""
    global _sf_client
    _sf_client = None


def authenticate(username: str, password: str, security_token: str) -> bool:
    """Verify Salesforce credentials by connecting via simple_salesforce."""
    global _sf_client
    clear_salesforce_client()

    cleaned_username = username.strip()
    if not all([cleaned_username, password, security_token]):
        return False

    try:
        client = Salesforce(
            username=cleaned_username,
            password=password,
            security_token=security_token,
            domain=SALESFORCE_DOMAIN,
        )
    except SalesforceAuthenticationFailed:
        return False
    except requests.exceptions.RequestException as exc:
        raise SalesforceConnectionError(f"Unable to reach Salesforce: {exc}") from exc

    _sf_client = client
    return True


def retrieve_sales_reps(sf_client: Salesforce | None = None) -> dict[str, str]:
    """Retrieve Salesforce sales reps mapped to user IDs via SOQL.

    Queries both active and inactive users whose UserRole.Name is in
    SALES_REP_ROLES, ordering active users first so active reps retain their
    plain display name and any duplicate names are disambiguated with their ID.
    Also resets stubbed lead counts to STUB_DEFAULT_LEADS for pending stubbed
    reassignment calculations.
    """
    client = sf_client or get_salesforce_client()
    if client is None:
        raise RuntimeError("Not authenticated with Salesforce")

    roles_clause = ", ".join(f"'{role}'" for role in SALES_REP_ROLES)
    query = (
        "SELECT Id, Name, IsActive, UserRole.Name "
        "FROM User "
        f"WHERE UserRole.Name IN ({roles_clause}) "
        "ORDER BY IsActive DESC, Name ASC, Id ASC"
    )

    try:
        results = client.query_all(query)
    except SalesforceExpiredSession:
        clear_salesforce_client()
        raise
    except requests.exceptions.RequestException as exc:
        raise SalesforceConnectionError(f"Unable to reach Salesforce: {exc}") from exc
    except SalesforceError as exc:
        raise SalesforceQueryError(
            f"Failed to retrieve sales reps from Salesforce: {exc}"
        ) from exc

    sales_reps: dict[str, str] = {}
    for record in results.get("records", []):
        user_id = (record.get("Id") or "").strip()
        name = (record.get("Name") or "").strip()
        if not user_id or not name:
            continue
        key = name if name not in sales_reps else f"{name} ({user_id})"
        sales_reps[key] = user_id

    STUB_REP_LEADS.clear()
    STUB_REP_LEADS.update({rep_name: STUB_DEFAULT_LEADS for rep_name in sales_reps})
    return sales_reps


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
    sales_reps: dict[str, str],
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
