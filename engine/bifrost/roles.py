"""The roles an event of the one ledger may carry beside its actor (the login). Standard library only."""
# Bifrost 2.0 (P1): the roles an event of the one ledger may carry beside its actor (the login). Dum-E writes; the others are sources or deciders, never writers.
LEDGER_ROLES = ("Alan", "Jarvis", "Wanda", "Builder", "Reader", "Merge specialist", "Dum-E", "Engine", "Sweep", "CI", "Mergify", "GitHub")


def is_ledger_role(value):
    """True only for the exact role text of the list above."""
    return isinstance(value, str) and value in LEDGER_ROLES
