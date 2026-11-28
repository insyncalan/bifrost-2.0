"""P8 real-cut dry run: engine/release/cut_dry_run.py walks plan, cut steps and Released check on a scratch git repo and sends NOTHING.
LIMIT: scratch git repos and plain-data snapshots only; no real Dum-E request, no GitHub call, no real asset check (no draft exists).
Run: cd engine && python3 -m unittest tests.test_p8_dry_run"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "release" / "cut_dry_run.py"
NOON = "2026-11-27T12:00:00+04:00"


def scratch(d, names):
    """A scratch repo with one commit per name; returns the shas."""
    def git(*a):
        return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    out = []
    for n in names:
        Path(d, n).write_text(n)
        git("add", n)
        git("commit", "-q", "-m", n)
        out.append(git("rev-parse", "HEAD"))
    return out


def snapshot(shas, green, late=None, mac_off=False):
    """5 user-visible merges at shas[0..], optionally one more merged after the green sha."""
    merges = [{"row": "r%d" % i, "pr": i, "merge_sha": shas[0], "files": ["src/clark/app.py"]} for i in range(5)]
    if late:
        merges.append({"row": "late", "pr": 9, "merge_sha": late, "files": ["src/clark/app.py"]})
    return {"last_release": {"tag": "v1.0.0", "sha": "old"}, "next_tag": "v1.0.1", "merges": merges,
            "main": [{"sha": green, "mergify": "success"}], "mac": {"runner": "off" if mac_off else "on", "build": "not_run" if mac_off else "ok"},
            "ready": [{"lead": l, "sha": green, "evidence": "ran the suite on the sha", "ready": True} for l in ("lead-a", "lead-b")], "epics": []}


def dry(d, snap, *extra):
    f = Path(d, "snap.json")
    f.write_text(json.dumps(snap))
    run = subprocess.run([sys.executable, str(SCRIPT), "--snapshot", str(f), "--repo", d, "--main-ref", "HEAD", "--now", NOON, *extra], capture_output=True, text=True)
    return run.returncode, (json.loads(run.stdout) if run.stdout.strip() else None), run.stderr


class DryRun(unittest.TestCase):
    def test_1_five_merges_cut_would_send_the_ops_in_order_and_nothing_is_sent(self):
        with tempfile.TemporaryDirectory() as d:
            shas = scratch(d, ["a", "b"])
            code, out, err = dry(d, snapshot(shas, shas[1]), "--mac-zip")
        self.assertEqual(code, 0, err)
        self.assertTrue(out["plan"]["cut"], out["plan"]["reason"])
        self.assertEqual([w["op"] for w in out["would_send"]],
                         ["commit.get", "git.ref.create", "run.list", "release.create_draft", "release.asset_upload", "release.publish"])
        self.assertTrue(out["published_in_dry_run"])
        self.assertTrue(any(l["step"] == "check_assets" and l["result"] == "not run (dry run)" for l in out["log"]))
        self.assertTrue(any("dry run" in n and "asset check" in n for n in out["notes"]))
        code_lines = [l.strip() for l in SCRIPT.read_text().splitlines()]
        imports = [l for l in code_lines if l.startswith(("import ", "from "))]
        self.assertFalse([l for l in imports if "dume_client" in l or "dume_queue" in l], imports)
        self.assertFalse([l for l in code_lines if "dume_request(" in l and not l.startswith("#")])

    def test_2_four_merges_no_cut_would_send_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            shas = scratch(d, ["a", "b"])
            s = snapshot(shas, shas[1])
            s["merges"] = s["merges"][:4]
            code, out, err = dry(d, s)
        self.assertEqual(code, 0, err)
        self.assertFalse(out["plan"]["cut"])
        self.assertEqual((out["would_send"], out["published_in_dry_run"], out["released"]), ([], False, []))

    def test_3_mac_off_still_published_with_ticket_and_no_zip_upload(self):
        with tempfile.TemporaryDirectory() as d:
            shas = scratch(d, ["a", "b"])
            code, out, err = dry(d, snapshot(shas, shas[1], mac_off=True))
        self.assertEqual(code, 0, err)
        self.assertTrue(out["published_in_dry_run"])
        self.assertEqual(out["mac_ticket"]["release"], "Tech Debt - Priority")
        self.assertNotIn("release.asset_upload", [w["op"] for w in out["would_send"]])

    def test_4_a_row_merged_after_the_planned_sha_stays_and_is_not_released(self):
        with tempfile.TemporaryDirectory() as d:
            shas = scratch(d, ["a", "b", "c"])
            code, out, err = dry(d, snapshot(shas, shas[1], late=shas[2]))
        self.assertEqual(code, 0, err)
        self.assertEqual(out["stays"], ["late"])
        self.assertNotIn("late", out["released"])
        self.assertEqual(sorted(out["released"]), ["r0", "r1", "r2", "r3", "r4"])

    def test_5_a_bad_snapshot_or_clone_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "bad.json").write_text("{not json")
            run = subprocess.run([sys.executable, str(SCRIPT), "--snapshot", str(Path(d, "bad.json")), "--repo", d], capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stderr)


if __name__ == "__main__":
    unittest.main()
