"""Stubbed Salesforce/MARBLES backend operations.

Replace stubbed functions here with real Salesforce API integrations later.
"""

STUB_USERNAME = "user"
STUB_PASSWORD = "password"
STUB_SECURITY_TOKEN = "token123"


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
