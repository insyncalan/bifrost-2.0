"""gh_shared.py: the ONE GitHub transport (22-11, Alan: keep Keeper and Dum-E, unify the GitHub transport). Every `gh api` subprocess in Keeper and Dum-E goes through gh_raw.
It adds no sleeps, caps or throttles (Alan 21-11: no hard stop on gh calls, NEVER). Callers (dume_consumer.gh_call, keeper_router.gh_transport) interpret status, headers, rate limits."""
import os, re, subprocess
_PROJ_RE = re.compile(r"projectv2|projectsv2", re.I)
_PROJ_TOKEN_FILE = "/etc/creaite/secrets/project-board"
def _project_env(args, input_text):
    """25-11: Project v2 calls (graphql projectV2 or users/../projectsV2 paths) use the project-board token, passed only via the subprocess env. Any failure -> None (old login)."""
    try:
        if not _PROJ_RE.search(" ".join(map(str, args)) + " " + (input_text or "")): return None
        with open(_PROJ_TOKEN_FILE) as f: t = f.read().strip()
        if not t: return None
        e = dict(os.environ); e["GH_TOKEN"] = t; return e
    except Exception: return None
def parse_head(out):
    """raw `gh api -i` stdout -> (status:int, headers:dict lowercase, body_text)."""
    head, _, rest = out.partition("\r\n\r\n") if "\r\n\r\n" in out else out.partition("\n\n")
    m = re.match(r"HTTP/\S+ (\d+)", head); st = int(m.group(1)) if m else 0
    hd = {}
    for l in head.splitlines()[1:]:
        if ":" in l: k, _, v = l.partition(":"); hd[k.strip().lower()] = v.strip()
    return st, hd, rest
def gh_raw(args, input_text=None, timeout=120):
    """run `gh api -i <args>`. Returns dict(status, headers, body_text, stderr). Raises subprocess.TimeoutExpired on timeout (callers map it)."""
    r = subprocess.run(["gh", "api", "-i"] + list(args), input=input_text, capture_output=True, text=True, timeout=timeout, env=_project_env(args, input_text))
    st, hd, rest = parse_head(r.stdout)
    return dict(status=st, headers=hd, body_text=rest, stderr=r.stderr or "")
