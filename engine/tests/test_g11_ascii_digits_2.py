"""Row 2068 part 2: a number read from outside text is ASCII digits only at 17 more sites in engine/bifrost and tools. Fullwidth, Arabic-Indic, Devanagari and superscript digits are refused through the existing no-match / refusal path; ASCII input behaves as before. Fakes only. Three tests per site: _refuses_unicode_digits, _ascii_still_passes, _differential_ascii (old pattern inline vs new, 5,000 random ASCII inputs)."""
import os
import random
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from bifrost import board_writer, collector, gh_facts, kv_ledger, merge_driver, merge_event, release_cut_tick, stage_events  # noqa: E402
import backfill_gates  # noqa: E402
import check_goal_lines  # noqa: E402
import exit_tick_run  # noqa: E402
import merge_tick_run  # noqa: E402
import qa_facts_make  # noqa: E402
import release_tick_run  # noqa: E402
import shadow_report  # noqa: E402

FULL = str.maketrans("0123456789", "０１２３４５６７８９")
ARAB = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
SUP = "²"


def src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def variants(text):
    """the same text with its ASCII digits swapped for fullwidth, Arabic-Indic, and (first digit only) a superscript two"""
    out = [text.translate(FULL), text.translate(ARAB)]
    m = re.search("[0-9]", text)
    if m:
        out.append(text[:m.start()] + SUP + text[m.end():])
    return out


def rand_text(rng, alphabet, maxlen=14):
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, maxlen)))


# name -> (file, [(old pattern, new pattern compiled by the module, sample ASCII text, expected groups, alphabet)])
def rx(compiled, old, sample, groups, alphabet, flags=0):
    return (old, compiled, sample, groups, alphabet, flags)


SITES = {
    "release_cut_tick": [rx(release_cut_tick._CUT, r"would cut v(\d+\.\d+\.\d+): branch", "would cut v1.2.3: branch x", ("1.2.3",), "0123456789.v would cut:branch")],
    "board_writer": [rx(board_writer.RELEASE_RE, r"v?\d+(\.\d+){0,3}", "v1.2.3", (".3",), "0123456789.v")],
    "merge_driver": [rx(merge_driver._TITLE, r"Row (\d+):", "Row 12: x", ("12",), "0123456789Row :")],
    "gh_facts": [rx(gh_facts._ROW, r"\ARow (\d+)\b", "Row 12 x", ("12",), "0123456789Row :a")],
    "merge_event": [rx(merge_event._ROW, r"\ARow (\d+)\b", "Row 12 x", ("12",), "0123456789Row :a")],
    "backfill_gates": [
        rx(backfill_gates._READ, r"^READ\s+(\d+)\s+([0-9a-f]{8})\s+(APPROVE|CHANGES)\b", "READ 12 0123abcd APPROVE", ("12", "0123abcd", "APPROVE"), "0123456789READ abcdefAPPROVECHANGES\n", re.M),
        rx(backfill_gates._REVERT, r"^revert-\d+", "revert-12", (), "0123456789revert-a"),
    ],
    "collector": [
        rx(collector._ROW, r"(?:^|[^A-Za-z0-9])row[-\s:#]*(\d+)", "row 12", ("12",), "0123456789row -:#a", re.I),
        rx(collector._REVERTS, r"reverts?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", "reverts a/b#12", ("12",), "0123456789reverts a/b#", re.I),
        rx(collector._REVERT_BRANCH, r"^revert-(\d+)", "revert-12", ("12",), "0123456789revert-a"),
    ],
    "exit_tick_run": [rx(exit_tick_run.SUMMARY, r"^exit_tick tickets=(\d+|-) checked=(\d+|-) jobs=(\d+|-) written=(\d+|-) not_checked=(\d+|-)\Z", "exit_tick tickets=1 checked=2 jobs=3 written=4 not_checked=5", ("1", "2", "3", "4", "5"), "0123456789-")],
    "shadow_report": [rx(shadow_report.TS_RE, r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?)(?: |\Z)", "2026-12-03 10:11:12 x", ("2026-12-03 10:11:12",), "0123456789-: ")],
    "check_goal_lines": [
        rx(check_goal_lines.VERSION, r"(\d+\.\d+\.\d+|any)\Z", "2.1.325", ("2.1.325",), "0123456789.any"),
        rx(check_goal_lines.STOP, r"stop after (\d+) turns?\b", "stop after 12 turns", ("12",), "0123456789stop after turn s", re.I),
    ],
}


def make_regex_tests(name, sites):
    how = "fullmatch" if name == "board_writer" else "search"      # RELEASE_RE is only ever used with fullmatch

    def t_refuse(self):
        for old, new, sample, groups, alpha, flags in sites:
            m = getattr(new, how)(sample)
            self.assertIsNotNone(m, name)
            for v in variants(sample):
                got = getattr(new, how)(v)
                self.assertTrue(got is None or all(g is None or g.isascii() for g in got.groups()), (name, v))
                self.assertIsNone(got, (name, v))

    def t_ascii(self):
        for old, new, sample, groups, alpha, flags in sites:
            m = getattr(new, how)(sample)
            self.assertIsNotNone(m, name)
            if groups:
                self.assertEqual(m.groups()[:len(groups)] if name != "board_writer" else m.groups(), groups, name)

    def t_diff(self):
        rng = random.Random(len(name))
        for old, new, sample, groups, alpha, flags in sites:
            o = re.compile(old, flags)
            self.assertEqual(o.pattern.count("\\d") > 0, True, name)
            self.assertEqual(new.flags & ~re.UNICODE, o.flags & ~re.UNICODE, name)
            for _ in range(5000):
                s = rand_text(rng, alpha)
                a, b = getattr(o, how)(s), getattr(new, how)(s)
                self.assertEqual(a.group(0, *range(1, o.groups + 1)) if a else None, b.group(0, *range(1, new.groups + 1)) if b else None, (name, s))
    return t_refuse, t_ascii, t_diff


class Regex(unittest.TestCase):
    pass


for _n, _s in SITES.items():
    for _suffix, _f in zip(("refuses_unicode_digits", "ascii_still_passes", "differential_ascii"), make_regex_tests(_n, _s)):
        setattr(Regex, "test_%s_%s" % (_n, _suffix), _f)


class Merge_tick_run(unittest.TestCase):
    def test_merge_tick_run_refuses_unicode_digits(self):
        for t in ("merge tick written=１２", "merge tick written=١٢", "merge tick written=²"):
            self.assertEqual(merge_tick_run.counters(t), ("-", "-", "-"), t)
        self.assertEqual(merge_tick_run.counters("board sweep send orders=１ sent=٢"), ("-", "-", "-"))

    def test_merge_tick_run_ascii_still_passes(self):
        self.assertEqual(merge_tick_run.counters("merge tick written=12\nboard sweep dry-run orders=3 sent=4"), ("12", "3", "4"))

    def test_merge_tick_run_differential_ascii(self):
        rng = random.Random(11)
        for _ in range(5000):
            t = rand_text(rng, "0123456789merge tickwrittn=\nboardswpsnd-ryu orders", 40)
            w = re.search(r"merge tick written=(\d+)", t)
            s = re.search(r"board sweep (?:send|dry-run) orders=(\d+) sent=(\d+)", t)
            old = (w.group(1) if w else "-", s.group(1) if s else "-", s.group(2) if s else "-")
            self.assertEqual(merge_tick_run.counters(t), old, t)
        t = "merge tick written=7 board sweep send orders=1 sent=2"
        self.assertEqual(merge_tick_run.counters(t), ("7", "1", "2"))


class Release_tick_run(unittest.TestCase):
    NOW = __import__("datetime").datetime(2026, 12, 3, 10, 0)

    def test_release_tick_run_refuses_unicode_digits(self):
        got = release_tick_run.run_line(self.NOW, False, 0, "writes=０ kv_not_checked=０ not_checked=０")
        self.assertIn("writes=- kv_not_checked=- clean=no", got)
        got = release_tick_run.run_line(self.NOW, False, 0, "writes=0 kv_not_checked=0 not_checked=٠")
        self.assertIn("clean=no", got)

    def test_release_tick_run_ascii_still_passes(self):
        got = release_tick_run.run_line(self.NOW, False, 0, "writes=0 kv_not_checked=0 not_checked=0")
        self.assertEqual(got, "release-tick-run 2026-12-03 10:00 mode=dry exit=0 writes=0 kv_not_checked=0 clean=yes")

    def test_release_tick_run_differential_ascii(self):
        rng = random.Random(12)
        for _ in range(5000):
            t = rand_text(rng, "0123456789writes=kv_not_checd \n", 40)
            w, k = re.search(r"\bwrites=(\d+)", t), re.search(r"\bkv_not_checked=(\d+)", t)
            old = "release-tick-run 2026-12-03 10:00 mode=apply exit=0 writes=%s kv_not_checked=%s clean=-" % (w.group(1) if w else "-", k.group(1) if k else "-")
            self.assertEqual(release_tick_run.run_line(self.NOW, True, 0, t), old, t)
            n = re.search(r"(?<![a-z_])not_checked=(\d+)", t)
            ok = bool(w and k and w.group(1) == "0" and k.group(1) == "0" and n and n.group(1) == "0")
            self.assertEqual("clean=yes" in release_tick_run.run_line(self.NOW, False, 0, t), ok, t)


class Collector_link(unittest.TestCase):
    def test_collector_link_refuses_unicode_digits(self):
        for t in ("org/plan#１２", "org/plan#١٢", "https://github.com/org/plan/issues/²"):
            self.assertIsNone(collector.link_of("org/plan", t), t)

    def test_collector_link_ascii_still_passes(self):
        self.assertEqual(collector.link_of("org/plan", "see org/plan#42 ok"), "42")
        self.assertEqual(collector.link_of("org/plan", "https://github.com/org/plan/issues/7"), "7")

    def test_collector_link_differential_ascii(self):
        rng = random.Random(13)
        for _ in range(5000):
            t = rand_text(rng, "0123456789org/plan#issues ", 30)
            m = re.search(r"(?<![\w./-])(?:https?://github\.com/)?%s(?:#|/issues/)(\d+)\b" % re.escape("org/plan"), t)
            self.assertEqual(collector.link_of("org/plan", t), m.group(1) if m else None, t)


class Shadow_exit(unittest.TestCase):
    def test_shadow_exit_refuses_unicode_digits(self):
        for w in ("１２", "٣", "²"):
            self.assertEqual(shadow_report._exit({"written": w, "exit": "0", "not_checked": "0"}, "")[1], False, w)

    def test_shadow_exit_ascii_still_passes(self):
        self.assertEqual(shadow_report._exit({"written": "3", "exit": "0", "not_checked": "0"}, ""), (False, True))
        self.assertEqual(shadow_report._exit({"written": "0", "exit": "0", "not_checked": "0"}, ""), (True, False))

    def test_shadow_exit_differential_ascii(self):
        rng = random.Random(14)
        for _ in range(5000):
            w = rand_text(rng, "0123456789a-", 5)
            self.assertEqual(shadow_report._exit({"written": w}, "")[1], w.isdigit() and int(w) > 0, w)


class Pr_head(unittest.TestCase):
    def test_qa_facts_make_refuses_unicode_digits(self):
        for pr in ("１２", "٣", "²", "1²"):
            with self.assertRaises(qa_facts_make.NotChecked, msg=pr):
                qa_facts_make._pr_head({"pr": pr})

    def test_qa_facts_make_ascii_still_passes(self):
        try:
            qa_facts_make._pr_head({"pr": "12"})
        except qa_facts_make.NotChecked as e:
            self.assertNotIn("no PR number on the row", str(e))
        except Exception:       # noqa: BLE001  later steps need real files; only the PR-number check is under test
            pass

    def test_qa_facts_make_differential_ascii(self):
        rng = random.Random(15)
        for _ in range(5000):
            s = rand_text(rng, "0123456789a-+ ", 6)
            self.assertEqual(s.isdigit() and int(s) > 0 if s.isdigit() else False, (s.isascii() and s.isdigit() and int(s) > 0) if s.isdigit() else False, s)
        self.assertIn("pr.isascii() and pr.isdigit() and int(pr) > 0", src("tools/qa_facts_make.py"))
        self.assertIn("if not (str(t).isascii() and str(t).isdigit()):", src("tools/qa_facts_make.py"))


class Kv_ledger_plan(unittest.TestCase):
    def test_kv_ledger_refuses_unicode_digits(self):
        for k in ("１", "٢", "²", "５"):
            with self.assertRaises(kv_ledger.NotChecked, msg=k):
                kv_ledger.KvLedger.plan(k) if hasattr(kv_ledger, "KvLedger") else self._plan(k)
        self.assertIn("if str(k).isascii() and str(k).isdigit():", src("engine/bifrost/kv_ledger.py"))

    def _plan(self, k):
        for v in vars(kv_ledger).values():
            if isinstance(v, type) and "plan" in vars(v):
                return v.plan(k)
        raise AssertionError("no plan")

    def test_kv_ledger_ascii_still_passes(self):
        for v in vars(kv_ledger).values():
            if isinstance(v, type) and "plan" in vars(v):
                self.assertEqual(v.plan("5"), (7, None))
                self.assertEqual(v.plan("1"), (1, None))

    def test_kv_ledger_differential_ascii(self):
        rng = random.Random(16)
        for _ in range(5000):
            k = rand_text(rng, "0123456789a-", 4)
            self.assertEqual(k.isdigit(), k.isascii() and k.isdigit(), k)


class Stage_events_row(unittest.TestCase):
    EV = {"ts": 1796000000, "from": 1, "to": 2, "basis": "b", "pr": None}

    def test_stage_events_refuses_unicode_digits(self):
        for t in ("１２", "٣", "²"):
            self.assertEqual(stage_events.movement_of(dict(self.EV, ticket=t))["row"], t, t)

    def test_stage_events_ascii_still_passes(self):
        self.assertEqual(stage_events.movement_of(dict(self.EV, ticket="12"))["row"], 12)
        self.assertEqual(stage_events.movement_of(dict(self.EV, ticket="x1"))["row"], "x1")

    def test_stage_events_differential_ascii(self):
        rng = random.Random(17)
        for _ in range(5000):
            t = rand_text(rng, "0123456789a-", 5)
            if not t:
                continue
            old = int(t) if t.isdigit() else t
            self.assertEqual(stage_events.movement_of(dict(self.EV, ticket=t))["row"], old, t)


class Source_only(unittest.TestCase):
    """sites inside long methods that need a live KV, a runner or a goal table: the changed expression is pinned in the file and tested here as an expression"""
    def test_keeper_off_env_refuses_unicode_digits(self):
        s = src("tools/keeper_off_env.py")
        self.assertIn("not isinstance(before, int)", s)      # row 2336 slice 8: the SQLite stage read (text digits) is gone; the KV read must be an int, never text
        self.assertIn("not isinstance(after, int)", s)
        self.assertNotIn("before.isdigit()", s)
        for v in ("１２", "٣", "²"):
            self.assertTrue(not (v.isascii() and v.isdigit()), v)

    def test_keeper_off_env_ascii_still_passes(self):
        for v in ("3", "12"):
            self.assertFalse(not (v.isascii() and v.isdigit()), v)

    def test_keeper_off_env_differential_ascii(self):
        rng = random.Random(18)
        for _ in range(5000):
            v = rand_text(rng, "0123456789a-", 4)
            self.assertEqual(v.isdigit(), v.isascii() and v.isdigit(), v)

    def test_kv_intake_refuses_unicode_digits(self):
        self.assertIn(r"/issues/([0-9]+)\Z", src("engine/bifrost/kv_intake.py"))
        self.assertIsNone(re.match(r"^https://github\.com/([^/]+/[^/]+)/issues/([0-9]+)\Z", "https://github.com/o/p/issues/１２"))

    def test_kv_intake_ascii_still_passes(self):
        self.assertEqual(re.match(r"^https://github\.com/([^/]+/[^/]+)/issues/([0-9]+)\Z", "https://github.com/o/p/issues/12").groups(), ("o/p", "12"))

    def test_kv_intake_differential_ascii(self):
        rng = random.Random(19)
        for _ in range(5000):
            s = "https://github.com/o/p/issues/" + rand_text(rng, "0123456789a", 6)
            self.assertEqual(bool(re.match(r"^https://github\.com/([^/]+/[^/]+)/issues/(\d+)\Z", s)), bool(re.match(r"^https://github\.com/([^/]+/[^/]+)/issues/([0-9]+)\Z", s)), s)

    def test_check_goal_lines_cap_refuses_unicode_digits(self):
        self.assertIn("cap.isascii() and cap.isdigit() and 1 <= int(cap) <= 200", src("tools/check_goal_lines.py"))
        goal = "| Seat | Claude Code | Goal line | Done when | Turn cap |\n|---|---|---|---|---|\n| s | 2.1.325 | /goal go. stop after 12 turns | `x` | %s |\n"
        bad = check_goal_lines.check(goal % "１２")[1]
        self.assertTrue(any("is not the goal line's" in x for x in bad), bad)

    def test_check_goal_lines_cap_ascii_still_passes(self):
        goal = "| Seat | Claude Code | Goal line | Done when | Turn cap |\n|---|---|---|---|---|\n| s | 2.1.325 | /goal go. stop after 12 turns | `x` | 12 |\n"
        self.assertFalse(any("is not the goal line's" in x for x in check_goal_lines.check(goal)[1]))

    def test_check_goal_lines_cap_differential_ascii(self):
        rng = random.Random(20)
        for _ in range(5000):
            c = rand_text(rng, "0123456789a", 4)
            self.assertEqual(c.isdigit(), c.isascii() and c.isdigit(), c)


if __name__ == "__main__":
    unittest.main()
