"""Row 2245: the CODEOWNERS guard on engine/tests/ is removed; the other 7 lines stay."""
import fnmatch
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PATH = ROOT / ".github" / "CODEOWNERS"
OWNER = "@insyncalan"
SEVEN = ["/.github/", "/.mergify.yml", "/tools/", "/engine/run_tests.py", "/tower-patch/", "/engine/xstate/", "/engine/bifrost/"]


def rules():
    out = []
    for line in PATH.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            parts = line.split()
            out.append((parts[0], parts[1:]))
    return out


def owners_of(path):
    """Last matching rule wins; folder rules (trailing slash) match everything below, a file rule matches that file."""
    got = None
    for pat, own in rules():
        p = pat.lstrip("/")
        if pat.endswith("/"):
            hit = path.startswith(p)
        else:
            hit = fnmatch.fnmatch(path, p)
        if hit:
            got = own
    return got


class Defect2245(unittest.TestCase):
    def test_codeowners_loses_only_the_engine_tests_line(self):
        r = rules()
        self.assertEqual([p for p, _ in r], SEVEN)             # 7 lines, in order
        for _, own in r:
            self.assertEqual(own, [OWNER])
        self.assertEqual([p for p, _ in r if "engine/tests" in p], [])   # 0 lines name engine/tests

    def test_engine_tests_paths_are_unowned_and_the_other_guards_hold(self):
        for p in ("engine/tests/test_x.py", "engine/tests/pins/frozen_shas.json", "engine/tests/deep/a.py"):
            self.assertIsNone(owners_of(p), p)                  # 3 unowned
        for p in ("engine/run_tests.py", "tools/a.py", "engine/bifrost/a.py"):
            self.assertEqual(owners_of(p), [OWNER], p)          # 3 still owned

    def test_codeowners_text_is_exactly_the_seven_lines(self):
        want = "".join("%s %s\n" % (p, OWNER) for p in SEVEN)
        self.assertEqual(PATH.read_text(), want)


if __name__ == "__main__":
    unittest.main()
