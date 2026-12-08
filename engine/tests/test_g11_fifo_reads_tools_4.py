"""Row 2054 group 2 part F2d: qa_tick (--facts, --state), recheck (_json), release_tick (--cut, --published), stop_hook_install (--settings), gh_facts_collect (_read_at_of) and queue_tick (load_done)
refuse a non-regular input file (a FIFO, a symlink, a file over 8 MB) through exit_tick._load before they read it, with the line they already print for an unreadable input, instead of blocking in open().
Every run is a subprocess under a 20 second timeout, so a regression fails fast. The race test swaps the path to a FIFO inside the first os.open of the path (the lstat saw a regular file)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
CAP = "file too big (over 8388608 bytes)"
KV = "NOT CHECKED: live KV not reachable"
DRIVER = r'''
import json, os, runpy, sys, importlib.util
spec = json.loads(sys.argv[1])
if spec["race"]:
    real, seen = os.open, []
    def swap(p, *a, **k):
        if not seen and str(p) == spec["target"]:
            seen.append(1)
            os.rename(spec["target"], spec["target"] + ".gone")
            os.mkfifo(spec["target"])
        return real(p, *a, **k)
    os.open = swap
if spec["kind"] == "cli":
    sys.argv = [spec["tool"]] + spec["argv"]
    runpy.run_path(spec["tool"], run_name="__main__")
else:
    m = importlib.util.spec_from_file_location("tool_under_test", spec["tool"])
    mod = importlib.util.module_from_spec(m)
    m.loader.exec_module(mod)
    from pathlib import Path
    exec(spec["code"], {"mod": mod, "P": spec["arg"], "Path": Path})
'''


def site_specs():
    """id -> (kind, tool, file name, argv/code builder of the target path, refusal text, valid content, valid check). arg = the path the tool is given."""
    ok_facts = "{}"
    return {
        "qa_tick --facts": ("cli", "qa_tick.py", "facts.json", lambda p, d: ["--kv", "--facts", p], "not checked: facts.json is not a regular file", ok_facts, lambda o, rc: o.startswith(KV) and rc == 2),
        "qa_tick --state": ("cli", "qa_tick.py", "state.json", lambda p, d: ["--kv", "--facts", d + "/okfacts.json", "--apply", "--state", p], "not checked: state file: state.json is not a regular file", '{"apply_done": []}', lambda o, rc: o.startswith(KV) and rc == 2),
        "qa_tick json_load (--gh-facts files)": ("call", "qa_tick.py", "gh.json", lambda p, d: "\ntry:\n    print(repr(mod.json_load(P)))\nexcept (OSError, ValueError) as e:\n    print('NOT CHECKED: %s' % e)", "NOT CHECKED: gh.json is not a regular file", '{"a": 1}', lambda o, rc: o == "{'a': 1}\n"),
        "release_tick --cut": ("cli", "release_tick.py", "cut.json", lambda p, d: ["--kv", "--cut", p], "NOT CHECKED: the --cut file is not readable", "{}", lambda o, rc: o == "NOT CHECKED: the --cut file has no tag vN.N.N or vN.N.N-rcN and is not skipped\n" and rc == 2),
        "release_tick --published": ("cli", "release_tick.py", "pub.json", lambda p, d: ["--kv", "--published", p], "NOT CHECKED: pub.json is not a regular file", "{}", lambda o, rc: o.startswith(KV) and rc == 2),
        "stop_hook_install --settings": ("cli", "stop_hook_install.py", "settings.json", lambda p, d: ["--settings", p, "--pre-ci", "x"], "not changed: settings.json is not a regular file", "{}", lambda o, rc: rc == 0 and '"Stop"' in o),
        "recheck _json": ("call", "recheck.py", "bodies.json", lambda p, d: "print(repr(mod._json(P)))", "None", '{"a": 1}', lambda o, rc: o == "{'a': 1}\n"),
        "gh_facts_collect _read_at_of": ("call", "gh_facts_collect.py", "7-abcd1234.json", lambda p, d: "print(repr(mod._read_at_of(Path(P))))", "None", '{"7": {"read_at": "2026-01-01T00:00:00Z"}}', lambda o, rc: o == "1767225600\n"),
        "queue_tick load_done": ("call", "queue_tick.py", "queue-done.json", lambda p, d: "\ntry:\n    print(sorted(mod.load_done(%r)))\nexcept ValueError as e:\n    print('NOT CHECKED: %%s' %% e)" % os.path.dirname(p), "NOT CHECKED: the done file cannot be read: OSError", '["b", "a"]', lambda o, rc: o == "['a', 'b']\n"),
    }


def run(site, d, target, race=False):
    """(rc, combined output lines text, seconds) of the site run against target."""
    kind, tool, name, build, _, _, _ = site_specs()[site]
    spec = {"kind": kind, "tool": str(TOOLS / tool), "target": target, "race": race, "arg": target}
    if kind == "cli":
        spec["argv"] = build(target, d)
    else:
        spec["code"] = build(target, d)
    env = dict(os.environ, HOME=d + "/home", PYTHONPATH="%s:%s" % (ROOT / "engine", TOOLS), PYTHONDONTWRITEBYTECODE="1", BIFROST_HEARTBEATS=d + "/beats.jsonl")
    env.pop("GH_TOKEN", None)
    t0 = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-c", DRIVER, json.dumps(spec)], cwd=str(ROOT), capture_output=True, text=True, timeout=20, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise AssertionError("%s hung for 20 seconds on a non-regular input file (open() blocked)" % site) from None
    return p.returncode, p.stdout + p.stderr, time.monotonic() - t0


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = os.path.realpath(self.tmp.name)
        os.mkdir(self.d + "/home")
        Path(self.d, "okfacts.json").write_text("{}")

    def sites(self):
        return sorted(site_specs())

    def check_refused(self, site, rc, out, why):
        want = site_specs()[site][4]
        if site_specs()[site][0] == "call":
            self.assertEqual((out, rc), (want + "\n", 0), site + ": " + why)
        else:
            self.assertEqual((out, rc), (want + "\n", 2), site + ": " + why)
        self.assertNotIn("Traceback", out, site)


class Refuse(Base):
    def test_fifo(self):
        for site in self.sites():
            with self.subTest(site):
                p = "%s/%s" % (self.d, site_specs()[site][2])
                os.mkfifo(p)
                rc, out, secs = run(site, self.d, p)
                self.check_refused(site, rc, out, "a FIFO")
                os.unlink(p)

    def test_symlink_to_fifo(self):
        for site in self.sites():
            with self.subTest(site):
                real, link = self.d + "/real.fifo", "%s/%s" % (self.d, site_specs()[site][2])
                os.mkfifo(real)
                os.symlink(real, link)
                if site == "stop_hook_install --settings":
                    rc, out, secs = run(site, self.d, link)      # realpath: the tool opens the FIFO itself
                    self.assertEqual((out, rc), ("not changed: real.fifo is not a regular file\n", 2))
                else:
                    rc, out, secs = run(site, self.d, link)
                    self.check_refused(site, rc, out, "a symlink to a FIFO")
                os.unlink(link)
                os.unlink(real)

    def test_symlink_to_regular_file_is_refused_too(self):
        real, link = self.d + "/real.json", self.d + "/facts.json"
        Path(real).write_text("{}")
        os.symlink(real, link)
        rc, out, secs = run("qa_tick --facts", self.d, link)
        self.check_refused("qa_tick --facts", rc, out, "a symlink to a regular file (stricter than before)")

    def test_over_8_mb_is_not_checked_without_a_traceback(self):
        want = {"qa_tick --facts": "not checked: " + CAP, "qa_tick --state": "not checked: state file: " + CAP, "release_tick --cut": "NOT CHECKED: the --cut file is not readable","qa_tick json_load (--gh-facts files)": "NOT CHECKED: "+CAP,
                "stop_hook_install --settings": "not changed: " + CAP, "recheck _json": "None", "gh_facts_collect _read_at_of": "None", "queue_tick load_done": "NOT CHECKED: the done file cannot be read: ValueError"}
        for site in self.sites():
            with self.subTest(site):
                p = "%s/%s" % (self.d, site_specs()[site][2])
                with open(p, "wb") as f:
                    f.truncate(9 * 1024 * 1024)
                rc, out, secs = run(site, self.d, p)
                self.assertNotIn("Traceback", out, site)
                if site == "release_tick --published":
                    self.assertTrue(out.startswith(KV) and out.count("\n") == 1 and rc == 2, out)      # a too-big file is no pub: the tool goes on to the KV and says so
                else:
                    self.assertEqual(out, want[site] + "\n", site)
                os.unlink(p)

    def test_a_valid_file_is_read_as_before(self):
        for site in self.sites():
            with self.subTest(site):
                kind, tool, name, build, why, content, good = site_specs()[site]
                p = "%s/%s" % (self.d, name)
                Path(p).write_text(content)
                rc, out, secs = run(site, self.d, p)
                self.assertTrue(good(out, rc), "%s: rc=%s out=%r" % (site, rc, out))
                os.unlink(p)

    def test_a_missing_file_keeps_its_old_line(self):
        rc, out, secs = run("qa_tick --facts", self.d, self.d + "/nope.json")
        self.assertEqual((rc, out), (2, "not checked: [Errno 2] No such file or directory: '%s/nope.json'\n" % self.d))
        rc, out, secs = run("queue_tick load_done", self.d, self.d + "/queue-done.json")
        self.assertEqual((rc, out), (0, "[]\n"))


class Race(Base):
    def test_a_path_swapped_to_a_fifo_inside_the_open_is_refused(self):
        for site in self.sites():
            with self.subTest(site):
                p = "%s/%s" % (self.d, site_specs()[site][2])
                Path(p).write_text(site_specs()[site][5])
                rc, out, secs = run(site, self.d, p, race=True)
                self.assertTrue(os.path.exists(p + ".gone"), site + ": the swap did not happen")
                self.check_refused(site, rc, out, "a swap race")
                os.unlink(p)
                os.unlink(p + ".gone")


if __name__ == "__main__":
    unittest.main()
