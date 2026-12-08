"""stop_say.sh + stop_say_kit.patch (Row 2274): STOP lines from the Cap, Stark and Parker boxes reach Jarvis AND Wanda.
Every test runs in a temp folder: the send is a stub wo.py / stub wrapper / stub box_msg.py, no NATS, no live outbox, no cron.
The patch is applied with plain `patch -p1` (no fuzz, no offset) to PINNED copies in fixtures/ of the tower hook, the kit copy of
the hook and the kit installer files (sha256 checked), so these tests run the same on the tower and in Bifrost CI.
LIMIT: kits/fde-kit/install.sh is the 05-12 kit copy on the tower (sha256 04592347...), NOT the bb9cbed one the ticket cites
(that one has an `endswith("/hawkeye")` test; this copy has none). The install.sh hunk is NOT CHECKED against bb9cbed."""
import hashlib, json, os, shutil, stat, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.join(HERE, "stop_say_kit.patch")
WRAPPER = os.path.join(HERE, "stop_say.sh")
FIX = os.path.join(HERE, "fixtures")
# tree path: (fixture file, sha256 before the patch)
PINS = {
    "hooks/stop_report.py": ("stop_report.live-a9ccdc52.py", "a9ccdc5284454c240bf1f612424bfcb9233decc3ee4e5fe7069d262da56ac9eb"),
    "kits/fde-kit/files/wo/hooks/stop_report.py": ("stop_report.live-a9ccdc52.py", "a9ccdc5284454c240bf1f612424bfcb9233decc3ee4e5fe7069d262da56ac9eb"),
    "kits/fde-kit/install.sh": ("install.live-04592347.sh", None),
    "kits/fde-kit/settings.template.json": ("settings.template.live-ae51deeb.json", None),
    "kits/fde-kit/permissions.template.json": ("permissions.template.live-6dd00090.json", None)}
HAVE_PATCH = bool(shutil.which("patch"))
MSG = "cap STOP 12:00 Dubai: head abc"
NOW = "1800000000"
STUB_WO = ("import json, os, sys\n"
           "a = sys.argv[1:]\n"
           "open(os.environ['ARGV_OUT'], 'a').write(json.dumps(a) + '\\n')\n"
           "to = a[a.index('--to') + 1] if '--to' in a else ''\n"
           "bad = [x for x in os.environ.get('STUB_FAIL_TO', '').split(',') if x]\n"
           "sys.exit(int(os.environ.get('STUB_RC', '0')) if (not bad or to in bad) else 0)\n")
STUB_ARGV = "#!/usr/bin/env python3\nimport json, os, sys\nopen(os.environ['ARGV_OUT'], 'a').write(json.dumps(sys.argv) + '\\n')\n"


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def text(p):
    with open(p) as f:
        return f.read()


def lines(p):
    if not os.path.isfile(p):
        return []
    with open(p) as f:
        return [json.loads(x) for x in f.read().splitlines()]


def build_tree(tmp):
    """pinned copies laid out like ~/wo, then the patch applied; returns the folder"""
    tree = os.path.join(tmp, "tree")
    for rel, (fx, want) in PINS.items():
        src = os.path.join(FIX, fx)
        if want:
            assert sha(src) == want, rel
        os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
        shutil.copy(src, os.path.join(tree, rel))
    r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tree, capture_output=True, text=True)
    assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout and "rej" not in r.stdout, r.stdout + r.stderr
    return tree


def write(path, text, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        write(os.path.join(self.tmp, "home", "wo", "wo.py"), STUB_WO, 0o644)
        self.out = os.path.join(self.tmp, "argv.jsonl")

    def run_wrapper(self, lead, msg, **env):
        e = {"PATH": os.environ["PATH"], "HOME": os.path.join(self.tmp, "home"), "ARGV_OUT": self.out}
        e.update(env)
        return subprocess.run(["bash", WRAPPER, lead, msg], env=e, capture_output=True, text=True).returncode

    def test_wrapper_runs_wo_say_to_the_named_lead(self):
        self.assertEqual(stat.S_IMODE(os.stat(WRAPPER).st_mode), 0o755)
        g = subprocess.run(["git", "ls-files", "-s", "--", WRAPPER], cwd=HERE, capture_output=True, text=True)
        if g.returncode == 0 and g.stdout.strip():
            self.assertTrue(g.stdout.startswith("100755 "), g.stdout)
        self.assertEqual(self.run_wrapper("wanda", MSG), 0)
        self.assertEqual(lines(self.out), [["say", MSG, "--to", "wanda", "--no-gh"]])

    def test_wrapper_exit_code_follows_wo_py(self):
        self.assertEqual(self.run_wrapper("wanda", MSG, STUB_RC="0"), 0)
        self.assertEqual(self.run_wrapper("wanda", MSG, STUB_RC="1"), 1)


class Hook(unittest.TestCase):
    """the PATCHED tower hook run as a process against a temp git repo"""
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        c.tree = build_tree(c.tmp)
        c.hook = os.path.join(c.tree, "hooks", "stop_report.py")

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.home = os.path.join(self.d, "home")
        self.repo = os.path.join(self.d, "repo")
        self.state = os.path.join(self.d, "state")
        os.makedirs(self.home)
        os.makedirs(self.repo)
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        for a in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(g + a, cwd=self.repo, check=True, capture_output=True)
        self.out = os.path.join(self.d, "argv.jsonl")

    def stop(self, **env):
        e = {"PATH": os.environ["PATH"], "HOME": self.home, "ARGV_OUT": self.out, "STOP_REPORT_WHO": "cap",
             "STOP_REPORT_HOME": self.state, "STOP_REPORT_NOW": NOW}
        e.update(env)
        r = subprocess.run([sys.executable, self.hook], input=json.dumps({"hook_event_name": "Stop", "cwd": self.repo}),
                           env=e, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def errors(self):
        p = os.path.join(self.state, "errors.log")
        return text(p).splitlines() if os.path.isfile(p) else []

    @unittest.skipUnless(HAVE_PATCH, "no patch binary")
    def test_pin_one_stop_calls_the_say_wrapper_for_jarvis_then_wanda(self):
        stub = os.path.join(self.d, "say_stub.py")
        write(stub, STUB_ARGV)
        self.stop(STOP_REPORT_SAY=stub)
        calls = lines(self.out)
        self.assertEqual(len(calls), 2)
        self.assertEqual([c[:2] for c in calls], [[stub, "jarvis"], [stub, "wanda"]])
        self.assertEqual(len(calls[0]), 3)
        self.assertEqual(calls[0][2], calls[1][2])
        self.assertIn(" STOP ", calls[0][2])

    @unittest.skipUnless(HAVE_PATCH, "no patch binary")
    def test_pin_a_failed_jarvis_send_does_not_stop_the_wanda_send(self):
        write(os.path.join(self.home, "wo", "wo.py"), STUB_WO, 0o644)
        self.stop(STOP_REPORT_SAY=WRAPPER, STUB_FAIL_TO="jarvis", STUB_RC="1")
        calls = lines(self.out)
        self.assertEqual([c[c.index("--to") + 1] for c in calls], ["jarvis", "wanda"])
        st = json.loads(text(os.path.join(self.state, "cap.json")))   # fingerprint saved (any send ok)
        self.assertEqual(st["t"], float(NOW))
        errs = self.errors()
        self.assertEqual(len(errs), 1)
        self.assertTrue(errs[0].endswith("send jarvis rc=1"), errs)

    @unittest.skipUnless(HAVE_PATCH and not os.path.isfile("/Users/alanmahon/dev.env/comms/_tools/say.sh"), "no patch binary, or the Mac say.sh is present")
    def test_box_msg_fallback_logs_that_wanda_was_not_sent(self):
        write(os.path.join(self.home, "bin", "box_msg.py"), STUB_ARGV)
        self.stop()   # STOP_REPORT_SAY unset
        calls = lines(self.out)
        self.assertEqual(len(calls), 1)   # jarvis only
        self.assertEqual(calls[0][1:3], [os.path.join(self.home, "bin", "box_msg.py"), "say"] if calls[0][0] == "python3" else calls[0][1:3])
        errs = [e for e in self.errors() if "box_msg has one channel" in e]
        self.assertEqual(len(errs), 1)
        self.assertIn("send wanda: box_msg has one channel (jarvis)", errs[0])
        self.assertEqual(len(self.errors()), 1)


@unittest.skipUnless(HAVE_PATCH, "no patch binary")
class Kit(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        c.tree = build_tree(c.tmp)
        c.kit = os.path.join(c.tree, "kits", "fde-kit")

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def render(self, role):
        """run the python block of the patched install.sh for a home folder named .../<role>; returns the Stop + SubagentStop stop_report commands"""
        src = text(os.path.join(self.kit, "install.sh"))
        block = src.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0] + "\n"
        script = os.path.join(self.tmp, "block.py")
        with open(script, "w") as f:
            f.write(block)
        h = os.path.join(self.tmp, "homes", role)
        os.makedirs(os.path.join(h, ".claude"), exist_ok=True)
        r = subprocess.run([sys.executable, script, self.kit, h, role, "2", "no"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        s = json.loads(text(os.path.join(h, ".claude", "settings.json.new")))
        cmds = [k["command"] for ev in ("Stop", "SubagentStop") for g in s["hooks"][ev] for k in g["hooks"] if "stop_report.py" in k["command"]]
        return h, cmds

    def test_installer_sets_the_say_prefix_for_cap_stark_and_parker(self):
        total = 0
        for role in ("cap", "stark", "parker"):
            h, cmds = self.render(role)
            self.assertEqual(len(cmds), 2, role)
            for c in cmds:
                self.assertEqual(c, "STOP_REPORT_WHO=%s STOP_REPORT_SAY=%s/wo/hooks/stop_say.sh python3 %s/wo/hooks/stop_report.py" % (role, h, h))
                self.assertIn(" STOP_REPORT_SAY=%s/wo/hooks/stop_say.sh " % h, c)
                total += 1
        self.assertEqual(total, 6)
        h, cmds = self.render("banner")
        self.assertEqual(len(cmds), 2)
        self.assertEqual([c for c in cmds if "STOP_REPORT_SAY" in c], [])

    def test_patch_adds_the_kit_wrapper_and_keeps_the_two_hook_copies_identical(self):
        self.assertEqual(text(os.path.join(self.kit, "files", "wo", "hooks", "stop_say.sh")), text(WRAPPER))
        self.assertEqual(sha(os.path.join(self.tree, "hooks", "stop_report.py")),
                         sha(os.path.join(self.kit, "files", "wo", "hooks", "stop_report.py")))


if __name__ == "__main__":
    unittest.main()
