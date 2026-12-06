"""Row 2068 part 1 (AP1-AP6): a ticket, tag or PR number read from outside is ASCII digits only. Fullwidth, Arabic-Indic, Devanagari and superscript digits are refused at six named sites; ASCII input behaves as before. Fakes only."""
import contextlib
import io
import os
import random
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from bifrost import entry_facts, live_gates, qa_feed, read_record  # noqa: E402
import recheck as recheck_tool  # noqa: E402
import release_tick  # noqa: E402

UNI = ["１２３", "٣", "²", "१२", "1²", "١٢٣", "12３"]
SHA = "0123abcd"


def rand_ascii(rng, alphabet, maxlen=8):
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, maxlen)))


class Ap1EntryFacts(unittest.TestCase):
    def run_main(self, ticket):
        d = tempfile.mkdtemp()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = entry_facts.main(["--repo", "r", "--ticket", ticket, "--out", os.path.join(d, "o.json"),
                                   "--ts", "2026-12-03T00:00:00Z", "--ledger", os.path.join(d, "none.db")])
        return rc, err.getvalue()

    def test_ap1_entry_facts_refuses_unicode_digits(self):
        for t in UNI + ["7,１２３", "٣,7"]:
            rc, err = self.run_main(t)
            self.assertEqual(rc, 2, t)
            self.assertIn("--ticket takes comma separated ticket numbers", err, t)

    def test_ap1_entry_facts_ascii_still_passes(self):
        for t in ("7", "123", "7,123"):
            rc, err = self.run_main(t)
            self.assertNotIn("--ticket takes comma separated ticket numbers", err, t)

    def test_ap1_entry_facts_differential_ascii(self):
        rng = random.Random(1)
        for _ in range(5000):
            t = rand_ascii(rng, "0123456789,a- ")
            old = all(re.fullmatch(r"\d+", x) for x in t.split(","))
            new = all(re.fullmatch(r"[0-9]+", x) for x in t.split(","))
            self.assertEqual(old, new, t)
        self.assertIn('re.fullmatch(r"[0-9]+", t)', open(os.path.join(ROOT, "engine", "bifrost", "entry_facts.py")).read())


class Ap2Recheck(unittest.TestCase):
    def run_main(self, ticket):
        out = []
        rc = recheck_tool.main([ticket, "--by", "X"], kv_open=lambda n: None, ts=lambda: "t", out=out.append)
        return rc, out

    def test_ap2_recheck_refuses_unicode_digits(self):
        for t in UNI:
            rc, out = self.run_main(t)
            self.assertEqual(rc, 2, t)
            self.assertEqual(out, ["REFUSED: a ticket number and --by NAME are required"], t)

    def test_ap2_recheck_ascii_still_passes(self):
        for t in ("7", "123"):
            rc, out = self.run_main(t)
            self.assertNotIn("REFUSED: a ticket number and --by NAME are required", out, t)

    def test_ap2_recheck_differential_ascii(self):
        rng = random.Random(2)
        for _ in range(5000):
            t = rand_ascii(rng, "0123456789a-+ ")
            self.assertEqual(t.isdigit(), (t.isascii() and t.isdigit()), t)


class Ap3Ap4QaFeed(unittest.TestCase):
    def inner(self, ticket, seen):
        def load(p):
            seen.append(p)
            return {str(ticket): {"head_sha": SHA + "ffff", "pr": 5}}
        return qa_feed.inner_of(ticket, {"pr": 5}, SHA + "ffff", "/g", load)

    def test_ap3_qa_feed_refuses_unicode_digits(self):
        for t in UNI:
            seen = []
            with self.assertRaises(qa_feed.Cannot):
                self.inner(t, seen)
            self.assertEqual(seen, [], t)

    def test_ap3_qa_feed_ascii_still_passes(self):
        for t in ("7", "123"):
            seen = []
            self.assertEqual(self.inner(t, seen), {"head_sha": SHA + "ffff", "pr": 5})
            self.assertEqual(seen, ["/g/%s-%s.json" % (t, SHA)])

    def test_ap3_qa_feed_differential_ascii(self):
        rng = random.Random(3)
        for _ in range(5000):
            t = rand_ascii(rng, "0123456789a-")
            self.assertEqual(str(t).isdigit(), (str(t).isascii() and str(t).isdigit()), t)

    def test_ap4_qa_feed_numstat_refuses_unicode_digits(self):
        for t in UNI:
            with self.assertRaises(ValueError):
                qa_feed.parse_numstat("%s\t1\tf.py\n" % t)
            with self.assertRaises(ValueError):
                qa_feed.parse_numstat("1\t%s\tf.py\0" % t)

    def test_ap4_qa_feed_numstat_ascii_still_passes(self):
        self.assertEqual(qa_feed.parse_numstat("3\t4\tf.py\n-\t-\tb.bin\n"), (7, ["f.py", "b.bin"]))
        self.assertEqual(qa_feed.parse_numstat("123\t0\ta\0"), (123, ["a"]))

    def test_ap4_qa_feed_numstat_differential_ascii(self):
        rng = random.Random(4)
        for _ in range(5000):
            a, b = rand_ascii(rng, "0123456789-x", 4), rand_ascii(rng, "0123456789-x", 4)
            old = a.isdigit() and b.isdigit()
            new = a.isascii() and a.isdigit() and b.isascii() and b.isdigit()
            self.assertEqual(old, new, (a, b))


class Ap5ReleaseTick(unittest.TestCase):
    def read_cut(self, tag):
        import json
        d = tempfile.mkdtemp()
        p = os.path.join(d, "c.json")
        with open(p, "w") as f:
            json.dump({"tag": tag}, f)
        return release_tick.read_cut(p)

    def test_ap5_release_tick_refuses_unicode_digits(self):
        for tag in ("v１.٢.３", "v1.2.²", "v٣.0.0", "v१.२.३", "v1.2.3²"):
            c, why = self.read_cut(tag)
            self.assertIsNone(c, tag)
            self.assertEqual(why, "NOT CHECKED: the --cut file has no tag vN.N.N or vN.N.N-rcN and is not skipped", tag)

    def test_ap5_release_tick_ascii_still_passes(self):
        for tag in ("v1.2.3", "v10.0.123"):
            c, why = self.read_cut(tag)
            self.assertEqual((c, why), ({"tag": tag}, None))

    def test_ap5_release_tick_differential_ascii(self):
        rng = random.Random(5)
        for _ in range(5000):
            t = "v" + ".".join(rand_ascii(rng, "0123456789", 3) for _ in range(rng.randint(2, 4)))
            if rng.random() < 0.2:
                t += rng.choice(["\n", " ", "x"])
            self.assertEqual(bool(re.fullmatch(r"v\d+\.\d+\.\d+", t)), bool(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", t)), t)
            c, _ = self.read_cut(t) if rng.random() < 0.01 else (None, None)
            if c is not None:
                self.assertTrue(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", t))


class Ap6ReadGate(unittest.TestCase):
    def test_ap6_read_record_refuses_unicode_digits(self):
        for n in UNI:
            self.assertIsNone(read_record.parse_read_line("READ %s %s CHANGES" % (n, SHA)), n)
            self.assertIsNone(read_record.parse_read_line("READ %s %s APPROVE (reader-a, x)" % (n, SHA)), n)
            self.assertIsNone(read_record.tolerant_changes("READ %s CHANGES: x" % n), n)
            self.assertIsNone(read_record.parse_byeye_line("BYEYE %s %s OK (reader-a, widths 1400 900)" % (n, SHA)), n)
            self.assertIsNone(live_gates.parse_retraction("READ %s %s RETRACTED (reader-a)" % (n, SHA)), n)

    def test_ap6_read_record_ascii_still_passes(self):
        for n in ("7", "123"):
            self.assertEqual(read_record.parse_read_line("READ %s %s CHANGES (reader-a, x)" % (n, SHA)),
                             dict(pr=n, sha8=SHA, verdict="CHANGES", by="reader-a"))
            self.assertEqual(read_record.tolerant_changes("READ %s CHANGES: x" % n), (n, None, None))
            self.assertEqual(read_record.parse_byeye_line("BYEYE %s %s OK (reader-a, widths 1400 900)" % (n, SHA)),
                             {"pr": n, "sha8": SHA, "by": "reader-a"})
            self.assertEqual(live_gates.parse_retraction("READ %s %s RETRACTED (reader-a)" % (n, SHA)),
                             dict(pr=n, sha8=SHA, by="reader-a"))

    def test_ap6_read_record_differential_ascii(self):
        rng = random.Random(6)
        pats = [(r"^READ (\d+) ([0-9a-f]{8}) (APPROVE|CHANGES)(?:[ \t]+([^\n]*))?$", read_record.READ),
                (r"^READ (\d+) ([0-9a-f]{8}) RETRACTED(?:[ \t]+([^\n]*))?$", live_gates.RETRACT),
                (r"^BYEYE (\d+) ([0-9a-f]{8}) OK \(([^,;()\n]+), widths 1400 900\)[ \t]*$", read_record.BYEYE),
                (read_record._CHG.pattern.replace("([0-9]+)", r"(\d+)", 1), read_record._CHG)]
        for _ in range(5000):
            n = rand_ascii(rng, "0123456789x", 4)
            tail = rng.choice([" %s CHANGES (A, b)" % SHA, " %s APPROVE" % SHA, " %s RETRACTED (A)" % SHA, " CHANGES: x",
                               " %s OK (A, widths 1400 900)" % SHA, " 9abcdef CHANGES", " %s CHANGES\n" % SHA])
            s = rng.choice(["READ ", "BYEYE "]) + n + tail
            for old_pat, new in pats:
                mo, mn = re.match(old_pat, s), new.match(s)
                self.assertEqual(mo and mo.groups(), mn and mn.groups(), s)


if __name__ == "__main__":
    unittest.main()
