"""A small port of the clark CI scan, for the local pre-CI (W5-7). What a change BASE..HEAD adds is checked with git alone: no network, no write, nothing printed that matches.

    python3 tools/ci_scan.py --repo CLONE --base BASE [--head HEAD]     exit 0 clean, 1 refused, 2 could not scan (a failure to scan is never a pass)

Checks, on the files the change adds or modifies and on its commits: (1) a secret (the clark pattern list: keys, tokens, a password in an address, an authorization header),
(2) a secret-looking file name (.env, *.pem, *.key, id_rsa...), (3) a program or archive (by suffix or by magic bytes), (4) a file over 5 MB, (5) a commit author, committer or message address
that is not a noreply address. It prints counts and kinds and a file number, never the matched text.
LIMIT: NOT the full clark scan: no listed-word guard (the word list lives in the clark repo), no zip walking, no image checks, no workflow-injection rules. A clean here is not a clean there."""
import argparse
import re
import subprocess
import sys

MAX_BYTES = 5 * 1024 * 1024
SECRETS = (
    ("a private key", re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP |ENCRYPTED )?PRIVATE KEY")),
    ("a GitHub token", re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})")),
    ("an AWS access key", re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Slack token", re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{8,}")),
    ("a JSON web token", re.compile(rb"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("an Anthropic or OpenAI key", re.compile(rb"\bsk-(?:ant-|proj-|svcacct-|admin-)[A-Za-z0-9_-]{8,}|\bsk-[A-Za-z0-9]{32,}")),
    ("a Stripe live key", re.compile(rb"\b[sr]k_live_[A-Za-z0-9]{8,}")),
    ("a Google API key", re.compile(rb"\bAIza[0-9A-Za-z_-]{30,}")),
    ("an npm token", re.compile(rb"\bnpm_[A-Za-z0-9]{20,}|_authToken\s*=\s*[A-Za-z0-9][^\s$\x22']{15,}")),
    ("a PyPI token", re.compile(rb"\bpypi-[A-Za-z0-9_-]{20,}")),
    ("a password in an address", re.compile(rb"[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@[^/\s]")),
    ("an authorization header", re.compile(rb"(?i)authorization\s*[:=]\s*[\x22']?(?:bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}")),
)
SECRET_NAMES = re.compile(r"(^|/)(\.env(\..*)?|.*\.(pem|key|p12|pfx|keystore)|id_(rsa|dsa|ecdsa|ed25519).*|\.netrc|\.pgpass)$")
ARCHIVE = (".zip", ".gz", ".tgz", ".tar", ".bz2", ".xz", ".7z", ".rar", ".jar", ".whl", ".egg", ".docx", ".xlsx", ".pptx", ".exe", ".dll", ".so", ".dylib", ".pyc", ".pyd", ".class", ".bin", ".dmg", ".pkg")
MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"7z\xbc\xaf", b"Rar!\x1a\x07", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"%PDF", b"\xfd7zXZ")
NOREPLY = re.compile(r"^(?:\d+\+)?[A-Za-z0-9-]+@users\.noreply\.github\.com\Z|^noreply@github\.com\Z|^noreply@anthropic\.com\Z")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _git(repo, *a, raw=False):
    p = subprocess.run(["git", "-C", repo, *a], capture_output=True, timeout=120)
    if p.returncode:
        raise RuntimeError(f"git {a[0]} failed ({p.returncode})")
    return p.stdout if raw else p.stdout.decode("utf-8", "replace")


def scan(repo, base, head):
    """-> {"result": "clean"|"refused", "findings": [kind strings]} (file numbers, never names or matched text)."""
    mb = _git(repo, "merge-base", base, head).strip()
    files = [f for f in _git(repo, "diff", "--name-only", "--diff-filter=AMR", "-z", mb, head).split("\0") if f]
    found = []
    for n, f in enumerate(files, 1):
        data = _git(repo, "show", f"{head}:{f}", raw=True)
        if SECRET_NAMES.search(f):
            found.append(f"file #{n}: a secret-looking file name")
        if f.lower().endswith(ARCHIVE) or data.startswith(MAGIC):
            found.append(f"file #{n}: a program or archive")
        if len(data) > MAX_BYTES:
            found.append(f"file #{n}: over 5 MB")
        found += [f"file #{n}: {kind}" for kind, rx in SECRETS if rx.search(data)]
    for line in _git(repo, "log", "--format=%H%x1f%ae%x1f%ce%x1f%B%x1e", f"{mb}..{head}").split("\x1e"):
        if not line.strip():
            continue
        h, ae, ce, body = line.strip().split("\x1f", 3)
        bad = [x for x in (ae, ce) if not NOREPLY.match(x)] + [x for x in EMAIL.findall(body) if not NOREPLY.match(x)]
        if bad:
            found.append(f"commit {h[:8]}: {len(bad)} address(es) that are not noreply")
    return {"result": "refused" if found else "clean", "findings": found}


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("--repo", required=True)
    a.add_argument("--base", required=True)
    a.add_argument("--head", default="HEAD")
    n = a.parse_args(argv)
    try:
        r = scan(n.repo, n.base, n.head)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"could not scan: {type(e).__name__}", file=sys.stderr)
        return 2
    for f in r["findings"]:
        print(f)
    print(r["result"])
    return 0 if r["result"] == "clean" else 1


if __name__ == "__main__":
    sys.exit(main())
