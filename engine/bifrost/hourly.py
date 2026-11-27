"""P9b S7: the hourly script for Dum-E's box. SHADOW ONLY (Keeper stays on): it reads GitHub and project #3 (GET, and one read-only GraphQL query), runs bifrost.drift_job.run_hour
against its own ledger file, and writes every order and alert to the shadow file. It never writes the board and holds no token of its own: the token is read from the
environment (BIFROST_GH_TOKEN, scopes: repo read, project read). http(method, url, headers, data) -> (status, etag, body) is injected (tests); the real one is urllib.
Exit: 0 an hour ran (reads that failed are NOT CHECKED lines in the drift log), 2 no token or unreadable arguments (nothing read, nothing written)."""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

from . import dume, drift_job, live_reads
from .collector import Collector, EtagPoller

API = "https://api.github.com"
MAX_PAGES = 50       # 5000 cards: beyond it the board is NOT CHECKED, not cut
QUERY = ('query($owner:String!,$n:Int!,$after:String){user(login:$owner){projectV2(number:$n){items(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{content{... on Issue{number title repository{nameWithOwner}}} '
         'status:fieldValueByName(name:"Status"){... on ProjectV2ItemFieldSingleSelectValue{name}} release:fieldValueByName(name:"Release"){... on ProjectV2ItemFieldSingleSelectValue{name}}}}}}}')


def urllib_http(method, url, headers, data=None):
    req = urllib.request.Request(url, method=method, headers=headers, data=json.dumps(data).encode() if data is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get("ETag"), json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, None, None
    except (urllib.error.URLError, OSError, ValueError):      # a timeout, a refused connection, a body that is not JSON: an unread answer, never an exit with a traceback
        return 599, None, None


def _select_name(v):
    """A single-select field's value: {"name": ...} (GraphQL and REST); a bare string is taken as it is. Project #3's Release is a single-select (Jarvis, real read 27-11)."""
    return v.get("name") if isinstance(v, dict) else v


class Transport:
    def __init__(self, http, token, repos, owner, project, state, plan_repo=None):
        self.http, self.repos, self.owner, self.project, self.state = http, repos, owner, project, state
        self.plan_repo = plan_repo or owner + "/clark-plan"      # a ledger row N is clark-plan #N: an issue of another repo has no row (Parker 27-11)
        self.h = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
        self.poller = EtagPoller(self._get, state.get("etags"))

    def _get(self, path, headers):
        return self.http("GET", API + path, dict(self.h, **headers))

    def _board_graphql(self):
        out, after = [], None
        for _ in range(MAX_PAGES):
            st, _, body = self.http("POST", API + "/graphql", self.h, {"query": QUERY, "variables": {"owner": self.owner, "n": self.project, "after": after}})
            if st != 200 or not body or body.get("errors"):
                raise OSError("graphql status %s" % st)
            items = body["data"]["user"]["projectV2"]["items"]
            out += [{"number": n["content"]["number"] if (n["content"].get("repository") or {}).get("nameWithOwner") == self.plan_repo else None, "title": n["content"]["title"], "status": (n.get("status") or {}).get("name"), "release": (n.get("release") or {}).get("name")}
                    for n in items["nodes"] if n.get("content")]
            if not items["pageInfo"]["hasNextPage"]:
                return out
            after = items["pageInfo"]["endCursor"]
        raise OSError("board has more than %s pages: not read in full" % MAX_PAGES)      # an incomplete board is never 'the board'

    def _board_rest(self):
        """The failover reads ONE page: GitHub's Projects REST list pages by cursors in the Link header, which this transport does not read (NOT CHECKED against the docs
        answer). A full page (100) may be a cut board: not read in full -> OSError -> board None."""
        st, _, body = self.http("GET", API + "/users/%s/projectsV2/%s/items?per_page=100" % (self.owner, self.project), self.h)
        if st != 200 or body is None:
            raise OSError("rest status %s" % st)
        if len(body) >= 100:
            raise OSError("rest board page is full: more cards may exist, not read in full")
        out = []
        for it in body:      # LIMIT: this field shape is read from the API docs, not from a real answer (NOT CHECKED)
            f = {x.get("name"): x.get("value") for x in it.get("fields") or []}
            c = it.get("content") or {}
            out.append({"number": c.get("number") if str(c.get("repository_url") or "").endswith("/repos/" + self.plan_repo) else None, "title": c.get("title"), "status": (f.get("Status") or {}).get("name"), "release": _select_name(f.get("Release"))})
        return out

    def board(self):
        return live_reads.board_read(self._board_graphql, self._board_rest)

    def _open_prs(self, repo):
        out = []
        for page in range(1, MAX_PAGES + 1):
            st, _, prs = self.http("GET", API + "/repos/%s/pulls?state=open&per_page=100&page=%s" % (repo, page), self.h)
            if st != 200 or prs is None:
                return None
            out += prs
            if len(prs) < 100:
                return out
        return None

    def github_facts(self, since):
        facts = live_reads.github_facts(self.poller, self.repos, since)
        if facts is None:
            return None
        hour = int(since) // 3600
        un = self.state.setdefault("unknown", {})
        for repo in self.repos:
            prs = self._open_prs(repo)
            if prs is None:
                return None      # the open-PR list could not be read in full: the whole GitHub read is NOT CHECKED this hour
            got = live_reads.mergeable_items(self.poller, repo, prs, hour, un.setdefault(repo, {}))
            c = Collector(facts.append)
            for item in got["items"]:
                c.ingest(item)
        return facts


def main(argv=None, http=urllib_http, env=None, now=time.time):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(prog="bifrost-hourly", description=__doc__.split("\n")[0])
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--drift-log", required=True)
    ap.add_argument("--shadow", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--repos", default="insyncalan/clark,insyncalan/clark-plan")
    ap.add_argument("--owner", default="insyncalan")
    ap.add_argument("--project", type=int, default=3)
    ap.add_argument("--after-outage", action="store_true", help="read GitHub from the beginning, once, with no saved ETags")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    token = env.get("BIFROST_GH_TOKEN")
    if not token:
        print("NOT CHECKED: BIFROST_GH_TOKEN is not set: nothing read, nothing written", file=sys.stderr)
        return 2
    try:
        state = json.load(open(a.state))
    except (OSError, ValueError):
        state = {}
    if a.after_outage:
        state["etags"] = {}
    tr = Transport(http, token, a.repos.split(","), a.owner, a.project, state)
    with open(a.shadow, "a", encoding="utf-8") as sh:
        def emit(o):
            sh.write(json.dumps(o, sort_keys=True, default=str) + "\n")
        gw = dume.Gateway(a.ledger, now=lambda: int(now()), alert=emit)
        try:
            drift_job.run_hour(tr, gw, a.drift_log, now(), emit, after_outage=a.after_outage)
        finally:
            gw.close()
    state["etags"] = tr.poller.state()
    tmp = a.state + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, a.state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
