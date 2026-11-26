"""Box X.1 [FDE] (docs/bifrost-2.0-build-plan-24-11.md:176):
"package.json in xstate/ with xstate pinned to exactly 5.33.4 and a lockfile;
`npm ci` is reproducible offline."

Clauses tested:
  C1 xstate/package.json dependencies.xstate is exactly "5.33.4" (no ^, ~, range, tag).
  C2 xstate/package-lock.json exists, lockfileVersion >= 2, root package pins "5.33.4",
     packages["node_modules/xstate"] is version 5.33.4 with a sha512 integrity hash,
     and it is the only package in the lock (xstate 5.33.4 has no dependencies).
  C3 an offline `npm ci` into a temp copy of xstate/ (package.json + package-lock.json),
     with npm_config_offline=true, --offline, a bad registry (http://127.0.0.1:9/)
     and a COPY of the npm cache, exits 0 and installs node_modules/xstate/package.json
     version 5.33.4; `import('xstate')` loads; the lockfile is not changed.
  C4 reproducible: two such runs give byte-identical node_modules trees.
  C5 the offline switch is real: the same run with an EMPTY cache fails with
     ENOTCACHED, and a non-offline run with an empty cache and the bad registry fails
     (so a C3 success cannot have come from the network).

LIMIT:
  - The cache is a copy of the box's npm cache (env BIFROST_NPM_CACHE, else
    `npm config get cache`). The test proves "offline from THIS cache", not that a
    fresh machine with no cache can install; filling the cache needs the network once.
  - The integrity hash is checked by npm against the cached tarball; the test does not
    fetch the registry tarball to compare it against the published one.
  - --ignore-scripts is used (as in the box's EVIDENCE); xstate 5.33.4 has no install
    scripts, not checked beyond the lock having no hasInstallScript flag.
  - Node/npm versions are whatever the box has; "reproducible" is checked on one box
    and one npm version only.
  - If npm or node is absent, C3-C5 are skipped with that reason; C1-C2 still run.
  - Temp dirs are created under build/ (beside this tests/ folder) and removed after.
  - Env BIFROST_XSTATE_DIR overrides the xstate/ dir (used for mutants only).
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BUILD = Path(__file__).resolve().parent.parent
XSTATE = Path(os.environ.get("BIFROST_XSTATE_DIR", BUILD / "xstate"))
PIN = "5.33.4"
BAD_REGISTRY = "http://127.0.0.1:9/"
NPM = shutil.which("npm")
NODE = shutil.which("node")


def box_cache():
    c = os.environ.get("BIFROST_NPM_CACHE")
    if c:
        return Path(c)
    out = subprocess.run([NPM, "config", "get", "cache"], capture_output=True,
                         text=True, timeout=60)
    return Path(out.stdout.strip())


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not p.is_symlink():
            h.update(rel.encode() + b"\0" + p.read_bytes() + b"\0")
        elif p.is_symlink():
            h.update(rel.encode() + b"\0L" + os.readlink(p).encode() + b"\0")
    return h.hexdigest()


class Pin(unittest.TestCase):
    def test_c1_package_json_pins_exactly(self):
        pkg = json.loads((XSTATE / "package.json").read_text())
        self.assertEqual(pkg["dependencies"], {"xstate": PIN})
        for k in ("devDependencies", "optionalDependencies", "peerDependencies",
                  "overrides"):
            self.assertNotIn(k, pkg)

    def test_c2_lockfile_resolves_xstate_with_integrity(self):
        lock = json.loads((XSTATE / "package-lock.json").read_text())
        self.assertGreaterEqual(lock["lockfileVersion"], 2)
        self.assertEqual(lock["packages"][""]["dependencies"], {"xstate": PIN})
        x = lock["packages"]["node_modules/xstate"]
        self.assertEqual(x["version"], PIN)
        self.assertEqual(x["resolved"],
                         "https://registry.npmjs.org/xstate/-/xstate-5.33.4.tgz")
        self.assertRegex(x["integrity"], r"^sha512-[A-Za-z0-9+/]{86}==$")
        self.assertNotIn("hasInstallScript", x)
        self.assertEqual(sorted(lock["packages"]), ["", "node_modules/xstate"])


@unittest.skipIf(NPM is None or NODE is None, "npm or node absent on this box")
class OfflineCi(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix=".x1-npmci-", dir=BUILD))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        src = box_cache()
        self.assertTrue((src / "_cacache").is_dir(), f"no npm cache at {src}")
        self.cache = self.tmp / "cache"
        shutil.copytree(src / "_cacache", self.cache / "_cacache")
        self.empty = self.tmp / "empty-cache"
        self.empty.mkdir()

    def copy_xstate(self, name):
        d = self.tmp / name
        d.mkdir()
        for f in ("package.json", "package-lock.json"):
            shutil.copy(XSTATE / f, d / f)
        return d

    def ci(self, where, cache, offline=True):
        env = {k: v for k, v in os.environ.items() if not k.lower().startswith("npm_")}
        env.update({
            "npm_config_cache": str(cache),
            "npm_config_registry": BAD_REGISTRY,
            "npm_config_userconfig": str(self.tmp / "no-npmrc"),
            "npm_config_globalconfig": str(self.tmp / "no-global-npmrc"),
            "npm_config_update_notifier": "false",
            "npm_config_fetch_retries": "0",
            "npm_config_fetch_timeout": "5000",
            "npm_config_audit": "false",
            "npm_config_fund": "false",
        })
        cmd = [NPM, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
        if offline:
            env["npm_config_offline"] = "true"
            cmd.append("--offline")
        return subprocess.run(cmd, cwd=where, env=env, capture_output=True,
                              text=True, timeout=180)

    def test_c3_c4_offline_ci_installs_pin_and_is_reproducible(self):
        hashes = []
        for name in ("a", "b"):
            d = self.copy_xstate(name)
            lock_before = (d / "package-lock.json").read_bytes()
            r = self.ci(d, self.cache)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("added 1 package", r.stdout)
            inst = json.loads((d / "node_modules/xstate/package.json").read_text())
            self.assertEqual(inst["name"], "xstate")
            self.assertEqual(inst["version"], PIN)
            self.assertEqual((d / "package-lock.json").read_bytes(), lock_before)
            ld = subprocess.run(
                [NODE, "--input-type=module", "-e",
                 "const x = await import('xstate'); "
                 "console.log(typeof x.createMachine, typeof x.createActor)"],
                cwd=d, capture_output=True, text=True, timeout=60)
            self.assertEqual((ld.returncode, ld.stdout.strip()), (0, "function function"),
                             ld.stderr)
            hashes.append(tree_hash(d / "node_modules"))
        self.assertEqual(hashes[0], hashes[1])

    def test_c5_empty_cache_offline_fails_enotcached(self):
        d = self.copy_xstate("c")
        r = self.ci(d, self.empty)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ENOTCACHED", r.stdout + r.stderr)
        self.assertFalse((d / "node_modules/xstate").exists())

    def test_c5_bad_registry_really_fails_online(self):
        d = self.copy_xstate("d")
        r = self.ci(d, self.empty, offline=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.stdout + r.stderr, r"ECONNREFUSED|EAI_AGAIN|ENOTFOUND|ETIMEDOUT")
        self.assertFalse((d / "node_modules/xstate").exists())


if __name__ == "__main__":
    unittest.main()
