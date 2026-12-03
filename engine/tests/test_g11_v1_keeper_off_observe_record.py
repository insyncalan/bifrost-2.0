"""Row 2023 (goal G11): `keeper_off.py --observe` opens its record file only after the env is built and the observe result is ready,
and it redacts NAME=value env assignments (NAME holding token, key, secret or password, any case) from what it records and prints."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_g11_v1_keeper_off_observe as base  # noqa: E402

k = base.k
SECRET_CRON = ("*/15 * * * * API_TOKEN=abc123 cd ~/bifrost && python3 bifrost_feed.py >>feed.log 2>&1\n"
               "#PAUSED-23-11-x * * * * * MY_secret=s3cr3t DB_PASSWORD='pa ss' cd ~/wo && keeper.py once")
SECRET_PS = "python3 keeper.py once SSH_KEY=k3y99 PATH=/usr/bin"


class Record(base.Base):
    def test_env_build_failure_leaves_no_record_file(self):
        out = base.io.StringIO()

        def boom(n):
            raise RuntimeError("env build failed")

        with base.contextlib.redirect_stdout(out):
            code = k.main(self.obs(), env_factory=boom)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: RuntimeError: env build failed", out.getvalue())
        self.assertEqual(os.listdir(self.dir), [])

    def test_existing_record_is_still_refused_and_env_not_built(self):
        path = Path(self.dir) / "keeper-off-record-observed-7.jsonl"
        path.write_text("old\n")
        code, out, called = base.run_main(self.obs(), self.env)
        self.assertEqual(code, 2)
        self.assertIn(f"keeper_off: REFUSED: {path} exists; nothing was run.", out)
        self.assertEqual(path.read_text(), "old\n")
        self.assertEqual(called, [])

    def test_secrets_are_redacted_in_file_and_output_statuses_unchanged(self):
        plain = base.FakeEnv(self.dir, cron=SECRET_CRON, ps=SECRET_PS)
        code, out, _ = base.run_main(self.obs(), plain)
        text = (Path(self.dir) / "keeper-off-record-observed-7.jsonl").read_text()
        for leak in ("abc123", "s3cr3t", "pa ss", "k3y99"):
            self.assertNotIn(leak, text)
            self.assertNotIn(leak, out)
        self.assertIn("API_TOKEN=<redacted>", text)
        self.assertIn("SSH_KEY=<redacted>", text)
        self.assertIn("PATH=/usr/bin", text)
        rec = [json.loads(ln) for ln in text.splitlines()]
        self.assertEqual([r["step"] for r in rec], list("ABCDEFGHI"))
        self.assertEqual(plain.writes, [])
        self.assertEqual(code, 2 if any(r["result"]["status"] == "not_checked" for r in rec) else 1 if any(r["result"]["status"] == "refused" for r in rec) else 0)

    def test_redact_helper(self):
        r = k.redact
        self.assertEqual(r("a Token=1 b"), "a Token=<redacted> b")
        self.assertEqual(r("x PASSWORD=\"a b\" y"), "x PASSWORD=<redacted> y")
        self.assertEqual(r("GITHUB_SECRET_X=v A=b"), "GITHUB_SECRET_X=<redacted> A=b")
        self.assertEqual(r("monkey=1 KEYS=2"), "monkey=<redacted> KEYS=<redacted>")
        self.assertEqual(r("no assignment here, a == b"), "no assignment here, a == b")


if __name__ == "__main__":
    unittest.main()
