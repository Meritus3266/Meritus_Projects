"""The audit actions this system writes, with plain wording for the screen.

The database is the source of truth: an entry with an action that is not listed here is still
returned, shown with its raw action name. This list only adds friendly labels and feeds the
filter on the audit log screen.
"""

ACTIONS: dict[str, str] = {
    "report.created": "Report created",
    "analysis.reanalysis_requested": "Reanalysis requested",
    "user.created": "User created",
    "user.role_changed": "Role changed",
    "user.disabled": "User disabled",
    "user.enabled": "User enabled",
    "user.password_reset": "Password reset by a supervisor",
    "user.password_changed": "Password changed by the user",
}


def label_for(action: str) -> str:
    return ACTIONS.get(action, action)
