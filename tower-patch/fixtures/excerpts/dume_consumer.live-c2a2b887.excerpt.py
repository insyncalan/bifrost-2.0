# EXCERPT of the live tower ~/wo/dume_consumer.py (sha c2a2b887..., read by Jarvis 22-12 02:40 Dubai, lines 1354-1364 and the `correct` line of execute_ledger ~1373). Not the whole file: it exists so the patch of row 2411 can be tested.
import json


def correct_field_args(fields):
    """ledger.correct payload.fields -> the ledger_cmds correct options for the allowed keys only (entry_head, entered, qa_assignee, stopped, rework); an unknown key adds nothing. The value check is the ledger command's: a bad value is REFUSED there (loud), never dropped here."""
    if not isinstance(fields, dict): return []
    o = []
    if fields.get("entry_head"): o += ["--entry-head", str(fields["entry_head"])]
    if "entered" in fields: o += ["--entered", json.dumps(fields["entered"])]
    if "qa_assignee" in fields: o += ["--qa-assignee", fields["qa_assignee"] if isinstance(fields["qa_assignee"], str) else ""]
    if "stopped" in fields: o += ["--stopped", json.dumps(fields["stopped"])]
    if "rework" in fields: o += ["--rework", json.dumps(fields["rework"])]
    return o
