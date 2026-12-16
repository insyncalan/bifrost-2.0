"""Row 2361: the one shared way a tool opens the live KV to MOVE a stage (--apply): kv_ledger.open_live with the Dum-E stage_sender, the same sender
build_progress_tick uses since row 2328 (merged_to_5 since 2359, pickup_path since 2360). Without a sender kv_ledger refuses a stage change (row 2276: QueueUnreachable).
No second copy of the queue code: the sender is build_progress_tick.dume_stage_sender, the tower client is the one ready_fix_tick.load_dume loads. Read only opens keep
kv_ledger.cli_open and do not use this file."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import kv_ledger  # noqa: E402


def open_for_write(by):
    """-> the KVLedger handle opened as `by` with the Dum-E stage_sender, or None after printing the NOT CHECKED line to stderr when the tower client cannot be loaded
    (the tool then exits 2 BEFORE anything is read, written or moved)."""
    import build_progress_tick      # lazy: one sender, no second copy
    import ready_fix_tick      # lazy: one loader of the tower client
    try:
        send = ready_fix_tick.load_dume()
        return kv_ledger.open_live(by=by, stage_sender=build_progress_tick.dume_stage_sender(send))
    except kv_ledger.NotChecked as e:
        print(str(e), file=sys.stderr)
        return None
