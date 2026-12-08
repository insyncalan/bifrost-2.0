"""Row 2068 part 3: a number read from outside text is ASCII digits only at the 11 sites parts 1 and 2 missed (keeper_off_env verifier ids, entry_facts depends-on, exit_facts read_at, queue_tick READ lines (2), box_state instance, review_stamp block lines, drift release, collector time, stage_renumber log value, shadow_daily day files). Fullwidth, Arabic-Indic and superscript digits are refused through the existing no-match path; ASCII input behaves as before. Fakes only. Three tests per site: _refuses_unicode_digits, _ascii_still_passes, _differential_ascii (old code inline vs new, 5,000 random ASCII inputs). entry_facts.py:150 lives inside a function that needs a live KV/DB: that site is pinned by source text and by the inline pattern."""
import json
import os
import random
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from bifrost import collector, drift, review_stamp  # noqa: E402
import box_state  # noqa: E402
import exit_facts  # noqa: E402
import keeper_off_env  # noqa: E402
import queue_tick  # noqa: E402
import shadow_daily  # noqa: E402
import stage_renumber  # noqa: E402

FULL = str.maketrans("0123456789", "０１２３４５６７８９")
ARAB = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
N = 5000


def src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def variants(text):
    out = [text.translate(FULL), text.translate(ARAB)]
    m = re.search("[0-9]", text)
    if m:
        out.append(text[:m.start()] + "²" + text[m.end():])
    return out


def rand(rng, alphabet, maxlen=14):
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, maxlen)))


def verifier_new(text):
    env = object.__new__(keeper_off_env.RealEnv)
    env.verifier = "v.py"
    env.runner = lambda argv, cwd=None: (1, text)
    return env.run_verifier()["failing"]


def verifier_old(text):
    return sorted({i for ln in text.splitlines() if "fail" in ln.lower() for i in re.findall(r"\bI\d+\b", ln)})


def deps_new(m):
    return re.findall(r"[0-9]+", m)


def deps_old(m):
    return re.findall(r"\d+", m)


def collector_new(t):
    try:
        return collector.dubai(t)
    except ValueError:
        return "ValueError"


def collector_old(t):
    from datetime import datetime
    try:
        d = datetime.fromisoformat(re.sub(r"\.\d+", "", t.replace("Z", "+00:00")))
    except ValueError:
        return "ValueError"
    return d.astimezone(collector.DUBAI).isoformat() if d.tzinfo else d.replace(tzinfo=collector.timezone.utc).astimezone(collector.DUBAI).isoformat()


def norm_old(x):
    x = x.strip()
    x = x[1:] if len(x) > 1 and x[0] in "vV" and x[1].isdigit() else x
    return x or None


def val_old(v):
    return None if v == "null" else int(v) if v.lstrip("-").isdigit() else v


def val_new(v):
    return stage_renumber._val(v)


def history_days(names):
    d = tempfile.mkdtemp()
    saved = shadow_daily.fill_gaps
    try:
        for n in names:
            with open(os.path.join(d, n), "w") as f:
                json.dump({"status": "clean", "day": n[:-5]}, f)
        shadow_daily.fill_gaps = lambda r, day: r
        return [r["day"] for r in shadow_daily.history(d, "￿")]
    finally:
        shadow_daily.fill_gaps = saved
        shutil.rmtree(d)


def history_old_names(names):
    return [n[:-5] for n in sorted(set(names)) if n.endswith(".json") and n[:4].isdigit() and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", n[:-5])]      # row 2193: only a regular <YYYY-MM-DD>.json counts


def rxm(rx):
    return lambda t: (lambda m: None if m is None else m.groups())(rx.match(t))


def sha_up(rx):
    return lambda t: rx.sub(lambda m: m.group(1) + m.group(2).lower(), t)


# name -> (new callable, old callable, ascii sample, expected result, unicode-digit sample, alphabet)
SITES = {
    "keeper_off_env_verifier": (verifier_new, verifier_old, "check I<<12>> fail\nok I3\nfail I<<7>> I<<12>>", ["I12", "I7"], None, "0123456789 Ifail\nok"),
    "exit_facts_read_at": (rxm(exit_facts.READ_AT), rxm(re.compile(r"\d{4}-\d\d-\d\dT")), "<<2026>>-12-03T10:00", (), None, "0123456789-T"),
    "queue_tick_sha_up": (sha_up(queue_tick._SHA_UP), sha_up(re.compile(r"^(READ \d+ )([0-9A-Fa-f]{8})(?= )")), "READ <<12>> ABCDEF01 x", "READ 12 abcdef01 x", None, "0123456789READ ABCDEFabcdef "),
    "queue_tick_nohead": (queue_tick._no_head_changes, lambda b: (lambda m: m.group(1) if m else None)(re.compile(r"^READ (\d+) CHANGES(?:[ \t]+([^\n]*))?$").match(b.strip().split("\n", 1)[0].rstrip())), "READ <<12>> CHANGES x", "12", None, "0123456789READ CHANGES x\n"),
    "box_state_instance": (lambda t: box_state.box_of({"instance": t}), lambda t: re.sub(r":\d+\Z", "", t), "host:<<9100>>", "host", None, "0123456789:ab"),
    "review_stamp_block": (lambda t: bool(review_stamp.BLOCK.match(t)), lambda t: bool(re.compile(r"^\s*(?:[-*]\s+)?[*_]*(?:size|split|risk|test cases)\b|^\s*\d+[.)]\s", re.I).match(t)), "<<12>>. a case", True, None, "0123456789.) Size-*"),
    "drift_release": (drift.norm_release, norm_old, "v<<1>>.2", "1.2", None, "0123456789vV. "),
    "collector_time": (collector_new, collector_old, "2026-12-03T10:11:12.<<123>>+00:00", "2026-12-03T14:11:12+04:00", None, "0123456789"),
    "stage_renumber_val": (val_new, val_old, "-<<12>>", -12, None, "0123456789-nul"),
}


class T(unittest.TestCase):
    def sample_in(self, k, text):
        new = SITES[k][0]
        return new(text)


def unis(tpl, sup=False):
    fs = [lambda d: d.translate(FULL), lambda d: d.translate(ARAB)] + ([lambda d: "²" + d[1:]] if sup else [])
    return [re.sub(r"<<(.*?)>>", lambda m: f(m.group(1)), tpl) for f in fs]


def make(k):
    new, old, tpl, expect, _u, alpha = SITES[k]
    sample = re.sub(r"<<(.*?)>>", r"\1", tpl)

    def refuses(self):
        for u in unis(tpl, k in ("drift_release", "stage_renumber_val")):
            try:
                got = new(u)
            except ValueError:
                got = "ValueError"
            try:
                bad = old(u)
            except ValueError:
                bad = "ValueError"
            if k == "stage_renumber_val":
                self.assertEqual(got, u, k)       # kept as text, no crash and no number
            elif k == "drift_release":
                self.assertEqual(got, u, k)       # the "v" stays: not read as a number
            elif k == "box_state_instance":
                self.assertEqual(got, u, k)
            elif k == "queue_tick_sha_up" or k == "queue_tick_nohead":
                self.assertEqual(got, None if k == "queue_tick_nohead" else u, k)
            elif k == "review_stamp_block":
                self.assertFalse(got, k)
            elif k == "keeper_off_env_verifier":
                self.assertEqual(got, [], k)
            elif k == "collector_time":
                self.assertEqual(got, "ValueError", k)
            else:
                self.assertIsNone(got, k)
            self.assertNotEqual(bad, got, k + " old code accepted it")

    def ascii_ok(self):
        self.assertEqual(new(sample), expect if k != "exit_facts_read_at" else (), k)
        if k == "exit_facts_read_at":
            self.assertIsNotNone(exit_facts.READ_AT.match(sample))

    def diff(self):
        rng = random.Random(2068)
        for _ in range(N):
            t = rand(rng, alpha)
            if k == "collector_time":
                t = "2026-12-03T10:11:12" + rng.choice(["", ".", ".%d" % rng.randint(0, 999999)]) + rng.choice(["+00:00", "Z", "+04:00", ""])
            try:
                a = new(t)
            except ValueError:
                a = "ValueError"
            try:
                b = old(t)
            except ValueError:
                b = "ValueError"
            self.assertEqual(a, b, (k, t))

    return refuses, ascii_ok, diff


for _k in SITES:
    for _n, _f in zip(("_refuses_unicode_digits", "_ascii_still_passes", "_differential_ascii"), make(_k)):
        setattr(T, "test_" + _k + _n, _f)


class Inline(unittest.TestCase):
    def test_entry_facts_deps_refuses_unicode_digits(self):
        s = src("engine/bifrost/entry_facts.py")
        self.assertIn('re.findall(r"[0-9]+", m)', s)
        self.assertNotIn('re.findall(r"\\d+", m)', s)
        self.assertEqual(deps_new("Row １２ and ٣"), [])
        self.assertNotEqual(deps_old("Row １２ and ٣"), [])

    def test_entry_facts_deps_ascii_still_passes(self):
        self.assertEqual(deps_new("rows 12, 7 and 300"), ["12", "7", "300"])

    def test_entry_facts_deps_differential_ascii(self):
        rng = random.Random(2068)
        for _ in range(N):
            t = rand(rng, "0123456789, androw#", 30)
            self.assertEqual(deps_new(t), deps_old(t), t)

    def test_shadow_daily_refuses_unicode_digits(self):
        self.assertEqual(history_days(["２０２６-12-01.json", "٢٠٢٦-12-01.json", "²026-12-01.json"]), [])

    def test_shadow_daily_ascii_still_passes(self):
        self.assertEqual(history_days(["2026-12-01.json", "2026-12-02.json"]), ["2026-12-01", "2026-12-02"])

    def test_shadow_daily_differential_ascii(self):
        rng = random.Random(2068)
        names = {rand(rng, "0123456789ab-", 6) + ".json" for _ in range(N)}
        names = {n for n in names if len(n) > 5}
        self.assertGreater(len(names), 1000)
        names |= {"20%02d-%02d-%02d.json" % (rng.randint(0, 99), rng.randint(1, 12), rng.randint(1, 28)) for _ in range(40)}      # row 2193: regular day names, so the compare is not empty on both sides
        self.assertTrue(history_old_names(names))
        self.assertEqual(history_days(sorted(names)), history_old_names(names))


if __name__ == "__main__":
    unittest.main()
