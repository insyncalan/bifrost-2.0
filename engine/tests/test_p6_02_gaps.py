"""P6-02 gap tests (risk flag of a ticket): what the box tests in test_p6_qa and test_p6_wire leave open. The path rule of the risk (extension vs token, separators,
near words), the refusals of computed, entry and computed_from_git with their reason text, the rules file refusals, risk said by the ticket alone, and the
shape and order of the entry envelopes. Real temp files and a real scratch git repository, no sleep."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A = "a" * 40


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class RiskGaps(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.repo)

    def risk(self, *paths):
        return self.qa.computed(1, list(paths))["risk"]

    def put(self, name, text):
        p = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def entry(self, declared, comp, head=A):
        return self.qa.entry("1712", declared, comp, head=head, ts=T0)

    # computed

    def test_computed_refuses_unread_input_with_its_reason_and_takes_an_empty_list(self):
        for bad in (-1, True, 1.5, "5", None):
            with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                self.qa.computed(bad, ["src/a.py"])
            self.assertEqual(str(cm.exception), "not checked: the changed lines or the paths were not read")
        with self.assertRaises(ValueError) as cm:
            self.qa.computed(5, None)
        self.assertEqual(str(cm.exception), "not checked: the changed lines or the paths were not read")
        self.assertEqual(self.qa.computed(0, []), {"size": "S", "lines": 0, "risk": []})
        self.assertEqual(self.qa.computed(7, iter(["x/ledger.py"]))["risk"], ["data"])

    def test_an_extension_counts_only_as_the_last_part_of_a_name_with_a_dot(self):
        self.assertEqual(self.risk("html", "src/css", "src/js/app.py", "page.html.bak", "html.py", "css/readme.md"), [])
        self.assertEqual(self.risk("app.min.js"), ["visible UI"])
        self.assertEqual(self.risk("a/style.CSS"), ["visible UI"])

    def test_a_token_word_counts_in_any_part_and_an_extension_word_is_not_a_token(self):
        self.assertEqual(self.risk("notes.db"), ["data"])
        self.assertEqual(self.risk("src/db/x.py"), ["data"])
        self.assertEqual(self.risk("x.key"), ["security"])
        self.assertEqual(self.risk("src/js/x.txt", "css/x.txt"), [])

    def test_near_words_and_other_separators(self):
        self.assertEqual(self.risk("keys.txt", "migration/0001.sql", "tokens.py", "authz.py", "sqlite3.py", "databases/x.py", "secretary.md"), [])
        self.assertEqual(self.risk("a-db-b.txt"), ["data"])
        self.assertEqual(self.risk("a_key_b.txt"), ["security"])
        self.assertEqual(self.risk("a.auth.b"), ["security"])
        self.assertEqual(self.risk("x/Secret/y.txt"), ["security"])
        self.assertEqual(self.risk("x/secrets.yml"), ["security"])

    def test_many_paths_give_each_kind_once_in_sorted_order(self):
        self.assertEqual(self.risk("p/page.html", "b/db.py", "a/auth.py", "c/db.py", "d/auth.py", "e/x.css"), ["data", "security", "visible UI"])
        self.assertEqual(self.risk("ledger.html"), ["data", "visible UI"])

    def test_size_band_edges_and_the_lines_kept(self):
        got = self.qa.computed(0, ["a.py"])
        self.assertEqual((got["size"], got["lines"]), ("S", 0))
        self.assertEqual([self.qa.computed(n, [])["size"] for n in (1, 399, 400, 800, 801)], ["S", "S", "M", "M", "L"])
        self.assertEqual(self.qa.computed(10**6, [])["lines"], 10**6)

    # the rules file

    def rules_file(self, edit):
        rules = json.loads(json.dumps(self.qa.load()))
        edit(rules)
        p = os.path.join(self.tmp.name, "qa.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(rules, f)
        return p

    def test_load_refuses_a_risk_without_its_path_rule_and_a_bad_path_rule(self):
        def drop(r):
            del r["risk_paths"]["data"]

        def extra(r):
            r["risk_paths"]["fire"] = {"tokens": ["fire"]}

        def first(r):
            r["risks"] = ["data", "none", "visible UI", "security"]

        def sizes(r):
            r["sizes"] = ["S", "L", "M"]
        for edit in (drop, extra, first, sizes):
            with self.assertRaises(ValueError, msg=edit.__name__) as cm:
                self.qa.load(self.rules_file(edit))
            self.assertEqual(str(cm.exception), "qa rules: every risk but none needs its path rule, and no other risk has one")

        def upper(r):
            r["risk_paths"]["data"]["tokens"] = ["DB"]

        def dotted(r):
            r["risk_paths"]["data"]["tokens"] = ["a.b"]

        def empty(r):
            r["risk_paths"]["data"] = {}

        def strange(r):
            r["risk_paths"]["data"] = {"tokens": ["db"], "paths": ["x"]}

        def number(r):
            r["risk_paths"]["data"]["tokens"] = [5]

        def ext_bad(r):
            r["risk_paths"]["visible UI"]["extensions"] = [".html"]
        for edit in (upper, dotted, empty, strange, number, ext_bad):
            with self.assertRaises(ValueError, msg=edit.__name__) as cm:
                self.qa.load(self.rules_file(edit))
            self.assertTrue(str(cm.exception).startswith("qa rules: the path rule of "), str(cm.exception))
            self.assertTrue(str(cm.exception).endswith(" must list extensions or tokens, lower-case words"), str(cm.exception))

    def test_load_names_the_kind_whose_path_rule_is_bad(self):
        def bad(r):
            r["risk_paths"]["security"]["tokens"] = ["Auth"]
        with self.assertRaises(ValueError) as cm:
            self.qa.load(self.rules_file(bad))
        self.assertEqual(str(cm.exception), "qa rules: the path rule of security must list extensions or tokens, lower-case words")

    # entry

    def test_a_risk_the_ticket_declares_is_kept_and_needs_the_read_without_a_raise(self):
        data = self.entry({"size": "S", "risk": "data"}, self.qa.computed(5, ["src/a.py"]))
        self.assertEqual((data["raised"], data["risk"], data["required"]["read"], data["required"]["by_eye"]), (False, ["data"], True, False))
        self.assertNotIn("RISK_RAISED", [e["event"]["kind"] for e in data["envelopes"]])
        ui = self.entry({"size": "S", "risk": "visible UI"}, self.qa.computed(5, ["src/a.py"]))
        self.assertEqual((ui["raised"], ui["risk"], ui["required"]["read"], ui["required"]["by_eye"]), (False, ["visible UI"], True, True))
        same = self.entry({"size": "S", "risk": "security"}, self.qa.computed(5, ["src/auth/x.py"]))
        self.assertEqual((same["raised"], same["risk"]), (False, ["security"]))

    def test_a_computed_kind_the_ticket_did_not_declare_raises_and_both_kinds_are_kept(self):
        got = self.entry({"size": "S", "risk": "data"}, self.qa.computed(5, ["src/db/a.py", "src/auth/b.py"]))
        self.assertEqual((got["raised"], got["risk"], got["required"]["by_eye"]), (True, ["data", "security"], True))      # a raise needs the by-eye too
        wider = self.entry({"size": "S", "risk": "security"}, self.qa.computed(5, ["src/db/a.py"]))
        self.assertEqual((wider["raised"], wider["risk"]), (True, ["data", "security"]))
        self.assertEqual(self.entry({"size": "S", "risk": "data"}, self.qa.computed(5, ["src/db/a.py", "ledger.py"]))["raised"], False)

    def test_the_raise_envelope_carries_what_was_declared_and_computed(self):
        declared = {"size": "S", "risk": "none"}
        comp = self.qa.computed(12, ["src/page.html"])
        got = self.entry(declared, comp)
        first = got["envelopes"][0]
        declared["risk"] = "data"
        self.assertEqual(first["event"], {"kind": "RISK_RAISED", "declared": {"size": "S", "risk": "none"}, "computed": comp, "size": "S", "risk": ["visible UI"]})
        self.assertEqual((first["source_id"], first["ticket"], first["source"], first["actor"], first["role"], first["ts"], first["head"]),
                         (f"1712:risk:{A}", "1712", "qa", "engine", "Engine", T0, A))

    def test_a_declared_size_above_the_computed_one_stands(self):
        got = self.entry({"size": "L", "risk": "none"}, self.qa.computed(10, ["src/a.py"]))
        self.assertEqual((got["size"], got["raised"], got["required"]["read"], got["required"]["by_eye"]), ("L", False, True, False))
        up = self.entry({"size": "M", "risk": "none"}, self.qa.computed(900, ["src/a.py"]))
        self.assertEqual((up["size"], up["raised"]), ("L", True))

    def test_entry_refuses_a_bad_declared_risk_or_head_with_its_reason(self):
        comp = self.qa.computed(5, ["src/a.py"])
        for declared in ({"size": "S", "risk": "bogus"}, {"size": "S", "risk": None}, {"size": "S", "risk": "None"}, {"size": "S"}, {"size": "XL", "risk": "none"}, {}):
            with self.assertRaises(ValueError, msg=repr(declared)) as cm:
                self.entry(declared, comp)
            self.assertTrue(str(cm.exception).startswith("the ticket declares no size or risk from the lists: "), str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            self.entry({"size": "S", "risk": "bogus"}, comp)
        self.assertEqual(str(cm.exception), "the ticket declares no size or risk from the lists: 'S', 'bogus'")
        for head in ("abc", "A" * 40, "a" * 39, "a" * 41, None):
            with self.assertRaises(ValueError, msg=repr(head)) as cm:
                self.entry({"size": "S", "risk": "none"}, comp, head=head)
            self.assertEqual(str(cm.exception), "the head is not a full sha")

    def test_entry_envelopes_run_in_the_rules_order_and_only_the_mac_check_never_blocks(self):
        calm = self.entry({"size": "S", "risk": "none"}, self.qa.computed(5, ["src/a.py"]))
        self.assertEqual([e["event"]["check"] for e in calm["envelopes"]], ["test_honesty", "scope", "ci", "mac"])
        self.assertEqual({k: v for k, v in calm["required"].items()}, {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False})
        raised = self.entry({"size": "S", "risk": "none"}, self.qa.computed(5, ["src/a.html"]))
        self.assertEqual([e["event"].get("check", e["event"]["kind"]) for e in raised["envelopes"]],
                         ["RISK_RAISED", "test_honesty", "scope", "ci", "read", "by_eye", "mac"])
        self.assertEqual([(e["event"]["check"], e["event"]["blocking"]) for e in raised["envelopes"][1:]],
                         [("test_honesty", True), ("scope", True), ("ci", True), ("read", True), ("by_eye", True), ("mac", False)])
        self.assertEqual([e["source_id"] for e in raised["envelopes"][-2:]], [f"1712:start:by_eye:{A}", f"1712:start:mac:{A}"])

    # computed_from_git

    def commit(self, msg):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def start(self):
        git(self.repo, "init", "-q", "-b", "main")
        self.put("docs/a.txt", "".join(f"l{i}\n" for i in range(10)))
        self.put("web/old.js", "".join(f"j{i}\n" for i in range(5)))
        self.put("src/keep.py", "k\n")
        return self.commit("base")

    def test_git_counts_insertions_and_deletions_and_the_names_of_deleted_and_new_files(self):
        base = self.start()
        git(self.repo, "checkout", "-q", "-b", "row")
        self.put("docs/a.txt", "".join(f"l{i}\n" for i in range(2, 10)) + "x\ny\nz\n")      # 2 deleted, 3 added
        os.remove(os.path.join(self.repo, "web/old.js"))                                      # 5 deleted
        self.put("db/new.py", "1\n2\n3\n4\n")                                                  # 4 added
        head = self.commit("work")
        got = self.qa.computed_from_git(self.repo, base, head)
        self.assertEqual((got["lines"], got["size"], got["risk"]), (14, "S", ["data", "visible UI"]))

    def test_git_counts_a_change_of_only_insertions_and_only_deletions(self):
        base = self.start()
        git(self.repo, "checkout", "-q", "-b", "row")
        self.put("src/keep.py", "k\nm\nn\n")
        add = self.commit("add")
        self.assertEqual(self.qa.computed_from_git(self.repo, base, add)["lines"], 2)
        self.put("src/keep.py", "")
        gone = self.commit("cut")
        self.assertEqual(self.qa.computed_from_git(self.repo, add, gone)["lines"], 3)

    def test_git_with_no_difference_is_zero_lines_and_no_risk(self):
        base = self.start()
        self.assertEqual(self.qa.computed_from_git(self.repo, base, base), {"size": "S", "lines": 0, "risk": []})

    def test_git_measures_from_the_fork_point_not_from_what_main_did_after(self):
        base = self.start()
        git(self.repo, "checkout", "-q", "-b", "row")
        self.put("src/keep.py", "k\nm\n")
        head = self.commit("work")
        git(self.repo, "checkout", "-q", "main")
        self.put("auth/big.py", "".join(f"{i}\n" for i in range(500)))
        main = self.commit("main moves")
        got = self.qa.computed_from_git(self.repo, main, head)
        self.assertEqual((got["lines"], got["risk"]), (1, []))
        self.assertEqual(self.qa.computed_from_git(self.repo, base, head)["lines"], 1)

    def test_git_takes_a_big_change_to_the_l_band(self):
        base = self.start()
        git(self.repo, "checkout", "-q", "-b", "row")
        self.put("src/big.py", "".join(f"{i}\n" for i in range(801)))
        head = self.commit("work")
        self.assertEqual((self.qa.computed_from_git(self.repo, base, head)["size"]), "L")

    def test_git_refuses_a_ref_git_should_not_see_and_a_ref_it_does_not_know(self):
        base = self.start()
        for bad in ("-x", "a..b", "a b", "", None, "/x"):
            with self.assertRaises(RuntimeError, msg=repr(bad)) as cm:
                self.qa.computed_from_git(self.repo, bad, base)
            self.assertTrue(str(cm.exception).startswith("not a branch name or sha: "), str(cm.exception))
            with self.assertRaises(RuntimeError, msg=repr(bad)) as cm:
                self.qa.computed_from_git(self.repo, base, bad)
            self.assertTrue(str(cm.exception).startswith("not a branch name or sha: "), str(cm.exception))
        with self.assertRaises(RuntimeError) as cm:
            self.qa.computed_from_git(self.repo, base, "nosuchbranch")
        self.assertTrue(str(cm.exception).startswith("git diff --shortstat failed (128): "), str(cm.exception))


if __name__ == "__main__":
    unittest.main()
