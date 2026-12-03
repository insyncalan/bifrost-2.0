"""Item 1.7: events are signed by a ROLE, never a name. Standard library only."""
ROLES = ("FDE", "Product Manager", "Head", "Human", "CI", "Scheduler", "wanda")      # Scheduler: the clock's own role (migration 0003). wanda: the Specialist (Technical Architect and Tooling), added by ruling 25-11 00:35 (WO-M18754, migration 0005); the word is the role, "Wanda" the name is still refused


def is_role(value):
    """True only for the exact canonical role text. A person's name, a lower-case role or a padded one is not a role."""
    return isinstance(value, str) and value in ROLES


def check_signer(allowed, role):
    """allowed = the roles a ruleset lists as signers. -> '' when fine, else the reason."""
    if not is_role(role):
        return f"signed_by {role!r} is not a role"
    if role not in allowed:
        return f"role {role} may not sign here (allowed: {', '.join(allowed)})"
    return ""


# Bifrost 2.0 (P1): the roles an event of the one ledger may carry beside its actor (the login). Dum-E writes; the others are sources or deciders, never writers.
LEDGER_ROLES = ("Alan", "Jarvis", "Wanda", "Builder", "Reader", "Merge specialist", "Dum-E", "Engine", "Sweep", "CI", "Mergify", "GitHub")


def is_ledger_role(value):
    """True only for the exact role text of the list above."""
    return isinstance(value, str) and value in LEDGER_ROLES


# Row 2041 (BIF-02): the role of an event comes from the AUTHENTICATED writer (the name the transport proved), never from the envelope. 'Dum-E' is the one writer process: it records events of the SOURCES (itself, the engine, CI, Mergify, GitHub, the sweep)
# and may name any of those roles; every other writer name carries exactly its own role, and the role the caller typed is ignored. A human role (Alan, Jarvis, Wanda, Builder, Reader, Merge specialist) is never accepted from a bare envelope.
# An owner step (NATS users and ACLs, outside this row) must map each login to one of these names.
WRITER_ROLES = {"Dum-E": ("Dum-E", "Engine", "CI", "Mergify", "GitHub", "Sweep"), "Alan": ("Alan",), "Jarvis": ("Jarvis",), "Wanda": ("Wanda",), "Builder": ("Builder",), "Reader": ("Reader",), "Merge specialist": ("Merge specialist",)}
