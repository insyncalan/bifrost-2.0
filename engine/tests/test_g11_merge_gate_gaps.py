"""G11 row 2051: CODEOWNERS owns the tower patch and xstate folders; the base gate copy step comes right before the test run.
Standard library only: the repo files are read as text, the path comes from this file."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODEOWNERS = ROOT / ".github" / "CODEOWNERS"
WORKFLOW = ROOT / ".github" / "workflows" / "bifrost-ci.yml"
COPY_STEP = "Gate script from the base"
RUN_STEP = "Engine tests"


def owner_lines(path):
    out = {}
    for raw in Path(path).read_text().splitlines():
        line = re.sub(r"\s+#.*$", "", raw).strip()
        if line and not line.startswith("#"):
            parts = line.split()
            out.setdefault(parts[0], []).append(parts[1:])
    return out


def ordered_rules(path):
    """[(pattern, owners)] in file order; the last matching pattern wins."""
    out = []
    for raw in Path(path).read_text().splitlines():
        line = re.sub(r"\s+#.*$", "", raw).strip()
        if line and not line.startswith("#"):
            parts = line.split()
            out.append((parts[0], parts[1:]))
    return out


def pattern_regex(pattern):
    """gitignore-style pattern to a regex on a repo-relative path without a leading slash."""
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    body = pattern.lstrip("/")
    dir_only = body.endswith("/")
    body = body.rstrip("/")
    out = ""
    i = 0
    while i < len(body):
        c = body[i]
        if body.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
            continue
        if body.startswith("**", i):
            out += ".*"
            i += 2
            continue
        out += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
        i += 1
    head = "^" if anchored else "^(?:.*/)?"
    tail = "/.*$" if dir_only else "(?:/.*)?$"
    return re.compile(head + out + tail)


def last_match(rules, rel):
    found = None
    for pattern, owners in rules:
        if pattern_regex(pattern).match(rel):
            found = (pattern, owners)
    return found


def step_spans(path):
    """(first line, last line, name) of every `- name:` step, 1-based; a step ends before the next step or a line less indented."""
    lines = Path(path).read_text().splitlines()
    starts = [(i, re.match(r"^(\s*)- name:\s*(.*)$", l)) for i, l in enumerate(lines)]
    starts = [(i, m) for i, m in starts if m]
    spans = []
    for k, (i, m) in enumerate(starts):
        end = len(lines) - 1
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if s.strip() and len(s) - len(s.lstrip()) <= len(m.group(1)):
                end = j - 1
                break
        while end > i and not lines[end].strip():
            end -= 1
        spans.append((i + 1, end + 1, m.group(2)))
    return spans


class Owners(unittest.TestCase):
    def test_tower_patch_and_xstate_are_owned(self):
        lines = owner_lines(CODEOWNERS)
        for path in ("/tower-patch/", "/engine/xstate/"):
            self.assertIn(path, lines, path)
            self.assertEqual(len(lines[path]), 1, path)
            self.assertEqual(len(lines[path][0]), 1, path)

    def test_both_lines_are_owned_by_exactly_the_one_handle(self):
        lines = owner_lines(CODEOWNERS)
        for path in ("/tower-patch/", "/engine/xstate/"):
            self.assertEqual(lines[path], [["@insyncalan"]], path)

    def test_no_later_line_overrides_the_two_folders(self):
        rules = ordered_rules(CODEOWNERS)
        mine = ("/tower-patch/", "/engine/xstate/")
        for folder in ("tower-patch/", "engine/xstate/"):
            tracked = subprocess.run(
                ["git", "ls-files", "-z", "--", folder], cwd=ROOT, check=True,
                stdout=subprocess.PIPE).stdout.decode().split("\0")
            tracked = [t for t in tracked if t]
            self.assertTrue(tracked, folder)
            for rel in tracked:
                hit = last_match(rules, rel)
                self.assertIsNotNone(hit, rel)
                self.assertIn(hit[0], mine, rel)


class Order(unittest.TestCase):
    def test_the_base_gate_copy_step_comes_before_the_test_run(self):
        spans = step_spans(WORKFLOW)
        copy = [s for s in spans if s[2].startswith(COPY_STEP)]
        run = [s for s in spans if s[2].startswith(RUN_STEP)]
        self.assertEqual(len(copy), 1)
        self.assertEqual(len(run), 1)
        self.assertEqual(run[0][0] - copy[0][1], 1)


if __name__ == "__main__":
    unittest.main()
