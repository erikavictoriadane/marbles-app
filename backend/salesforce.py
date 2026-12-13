"""Salesforce/MARBLES backend operations.

`authenticate()`, `retrieve_sales_reps()`, `submit()`, `export_as_csv()`, and
`apply()` connect to Salesforce via `simple_salesforce` for querying,
Master Audit CSV exports, and Bulk API Account/Contact owner updates.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
import concurrent.futures
import csv
from datetime import datetime
import os
from pathlib import Path
import random
import re
import sys
import threading
from typing import Any

import requests
from simple_salesforce import Salesforce, SalesforceAuthenticationFailed
from simple_salesforce.exceptions import SalesforceError, SalesforceExpiredSession

SALESFORCE_DOMAIN = "login"
SALES_REP_ROLES: tuple[str, ...] = (
    "WebMD Agent 1 - Sales",
    "Manager - Sales",
)

# Cap contacts per account so a single large account doesn't dominate a rep's batch
MAX_CONTACTS_PER_ACCOUNT = 25

# Name and email text exclusions (matching ReassignConversicaAccounts.py)
NAME_EXCLUSIONS: tuple[str, ...] = (
    "IBQATEST", "Dental", "Dentist", "DDS", "Dentistry", "Smiles", "Tooth",
    "Orthodontics", "Bad Lead", "Bad", "dead", "duplicate", "dupe", "patient",
    "billing", "Mind", "Mental", "Counseling", "psychology", "therapist",
    "Family Medical Clinic", "Pierre Physician Group",
)

EMAIL_EXCLUSIONS: tuple[str, ...] = (
    "dentist", "dds", "dentistry", "smiles", "tooth", "orthodontics",
    "jourrapide.com", "teleworm.us", "rhyta.com", "yandex.com", "dayrep.com",
    "armyspy.com", "eth_creator", "ibpxl.com", "internetbrands.com",
)

# Known validation-failing IDs in Salesforce org
FAILING_CONTACT_IDS: frozenset[str] = frozenset({"0035d00006rb8VG", "0035d00006rb6Df"})
FAILING_ACCOUNT_IDS: frozenset[str] = frozenset({
    "0015d00004MIlpSAAT",
    "0015d00004MIlpS",
    "0015d00003f8ePmAAI",
    "0015d00003f8ePm",
})

CSV_AUDIT_COLUMNS: tuple[str, ...] = (
    "AccountId",
    "AccountName",
    "AccountLastActivityDate",
    "ContactId",
    "FirstName",
    "LastName",
    "Email",
    "Phone",
    "Original_Owner_Name",
    "Original_Owner_Id",
    "New_Owner_Name",
    "New_Owner_Id",
)

_NAME_EXCLUSION_RE = re.compile(
    "|".join(re.escape(term) for term in NAME_EXCLUSIONS),
    re.IGNORECASE,
)
_EMAIL_EXCLUSION_RE = re.compile(
    "|".join(re.escape(term) for term in EMAIL_EXCLUSIONS),
    re.IGNORECASE,
)


class SalesforceConnectionError(RuntimeError):
    """Raised when the Salesforce login endpoint cannot be reached."""


class SalesforceQueryError(RuntimeError):
    """Raised when a Salesforce SOQL query fails."""


class InsufficientEligibleContactsError(ValueError):
    """Raised when a source rep has fewer eligible contacts than requested."""


_sf_client: Salesforce | None = None
_pending_reassignment_data: dict[str, Any] | None = None


def get_salesforce_client() -> Salesforce | None:
    """Return the active authenticated Salesforce client, if any."""
    return _sf_client


def get_pending_reassignment_data() -> dict[str, Any] | None:
    """Return the latest calculated account/contact reassignment records, if any."""
    return _pending_reassignment_data


def clear_pending_reassignment_data() -> None:
    """Clear any cached pending account/contact reassignment records."""
    global _pending_reassignment_data
    _pending_reassignment_data = None


def clear_salesforce_client() -> None:
    """Clear any cached Salesforce client and pending reassignment records."""
    global _sf_client
    _sf_client = None
    clear_pending_reassignment_data()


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


def _run_soql_query(
    client: Salesforce,
    query: str,
    page_cb: Callable[[int, int, bool], None] | None = None,
) -> list[dict[str, Any]]:
    """Execute a SOQL query and optionally emit per-page progress updates."""
    try:
        if page_cb is None:
            results = client.query_all(query)
            return list(results.get("records", []))

        all_records: list[dict[str, Any]] = []
        result = client.query(query)
        while True:
            batch = result.get("records", [])
            all_records.extend(batch)
            done = bool(result.get("done", True))
            total_size = int(result.get("totalSize", len(all_records)) or len(all_records))
            page_cb(len(all_records), total_size, done)
            if done:
                return all_records
            result = client.query_more(result["nextRecordsUrl"], identifier_is_url=True)
    except SalesforceExpiredSession:
        clear_salesforce_client()
        raise
    except requests.exceptions.RequestException as exc:
        raise SalesforceConnectionError(f"Unable to reach Salesforce: {exc}") from exc
    except SalesforceError as exc:
        raise SalesforceQueryError(f"Salesforce SOQL query failed: {exc}") from exc


def retrieve_sales_reps(sf_client: Salesforce | None = None) -> dict[str, str]:
    """Retrieve Salesforce sales reps mapped to user IDs via SOQL.

    Queries both active and inactive users whose UserRole.Name is in
    SALES_REP_ROLES, ordering active users first so active reps retain their
    plain display name and any duplicate names are disambiguated with their ID.
    """
    client = sf_client or get_salesforce_client()
    if client is None:
        raise RuntimeError("Not authenticated with Salesforce")

    clear_pending_reassignment_data()

    roles_clause = ", ".join(f"'{role}'" for role in SALES_REP_ROLES)
    query = (
        "SELECT Id, Name, IsActive, UserRole.Name "
        "FROM User "
        f"WHERE UserRole.Name IN ({roles_clause}) "
        "ORDER BY IsActive DESC, Name ASC, Id ASC"
    )

    records = _run_soql_query(client, query)

    sales_reps: dict[str, str] = {}
    for record in records:
        user_id = (record.get("Id") or "").strip()
        name = (record.get("Name") or "").strip()
        if not user_id or not name:
            continue
        key = name if name not in sales_reps else f"{name} ({user_id})"
        sales_reps[key] = user_id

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
            shell32 = ctypes.windll.shell32
            ole32 = ctypes.windll.ole32

            sh_get_known_folder_path = shell32.SHGetKnownFolderPath
            sh_get_known_folder_path.argtypes = [
                ctypes.POINTER(GUID),
                wintypes.DWORD,
                wintypes.HANDLE,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            sh_get_known_folder_path.restype = ctypes.c_long

            co_task_mem_free = ole32.CoTaskMemFree
            co_task_mem_free.argtypes = [ctypes.c_void_p]
            co_task_mem_free.restype = None

            path_ptr = ctypes.c_void_p()
            hr = sh_get_known_folder_path(
                ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr)
            )
            try:
                if hr == 0 and path_ptr.value:
                    downloads_dir = Path(ctypes.wstring_at(path_ptr.value))
            finally:
                if path_ptr.value:
                    co_task_mem_free(path_ptr)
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


def _build_source_rep_queries(rep_id: str) -> dict[str, str]:
    """Build the four read-only SOQL queries for a source sales rep."""
    return {
        "tasks": f"""
            SELECT AccountId
            FROM Task
            WHERE Account.OwnerId = '{rep_id}'
              AND AccountId != null
              AND (IsClosed = false OR ActivityDate >= TODAY)
        """,
        "events": f"""
            SELECT AccountId
            FROM Event
            WHERE Account.OwnerId = '{rep_id}'
              AND AccountId != null
              AND (StartDateTime >= TODAY OR ActivityDate >= TODAY)
        """,
        "opportunities": f"""
            SELECT AccountId
            FROM Opportunity
            WHERE Account.OwnerId = '{rep_id}'
              AND AccountId != null
              AND IsClosed = false
              AND StageName IN ('Demo Scheduled', 'Demo Rescheduled')
        """,
        "contacts": f"""
            SELECT Id, FirstName, LastName, Email, Phone,
                   AccountId, Account.Name, Account.OwnerId, Account.Owner.Name,
                   Account.LastActivityDate, Account.Market__c, Account.Brand__c,
                   Contact.Most_Recent_Campaign_Name__c
            FROM Contact
            WHERE Account.OwnerId = '{rep_id}'
              AND Account.RecordType.Name = 'WebMD'
              AND (Account.LastActivityDate < LAST_N_DAYS:7 OR Account.LastActivityDate = null)
              AND (Account.No_of_active_orders__c = 0 OR Account.No_of_active_orders__c = null)
              AND (Account.Account_Hierarchy_Type__c NOT IN ('Child', 'WebMD Billing', 'WebMD Doctor') OR Account.Account_Hierarchy_Type__c = null)
              AND Account.Do_Not_Email__c = false
              AND (Account.Market__c != 'Dental' OR Account.Market__c = null)
              AND (Account.Brand__c != 'DentalFind' OR Account.Brand__c = null)
              AND HasOptedOutOfEmail = false
              AND Email != null
              AND (Account_Status__c NOT IN ('Active', 'Cancelled', 'Dupe', 'Duplicate') OR Account_Status__c = null)
              AND Id IN (
                  SELECT ContactId
                  FROM CampaignMember
                  WHERE Campaign.Name LIKE '%ConversicaOpeners%'
                    AND Campaign.Name LIKE '%SENT%'
                    AND Campaign.IsActive = true
              )
        """,
    }


def _filter_eligible_contacts_by_account(
    raw_by_kind: dict[str, list[dict[str, Any]]],
    max_contacts_per_account: int | None = MAX_CONTACTS_PER_ACCOUNT,
) -> dict[str, list[dict[str, Any]]]:
    """Apply busy-account, text, failing-ID, and account-size filters."""
    busy_account_ids: set[str] = set()
    for kind in ("tasks", "events", "opportunities"):
        for record in raw_by_kind.get(kind, []):
            acc_id = record.get("AccountId")
            if acc_id:
                busy_account_ids.add(acc_id)

    seen_contact_ids: set[str] = set()
    by_account: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for record in raw_by_kind.get("contacts", []):
        contact_id = (record.get("Id") or "").strip()
        account_id = (record.get("AccountId") or "").strip()
        if not contact_id or not account_id:
            continue
        if contact_id in seen_contact_ids:
            continue
        seen_contact_ids.add(contact_id)

        if account_id in busy_account_ids:
            continue

        account_info = record.get("Account") or {}
        account_name = (account_info.get("Name") or "").strip()
        email = (record.get("Email") or "").strip()

        if _NAME_EXCLUSION_RE.search(account_name):
            continue
        if _EMAIL_EXCLUSION_RE.search(email):
            continue
        if contact_id in FAILING_CONTACT_IDS or contact_id[:15] in FAILING_CONTACT_IDS:
            continue
        if account_id in FAILING_ACCOUNT_IDS or account_id[:15] in FAILING_ACCOUNT_IDS:
            continue

        by_account[account_id].append(record)

    return {
        acc_id: contacts
        for acc_id, contacts in by_account.items()
        if max_contacts_per_account is None or len(contacts) <= max_contacts_per_account
    }


def _sample_accounts_for_contact_target(
    acc_counts: dict[str, int],
    target_contacts: int,
    seed: int = 42,
) -> tuple[list[str], int]:
    """Deterministically sample whole accounts until cumulative contacts approach target_contacts."""
    account_ids = sorted(acc_counts.keys())
    rng = random.Random(seed)
    rng.shuffle(account_ids)

    selected: list[str] = []
    running_contacts = 0
    for acc_id in account_ids:
        c_cnt = acc_counts[acc_id]
        if running_contacts >= target_contacts:
            break
        if running_contacts > 0 and abs((running_contacts + c_cnt) - target_contacts) > abs(
            running_contacts - target_contacts
        ):
            continue
        selected.append(acc_id)
        running_contacts += c_cnt

    return selected, running_contacts


_QUERY_PROGRESS_WEIGHTS: dict[str, float] = {
    "tasks": 1.5,
    "events": 0.5,
    "opportunities": 0.5,
    "contacts": 5.5,
}


def submit(
    current_owners: list[dict[str, Any]],
    new_owners: list[dict[str, Any]],
    sales_reps: dict[str, str],
    use_custom_weights: bool = False,
    sf_client: Salesforce | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Query eligible Salesforce accounts/contacts and compute an account-preserving reassignment plan."""
    global _pending_reassignment_data

    client = sf_client or get_salesforce_client()
    if client is None:
        raise RuntimeError("Not authenticated with Salesforce")

    clear_pending_reassignment_data()

    total_queries = 4 * len(current_owners)
    total_weight = sum(_QUERY_PROGRESS_WEIGHTS.values()) * len(current_owners)
    progress_lock = threading.Lock()
    query_fractions: dict[tuple[str, str], float] = {}
    completed_query_keys: set[tuple[str, str]] = set()
    rep_contacts_fetched: dict[str, int] = {entry["rep"]: 0 for entry in current_owners}
    rep_contacts_total: dict[str, int] = {entry["rep"]: 0 for entry in current_owners}
    last_percent = 0

    def emit_progress(stage: str, percent: float, message: str) -> None:
        nonlocal last_percent
        if progress_cb is None:
            return
        clamped = max(last_percent, max(0, min(100, int(round(percent)))))
        last_percent = clamped
        progress_cb(
            {
                "active": stage not in ("idle", "complete", "error"),
                "stage": stage,
                "percent": clamped,
                "message": message,
                "completed_queries": len(completed_query_keys),
                "total_queries": total_queries,
                "contacts_fetched": sum(rep_contacts_fetched.values()),
                "contacts_total": sum(rep_contacts_total.values()),
            }
        )

    def make_page_cb(rep_name: str, kind: str) -> Callable[[int, int, bool], None] | None:
        if progress_cb is None:
            return None

        def _on_page(fetched: int, total_size: int, done: bool) -> None:
            with progress_lock:
                if done:
                    fraction = 1.0
                    completed_query_keys.add((rep_name, kind))
                elif total_size > 0:
                    fraction = min(0.98, fetched / total_size)
                else:
                    fraction = 0.5
                key = (rep_name, kind)
                if fraction > query_fractions.get(key, 0.0):
                    query_fractions[key] = fraction

                if kind == "contacts":
                    rep_contacts_fetched[rep_name] = fetched
                    rep_contacts_total[rep_name] = max(rep_contacts_total[rep_name], total_size, fetched)

                weighted_done = sum(
                    _QUERY_PROGRESS_WEIGHTS[q_kind] * frac
                    for (_, q_kind), frac in query_fractions.items()
                )
                ratio = weighted_done / total_weight if total_weight > 0 else 1.0
                pct = 2.0 + ratio * 86.0

                c_fetched = sum(rep_contacts_fetched.values())
                c_total = sum(rep_contacts_total.values())
                done_q = len(completed_query_keys)
                if c_total > 0:
                    msg = (
                        f"Querying Salesforce ({c_fetched:,} / {c_total:,} contacts"
                        f" • {done_q}/{total_queries} queries done)"
                    )
                else:
                    msg = f"Querying Salesforce ({done_q}/{total_queries} queries done)"
                emit_progress("querying", pct, msg)

        return _on_page

    with progress_lock:
        emit_progress(
            "querying",
            2,
            f"Starting Salesforce queries for {len(current_owners)} rep(s)...",
        )

    # Phase 1: Query all source reps' Tasks, Events, Opportunities, and Contacts concurrently
    raw_by_rep: dict[str, dict[str, list[dict[str, Any]]]] = {
        entry["rep"]: {} for entry in current_owners
    }
    max_workers = max(1, min(8, 4 * len(current_owners)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map: dict[concurrent.futures.Future[list[dict[str, Any]]], tuple[str, str]] = {}
        for entry in current_owners:
            rep_name = entry["rep"]
            rep_id = sales_reps[rep_name]
            for kind, query in _build_source_rep_queries(rep_id).items():
                future = executor.submit(
                    _run_soql_query,
                    client,
                    query,
                    make_page_cb(rep_name, kind),
                )
                future_map[future] = (rep_name, kind)

        for future in concurrent.futures.as_completed(future_map):
            rep_name, kind = future_map[future]
            raw_by_rep[rep_name][kind] = future.result()

    with progress_lock:
        emit_progress(
            "filtering",
            90,
            "Filtering exclusions and sampling whole accounts...",
        )

    # Filter and sample whole accounts for each source rep
    sources_summary: list[dict[str, Any]] = []
    sampled_by_source: list[dict[str, Any]] = []

    for rep_idx, entry in enumerate(current_owners):
        rep_name = entry["rep"]
        rep_id = sales_reps[rep_name]
        requested = str(entry["num_leads"])

        eligible_by_account = _filter_eligible_contacts_by_account(
            raw_by_rep[rep_name],
            max_contacts_per_account=None if requested == "*" else MAX_CONTACTS_PER_ACCOUNT,
        )
        available_accounts = len(eligible_by_account)
        acc_counts = {acc_id: len(contacts) for acc_id, contacts in eligible_by_account.items()}
        available_contacts = sum(acc_counts.values())

        if requested == "*":
            sampled_acc_ids = sorted(eligible_by_account.keys())
            sampled_contact_count = available_contacts
        else:
            target_contacts = int(requested)
            if available_contacts < target_contacts:
                raise InsufficientEligibleContactsError(
                    f"Insufficient eligible contacts for {rep_name}: requested ~{target_contacts}, "
                    f"but only found {available_contacts} across {available_accounts} eligible accounts. "
                    "Enter a lower number or '*' to pull all available."
                )
            sampled_acc_ids, sampled_contact_count = _sample_accounts_for_contact_target(
                acc_counts,
                target_contacts,
                seed=42 + rep_idx,
            )

        sampled_accounts_map = {
            acc_id: eligible_by_account[acc_id] for acc_id in sampled_acc_ids
        }
        sampled_by_source.append(
            {
                "rep": rep_name,
                "user_id": rep_id,
                "accounts": sampled_accounts_map,
            }
        )
        sources_summary.append(
            {
                "rep": rep_name,
                "user_id": rep_id,
                "requested": requested,
                "available_accounts": available_accounts,
                "available_contacts": available_contacts,
                "accounts_taken": len(sampled_acc_ids),
                "contacts_taken": sampled_contact_count,
                "available_before": available_contacts,
                "taken": sampled_contact_count,
                "remaining_after": available_contacts - sampled_contact_count,
            }
        )

    total_contacts = sum(item["contacts_taken"] for item in sources_summary)
    total_accounts = sum(item["accounts_taken"] for item in sources_summary)
    if total_contacts == 0:
        raise InsufficientEligibleContactsError(
            "No eligible contacts were found across the selected source reps."
        )

    with progress_lock:
        emit_progress(
            "distributing",
            96,
            "Balancing whole accounts across receiving reps...",
        )

    # Phase 2: Balanced whole-account assignment to receiving reps (LPT greedy load balancing)
    dest_reps = [
        {
            "rep": entry["rep"],
            "id": sales_reps[entry["rep"]],
            "weight": int(entry.get("weight", 1)) if use_custom_weights else 1,
        }
        for entry in new_owners
    ]
    dest_contact_totals: dict[str, int] = {r["id"]: 0 for r in dest_reps}
    dest_account_totals: dict[str, int] = {r["id"]: 0 for r in dest_reps}
    account_to_new_rep: dict[str, dict[str, str]] = {}

    for source_data in sampled_by_source:
        accounts_map: dict[str, list[dict[str, Any]]] = source_data["accounts"]
        sorted_accs = sorted(
            ((acc_id, len(contacts)) for acc_id, contacts in accounts_map.items()),
            key=lambda item: (-item[1], item[0]),
        )
        source_dest_counts: dict[str, int] = {r["id"]: 0 for r in dest_reps}

        for acc_id, c_cnt in sorted_accs:
            chosen_rep = min(
                dest_reps,
                key=lambda r: (
                    (source_dest_counts[r["id"]] + c_cnt) / r["weight"],
                    (dest_contact_totals[r["id"]] + c_cnt) / r["weight"],
                    -r["weight"],
                    r["rep"],
                ),
            )
            account_to_new_rep[acc_id] = {
                "user_id": chosen_rep["id"],
                "rep": chosen_rep["rep"],
            }
            source_dest_counts[chosen_rep["id"]] += c_cnt
            dest_contact_totals[chosen_rep["id"]] += c_cnt
            dest_account_totals[chosen_rep["id"]] += 1

    # Cache concrete account and contact assignment rows for future CSV export / bulk API apply
    assigned_accounts: list[dict[str, Any]] = []
    assigned_contacts: list[dict[str, Any]] = []
    for source_data in sampled_by_source:
        orig_rep_name = source_data["rep"]
        orig_rep_id = source_data["user_id"]
        for acc_id, contacts in source_data["accounts"].items():
            new_owner = account_to_new_rep[acc_id]
            first_contact = contacts[0]
            account_info = first_contact.get("Account") or {}
            account_name = account_info.get("Name") or ""
            last_activity_date = account_info.get("LastActivityDate")

            assigned_accounts.append(
                {
                    "Id": acc_id,
                    "OwnerId": new_owner["user_id"],
                    "New Owner Name": new_owner["rep"],
                    "Account Name": account_name,
                    "Original Owner Name": orig_rep_name,
                    "Original Owner Id": orig_rep_id,
                    "Account LastActivityDate": last_activity_date,
                }
            )

            for contact in contacts:
                first_name = contact.get("FirstName") or ""
                last_name = contact.get("LastName") or ""
                contact_name = f"{first_name} {last_name}".strip()
                assigned_contacts.append(
                    {
                        "Id": contact["Id"],
                        "OwnerId": new_owner["user_id"],
                        "AccountId": acc_id,
                        "Account Name": account_name,
                        "First Name": contact.get("FirstName"),
                        "Last Name": contact.get("LastName"),
                        "Contact Name": contact_name,
                        "Email": contact.get("Email"),
                        "Phone": contact.get("Phone"),
                        "New Owner Name": new_owner["rep"],
                        "Original Owner Name": orig_rep_name,
                        "Original Owner Id": orig_rep_id,
                        "Account LastActivityDate": last_activity_date,
                    }
                )

    _pending_reassignment_data = {
        "accounts": assigned_accounts,
        "contacts": assigned_contacts,
    }

    recipients_summary = [
        {
            "rep": r["rep"],
            "user_id": r["id"],
            "weight": r["weight"],
            "accounts_assigned": dest_account_totals[r["id"]],
            "contacts_assigned": dest_contact_totals[r["id"]],
            "assigned": dest_contact_totals[r["id"]],
        }
        for r in dest_reps
    ]

    with progress_lock:
        emit_progress("complete", 100, "Distribution ready.")

    return {
        "total_accounts_distributed": total_accounts,
        "total_contacts_distributed": total_contacts,
        "total_leads_distributed": total_contacts,
        "use_custom_weights": use_custom_weights,
        "sources": sources_summary,
        "recipients": recipients_summary,
    }


def _resolve_downloads_file_path(downloads_dir: Path, prefix: str, ext: str) -> Path:
    """Return a non-colliding <prefix>_ddmmyyyy[_N].<ext> path inside downloads_dir."""
    stem = f"{prefix}_{datetime.now().strftime('%d%m%Y')}"
    candidate = downloads_dir / f"{stem}.{ext}"
    if not candidate.exists():
        return candidate

    suffix = 2
    while True:
        numbered = downloads_dir / f"{stem}_{suffix}.{ext}"
        if not numbered.exists():
            return numbered
        suffix += 1


def export_as_csv(
    plan: dict[str, Any] | None = None,
    output_dir: Path | None = None,
    pending_data: dict[str, Any] | None = None,
) -> Path:
    """Export the pending reassignment audit CSV to the user's Downloads directory."""
    _ = plan
    pending = pending_data if pending_data is not None else get_pending_reassignment_data()
    contacts = pending.get("contacts", []) if pending else []
    if not contacts:
        raise ValueError(
            "No reassignment data available to export. Submit a reassignment first."
        )

    rows = [
        {
            "AccountId": contact.get("AccountId") or "",
            "AccountName": contact.get("Account Name") or "",
            "AccountLastActivityDate": contact.get("Account LastActivityDate") or "",
            "ContactId": contact.get("Id") or "",
            "FirstName": contact.get("First Name") or "",
            "LastName": contact.get("Last Name") or "",
            "Email": contact.get("Email") or "",
            "Phone": contact.get("Phone") or "",
            "Original_Owner_Name": contact.get("Original Owner Name") or "",
            "Original_Owner_Id": contact.get("Original Owner Id") or "",
            "New_Owner_Name": contact.get("New Owner Name") or "",
            "New_Owner_Id": contact.get("OwnerId") or "",
        }
        for contact in contacts
    ]
    rows.sort(
        key=lambda row: (
            row["New_Owner_Name"],
            row["AccountName"],
            row["AccountId"],
            row["ContactId"],
        )
    )

    downloads_dir = output_dir or get_downloads_dir()
    downloads_dir.mkdir(parents=True, exist_ok=True)
    target = _resolve_downloads_file_path(downloads_dir, "reassigned_leads", "csv")

    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_AUDIT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    return target


_ERROR_CODE_LABELS: dict[str, str] = {
    "DUPLICATES_DETECTED": "Duplicate Record (DUPLICATES_DETECTED)",
    "DUPLICATE_VALUE": "Duplicate Record (DUPLICATE_VALUE)",
    "INSUFFICIENT_ACCESS_OR_READONLY": "Permissions Error (INSUFFICIENT_ACCESS_OR_READONLY)",
    "INSUFFICIENT_ACCESS_ON_CROSS_REFERENCE_ENTITY": (
        "Permissions Error (INSUFFICIENT_ACCESS_ON_CROSS_REFERENCE_ENTITY)"
    ),
    "FIELD_CUSTOM_VALIDATION_EXCEPTION": (
        "Validation Rule Error (FIELD_CUSTOM_VALIDATION_EXCEPTION)"
    ),
    "UNABLE_TO_LOCK_ROW": "Record Lock Error (UNABLE_TO_LOCK_ROW)",
    "ENTITY_IS_DELETED": "Deleted Record (ENTITY_IS_DELETED)",
    "INACTIVE_OWNER_OR_USER": "Inactive Owner (INACTIVE_OWNER_OR_USER)",
}
_STATUS_CODE_PREFIX_RE = re.compile(r"^([A-Z][A-Z0-9_]{2,})\s*:")


def _normalize_error_type(status_code: str | None, message: str) -> str:
    """Normalize a Salesforce Bulk API error into a deduplicatable category label."""
    code = (status_code or "").strip().upper()
    if not code and message:
        match = _STATUS_CODE_PREFIX_RE.match(message.strip())
        if match:
            code = match.group(1)

    if code:
        if code in _ERROR_CODE_LABELS:
            return _ERROR_CODE_LABELS[code]
        return f"{code.replace('_', ' ').title()} ({code})"

    lowered = message.lower()
    if "duplicate" in lowered:
        return "Duplicate Record"
    if "permission" in lowered or "insufficient access" in lowered:
        return "Permissions Error"
    if "validation" in lowered:
        return "Validation Rule Error"
    if "unable to lock" in lowered or "lock" in lowered:
        return "Record Lock Error"
    if "connection" in lowered or "timed out" in lowered or "timeout" in lowered:
        return "Connection Error"

    cleaned = " ".join(message.split())
    if len(cleaned) > 80:
        return cleaned[:77] + "..."
    return cleaned or "Unknown Salesforce Error"


def _extract_record_error_details(raw_errors: Any, raw_message: Any) -> tuple[str, str]:
    """Extract (error_type, detail_message) from a bulk result's error payload."""
    status_code: str | None = None
    messages: list[str] = []

    if isinstance(raw_errors, list):
        for item in raw_errors:
            if isinstance(item, dict):
                if not status_code and item.get("statusCode"):
                    status_code = str(item.get("statusCode"))
                msg = str(item.get("message") or "").strip()
                fields = item.get("fields")
                if isinstance(fields, list) and fields:
                    field_str = ", ".join(str(f) for f in fields if f)
                    if field_str:
                        msg = f"{msg} [fields: {field_str}]" if msg else f"fields: {field_str}"
                if msg:
                    messages.append(msg)
                elif item.get("statusCode"):
                    messages.append(str(item.get("statusCode")))
            elif item:
                messages.append(str(item).strip())
    elif isinstance(raw_errors, dict):
        if raw_errors.get("statusCode"):
            status_code = str(raw_errors.get("statusCode"))
        msg = str(raw_errors.get("message") or "").strip()
        if msg:
            messages.append(msg)
    elif raw_errors:
        messages.append(str(raw_errors).strip())

    if not messages and raw_message:
        messages.append(str(raw_message).strip())

    detail = "; ".join(messages) if messages else "Unknown bulk update failure"
    return _normalize_error_type(status_code, detail), detail


def _run_bulk_update(
    client: Salesforce,
    object_name: str,
    payload: list[dict[str, str]],
) -> dict[str, Any]:
    """Execute a Salesforce Bulk API v1 update for Account or Contact records."""
    if not payload:
        return {"attempted": 0, "succeeded": 0, "failed": 0, "errors": []}

    attempted = len(payload)
    try:
        bulk_obj = getattr(client.bulk, object_name)
        results = list(bulk_obj.update(payload, batch_size=10000, use_serial=False))
    except SalesforceExpiredSession:
        clear_salesforce_client()
        raise
    except requests.exceptions.RequestException as exc:
        detail = str(exc)
        return {
            "attempted": attempted,
            "succeeded": 0,
            "failed": attempted,
            "errors": [
                {
                    "object_name": object_name,
                    "record_id": "ALL",
                    "owner_id": "",
                    "error_type": "Connection Error",
                    "detail": detail,
                }
            ],
        }
    except SalesforceError as exc:
        detail = str(exc)
        status = getattr(exc, "status", None)
        code = str(status) if status and not str(status).isdigit() else None
        return {
            "attempted": attempted,
            "succeeded": 0,
            "failed": attempted,
            "errors": [
                {
                    "object_name": object_name,
                    "record_id": "ALL",
                    "owner_id": "",
                    "error_type": _normalize_error_type(code, detail),
                    "detail": detail,
                }
            ],
        }
    except Exception as exc:
        detail = str(exc) or exc.__class__.__name__
        return {
            "attempted": attempted,
            "succeeded": 0,
            "failed": attempted,
            "errors": [
                {
                    "object_name": object_name,
                    "record_id": "ALL",
                    "owner_id": "",
                    "error_type": _normalize_error_type(None, detail),
                    "detail": detail,
                }
            ],
        }

    succeeded = 0
    errors: list[dict[str, str]] = []
    for idx, res in enumerate(results):
        if isinstance(res, dict) and res.get("success"):
            succeeded += 1
            continue

        row_payload = payload[idx] if idx < len(payload) else {}
        record_id = str(
            (res.get("id") if isinstance(res, dict) else None)
            or row_payload.get("Id")
            or f"index {idx}"
        )
        owner_id = str(row_payload.get("OwnerId") or "")
        raw_errors = res.get("errors") if isinstance(res, dict) else res
        raw_message = res.get("message") if isinstance(res, dict) else None
        error_type, detail = _extract_record_error_details(raw_errors, raw_message)
        errors.append(
            {
                "object_name": object_name,
                "record_id": record_id,
                "owner_id": owner_id,
                "error_type": error_type,
                "detail": detail,
            }
        )

    failed = max(len(errors), attempted - succeeded)
    return {
        "attempted": attempted,
        "succeeded": succeeded,
        "failed": failed,
        "errors": errors,
    }


def _write_error_log(
    error_entries: list[dict[str, Any]],
    summary: dict[str, int],
    unique_errors: list[dict[str, Any]],
    output_dir: Path | None = None,
) -> Path:
    """Write all Bulk API reassignment failure details to Downloads/reassignment_errors_<ddmmyyyy>.txt."""
    downloads_dir = output_dir or get_downloads_dir()
    downloads_dir.mkdir(parents=True, exist_ok=True)
    target = _resolve_downloads_file_path(downloads_dir, "reassignment_errors", "txt")

    lines = [
        "MARBLES Lead Reassignment Error Report",
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        (
            f"Accounts: {summary['accounts_succeeded']} succeeded, "
            f"{summary['accounts_failed']} failed (of {summary['accounts_attempted']})"
        ),
        (
            f"Contacts: {summary['contacts_succeeded']} succeeded, "
            f"{summary['contacts_failed']} failed (of {summary['contacts_attempted']})"
        ),
        "",
        "Unique Error Types:",
    ]
    for err in unique_errors:
        lines.append(f"  - {err['error_type']}: {err['count']}")

    lines.extend(["", "Detailed Errors:"])
    for entry in error_entries:
        lines.append(
            f"[{entry['object_name']}] {entry['record_id']} | "
            f"TargetOwnerId={entry['owner_id'] or 'N/A'} | "
            f"{entry['error_type']} | {entry['detail']}"
        )

    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def apply(
    plan: dict[str, Any] | None = None,
    sf_client: Salesforce | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Bulk-update Account and Contact owners in Salesforce, log errors, and export CSV."""
    client = sf_client or get_salesforce_client()
    if client is None:
        raise RuntimeError("Not authenticated with Salesforce")

    pending = get_pending_reassignment_data()
    accounts = pending.get("accounts", []) if pending else []
    contacts = pending.get("contacts", []) if pending else []
    if not accounts and not contacts:
        raise ValueError(
            "No reassignment data available to apply. Submit a reassignment first."
        )

    account_payload: list[dict[str, str]] = []
    seen_account_ids: set[str] = set()
    for acc in accounts:
        acc_id = str(acc.get("Id") or "").strip()
        owner_id = str(acc.get("OwnerId") or "").strip()
        if acc_id and owner_id and acc_id not in seen_account_ids:
            seen_account_ids.add(acc_id)
            account_payload.append({"Id": acc_id, "OwnerId": owner_id})

    contact_payload: list[dict[str, str]] = []
    seen_contact_ids: set[str] = set()
    for con in contacts:
        con_id = str(con.get("Id") or "").strip()
        owner_id = str(con.get("OwnerId") or "").strip()
        if con_id and owner_id and con_id not in seen_contact_ids:
            seen_contact_ids.add(con_id)
            contact_payload.append({"Id": con_id, "OwnerId": owner_id})

    acc_res: dict[str, Any] = {"attempted": 0, "succeeded": 0, "failed": 0, "errors": []}
    con_res: dict[str, Any] = {"attempted": 0, "succeeded": 0, "failed": 0, "errors": []}
    all_errors: list[dict[str, Any]] = []
    unique_errors: list[dict[str, Any]] = []
    err_log_path: Path | None = None
    error_log_error: str | None = None
    csv_path: Path | None = None
    csv_export_error: str | None = None

    try:
        acc_res = _run_bulk_update(client, "Account", account_payload)
        con_res = _run_bulk_update(client, "Contact", contact_payload)
        all_errors = [*acc_res["errors"], *con_res["errors"]]

        if all_errors:
            error_counts = Counter(err["error_type"] for err in all_errors)
            unique_errors = [
                {"error_type": err_type, "count": count}
                for err_type, count in error_counts.most_common()
            ]
            summary = {
                "accounts_attempted": acc_res["attempted"],
                "accounts_succeeded": acc_res["succeeded"],
                "accounts_failed": acc_res["failed"],
                "contacts_attempted": con_res["attempted"],
                "contacts_succeeded": con_res["succeeded"],
                "contacts_failed": con_res["failed"],
            }
            try:
                err_log_path = _write_error_log(
                    all_errors,
                    summary,
                    unique_errors,
                    output_dir=output_dir,
                )
            except OSError as exc:
                error_log_error = f"Failed to write error log to Downloads folder: {exc}"
    finally:
        try:
            csv_path = export_as_csv(
                plan,
                output_dir=output_dir,
                pending_data=pending,
            )
        except (OSError, ValueError) as exc:
            csv_export_error = f"Failed to write CSV to Downloads folder: {exc}"

    return {
        "applied": True,
        "accounts_attempted": acc_res["attempted"],
        "accounts_succeeded": acc_res["succeeded"],
        "accounts_failed": acc_res["failed"],
        "contacts_attempted": con_res["attempted"],
        "contacts_succeeded": con_res["succeeded"],
        "contacts_failed": con_res["failed"],
        "total_errors": len(all_errors),
        "unique_errors": unique_errors,
        "error_log": (
            {"filename": err_log_path.name, "path": str(err_log_path)}
            if err_log_path is not None
            else None
        ),
        "error_log_error": error_log_error,
        "csv_export": (
            {
                "exported": True,
                "filename": csv_path.name,
                "path": str(csv_path),
                "rows": len(contacts),
            }
            if csv_path is not None
            else None
        ),
        "csv_export_error": csv_export_error,
    }
