"""SA BIF-05: the merge gate files (Mergify queue, CODEOWNERS, the CI workflow) cannot be passed by a PR that edits them.
Standard library only: the files are read as text, comment lines and trailing comments are dropped first."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWNER = "@insyncalan"
REVIEW = re.compile(r'^"#approved-reviews-by\s*>=\s*1"$')      # Mergify counts approvals with the # length prefix; the quotes keep it from being a YAML comment
PIN = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def code_lines(path):
    out = []
    for raw in Path(path).read_text().splitlines():
        line = re.sub(r"\s+#.*$", "", raw).rstrip()
        if line.strip() and not line.lstrip().startswith("#"):
            out.append(line)
    return out


def indent(line):
    return len(line) - len(line.lstrip())


def list_items(lines, key):
    """The items of every block `key:` (a line holding only the key), one list per block."""
    blocks = []
    for i, line in enumerate(lines):
        if re.match(r"^\s*-?\s*%s:\s*$" % re.escape(key), line):
            n, items, child = indent(line), [], None
            for nxt in lines[i + 1:]:
                if indent(nxt) <= n:
                    break
                if child is None:
                    child = indent(nxt)
                s = nxt.strip()
                if indent(nxt) == child and s.startswith("- "):          # direct children only: a condition nested in or:/not: is not a plain one
                    items.append(s[2:].strip())
            blocks.append(items)
    return blocks


def steps(lines):
    """Workflow steps as lists of lines: a step starts at a `- ` line indented 6."""
    out = []
    for line in lines:
        if re.match(r"^ {6}- ", line):
            out.append([line])
        elif out and indent(line) > 6:
            out[-1].append(line)
    return out


class MergeGateFiles(unittest.TestCase):
    def test_mergify_queue_requires_the_read_gate_and_scan(self):
        lines = code_lines(ROOT / ".mergify.yml")
        queue = list_items(lines, "queue_conditions")
        rules = list_items(lines, "conditions")
        self.assertEqual(len(queue), 1)
        self.assertEqual(len(rules), 1)
        for conds in queue + rules:
            self.assertEqual(sum(1 for c in conds if REVIEW.match(c)), 0, conds)   # the approved-reviews count is replaced by the read-gate check (Alan 08-12)
            for want in ("check-success = read-gate", "check-success = Scan", "check-success = engine", "label = queue", "-draft", "base = main"):
                self.assertEqual(conds.count(want), 1, (want, conds))

    def test_codeowners_covers_the_gate_files(self):
        path = ROOT / ".github" / "CODEOWNERS"
        self.assertTrue(path.is_file(), "no .github/CODEOWNERS")
        rules = {}
        for line in code_lines(path):
            parts = line.split()
            rules[parts[0].lstrip("/").rstrip("/")] = parts[1:]
        for want in (".github", ".mergify.yml", "tools", "engine/run_tests.py", "engine/tests"):
            self.assertIn(want, rules)
            self.assertEqual(rules[want], [OWNER], want)
        for line in code_lines(path):                  # the last matching line wins in CODEOWNERS: no line may hand a path to another owner
            self.assertEqual(line.split()[1:], [OWNER], line)
            self.assertNotEqual(line.split()[0], "*", line)

    def test_queue_rule_keeps_the_engine_check(self):
        lines = code_lines(ROOT / ".mergify.yml")
        blocks = list_items(lines, "queue_conditions") + list_items(lines, "merge_conditions")
        self.assertEqual(len(blocks), 2)
        for conds in blocks:
            self.assertIn("check-success = engine", conds)

    def test_gate_script_comes_from_the_base(self):
        lines = code_lines(ROOT / ".github" / "workflows" / "bifrost-ci.yml")
        text = "\n".join(lines)
        engine = text.split("\n  engine:\n", 1)[1].split("\n  scan:\n", 1)[0]
        st = steps(engine.split("\n"))
        side = None
        for i, s in enumerate(st):
            body = "\n".join(s)
            m = re.search(r"^\s+path:\s*(\S+)\s*$", body, re.M)
            if "actions/checkout@" in body and "github.event.pull_request.base.sha" in body and m:
                side = m.group(1).strip("\"'")
                self.assertNotIn(side, (".", "./", "engine"))
                self.assertRegex(body, r"(?m)^\s+ref:\s*\$\{\{\s*github\.event\.pull_request\.base\.sha\s*\}\}\s*$")
                break
        self.assertIsNotNone(side, "no checkout of the base sha into a side folder")
        copy = re.compile(r"\bcp\s+(-\S+\s+)*\"?%s/engine/run_tests\.py\"?\s+\"?engine/run_tests\.py\"?(\s*&&\s*rm\s+-rf\s+%s/?)?\s*$" % (re.escape(side), re.escape(side)), re.M)      # the side folder is removed after the copy so no older test scans it
        copy_at = [j for j, s in enumerate(st) if copy.search("\n".join(s))]
        run_at = [j for j, s in enumerate(st) if re.search(r"^\s+run:\s*python3 engine/run_tests\.py\s*$", "\n".join(s), re.M)]
        self.assertEqual(len(copy_at), 1)
        self.assertEqual(len(run_at), 1)
        self.assertLess(copy_at[0], run_at[0])
        for j in range(copy_at[0] + 1, run_at[0]):
            self.assertNotIn("run_tests", "\n".join(st[j]), "a step between the copy and the run touches run_tests")
        cond = r"^\s+if:\s*github\.event_name == 'pull_request'\s*$"
        for j in [j for j, s2 in enumerate(st) if "actions/checkout@" in "\n".join(s2) and "base.sha" in "\n".join(s2)] + copy_at:
            body = "\n".join(st[j])
            self.assertRegex(body, cond.replace("^", "(?m)^", 1))
            self.assertNotRegex(body, r"(?m)^\s+(continue-on-error|repository):")

    def test_workflow_keeps_read_only_permissions(self):
        lines = code_lines(ROOT / ".github" / "workflows" / "bifrost-ci.yml")
        i = lines.index("permissions:")
        self.assertEqual(lines[i + 1].strip(), "contents: read")
        self.assertEqual(sum(1 for l in lines if re.match(r"^\s*permissions:", l)), 1)
        self.assertNotRegex("\n".join(lines), r"(?m):\s*write\s*$")
        uses = [re.match(r"^\s*-?\s*uses:\s*(\S+)", l).group(1) for l in lines if re.match(r"^\s*-?\s*uses:", l)]
        self.assertGreaterEqual(len(uses), 4)
        for u in uses:
            self.assertRegex(u, PIN)


if __name__ == "__main__":
    unittest.main()
