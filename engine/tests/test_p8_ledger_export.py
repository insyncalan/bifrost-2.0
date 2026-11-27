"""P8 B6: tower/ledger_export.py turns the NEW ledger (read only) into the OLD ledger.json shape with the OLD stage numbers, so /live/ and the feed read it unchanged.
The ledger is built through the real writer path (dume.Gateway.append), never by hand-made rows. Temp files only; no network.
Test table below (NEW_OF) is written here on purpose, apart from the module's own map: the new numbers are those of rules/transitions.json (4 Ready to Merge, 5 Merged, 6 Released, 7 Reverted).
Run: cd engine && python3 -m unittest tests.test_p8_ledger_export"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))
EXPORT = ENGINE / "tower" / "ledger_export.py"
NOW = 1795772000
NEW_OF = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 4, 6: 4, 7: 5, 8: 6}      # old stage -> new stage (old 5 and 6 are one new stage, Ready to Merge; old 4 In reads is new 4 in sub-state Rework)
KEYS = ["gate0", "gh", "hold", "owner", "pr", "release", "row", "src", "stage", "title", "ts"]


def old_row(n, stage, release="1.4.0", owner="", hold="", title=None, pr=None, ts=NOW - 5000):
    return {"row": n, "stage": stage, "release": release, "owner": owner, "hold": hold, "pr": pr, "title": title or "title %d" % n, "src": "x", "ts": ts}


def decide(state, env):
    from bifrost import dume
    st = dume.fold(state, env)
    if "sub_state" in env["event"]:
        st["sub_state"] = env["event"]["sub_state"]
    return st


class Export(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(prefix="p8x-")
        self.addCleanup(self.d.cleanup)
        self.db, self.out = os.path.join(self.d.name, "ledger.db"), os.path.join(self.d.name, "out.json")
        self.seq = {}

    def put(self, gw, ticket, kind, stage=None, ts=NOW, **body):
        self.seq[ticket] = self.seq.get(ticket, 0) + 1
        got = gw.append({"ticket": str(ticket), "seq": self.seq[ticket], "source": "engine", "source_id": "%s-%d" % (ticket, self.seq[ticket]), "event": dict(body, kind=kind),
                         "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": ts})
        self.assertEqual(got["status"], "accepted", got)

    def build(self, rows, sub=None):
        """rows of the old shape -> a ledger through the gateway: title, owner, release, pr in the TICKET_CREATED body, the stage on the envelope, a hold as HOLD_SET."""
        from bifrost import dume
        gw = dume.Gateway(self.db, now=lambda: NOW + 100, backup=False, catch_up=False, decide=decide)
        try:
            for r in rows:
                body = {"title": r["title"]}
                for k in ("owner", "pr"):
                    if r[k]:
                        body[k] = r[k]
                if r["release"] != "none":
                    body["release"] = r["release"]
                if sub and r["row"] in sub:
                    body["sub_state"] = sub[r["row"]]
                self.put(gw, r["row"], "TICKET_CREATED", stage=NEW_OF[r["stage"]], ts=r["ts"], **body)
                if r["hold"]:
                    self.put(gw, r["row"], "HOLD_SET", ts=r["ts"] + 1, reason=r["hold"])
        finally:
            gw.close()

    def run_export(self, db=None, out=None, *extra):
        return subprocess.run([sys.executable, str(EXPORT), "--db", db or self.db, "--out", out or self.out, *extra], capture_output=True, text=True, cwd=str(ENGINE))

    def rows(self):
        with open(self.out, encoding="utf8") as f:
            return json.load(f)["rows"]

    def test_e1_round_trip_of_old_rows_with_old_stage_numbers(self):
        rows = [old_row(11, 0, "none"), old_row(12, 1, "none"), old_row(13, 2, "1.4.0", owner="cap", title="Build it"), old_row(14, 3, "none", pr=2228),
                old_row(15, 5, "1.4.1"), old_row(16, 6, "1.4.1"), old_row(17, 7, "1.4.0"), old_row(18, 8, "1.3.3", pr=1975), old_row(19, 2, "none", hold="waiting for the owner"),
                old_row(20, 4, "1.4.2")]
        self.build(rows, sub={20: "Rework"})
        p = self.run_export()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ledger_export: 10 rows written to %s" % self.out), p.stderr)
        got = self.rows()
        self.assertEqual([r["row"] for r in got], [11, 12, 13, 14, 15, 16, 17, 18, 19, 20])
        for g in got:
            self.assertEqual(sorted(g), KEYS)
            self.assertEqual(g["src"], "bifrost-ledger")
        for want, g in zip(rows, got):
            exp_stage = 6 if want["stage"] == 5 else want["stage"]          # documented: old 5 Reads passed and old 6 Merge ready are one new stage, which comes back as 6
            self.assertEqual({k: g[k] for k in ("row", "stage", "release", "owner", "hold", "title", "pr", "ts")},
                             {"row": want["row"], "stage": exp_stage, "release": want["release"], "owner": want["owner"], "hold": want["hold"], "title": want["title"], "pr": want["pr"], "ts": want["ts"]})

    def test_e2_the_real_consumer_check_passes_on_the_output(self):
        import views_check
        self.build([old_row(31, 1, "none"), old_row(32, 3, "1.4.0"), old_row(33, 8, "1.3.3")])
        self.assertEqual(self.run_export().returncode, 0)
        with open(self.out, encoding="utf8") as f:
            doc = json.load(f)
        led = {r["row"]: {"stage": r["stage"]} for r in doc["rows"]}
        res = views_check.check_views(led, {}, {"ledger_json": doc}, {}, NOW)
        line = [x for x in res if x["view"] == "ledger_json_vs_ledger"]
        self.assertEqual([x["status"] for x in line], ["OK"], res)

    def test_e3_read_only_and_an_unreadable_db_is_exit_2_with_no_output(self):
        self.build([old_row(41, 2, "1.4.0"), old_row(42, 3, "none")])
        before = (hashlib.md5(Path(self.db).read_bytes()).hexdigest(), os.stat(self.db).st_mtime_ns)
        self.assertEqual(self.run_export().returncode, 0)
        self.assertEqual((hashlib.md5(Path(self.db).read_bytes()).hexdigest(), os.stat(self.db).st_mtime_ns), before)
        self.assertEqual([n for n in os.listdir(self.d.name) if n.endswith(".tmp") or n.startswith(".ledger_export")], [])         # no temp file left (a read of a WAL database may make its -shm/-wal: SQLite, not a write of the ledger)
        gone, bad = os.path.join(self.d.name, "none.db"), os.path.join(self.d.name, "bad.db")
        Path(bad).write_bytes(b"this is no database file at all" * 20)
        for db in (gone, bad):
            out = os.path.join(self.d.name, "o-%s.json" % os.path.basename(db))
            p = self.run_export(db=db, out=out)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("NOT CHECKED:", p.stdout + p.stderr)
            self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(gone))

    def test_e4_a_non_numeric_ticket_id_is_skipped_and_counted(self):
        from bifrost import dume
        self.build([old_row(51, 2, "1.4.0")])
        gw = dume.Gateway(self.db, now=lambda: NOW + 100, backup=False, catch_up=False)
        try:
            self.put(gw, "abc", "TICKET_CREATED", stage=1, title="x")
        finally:
            gw.close()
        p = self.run_export()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([r["row"] for r in self.rows()], [51])
        self.assertIn("1 ticket", p.stderr)
        self.assertIn("skipped", p.stderr)
        self.assertEqual(p.stdout.strip(), "ledger_export: 1 rows written to %s" % self.out)

    def test_e5_reverted_after_release_is_old_8_with_hold_text(self):
        from bifrost import dume
        self.build([old_row(61, 8, "1.3.3"), old_row(62, 8, "1.3.3")])
        gw = dume.Gateway(self.db, now=lambda: NOW + 100, backup=False, catch_up=False)
        try:
            self.put(gw, 61, "PR_REVERTED", stage=7, ts=NOW)
            self.put(gw, 62, "PR_REVERTED", stage=7, ts=NOW)
            self.put(gw, 62, "HOLD_SET", ts=NOW + 1, reason="revert under review")
        finally:
            gw.close()
        self.assertEqual(self.run_export().returncode, 0)
        a, b = self.rows()
        self.assertEqual((a["stage"], a["hold"]), (8, "Reverted after release"))
        self.assertEqual((b["stage"], b["hold"]), (8, "revert under review"))

    def test_e6_the_same_ledger_exported_twice_is_byte_identical(self):
        self.build([old_row(72, 3, "none", pr=9), old_row(71, 8, "1.3.3"), old_row(73, 2, "1.4.0", owner="cap", hold="why")])
        second = os.path.join(self.d.name, "second.json")
        self.assertEqual(self.run_export(None, None, "--now", str(NOW)).returncode, 0)          # at is the export time: the same --now for byte identity
        self.assertEqual(self.run_export(None, second, "--now", str(NOW)).returncode, 0)
        self.assertEqual(Path(self.out).read_bytes(), Path(second).read_bytes())
        self.assertEqual([r["row"] for r in self.rows()], [71, 72, 73])

    def test_e7_unicode_digit_id_is_skipped_not_a_crash(self):
        from bifrost import dume
        gw = dume.Gateway(self.db, now=lambda: NOW + 100, backup=False, catch_up=False, decide=decide)
        self.put(gw, "\u00b2", "TICKET_CREATED", stage=1, title="x")
        self.put(gw, "5", "TICKET_CREATED", stage=1, title="y")
        gw.close()
        p = self.run_export()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([r["row"] for r in self.rows()], [5])

    def test_e8_out_file_is_world_readable(self):
        self.build([old_row(1, 1, "none")])
        self.assertEqual(self.run_export().returncode, 0)
        self.assertEqual(os.stat(self.out).st_mode & 0o044, 0o044)

    def test_e9_title_cut_to_100_and_pr_is_an_int_like_the_old_ledger(self):
        self.build([old_row(1, 1, "none", title="t" * 300, pr="2228")])
        self.assertEqual(self.run_export().returncode, 0)
        r = self.rows()[0]
        self.assertEqual(len(r["title"]), 100)
        self.assertEqual(r["pr"], 2228)

    def test_e10_owner_of_a_seeded_row_is_exported(self):
        from bifrost import dume
        gw = dume.Gateway(self.db, now=lambda: NOW + 100, backup=False, catch_up=False, decide=decide)
        self.put(gw, 5, "SEEDED_FROM_OLD_LEDGER", stage=2, release="1.4.0", title="t", owner="cap")
        gw.close()
        self.assertEqual(self.run_export().returncode, 0)
        self.assertEqual(self.rows()[0]["owner"], "cap")

    def test_e11_rows_seeded_by_the_real_seed_export_with_their_old_numbers_and_the_known_loss(self):
        """the real seed (bifrost.seed, through seed.decide), then the export: old 0 1 2 3 7 8 come back as they were, old 5 and 6 come back as 6; an old 4 (In reads) also comes back as 6:
        the seed keeps no trace of it (it writes no Rework sub-state), so that one is a KNOWN LOSS, pinned here so a change to the seed or the exporter is seen."""
        rows = [old_row(n, st, "1.4.0") for n, st in ((10, 0), (11, 1), (12, 2), (13, 3), (14, 4), (15, 5), (16, 6), (17, 7), (18, 8))]
        src = os.path.join(self.d.name, "old.json")
        with open(src, "w", encoding="utf8") as f:
            json.dump({"rows": rows}, f)
        p = subprocess.run([sys.executable, "-m", "bifrost.seed", src, "--ledger", self.db, "--apply"], capture_output=True, text=True, cwd=str(ENGINE))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.run_export().returncode, 0)
        got = {r["row"]: r["stage"] for r in self.rows()}
        self.assertEqual(got, {10: 0, 11: 1, 12: 2, 13: 3, 14: 6, 15: 6, 16: 6, 17: 7, 18: 8})


if __name__ == "__main__":
    unittest.main()
