"""G11 N3c: qa_run.sh writes junit.xml of the NAMED tests into its run folder through tools/qa_server/qa_junit.py (stdlib only); the verdict, stdout and exit code never change.
Every test runs the real helper or the real script on a fixture repo with a fake load gate: no network, no gh, no tower, no KV, HOME in a temp dir."""
import ast
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOL = os.path.join(REPO, "tools", "qa_server", "qa_junit.py")
SCRIPT = os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
HONESTY = os.path.join(REPO, "tools", "honesty_check.py")
DOC = os.path.join(REPO, "docs", "qa-server.md")
HEAD = "a" * 40
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
MIXED = ("import unittest\n\n\nclass A(unittest.TestCase):\n"
         "    def test_ok(self):\n        pass\n\n"
         "    def test_ok_more(self):\n        pass\n\n"
         "    def test_bad(self):\n        self.assertEqual(1, 2)\n\n"
         "    def test_boom(self):\n        raise RuntimeError('boom')\n\n"
         "    @unittest.skip('later')\n    def test_skipped(self):\n        pass\n")
TWO = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 2)\n"
THREE = TWO + "\n    def test_three(self):\n        self.assertEqual(3, 3)\n"
FAILING = THREE.replace("assertEqual(2, 2)", "assertEqual(2, 3)")


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = dict(os.environ, HOME=self.tmp)

    def put(self, rel, text, mode="w"):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as fh:
            fh.write(text)
        return path

    def tool(self, *args, cwd=None):
        return subprocess.run([sys.executable, TOOL, *args], cwd=cwd or self.tmp, env=self.env, capture_output=True, text=True, timeout=60)

    def flags(self, named, out, **kw):
        a = {"--named": named, "--head": HEAD, "--ref": "local", "--out": out}
        a.update(kw)
        return [x for k, v in a.items() if v is not None for x in (k, v)]


class Writer(Base):
    def test_pass_fail_error_skip_and_the_root_attributes(self):
        self.put("work/tests/test_m.py", MIXED)
        named = self.put("named.txt", "".join("tests/test_m.py::%s\n" % n for n in ("test_ok", "test_bad", "test_boom", "test_skipped")))
        out = os.path.join(self.tmp, "j.xml")
        r = self.tool(*self.flags(named, out, **{"--ticket": "1992"}), cwd=os.path.join(self.tmp, "work"))
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        root = ET.parse(out).getroot()
        self.assertEqual(root.tag, "testsuites")
        self.assertEqual(dict(root.attrib, **{}), {"head": HEAD, "ref": "local", "ticket": "1992", "tests": "4", "failures": "1", "errors": "1", "skipped": "1", "named": "4"})
        suites = root.findall("testsuite")
        self.assertEqual([s.get("name") for s in suites], ["test_m"])
        cases = {c.get("name"): c for c in suites[0].findall("testcase")}
        self.assertEqual(set(cases), {"test_ok", "test_bad", "test_boom", "test_skipped"})
        for c in cases.values():
            self.assertEqual(c.get("classname"), "test_m.A")
            float(c.get("time"))
        self.assertEqual([ch.tag for ch in cases["test_ok"]], [])
        self.assertEqual([ch.tag for ch in cases["test_bad"]], ["failure"])
        self.assertEqual([ch.tag for ch in cases["test_boom"]], ["error"])
        self.assertEqual([ch.tag for ch in cases["test_skipped"]], ["skipped"])
        self.assertIn("boom", cases["test_boom"][0].get("message"))
        self.assertIn("later", cases["test_skipped"][0].get("message"))
        # no ticket flag: no ticket attribute
        out2 = os.path.join(self.tmp, "j2.xml")
        self.assertEqual(self.tool(*self.flags(named, out2), cwd=os.path.join(self.tmp, "work")).returncode, 0)
        self.assertNotIn("ticket", ET.parse(out2).getroot().attrib)

    def test_exact_name_and_a_missing_test_has_no_testcase(self):
        self.put("work/tests/test_m.py", MIXED)
        self.put("work/tests/test_broken.py", "import no_such_module_anywhere\n")
        named = self.put("named.txt", "tests/test_m.py::test_ok\ntests/test_m.py::test_nope\ntests/test_gone.py::test_ok\ntests/test_broken.py::test_x\n")
        out = os.path.join(self.tmp, "j.xml")
        r = self.tool(*self.flags(named, out), cwd=os.path.join(self.tmp, "work"))
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        root = ET.parse(out).getroot()
        got = sorted((c.get("classname"), c.get("name"), [ch.tag for ch in c]) for c in root.iter("testcase"))
        self.assertEqual(got, [("test_broken", "test_broken.import", ["error"]), ("test_m.A", "test_ok", [])])    # test_ok_more is NOT selected; test_nope and test_gone: no testcase
        self.assertEqual(root.get("named"), "4")
        self.assertEqual(root.get("errors"), "1")


class Fixtures(Base):
    SRC = ("import unittest\n\nSTATE = {}\n\n\ndef setUpModule():\n    STATE['mod'] = 'ready'\n\n\n"
           "class A(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        cls.x = 41\n\n"
           "    def test_uses_class_fixture(self):\n        self.assertEqual(self.x + 1, 42)\n\n"
           "    def test_uses_module_fixture(self):\n        self.assertEqual(STATE['mod'], 'ready')\n\n"
           "    def test_unnamed(self):\n        raise RuntimeError('not selected')\n\n\n"
           "class B(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise RuntimeError('class fixture broke')\n\n"
           "    def test_b_one(self):\n        pass\n\n    def test_b_two(self):\n        pass\n\n\n"
           "class C(unittest.TestCase):\n    def test_c(self):\n        pass\n")

    def run_it(self, src, names):
        self.put("work/tests/test_fx.py", src)
        named = self.put("named.txt", "".join("tests/test_fx.py::%s\n" % n for n in names))
        out = os.path.join(self.tmp, "j.xml")
        r = self.tool(*self.flags(named, out), cwd=os.path.join(self.tmp, "work"))
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        root = ET.parse(out).getroot()
        return root, {c.get("name"): c for c in root.iter("testcase")}

    def test_setupclass_and_setupmodule_run_once_for_the_named_tests(self):
        root, cases = self.run_it(self.SRC, ["test_uses_class_fixture", "test_uses_module_fixture"])
        self.assertEqual({k: [ch.tag for ch in c] for k, c in cases.items()}, {"test_uses_class_fixture": [], "test_uses_module_fixture": []})
        self.assertEqual((root.get("tests"), root.get("errors"), root.get("failures")), ("2", "0", "0"))

    def test_a_failing_setupclass_is_an_error_on_the_tests_of_that_class_only(self):
        root, cases = self.run_it(self.SRC, ["test_b_one", "test_c", "test_b_two", "test_uses_class_fixture"])
        self.assertEqual({k: [ch.tag for ch in c] for k, c in cases.items()},
                         {"test_b_one": ["error"], "test_b_two": ["error"], "test_c": [], "test_uses_class_fixture": []})
        self.assertIn("class fixture broke", cases["test_b_one"][0].get("message"))
        self.assertEqual((root.get("tests"), root.get("errors")), ("4", "2"))

    def test_a_failing_setupmodule_is_an_error_on_every_named_test_of_the_module(self):
        root, cases = self.run_it(self.SRC.replace("STATE['mod'] = 'ready'", "raise RuntimeError('module fixture broke')"), ["test_c", "test_uses_class_fixture"])
        self.assertEqual({k: [ch.tag for ch in c] for k, c in cases.items()}, {"test_c": ["error"], "test_uses_class_fixture": ["error"]})
        self.assertIn("module fixture broke", cases["test_c"][0].get("message"))


class Hostile(Base):
    def nc(self, r, why):
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("NOT CHECKED: qa_junit: " + why, r.stdout)
        self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_bad_named_file_and_bad_flags_are_not_checked(self):
        out = os.path.join(self.tmp, "j.xml")
        good = "tests/test_m.py::test_ok\n"
        cases = [
            (self.put("fifo_dummy", ""), None),
        ]
        os.unlink(cases[0][0])
        fifo = os.path.join(self.tmp, "named.fifo")
        os.mkfifo(fifo)
        folder = os.path.join(self.tmp, "named.d")
        os.mkdir(folder)
        real = self.put("real.txt", good)
        link = os.path.join(self.tmp, "link.txt")
        os.symlink(real, link)
        for n in (fifo, folder, link, os.path.join(self.tmp, "absent.txt")):
            self.nc(self.tool(*self.flags(n, out)), "named file is not a regular file")
        self.nc(self.tool(*self.flags(self.put("big.txt", good * 60000), out)), "named file is over 1048576 bytes")
        self.nc(self.tool(*self.flags(self.put("bin.txt", b"\xff\xfe\x00bad\n", "wb"), out)), "named file is not UTF-8")
        self.nc(self.tool(*self.flags(self.put("badid.txt", good + "tests/test_m.py::bad name\n"), out)), "bad test id: ")
        self.nc(self.tool(*self.flags(self.put("many.txt", "".join("tests/test_m.py::test_n%d\n" % i for i in range(201))), out)), "more than 200 named tests")
        self.nc(self.tool(*self.flags(self.put("blank.txt", "\n\n  \n"), out)), "no named test")
        okf = self.put("ok.txt", "\n" + good + "\n")                                       # blank lines are skipped
        self.nc(self.tool(*self.flags(okf, out, **{"--head": "A" * 40})), "bad --head")
        self.nc(self.tool(*self.flags(okf, out, **{"--head": "a" * 39})), "bad --head")
        self.nc(self.tool(*self.flags(okf, out, **{"--ref": "x1"})), "bad --ref")
        self.nc(self.tool(*self.flags(okf, out, **{"--ticket": "12a"})), "bad --ticket")
        for flag in ("--named", "--head", "--ref", "--out"):
            args = self.flags(okf, out)
            i = args.index(flag)
            self.nc(self.tool(*(args[:i] + args[i + 2:])), "missing flag " + flag)
        self.assertFalse(os.path.exists(out))
        self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith("j.xml")], [])


class Write(Base):
    def test_atomic_write_and_refuses_a_non_regular_out(self):
        self.put("work/tests/test_m.py", MIXED)
        named = self.put("named.txt", "tests/test_m.py::test_ok\n")
        work = os.path.join(self.tmp, "work")
        out = os.path.join(self.tmp, "o", "junit.xml.tmp")
        os.makedirs(os.path.dirname(out))
        with open(out, "w") as fh:
            fh.write("old")
        r = self.tool(*self.flags(named, out), cwd=work)
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o644)
        self.assertEqual(ET.parse(out).getroot().get("head"), HEAD)
        self.assertEqual(os.listdir(os.path.dirname(out)), ["junit.xml.tmp"])             # no temp file left
        for kind in ("fifo", "dir", "link"):
            bad = os.path.join(self.tmp, "bad_" + kind)
            if kind == "fifo":
                os.mkfifo(bad)
            elif kind == "dir":
                os.mkdir(bad)
            else:
                os.symlink(out, bad)
            before = sorted(os.listdir(self.tmp))
            r = self.tool(*self.flags(named, bad), cwd=work)
            self.assertEqual(r.returncode, 2, (kind, r.stdout, r.stderr))
            self.assertIn("REFUSED: --out %s exists and is not a regular file" % bad, r.stdout)
            self.assertEqual(sorted(os.listdir(self.tmp)), before)
        self.assertEqual(os.listdir(bad if os.path.isdir(bad) else self.tmp).count("junit.xml.tmp"), 0)
        # a crash while writing (the out folder is gone) leaves no file at all
        gone = os.path.join(self.tmp, "gone", "j.xml")
        r = self.tool(*self.flags(named, gone), cwd=work)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(os.path.dirname(gone)))


class Lines(Base):
    def test_summary_exit_codes_and_a_crash_is_not_a_traceback(self):
        self.put("work/tests/test_m.py", MIXED)
        named = self.put("named.txt", "tests/test_m.py::test_ok\ntests/test_m.py::test_bad\n")
        work = os.path.join(self.tmp, "work")
        out = os.path.join(self.tmp, "j.xml")
        r = self.tool(*self.flags(named, out), cwd=work)
        self.assertEqual(r.returncode, 0)                                                 # a failing named test is in the xml, the exit is still 0
        self.assertEqual(r.stdout, "qa_junit ref=local head=%s named=2 testcases=2 written=%s\n" % (HEAD[:8], out))
        gone = os.path.join(self.tmp, "nofolder", "j.xml")
        r = self.tool(*self.flags(named, gone), cwd=work)
        self.assertEqual((r.returncode, r.stdout), (2, "NOT CHECKED: qa_junit crashed (FileNotFoundError), nothing written\n"))
        self.assertNotIn("Traceback", r.stderr)
        r = self.tool(*self.flags(named, out, **{"--tests-dir": "nodir"}), cwd=work)
        self.assertEqual(r.returncode, 0)                                                 # a missing tests dir: no module found, no testcase (missing stays missing)
        self.assertIn("testcases=0", r.stdout)


class Script(Base):
    def setUp(self):
        super().setUp()
        self.gate = self.put("gate.sh", '#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')
        self.refuse = self.put("refuse.sh", '#!/bin/bash\ncase "$*" in *qa_junit*) exit 75;; esac\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')
        self.bad_tool = self.put("bad_tool.py", "import sys\nsys.exit(2)\n")
        self.n = 0

    def fixture(self, base_files, head_files):
        self.n += 1
        repo = os.path.join(self.tmp, "repo%d" % self.n)
        os.makedirs(repo)
        git(repo, "init", "-q")
        shas = []
        for files, msg in ((base_files, "base"), (head_files, "head")):
            for rel, text in files.items():
                path = os.path.join(repo, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write(text)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", msg)
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def run_qa(self, fx, runs=None, named_lines=None, honesty=True, **extra):
        """Runs qa_run.sh for real -> (rc, stdout, folder, verdict last line)."""
        repo, base, head = fx
        runs = runs or os.path.join(self.tmp, "runs%d" % self.n)
        env = dict(self.env, QA_RUNS=runs, QA_LOADGATE=self.gate)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM", "HONESTY", "QA_JUNIT_TOOL", "QA_JUNIT_TIMEOUT"):
            env.pop(k, None)
        if honesty:
            env["HONESTY"] = HONESTY
        env["QA_NAMED"] = self.put("named-%d.txt" % len(os.listdir(self.tmp)), "".join(l + "\n" for l in named_lines)) if named_lines is not None else os.path.join(self.tmp, "no-such-named-file")
        env.update(extra)
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=180)
        folder = os.path.join(runs, "facts", "local-" + head[:8])
        self.assertTrue(os.path.isdir(folder), (r.stdout, r.stderr))
        verdict = ""
        if os.path.isfile(os.path.join(folder, "verdict.txt")):
            with open(os.path.join(folder, "verdict.txt")) as fh:
                verdict = fh.read().splitlines()[-1]
        return r.returncode, r.stdout, folder, verdict, head

    def test_real_run_writes_junit_xml_for_the_head_and_ref(self):
        fx = self.fixture({"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        rc, out, folder, verdict, head = self.run_qa(fx, named_lines=["tests/test_a.py::test_one", "tests/test_a.py::test_three"])
        self.assertEqual(rc, 0, out)
        path = os.path.join(folder, "junit.xml")
        root = ET.parse(path).getroot()
        self.assertEqual((root.get("head"), root.get("ref"), root.get("tests"), root.get("failures")), (head, "local", "2", "0"))
        self.assertTrue(os.path.isfile(os.path.join(folder, "junit.log")))
        self.assertFalse(os.path.exists(path + ".tmp"))
        # no named file, or no timeout command: the step is skipped and no junit.xml exists
        rc, out, folder, verdict, head = self.run_qa(fx, runs=os.path.join(self.tmp, "runs-skip"))
        self.assertFalse(os.path.exists(os.path.join(folder, "junit.xml")))
        nobin = os.path.join(self.tmp, "nobin")
        os.makedirs(nobin)
        for tool in ("bash", "git", "python3", "grep", "sed", "awk", "paste", "mkdir", "rm", "mv", "dirname", "env", "cat", "nproc", "sleep", "date", "tee"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, os.path.join(nobin, tool))
        rc, out, folder, verdict, head = self.run_qa(fx, runs=os.path.join(self.tmp, "runs-nto"), named_lines=["tests/test_a.py::test_one"], PATH=nobin)
        self.assertFalse(os.path.exists(os.path.join(folder, "junit.xml")))

    def test_verdict_and_exit_code_are_the_same_whatever_the_junit_step_does(self):
        fx = self.fixture({"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": FAILING})
        named = ["tests/test_a.py::test_two", "tests/test_a.py::test_three"]
        runs = [
            ("skipped", self.run_qa(fx, runs=os.path.join(self.tmp, "r1"))),
            ("tool exits 2", self.run_qa(fx, runs=os.path.join(self.tmp, "r2"), named_lines=named, QA_JUNIT_TOOL=self.bad_tool)),
            ("gate refuses", self.run_qa(fx, runs=os.path.join(self.tmp, "r3"), named_lines=named, QA_LOADGATE=self.refuse)),
            ("working", self.run_qa(fx, runs=os.path.join(self.tmp, "r4"), named_lines=named)),
        ]
        ref = runs[0][1]
        self.assertEqual(ref[0], 1)
        self.assertEqual(ref[3], "QA local %s QA_FAILED tests:test_a" % ref[4][:8])
        for name, r in runs:
            self.assertEqual(r[0:2], ref[0:2], name)                                      # exit code and stdout byte for byte
            self.assertEqual(r[3], ref[3], name)
            has = os.path.exists(os.path.join(r[2], "junit.xml"))
            self.assertEqual(has, name == "working", name)
        root = ET.parse(os.path.join(runs[3][1][2], "junit.xml")).getroot()
        self.assertEqual((root.get("failures"), root.get("tests")), ("1", "2"))             # the junit file says fail; the verdict did not need it

    def test_a_failed_rerun_leaves_no_stale_junit_file(self):
        fx = self.fixture({"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        runs = os.path.join(self.tmp, "rr")
        named = ["tests/test_a.py::test_one"]
        rc, out, folder, verdict, head = self.run_qa(fx, runs=runs, named_lines=named)
        path = os.path.join(folder, "junit.xml")
        self.assertTrue(os.path.isfile(path))
        with open(path + ".tmp", "w") as fh:
            fh.write("<half")
        rc, out, folder, verdict, head = self.run_qa(fx, runs=runs, named_lines=named, QA_JUNIT_TOOL=self.bad_tool)
        self.assertEqual((rc, os.path.exists(path), os.path.exists(path + ".tmp")), (0, False, False))
        rc, out, folder, verdict, head = self.run_qa(fx, runs=runs, named_lines=named)
        self.assertTrue(os.path.isfile(path))
        rc, out, folder, verdict, head = self.run_qa(fx, runs=runs)                         # rerun with no named file: the old file goes too
        self.assertFalse(os.path.exists(path))

    def test_other_paths_write_no_junit_file(self):
        named = ["tests/test_a.py::test_one"]
        stub = "import sys\nsys.exit(0)\n"
        clark = self.fixture({"dev/run_tests.py": stub, "tests/test_a.py": TWO}, {"tests/test_a.py": THREE})
        outside = self.fixture({"engine/tests/test_a.py": TWO, "tests/test_b.py": TWO}, {"engine/tests/test_a.py": THREE, "tests/test_b.py": THREE})
        nochange = self.fixture({"engine/tests/test_a.py": TWO}, {"engine/x.txt": "x\n"})
        nohonesty = self.fixture({"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        for name, fx, honesty, want in (("clark", clark, True, None), ("outside", outside, True, 2), ("nochange", nochange, True, 2), ("nohonesty", nohonesty, False, 2)):
            rc, out, folder, verdict, head = self.run_qa(fx, runs=os.path.join(self.tmp, "o-" + name), named_lines=named, honesty=honesty)
            if want is not None:
                self.assertEqual(rc, want, (name, out))
            self.assertEqual([f for f in os.listdir(folder) if f.startswith("junit")], [], name)

    def test_the_file_gives_ids_head_and_ref_the_reader_needs(self):
        fx = self.fixture({"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        named = ["tests/test_a.py::test_one", "tests/test_a.py::test_three"]
        rc, out, folder, verdict, head = self.run_qa(fx, named_lines=named)
        root = ET.parse(os.path.join(folder, "junit.xml")).getroot()
        self.assertEqual((root.get("head"), root.get("ref")), (head, os.path.basename(folder).split("-")[0]))
        ids = set()
        for c in root.iter("testcase"):
            cls = c.get("classname")
            self.assertTrue(cls.startswith("test_"), cls)
            ids.add("tests/%s.py::%s" % (cls.split(".")[0], c.get("name")))
        self.assertEqual(ids, set(named))


class Hardening(Base):
    def test_syntax_order_no_network_and_stdlib_only(self):
        r = subprocess.run(["bash", "-n", SCRIPT], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        with open(SCRIPT) as fh:
            text = fh.read()
        start = text.index("# junit (N3c)")
        end = text.index("# CI intake")
        self.assertLess(text.index("pre_ci.err"), start)
        self.assertLess(start, end)
        step = text[start:end]
        self.assertEqual(len(step.splitlines()) < 30, True)
        self.assertEqual(re.findall(r"\b(?:curl|wget|gh|nc|ssh)\b|git\s+push", step), [])
        self.assertEqual([l for l in text.splitlines() if re.match(r"\s*set\s+-", l)], ["set -u"])
        self.assertIn('"$TO" -k 10 "${QA_JUNIT_TIMEOUT:-900}"', step)
        with open(TOOL) as fh:
            tree = ast.parse(fh.read())
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                mods.add(node.module.split(".")[0])
        self.assertTrue(mods)
        self.assertEqual(sorted(m for m in mods if m not in sys.stdlib_module_names), [])


class Doc(unittest.TestCase):
    def test_doc_names_the_file_and_the_fail_closed_rule(self):
        with open(DOC) as fh:
            text = fh.read()
        sec = text.split("## Where the run files go", 1)[1].split("\n## ", 1)[0]
        for word in ("`junit.xml`", "`junit.log`", "`QA_JUNIT_TOOL`", "`QA_JUNIT_TIMEOUT`", "900", "head and ref", "never changes the verdict", "no `junit.xml` = the reader says NOT CHECKED"):
            self.assertIn(word, sec)


if __name__ == "__main__":
    unittest.main()
