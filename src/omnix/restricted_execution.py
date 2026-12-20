"""Admission for unrestricted command and browser execution.

Job ownership, approval and a filtered environment do not establish filesystem,
network or credential isolation. No platform currently has verified product
isolation for these capabilities. Keep this closed until that evidence exists.
"""


def restricted_execution_verified() -> bool:
    """Return whether the product's restricted execution boundaries are proven."""
    return False


def launch_mcp_stdio(command: str, args: tuple[str, ...]):
    """Launch only through a verified isolated process transport when available.

    A global verification flag cannot make an ordinary subprocess isolated.
    Until the MCP-specific launcher exists, no executable is admitted.
    """
    raise PermissionError("MCP executable launch is unavailable pending verified isolation")
