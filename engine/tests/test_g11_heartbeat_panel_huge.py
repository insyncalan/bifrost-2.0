"""Row 1955: a big int literal in a beat line must not leak a marker object into the panel; only a huge ts fails closed."""
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path

from bifrost import heartbeat, heartbeat_notify, panel

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import heartbeat_check  # noqa: E402

NOW = 2_000_000_000


def _file(lines):
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    return path


def _beat(job="feed_events", ts=NOW - 5, **extra):
    d = {"job": job, "ts": ts}
    d.update(extra)
    return json.dumps(d)


def _raw(job, ts_text, result_text):
    return '{"job":"%s","ts":%s,"result":%s}' % (job, ts_text, result_text)


class PanelHuge(unittest.TestCase):
    def _rows(self, lines):
        path = _file(lines)
        self.addCleanup(os.unlink, path)
        return panel.pipeline_rows(path)

    def _row(self, rows, job="feed_events"):
        return [r for r in rows if r["job"] == job][0]

    def test_a_25_digit_result_keeps_the_panel_row_serialisable(self):
        big = 9999999999999999999999999
        row = self._row(self._rows([_raw("feed_events", str(int(time.time()) - 5), str(big))]))
        self.assertEqual(row["last_result"], big)
        json.dumps(row)

    def test_a_4301_digit_result_never_leaks_the_marker(self):
        rows = self._rows([_raw("feed_events", str(int(time.time()) - 5), "9" * 4301)])
        row = self._row(rows)
        self.assertEqual(row["last_result"], "not checked")
        json.dumps(rows)
        self.assertEqual(sum(type(v).__name__ == "_Huge" for r in rows for v in r.values()), 0)

    def test_a_huge_ts_still_fails_closed(self):
        path = _file([_raw("feed_events", "9" * 25, "1")])
        self.addCleanup(os.unlink, path)
        rows = panel.pipeline_rows(path)
        self.assertEqual(len(rows), len(heartbeat.JOBS))
        for r in rows:
            self.assertEqual((r["last_ran"], r["last_result"]), ("not checked", "not checked"), r["job"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = heartbeat_check.main(["--file", path], now=NOW)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out.getvalue())

    def _outputs(self, path):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = heartbeat_check.main(["--file", path], now=NOW)
        sc = heartbeat_notify.scan(path, NOW)
        return rc, out.getvalue(), repr(heartbeat_notify.missed_of(sc, NOW)), repr(heartbeat_notify.not_checked_of(sc))

    def test_other_field_huge_int_differential_is_clean(self):
        rnd = random.Random(1955)
        jobs = list(heartbeat.JOBS)
        for i in range(100):
            beats = []
            for j in rnd.sample(jobs, rnd.randint(1, len(jobs))):
                beats.append({"job": j, "ts": NOW - rnd.choice([5, 90, 5000, 400000]), "result": rnd.randint(0, 9)})
            k = rnd.randrange(len(beats))
            field = rnd.choice(["result", "extra", "n"])
            small = [json.dumps(b) for b in beats]
            body = {x: y for x, y in beats[k].items() if x != "result"} if field == "result" else dict(beats[k])
            base = dict(body, **{field: 5})
            big = json.dumps(dict(body, **{field: 0})).replace('"%s": 0' % field, '"%s": %s' % (field, "7" * rnd.randint(21, 4300)))
            small[k] = json.dumps(base)
            big_lines = list(small)
            big_lines[k] = big
            p1, p2 = _file(small), _file(big_lines)
            self.addCleanup(os.unlink, p1)
            self.addCleanup(os.unlink, p2)
            self.assertEqual(self._outputs(p1), self._outputs(p2), i)


if __name__ == "__main__":
    unittest.main()
