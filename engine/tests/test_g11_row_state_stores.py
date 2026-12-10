"""Row 1930 (V7): every store of row state outside the KV is listed in docs/row-state-stores.md; tools/row_state_stores.py is the read-only scanner.
Reads this repo's files and temp folders only: no KV, no GitHub, no tower file, no network. A new store must be read before it joins an allow-list below."""
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import row_state_stores as rss  # noqa: E402

MSG = "a new store must be read before it joins this list"
DOC = rss.read_text(str(ROOT / "docs" / "row-state-stores.md"))
TABLES = rss.parse_tables(DOC)
STORES = TABLES["store"]
FEED = (ROOT / "tower-patch" / "fixtures" / "bifrost_feed.live-01-12.py").read_text()

SQLITE_OPENERS = {          # file: why it opens sqlite (read from the open site)
    "engine/bifrost/audit_ready.py": "read-only open of a ledger copy to audit it",
    "engine/bifrost/back_move.py": "migrates a copy of the ledger to plan a move back",
    "engine/bifrost/cutover.py": "reads a ledger file, or builds a new one from rows",
    "engine/bifrost/db.py": "the one connect and migrate of the old sqlite ledger",
    "engine/bifrost/entry_facts.py": "read-only open of a ledger file for entry facts",
    "engine/bifrost/intake_check.py": "read-only open of a ledger file for the intake check",
    "engine/bifrost/notifier.py": "opens the notifier outbox file",
    "engine/bifrost/panel.py": "opens a ledger file for the panel",
    "engine/bifrost/rederive.py": "migrates a copy of the ledger to rederive",
    "engine/bifrost/seed_stage.py": "read-only open of a ledger file to seed stages",
    "tools/board_apply.py": "calls db.connect for the board apply path",
    "tools/build_progress_tick.py": "migrates a ledger file for the BUILD_STOPPED writer",
    "tools/daily_digest.py": "the notifier outbox, opened read only (mode=ro)",
    "tools/drift_daily.py": "migrates a ledger file for the daily drift check",
    "tools/drift_hourly.py": "migrates a ledger file for the hourly drift check",
    "tools/exit_tick.py": "read-only open of a ledger file for the run-log source; migrates a ledger file for the BUILD_EXIT_CHECKED writer",
    "tools/feed_events.py": "opens the ledger outbox for refresh jobs",
    "tools/keeper_off_env.py": "opens a ledger file for the Keeper-off steps",
    "tools/pickup_path.py": "migrates a ledger file for the pickup path",
    "tools/qa_submit.py": "migrates a ledger file or a copy of it for a QA submit",
    "tools/release_tick.py": "read-only open of a ledger file, migrate when state is kept",
    "tools/rework_notify.py": "read-only open of an outbox file for the rework notify",
    "tools/rework_tick.py": "read-only open of a ledger file for the rework tick",
    "tools/shadow_daily.py": "read-only open of a ledger file for the shadow compare",
    "tools/sweep_tick.py": "opens the notifier outbox file for the sweep flag sender (live only)",
}
STATE_WRITERS = {           # file: what json or jsonl it writes
    "engine/bifrost/controls.py": "control log and hold marker files",
    "engine/bifrost/db.py": "the ledger file itself: connect() makes a missing ledger file with os.open O_CREAT|O_RDWR 0600 (db.py:15; an existing file is only chmod 0600)",
    "engine/bifrost/heartbeat.py": "heartbeat jsonl (not row state)",
    "engine/bifrost/kv_ledger.py": "the WriteLog event log of KV ledger writes (row 2221): an append-only JSONL, not row state",
    "engine/bifrost/qa_results.py": "qa result lines",
    "engine/bifrost/stage_events.py": "stage event run marker",
    "engine/bifrost/stage_events_cutover.py": "the cutover run record stage_events_cutover.json (AP8 of row 1879)",
    "engine/tower/daily_cut.py": "last cut and tag json",
    "tools/acceptance_evidence.py": "the evidence set of one ticket: --save writes a text file the person names (open_regular for the inputs; the output is a report, not row state; a FIFO at the --save path is replaced by a file: a LIMIT)",
    "tools/auto_stamp_tick.py": "tick state keyed by ticket",
    "tools/board_read.py": "the board items file and the board options file made from two Dum-E reads (a producer output for the ready, board and merge ticks, not row state); the tool still reads project.items.list, so the allow rule for the requester board-read is still NOT CHECKED (Open question 2)",
    "tools/cut_run.py": "cut record, pending record and marker",
    "tools/daily_digest.py": "the digest file (--out, atomic tmp + replace)",
    "tools/exit_facts.py": "the exit_tick facts file made from gh facts, the ready signal, the DoD lines and the mirror diff (a producer output for exit_tick, not row state)",
    "tools/exit_facts_run.py": "the scheduled caller of exit_facts: the bodies file made from ticket reads, the lock file, and (through exit_facts) the exit_tick facts file (a producer output for exit_tick, not row state; row 2139 part 1)",
    "tools/exit_tick.py": "done pairs of ticket and head",
    "tools/feed_events.py": "tick state with refresh_pending, run log, seen events",
    "tools/box_state.py": "the one box-health state file made from Prometheus reads (a producer output for Jarvis, not row state)",
    "tools/build_progress_tick.py": "the once-record file <ticket>:BUILD_STOPPED:<since> in the bundle folder (build_progress_tick.py:132, os.open O_EXCL, one line)",
    "tools/build_results.py": "the build results JSON file (write_atomic: mkstemp in the same folder, fsync, os.replace, build_results.py:220)",
    "tools/digest_tick.py": "the lock file digest-tick.lock in the state folder (os.open O_RDWR|O_CREAT, digest_tick.py:70; it holds no data)",
    "tools/gh_facts_collect.py": "one facts file per ticket",
    "tools/junit_producer_cron.py": "RUNS/named/<ref>.txt, the test names of the DoD lines of one ticket body (a text file made by tmp + os.replace; not row state; the junit.xml itself is written by qa_run.sh) (row 2290)",
    "tools/pr_merged_feed.py": "the merged PR list file {written_at, window_from, prs} made from one Dum-E pr.list read, tmp + os.replace (a producer output for the merged-PR linker, not row state; row 2210)",
    "tools/pr_list_feed.py": "the open PR list file {written_at, prs} made from one Dum-E pr.list read, written tmp + os.replace, and the bare prs array file made by --check-fresh --emit-array for pr_link (a producer output for pr_link, not row state; no gh call; row 2199)",
    "tools/guard_refusal_proof.py": "the proof output file (--out, atomic tmp + replace)",
    "tools/pickup_inputs.py": "the eight pickup input files (claims, deps, files, bodies, stamps, adds, on-main, open-prs) made from KV and Dum-E reads (a producer output for pickup_tick_run, not row state; no gh call)",
    "tools/pickup_tick_run.py": "the pending builder-order file (orders not yet sent, atomic tmp + replace, row 2165; a producer file for the next tick, not row state; unreadable or special files are set aside)",
    "tools/reconcile_daily.py": "the one daily reconcile report file (a read-only comparison of the KV with GitHub and the board, written only with --write --report; a producer output for Jarvis, not row state)",
    "tools/macos_shard_filer.py": "the Tech Debt draft files and keys.json for failed or not-run macOS shards (dry by default, --apply only, staged then os.replace; a producer output for Dum-E, not row state; row 2227)",
    "tools/keeper_off.py": "the observe record file keeper-off-record-observed-<ts>.jsonl (one new file per --observe run, O_EXCL; a read-only record of the nine observe steps, not row state)",
    "tools/headless_watch.py": "the report file (--report-file, regular file only)",
    "tools/heartbeat_tick.py": "the heartbeat tick live gate counter: a JSON file {clean_dry: n} in --state, written tmp + os.replace; it holds no row state",
    "tools/keeper_off_env.py": "Keeper-off step record and save",
    "tools/make_rows.py": "rows file made from the ledger rows",
    "tools/merge_failed_run.py": "tick state keyed by event",
    "tools/merge_tick_run.py": "tick state keyed by event",
    "tools/merged_gh_state.py": "the failed-rows file gstate-failed.json (--state, tickets whose read failed, so the next run orders them last; not row state)",
    "tools/pickup_queue.py": "the pickup list file (write_list: temp file O_EXCL, fsync, os.replace, pickup_queue.py:80)",
    "tools/poll_events.py": "tick state of the poller",
    "tools/qa_tick.py": "tick state apply_done",
    "tools/queue_tick.py": "tick state keys",
    "tools/ready_fix_tick.py": "tick state of the ready fix",
    "tools/reader_launch.py": "the reader launch state file: JSON {launched: {ticket + head: session}, clean_dry: n} in --state, written tmp + os.replace (a launch record, not row state; row 2224)",
    "tools/release_tick.py": "tick state done, moved, tried, decided and a send log",
    "tools/release_tick_run.py": "the run lock file release-tick-run.lock (open 'a' + flock, holds no data); it only reads cut.json and writes no json (the tick it starts writes the state; row 2185)",
    "tools/rework_extra.py": "the --extra file made from the jobs file and the mirror (a producer output for rework_prs, not row state)",
    "tools/release_exec.py": "the step log release-exec-log.jsonl (a log, not row state)",
    "tools/plan_tick.py": "the run log plan-tick-runs.jsonl (a log of dry and apply runs, not row state; the rows go through the guard)",
    "tools/qa_facts_make.py": "the facts JSON file (_write_atomic: mkstemp, os.replace, qa_facts_make.py:202) and its lock file <out>.lock (os.open O_RDWR|O_CREAT, :284)",
    "tools/qa_scope.py": "the --facts JSON file rewritten with the scope (_write: mkstemp, fsync, os.replace, qa_scope.py:244)",
    "tools/shadow_daily.py": "daily shadow result",
    "tools/sweep_events.py": "the sweep events file made from the KV rows and the stage event log (a producer output for sweep_tick, not row state)",
    "tools/stop_hook_install.py": "settings file of the stop hook (not row state)",
    "tools/stop_hook_pre_ci.py": "pre ci sha marker (not row state)",
    "tools/sweep_tick.py": "tick state done",
}
SECOND_STORE_NAMES = {      # name: the files that may name it (tests and tower-patch are not scanned)
    "rows_owner.json": {"docs/row-state-stores.md"},
    "orders.db": {"docs/row-state-stores.md"},
    "notifier.db": {"docs/row-state-stores.md", "engine/tower/daily_cut.py", "docs/digest-tick-install.md", "tools/digest_tick.py"},
}


def row(**kw):
    base = {"store": "x", "kind": "derived", "state held": "stage", "writer": "w", "reader": "r", "rebuild source": "KV ITEMS", "verdict": "keep read-only",
            "owner": "o", "trigger": "t", "reason": "why", "file:line": "f:1"}
    return dict(base, **kw)


def find(frag):
    got = [r for r in STORES if frag in r["store"]]
    assert len(got) == 1, frag
    return got[0]


class Inventory(unittest.TestCase):
    KNOWN = ["dead copies", "ledger-stage-changes.jsonl", "state/notifier.db ticket tables", "pipeline/orders.db", "movements.jsonl", "release.json", "rows.json",
             "rows_owner.json", "ISSUEBODY bucket copy", "ISSUEBODY history", "board-releases.json", "keeper-state.json", "_keeper_reads", "backfill_gates.py", "tick state files", "outbox"]

    def test_every_known_store_has_a_complete_line(self):
        for frag in self.KNOWN:
            r = find(frag)
            self.assertTrue(all(r.values()) and len(r) == 11, frag)
        self.assertEqual(rss.problems(TABLES), [])
        lines = []
        rc = rss.main(["--root", str(ROOT)], out=lines.append)
        self.assertEqual(rc, 0)
        self.assertTrue(len(lines) >= len(STORES))
        for ln in lines:
            cells = ln.split(" | ")
            self.assertEqual(len(cells), 7, ln)
            self.assertTrue(all(c.strip() for c in cells), ln)
        self.assertEqual(find("pipeline/orders.db")["verdict"], rss.NC)

    def test_every_retire_line_has_an_owner_and_a_trigger(self):
        retire = [r for r in STORES if r["verdict"] == "retire"]
        for frag in ("dead copies", "ledger-stage-changes", "notifier.db ticket", "movements.jsonl", "keeper-state.json", "_keeper_reads", "backfill_gates.py"):
            self.assertIn(find(frag), retire, frag)
        for r in retire:
            self.assertNotIn(rss.NC, (r["owner"], r["trigger"]), r["store"])
        self.assertEqual(rss.problems({"store": [row(verdict="retire", owner=rss.NC)]}), ["x: a retire line needs an owner and a trigger"])
        self.assertEqual(rss.problems({"store": [row(verdict="retire", trigger=rss.NC)]}), ["x: a retire line needs an owner and a trigger"])


class Verdicts(unittest.TestCase):
    def test_keep_means_derived_read_only_and_primary_means_retire_or_convert(self):
        self.assertEqual(rss.problems(TABLES), [])
        for r in STORES:
            if r["verdict"] == "keep read-only":
                self.assertIn(r["kind"], ("derived", "read-only copy of GitHub"), r["store"])
                self.assertNotIn(r["rebuild source"], (rss.NC, "none"), r["store"])
            if r["kind"] == "primary":
                self.assertIn(r["verdict"], ("retire", "convert"), r["store"])
        self.assertEqual(rss.problems({"store": [row(kind="primary")]})[0], "x: keep needs a derived read-only view with a rebuild source")
        self.assertTrue(rss.problems({"store": [row(kind="primary", verdict="NOT CHECKED")]}))
        self.assertTrue(rss.problems({"store": [row(**{"rebuild source": rss.NC})]}))
        self.assertTrue(rss.problems({"store": [row(owner="")]}))

    def test_board_caches_are_views_and_the_keeper_fallback_retires(self):
        b, k = find("board-releases.json"), find("keeper-state.json")
        self.assertEqual((b["kind"], b["verdict"], b["rebuild source"]), ("derived", "keep read-only", "Dum-E project.items.list"))
        self.assertEqual((k["verdict"], k["trigger"]), ("retire", "Keeper-off cutover, row 1825"))
        self.assertRegex(FEED, r"board-releases\.json \(Dum-E project\.items\.list\) first, keeper-state only if missing")


class Scanner(unittest.TestCase):
    def test_sqlite_openers_are_exactly_the_allow_list(self):
        found, nc = rss.scan(str(ROOT))
        self.assertEqual(nc, [])
        self.assertEqual(found, sorted(SQLITE_OPENERS), MSG)

    def test_state_file_writers_are_exactly_the_allow_list(self):
        found, nc = rss.scan(str(ROOT), (), rss.WRITER, True)
        self.assertEqual(nc, [])
        self.assertEqual(sorted(set(found) - set(STATE_WRITERS)), [], MSG)
        self.assertEqual(sorted(set(STATE_WRITERS) - set(found)), [], "stale entry: no file writes it any more")

    def test_the_known_second_stores_are_not_written_by_new_code(self):
        for name, allowed in SECOND_STORE_NAMES.items():
            found, nc = rss.name_mentions(str(ROOT), name)
            self.assertEqual(nc, [])
            self.assertEqual(sorted(set(found) - allowed), [], MSG)

    def test_a_new_opener_and_a_new_writer_in_a_fixture_folder_are_found(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "tools").mkdir()
            (Path(d) / "tools" / "new.py").write_text("import sqlite3\nimport json\nopen('x', 'w')\n")
            self.assertEqual(rss.scan(d)[0], ["tools/new.py"])
            self.assertEqual(rss.scan(d, (), rss.WRITER, True)[0], ["tools/new.py"])
            (Path(d) / "tools" / "new.py").write_text("print(1)\n")
            self.assertEqual(rss.scan(d)[0], [])


class Owner(unittest.TestCase):
    def test_rows_owner_json_is_convert_or_retire_and_the_feed_owner_is_the_ledger_owner(self):
        r = find("rows_owner.json")
        self.assertIn(r["verdict"], ("convert", "retire"))
        self.assertIn(rss.NC, r["rebuild source"])
        self.assertIn("rows_truth.py:61", r["writer"])
        self.assertIn("owner = d.get(\"owner\") or NC  # ledger owner only", FEED)


class OpenClosed(unittest.TestCase):
    def test_issuebody_writes_here_are_history_and_wrote_keys_only(self):
        sites, keys = [], []
        for name, path in rss.files(str(ROOT)):
            t = rss.read_text(path)
            if re.search(r"hist\w*\.guard\.write\(", t):
                sites.append(name)
                keys += re.findall(r"_create\(\s*\"([^\"%]*)", t)
        self.assertEqual(sites, ["engine/bifrost/ready_fix_live.py"])
        self.assertEqual(len(keys), 3)
        for k in keys:
            self.assertTrue(k.startswith(("history.", "wrote.")), k)
        r = find("ISSUEBODY bucket copy")
        self.assertEqual((r["kind"], r["verdict"]), ("read-only copy of GitHub", "keep read-only"))

    def test_inventory_names_the_gates_push_follow_up_with_an_owner(self):
        got = [r for r in TABLES["follow-up"] if "gates_push.py:27" in r["follow-up"]]
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["owner"] and got[0]["owner"] != rss.NC)
        self.assertEqual(got[0]["status"], rss.NC)
        self.assertIn("Dum-E issue.get", got[0]["follow-up"])
        self.assertIn("fetched_at", got[0]["follow-up"])


class Hostile(unittest.TestCase):
    def run_tool(self, *extra):
        lines = []
        return rss.main(["--root", str(ROOT)] + list(extra), out=lines.append), lines

    def test_bad_files_are_not_checked_and_exit_2_never_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            fifo, sub, big, bad, link = (os.path.join(d, n) for n in ("f", "dir", "big.py", "bad.py", "ln.py"))
            os.mkfifo(fifo)
            os.mkdir(sub)
            Path(big).write_bytes(b"#" * (rss.MAX_INPUT + 1))
            Path(bad).write_bytes(b"\xff\xfe\x00")
            os.symlink(bad, link)
            for p in (fifo, sub, big, bad, link, os.path.join(d, "missing.py")):
                rc, lines = self.run_tool(p)
                self.assertEqual(rc, 2, p)
                self.assertTrue(any(ln.startswith("NOT CHECKED") for ln in lines), p)

    def test_control_characters_in_a_name_are_escaped(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a\nREFUSED\x1b.py")
            Path(p).write_bytes(b"\xff")
            rc, lines = self.run_tool(p)
            self.assertEqual(rc, 2)
            self.assertFalse(any(ln.startswith("REFUSED") for ln in lines))
            self.assertTrue(all("\x1b" not in ln and "\n" not in ln for ln in lines))

    def test_a_missing_or_broken_inventory_is_not_checked_and_a_rule_break_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_tool("--doc", os.path.join(d, "none.md"))[0], 2)
            bad = os.path.join(d, "bad.md")
            Path(bad).write_text(DOC.replace("| keep read-only | tower follow-up | none | rebuilt only, read-only view |", "| keep read-only | tower follow-up | | rebuilt only, read-only view |", 1))
            rc, lines = self.run_tool("--doc", bad)
            self.assertEqual(rc, 1)
            self.assertTrue(any(ln.startswith("REFUSED") for ln in lines))
            Path(bad).write_text("no table here\n")
            self.assertEqual(self.run_tool("--doc", bad)[0], 1)

    def test_the_tool_prints_to_stdout_and_exits_0_on_the_real_inventory(self):
        self.assertEqual(self.run_tool()[0], 0)


if __name__ == "__main__":
    unittest.main()
