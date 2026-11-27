"""bifrost-env.sh: ok case (pinned node first in PATH) and missing-dir case (one line, return 1).
Run directly: python3 engine/tests/test_bifrost_env_27_11.py"""
import os, shutil, subprocess, tempfile, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(ROOT, "bifrost-env.sh")
VER = open(os.path.join(ROOT, ".nvmrc")).read().strip().lstrip("v")


def run(home, shell):
    env = {"HOME": home, "PATH": "/usr/bin:/bin"}
    cmd = 'source "%s"; echo "rc=$?"; echo "PATH=$PATH"; echo "ND=${BIFROST_NODE_DIR:-unset}"' % SCRIPT
    return subprocess.run([shell, "-c", cmd], env=env, capture_output=True, text=True).stdout


class BifrostEnv(unittest.TestCase):
    def test_ok_prepends_pinned_node(self):
        for shell in [s for s in ("bash", "zsh") if shutil.which(s)]:
            with tempfile.TemporaryDirectory() as home:
                d = os.path.join(home, ".local", "opt", "node-v" + VER, "bin")
                os.makedirs(d)
                with open(os.path.join(d, "node"), "w") as f:
                    f.write("#!/bin/sh\necho v%s\n" % VER)
                os.chmod(os.path.join(d, "node"), 0o755)
                out = run(home, shell)
                self.assertIn("rc=0", out, shell)
                self.assertIn("PATH=%s:/usr/bin:/bin" % d, out, shell)
                self.assertIn("v" + VER, out, shell)

    def test_missing_dir_refuses(self):
        for shell in [s for s in ("bash", "zsh") if shutil.which(s)]:
            with tempfile.TemporaryDirectory() as home:
                out = run(home, shell)
                self.assertIn("rc=1", out, shell)
                self.assertIn("PATH=/usr/bin:/bin\n", out, shell)
                self.assertIn("ND=unset", out, shell)
                self.assertEqual(out.count("bifrost-env:"), 1, shell)


if __name__ == "__main__":
    unittest.main()
