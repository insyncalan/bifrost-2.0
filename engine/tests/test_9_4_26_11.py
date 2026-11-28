"""Box 9.4 (docs/bifrost-2.0-build-plan-24-11.md:166): "No secret printed or written; no real system dialogs in tests (stub osascript)."
Four clauses, each with an exact outcome:
  (a) no file of bifrost/, xstate/ (node_modules left out) or run_tests.py starts a process other than `node worker.mjs` (xengine.py) or imports a GUI/browser/process module;
      no file of bifrost/ or xstate/ (run_tests.py is left out here: it writes the osascript stub of (c)) names osascript / xdg-open / zenity / notify-send / kdialog / "display dialog" / /usr/bin/open / /usr/bin/say; `open` and `say` as commands are caught only as process
      starts (Python: AST, the one start is node worker.mjs; JS: no child_process / spawn / exec), not as words (prose and the state value "open" use them);
  (b) the node worker is started with an environment that carries no secret-looking variable (GH_TOKEN, GITHUB_TOKEN, *_KEY, *_SECRET, NATS creds, *_PASSWORD, *TOKEN*):
      fakes are put in os.environ and the env handed to the child is read, at the first start and at a restart (resume);
  (c) the suite's runner (run_tests.py) puts a stub `osascript` first on PATH that records every call, and a run with a call fails; a sample of the suite run with a
      recording stub first on PATH makes zero calls;
  (d) the CLI (dry run, --apply, a refused command, an unreadable db) with fake secrets in its environment writes none of them to stdout/stderr or to any file of the db.
LIMIT: (a) is a static scan of these source files (string names and AST calls), not of node_modules nor of what a dependency does at run time; a call built from parts
(getattr, a string joined at run time) is not seen. (b) reads the env that xengine hands to Popen, not /proc of the child. (c) stubs osascript only (not open, say or
another dialog tool; those are covered by the scan in (a)) and runs a SAMPLE of three test files, not the whole suite. (d) covers the CLI only (not readapi, importer,
scheduler) and the secret VALUES given here; a secret read from a file or another source is not tested."""
import ast
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bifrost import db, ledger, xengine  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402

FAKES = {"GH_TOKEN": "fake-secret-9-4-gh", "GITHUB_TOKEN": "fake-secret-9-4-github", "ACME_API_KEY": "fake-secret-9-4-key", "ACME_SECRET": "fake-secret-9-4-secret",
         "NATS_CREDS": "fake-secret-9-4-natscreds", "NATS_TOKEN": "fake-secret-9-4-natstoken", "NATS_USER_JWT": "fake-secret-9-4-natsjwt",
         "NATS_NKEY_SEED": "fake-secret-9-4-nkey", "DB_PASSWORD": "fake-secret-9-4-password"}
MARK = "fake-secret-9-4"
SECRETISH = re.compile(r"TOKEN|SECRET|_KEY$|KEY_|PASSWORD|PASSWD|CREDS|CREDENTIAL|JWT|NKEY|^NATS_", re.I)
PROC_CALLS = {"subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output", "subprocess.getoutput",
              "subprocess.getstatusoutput", "os.system", "os.popen", "os.startfile", "os.posix_spawn", "os.posix_spawnp", "pty.spawn",
              "asyncio.create_subprocess_exec", "asyncio.create_subprocess_shell"}
GUI_MODULES = {"webbrowser", "tkinter", "Tkinter", "pty", "PyQt5", "PyQt6", "PySide2", "PySide6", "wx", "gi", "AppKit", "Foundation", "objc", "applescript", "pyautogui"}
DIALOG_WORDS = re.compile(r"osascript|xdg-open|zenity|notify-send|kdialog|display dialog|/usr/bin/open|/usr/bin/say", re.I)   # a bare open / say is a word of prose and a state value ("open" issue, PR); as a COMMAND it is caught by the process scans
SAMPLE = ("tests.test_cli_4_1_to_4_3", "tests.test_cli_importer_25_11", "tests.test_chase_3_8_3_9")


def sources():
    py = sorted((ROOT / "bifrost").glob("*.py")) + [ROOT / "run_tests.py"]
    mjs = sorted(p for p in (ROOT / "xstate").rglob("*") if p.is_file() and "node_modules" not in p.relative_to(ROOT / "xstate").parts and p.suffix in (".mjs", ".js", ".cjs", ".json"))
    return py, mjs


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def proc_calls(path):
    """(file, line, call, first argument as a literal or '?') of every process start in a Python file; os.exec*/os.spawn* are counted too."""
    tree, found = ast.parse(path.read_text()), []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            name = dotted(n.func) or ""
            if name in PROC_CALLS or re.fullmatch(r"os\.(exec|spawn)\w*", name):
                try:
                    arg = ast.literal_eval(n.args[0]) if n.args else None
                except ValueError:
                    arg = "?"
                found.append((path.relative_to(ROOT).as_posix(), n.lineno, name, arg))
    return found


def imports(path):
    out = set()
    for n in ast.walk(ast.parse(path.read_text())):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            out.add(n.module.split(".")[0])
    return out


def js_specifiers(text):
    static = re.findall(r"""^\s*(?:import\s+(?:[^"';]*?\s+from\s+)?|export\s+[^"';]*?\s+from\s+)["']([^"']+)["']""", text, re.M)
    dynamic = re.findall(r"""\b(?:import|require)\s*\(\s*["']([^"']+)["']""", text)
    return set(static) | set(dynamic)


def env_without_mark():
    return {k: v for k, v in os.environ.items() if MARK not in v}


class A_NoDialogInTheCode(unittest.TestCase):
    def test_the_only_process_started_is_node_worker_mjs(self):
        py, _ = sources()
        found = [c for p in py for c in proc_calls(p)]
        self.assertEqual([(f, name, arg) for f, _, name, arg in found], [("bifrost/build.py", "subprocess.run", "?"),      # P5: git, for the five measures and the stop bundle (build._git, the one call site; pinned below)
                          ("bifrost/decider.py", "subprocess.run", ["node", "decide.mjs"]), ("bifrost/decider.py", "subprocess.run", ["node", "--version"]),
                          ("bifrost/qa_checks.py", "subprocess.run", "?"),      # P6 wiring: the clark scope and honesty scripts, one call site (qa_checks.subprocess_runner; tests inject a fake)
                          ("bifrost/tick_cli.py", "subprocess.run", "?"),      # P7 D2: the `dume` CLI, one call per request, only when the tick runs live (tick_cli.real_transport)
                          ("bifrost/xengine.py", "subprocess.Popen", ["node", "worker.mjs"])], found)      # P2: the decider's one call per decision and its Node version check
        self.assertEqual(re.findall(r"subprocess\.\w+\((.{0,40})", (ROOT / "bifrost" / "build.py").read_text()), ['["git", "-C", repo, *args], capture_outp'])      # P5: git and nothing else

    def test_no_gui_browser_or_pty_module_is_imported(self):
        py, _ = sources()
        self.assertEqual({p.relative_to(ROOT).as_posix(): sorted(imports(p) & GUI_MODULES) for p in py if imports(p) & GUI_MODULES}, {})

    def test_the_js_side_loads_no_process_or_dialog_module(self):
        _, mjs = sources()
        spec = set().union(*(js_specifiers(p.read_text()) for p in mjs if p.suffix != ".json"))
        self.assertEqual({s for s in spec if not s.startswith("./")}, {"node:readline", "node:fs", "node:path", "node:crypto", "node:url", "xstate", "xstate/graph"})
        for p in mjs:
            self.assertNotRegex(p.read_text(), r"child_process|\bexecSync\b|\bspawn\s*\(|\bexecFile\b|process\.binding", p.name)

    def test_no_file_names_osascript_open_say_or_a_dialog_tool(self):
        py, mjs = sources()
        hits = [(p.relative_to(ROOT).as_posix(), i, ln.strip()[:80]) for p in py[:-1] + mjs for i, ln in enumerate(p.read_text().splitlines(), 1) if DIALOG_WORDS.search(ln)]
        self.assertEqual(hits, [])

    def test_package_json_depends_on_xstate_only(self):
        import json
        pkg = json.loads((ROOT / "xstate" / "package.json").read_text())
        self.assertEqual((pkg.get("dependencies"), pkg.get("devDependencies"), pkg.get("scripts")), ({"xstate": "5.33.4"}, None, None))


class B_WorkerEnvironment(unittest.TestCase):
    def started(self, restart):
        real, seen = subprocess.Popen, []

        def spy(*a, **k):
            seen.append(dict(k.get("env") if k.get("env") is not None else os.environ))
            return real(*a, **k)

        with mock.patch.dict(os.environ, FAKES), mock.patch.object(xengine.subprocess, "Popen", side_effect=spy):
            e = XEngine()
            try:
                if restart:
                    e._broken = True                                    # the next call throws the worker away and starts one that resumes
                    self.assertEqual(sorted(e._call({"op": "info"})["versions"]), sorted(e.versions))
            finally:
                e.close()
        return seen

    def check(self, env):
        self.assertEqual(sorted(set(env) & set(FAKES)), [])
        self.assertEqual([k for k, v in env.items() if MARK in v], [])
        self.assertEqual(sorted(k for k in env if SECRETISH.search(k)), [])

    def test_first_start_carries_no_secret(self):
        seen = self.started(restart=False)
        self.assertEqual(len(seen), 1)
        self.check(seen[0])
        self.assertNotIn("BIFROST_RESUME", seen[0])

    def test_a_restart_carries_no_secret_and_resumes(self):
        seen = self.started(restart=True)
        self.assertEqual(len(seen), 2)
        for env in seen:
            self.check(env)
        self.assertEqual(seen[1].get("BIFROST_RESUME"), "1")

    def test_the_rulesets_folder_still_reaches_the_worker(self):
        real, seen = subprocess.Popen, []
        with mock.patch.dict(os.environ, FAKES), mock.patch.object(xengine.subprocess, "Popen", side_effect=lambda *a, **k: seen.append(k["env"]) or real(*a, **k)):
            e = XEngine(ROOT / "rulesets")
            e.close()
        self.assertEqual(seen[0].get("BIFROST_RULESETS"), str(ROOT / "rulesets"))
        self.check(seen[0])


def stub_dir(tmp):
    """A folder with a recording `osascript`: each call is one line in <tmp>/calls."""
    d = Path(tmp) / "bin"
    d.mkdir()
    s = d / "osascript"
    s.write_text('#!/bin/sh\necho "osascript $*" >> "%s"\nexit 1\n' % (Path(tmp) / "calls"))
    s.chmod(0o755)
    return d


class C_OsascriptIsStubbed(unittest.TestCase):
    def test_a_sample_of_the_suite_calls_osascript_zero_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = stub_dir(tmp)
            env = dict(env_without_mark(), PATH=str(d) + os.pathsep + os.environ.get("PATH", ""), PYTHONDONTWRITEBYTECODE="1",
                       PYTHONPATH=os.pathsep.join([str(ROOT.parent / "src"), str(ROOT.parent / "dev" / "tools"), str(ROOT.parent / "vendor"), str(ROOT), str(ROOT.parent)]))
            probe = subprocess.run(["sh", "-c", "osascript -e probe"], env=env, capture_output=True, text=True)
            self.assertEqual((probe.returncode, (Path(tmp) / "calls").read_text()), (1, "osascript -e probe\n"))   # the stub is the one found, and it records
            (Path(tmp) / "calls").unlink()
            r = subprocess.run([sys.executable, "-W", "ignore", "-m", "unittest", *SAMPLE], cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            self.assertRegex(r.stderr, r"\nOK\b")
            self.assertFalse((Path(tmp) / "calls").exists(), (Path(tmp) / "calls").read_text() if (Path(tmp) / "calls").exists() else "")

    def runner(self, test_body):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(ROOT / "run_tests.py", tmp)
            (Path(tmp) / "tests").mkdir()
            (Path(tmp) / "tests" / "test_probe.py").write_text(test_body)
            r = subprocess.run([sys.executable, "-W", "ignore", "run_tests.py"], cwd=tmp, env=dict(env_without_mark(), PYTHONDONTWRITEBYTECODE="1"),
                               capture_output=True, text=True, timeout=120)
            return r.returncode, r.stdout + r.stderr

    def test_the_runner_puts_a_stub_osascript_first_on_path(self):
        rc, out = self.runner("import shutil, sys, unittest\nclass P(unittest.TestCase):\n    def test_p(self):\n        print('WHICH', shutil.which('osascript'), file=sys.stderr)\n")
        self.assertEqual(rc, 0, out)
        which = re.search(r"WHICH (\S+)", out).group(1)
        self.assertNotEqual(which, "None", out)
        self.assertEqual(Path(which).name, "osascript")
        self.assertFalse(which.startswith(("/usr/", "/bin/", "/sbin/", "/System/", "/opt/")), which)

    def test_a_test_that_calls_osascript_fails_the_run_and_is_named(self):
        rc, out = self.runner("import subprocess, unittest\nclass P(unittest.TestCase):\n    def test_p(self):\n"
                              "        subprocess.run(['osascript', '-e', 'display dialog \"x\"'])\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("osascript was called 1 time(s) under test (stubbed, no dialog): osascript -e display dialog \"x\"", out)


class D_CliWritesNoSecret(unittest.TestCase):
    def test_cli_outputs_and_db_hold_no_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "l.db"
            con = db.migrate(db.connect(str(f)))
            e = XEngine()
            try:
                ledger.submit(con, {"ticket": "1500", "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head",
                                    "order_ref": "o1", "ts": 100}, e)
            finally:
                e.close()
                con.close()
            env = dict(os.environ, **FAKES, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
            runs = [(["own", "1500", "cap", "--by", "w"], 0, "DRY RUN row 1500 own"),
                    (["own", "1500", "cap", "--by", "w", "--apply"], 0, "OK row 1500 own"),
                    (["release", "1500", "1.3.9", "--by", "w", "--reason", "r", "--apply"], 0, "OK row 1500 release"),
                    (["own", "1500", "nobody", "--by", "w"], 1, "REFUSED: row 1500"),
                    (["own", "1500", "cap", "--by", "w", "--db", str(Path(tmp) / "no" / "x.db")], 2, "database could not be opened, NOT CHECKED")]
            for argv, rc, head in runs:
                full = argv if "--db" in argv else [*argv, "--db", str(f)]
                r = subprocess.run([sys.executable, "-W", "ignore", "-m", "bifrost.cli", *full], cwd=tmp, env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual((r.returncode, r.stdout.startswith(head)), (rc, True), r.stdout + r.stderr)
                self.assertNotIn(MARK, r.stdout + r.stderr)
                self.assertEqual([k for k in FAKES if k in r.stdout + r.stderr], [])
            files = sorted(p.name for p in Path(tmp).iterdir())
            self.assertEqual([p for p in files if p.startswith("l.db")], ["l.db"])
            self.assertEqual([p for p in Path(tmp).rglob("*") if p.is_file() and MARK.encode() in p.read_bytes()], [])
            with sqlite3.connect(str(f)) as c:
                self.assertEqual(c.execute("SELECT count(*) FROM events WHERE ticket='1500'").fetchone()[0], 3)
                for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    for row in c.execute('SELECT * FROM "%s"' % t):
                        self.assertNotIn(MARK, " ".join(map(str, row)), t)


if __name__ == "__main__":
    unittest.main()
