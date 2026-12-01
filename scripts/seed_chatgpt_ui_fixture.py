"""Seed synthetic ChatGPT account states for the isolated packaged UI journey.

This script requires OMNIX_DATA_DIR to point at a fresh test directory. It
creates only fake, DPAPI-protected local records and never contacts OpenAI.
"""
from __future__ import annotations

import os
import time

from omnix.chatgpt_oauth import ACCOUNT_INDEX, HOST_ID_NAME, ChatGPTOAuth
from omnix.secrets import set_secret


def main() -> int:
    root = os.environ.get("OMNIX_DATA_DIR")
    if not root:
        raise SystemExit("OMNIX_DATA_DIR must point to the isolated synthetic desktop data directory")

    manager = ChatGPTOAuth()
    now = int(time.time())
    shared = {
        "email": "synthetic-user@example.invalid",
        "scopes": ["openid", "profile", "email"],
        "refresh_token": None,
        "id_token": "synthetic-id-token-not-valid-for-authentication",
        "token_type": "Bearer",
        "host_id": "urn:uuid:00000000-0000-4000-8000-000000000001",
        "reauthorization_required": False,
    }
    manager._save_account({**shared, "client_id": "oaiapp_ui_fixture_one", "subject": "synthetic-subject-one",
                           "name": "Synthetic ChatGPT account one", "access_token": "synthetic-access-one",
                           "expires_at": now + 3600, "saved_at": now})
    manager._save_account({**shared, "client_id": "oaiapp_ui_fixture_two", "subject": "synthetic-subject-two",
                           "name": "Synthetic ChatGPT account two", "access_token": "synthetic-access-two",
                           "refresh_token": "synthetic-refresh-never-sent",
                           "expires_at": now - 30, "saved_at": now})
    set_secret(HOST_ID_NAME, shared["host_id"])
    # Read back through the public summary boundary. No token value is printed.
    accounts = manager.accounts()
    if (len(accounts) != 2 or {item["credential_state"] for item in accounts} != {"connected", "expired"}
            or not next(item for item in accounts if item["client_id"] == "oaiapp_ui_fixture_two")["refresh_available"]):
        raise SystemExit("Synthetic ChatGPT account fixture did not initialise as expected")
    print(f"Seeded two synthetic account registrations in {root}; no external request was made")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
