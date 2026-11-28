"""P9b S7: the hourly script for Dum-E's box. SHADOW ONLY (Keeper stays on): it reads GitHub and project #3 (GET, and one read-only GraphQL query), runs bifrost.drift_job.run_hour
against its own ledger file, and writes every order and alert to the shadow file. It never writes the board and holds no token of its own: the token is read from the
environment: BIFROST_GH_TOKEN (lead-read: repo reads) and BIFROST_PROJECT_TOKEN (project-board: ONLY the project #3 query, GraphQL and its REST failover). http(method, url, headers, data) -> (status, etag, body) is injected (tests); the real one is urllib.
A merge the Events API names is read once more (P9a): the PR (who merged), the merge commit's tree, EVERY changed file, and, when the Mergify bot merged it, the merge queue's
draft (its head, tree and the "Tests passed" run on it). The merge is handed on as ledger events (bifrost.merged.envelope: MERGED, and MERGE_FACTS with what was read); a fact
not read is null, and a merge not read whole is read again each hour for MERGE_RETRY_HOURS (state["merges"]), each fuller read a new MERGE_FACTS event.
LIMIT: the answer shapes of pulls/N/files, git/commits, the closed PR list and check-runs are from the API docs, NOT CHECKED against a real answer. The draft is looked for
in the 100 most recently updated closed PRs only; the newest merge-queue draft naming the PR is taken (a PR queued twice has several). Every other collector line is handed
on as its envelope too (bifrost.github_lines); a line that cannot be one (a release: no ticket) goes on raw and the gateway refuses it, on record. When the PR could not be read, the merge the event named is handed on with the
event's actor; a later read that names another merger is then refused by the ledger as the same event with other content (the merger in MERGE_FACTS is still right).
A draft that tests several PRs ("checking #7, #8") is found only for the first number. A PR of MAX_FILES files or more is read again each hour of the day and stays null.
Exit: 0 an hour ran (reads that failed are NOT CHECKED lines in the drift log), 2 no token or unreadable arguments (nothing read, nothing written)."""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

from . import dume, drift_job, feed, github_lines, known_reasons, live_reads, logrotate, merged, seed, shadow_replay, shadow_sink
from .collector import _DRAFT_TITLE, MAX_FILES, MERGIFY_BOT, Collector, EtagPoller, rest_pr_item
from .merge_path import COMBINED

API = "https://api.github.com"
KEEPER_ROWS_MAX_AGE = 2 * 3600      # a Keeper rows file older than this counts as unread (NOT CHECKED), never as the current ledger
CLOSED_REASON = "Keeper row closed on GitHub, not in the shadow ledger"      # the rule: a Keeper-only row whose gh.issue_state is closed is a known gap; an open one is a real gap
BACKLOG_REASON = "not seeded: backlog (no real release)"      # a Keeper row seed.plan skips for its release: the ledger does not track backlog rows (owner ruling 27-11); a real-release gap is NOT this
SHADOW_NOTE = "shadow map = the seeded ledger rows as they are, not a replay of the events"
MERGE_RETRY_HOURS = 24      # a merge whose facts were not read whole is read again each hour this long, then left as it is
QUEUE_REF = "mergify/merge-queue/"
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
    def __init__(self, http, token, repos, owner, project, state, plan_repo=None, now=time.time, project_token=None, dume_get=None):
        self.dume_get = dume_get      # opt-in: dume_get(repo, n) -> the Dum-E pr.get detail, read in place of REST pulls/N for the mergeable state
        self.http, self.repos, self.owner, self.project, self.state, self.now = http, repos, owner, project, state, now      # now: the clock of the retry of an owed merge
        self.plan_repo = plan_repo or owner + "/clark-plan"      # a ledger row N is clark-plan #N: an issue of another repo has no row (Parker 27-11)
        self.h = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}      # the lead-read token: every repo read
        self.hp = {"Authorization": "Bearer " + project_token, "Accept": "application/vnd.github+json"} if project_token else None      # the project-board token: ONLY the project #3 query
        self.poller = EtagPoller(self._get, state.get("etags"))

    def _get(self, path, headers):
        return self.http("GET", API + path, dict(self.h, **headers))

    def _board_graphql(self):
        if self.hp is None:
            raise OSError("no BIFROST_PROJECT_TOKEN: the board is not read")
        out, after = [], None
        for _ in range(MAX_PAGES):
            st, _, body = self.http("POST", API + "/graphql", self.hp, {"query": QUERY, "variables": {"owner": self.owner, "n": self.project, "after": after}})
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
        if self.hp is None:
            raise OSError("no BIFROST_PROJECT_TOKEN: the board is not read")
        st, _, body = self.http("GET", API + "/users/%s/projectsV2/%s/items?per_page=100" % (self.owner, self.project), self.hp)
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

    def issue_states(self, tickets):
        """ONE read-only GraphQL call (POST /graphql, needs repo read on the plan repo) for the issues of the tickets given:
        {ticket: "closed <stateReason lower-case, or no reason>" | "open"} (e.g. "closed completed", "closed not_planned", "closed duplicate", "closed no reason"). A ticket not read (no such issue, a non-number) has NO entry; the whole read failed -> None."""
        nums = [t for t in tickets if str(t).isdigit()]
        if not nums:
            return {}
        q = "query($owner:String!,$name:String!){repository(owner:$owner,name:$name){" + " ".join("i%s:issue(number:%s){state stateReason}" % (n, n) for n in nums) + "}}"
        owner, name = self.plan_repo.split("/", 1)
        try:
            st, _, body = self.http("POST", API + "/graphql", self.h, {"query": q, "variables": {"owner": owner, "name": name}})
            repo = body["data"]["repository"]
        except Exception:      # a transport error or an answer of another shape: not read, never a guess
            return None
        if st != 200 or not isinstance(repo, dict):
            return None
        out = {}
        for n in nums:
            i = repo.get("i%s" % n)
            if not isinstance(i, dict):
                continue
            if i.get("state") == "OPEN":
                out[n] = "open"
            elif i.get("state") == "CLOSED":
                out[n] = "closed " + str(i.get("stateReason") or "no reason").lower()
        return out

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

    def _read(self, path):
        """One GET with no ETag (a 304 would hide a fact still owed). -> the body, or None when it was not read."""
        try:
            st, _, body = self.http("GET", API + path, self.h)
        except Exception:
            return None
        return body if st == 200 else None

    def _tree(self, repo, sha):
        c = self._read("/repos/%s/git/commits/%s" % (repo, sha)) if isinstance(sha, str) and sha else None
        t = c.get("tree") if isinstance(c, dict) else None
        return t.get("sha") if isinstance(t, dict) else None

    def _files(self, repo, n):
        """Every path the PR changed, or None: a page not read, or MAX_FILES and more (GitHub lists no more than that, so the list is not known to be whole)."""
        out = []
        for page in range(1, MAX_FILES // 100 + 2):
            got = self._read("/repos/%s/pulls/%s/files?per_page=100&page=%s" % (repo, n, page))
            if not isinstance(got, list) or any(not isinstance(f, dict) or not isinstance(f.get("filename"), str) for f in got):
                return None
            out += [f["filename"] for f in got]
            if len(out) >= MAX_FILES:
                return None
            if len(got) < 100:
                return out
        return None

    def _queue(self, repo, n):
        """The merge queue's draft of PR n: {pr, head_sha, head_ref, tree, conclusion, run_url, run_id}, each null when not read; None when no draft was found."""
        closed = self._read("/repos/%s/pulls?state=closed&sort=updated&direction=desc&per_page=100" % repo)
        mine = []
        for d in closed if isinstance(closed, list) else []:
            head = d.get("head") if isinstance(d, dict) and isinstance(d.get("head"), dict) else {}
            m = _DRAFT_TITLE.match(str(d.get("title") or "")) if str(head.get("ref") or "").startswith(QUEUE_REF) else None
            if m and int(m.group(1)) == n:
                mine.append((str(d.get("created_at") or ""), d, head))
        if not mine:
            return None
        _, d, head = max(mine, key=lambda x: x[0])
        q = {"pr": d.get("number"), "head_sha": head.get("sha"), "head_ref": head.get("ref"), "tree": self._tree(repo, head.get("sha")), "conclusion": None, "run_url": None, "run_id": None}
        runs = self._read("/repos/%s/commits/%s/check-runs?check_name=%s&per_page=100" % (repo, head.get("sha"), COMBINED.replace(" ", "%20"))) if isinstance(head.get("sha"), str) else None
        named = [r for r in (runs.get("check_runs") if isinstance(runs, dict) and isinstance(runs.get("check_runs"), list) else []) if isinstance(r, dict) and r.get("name") == COMBINED]
        done = [r for r in named if r.get("status") == "completed" and isinstance(r.get("completed_at"), str)]
        if done and len(done) == len(named):      # a run of that name still going: the conclusion is not known yet (an older finished one is not it)
            r = max(done, key=lambda r: (r["completed_at"], r.get("id") if isinstance(r.get("id"), int) else 0))
            q.update(conclusion=r.get("conclusion"), run_url=r.get("html_url"), run_id=r.get("id"))
        return q

    def _merge(self, repo, n):
        """One merged PR read again -> (its lines as ledger envelopes, read whole?). ([], False) when the PR itself could not be read."""
        try:
            return self._merge_read(repo, n)
        except Exception:      # an answer of a shape nobody foresaw (a title that is a number, a date that is not one): this merge is not read, the hour goes on
            return [], False

    def _merge_read(self, repo, n):
        pr = self._read("/repos/%s/pulls/%s" % (repo, n))
        if not isinstance(pr, dict) or not (pr.get("merged") or pr.get("merged_at")) or pr.get("number") != n:
            return [], False
        by = pr.get("merged_by").get("login") if isinstance(pr.get("merged_by"), dict) else None
        more = {"tree": self._tree(repo, pr.get("merge_commit_sha")), "files": self._files(repo, n), "queue": self._queue(repo, n) if by == MERGIFY_BOT else None}
        lines = []
        item = rest_pr_item(dict(pr, merge_facts=more))
        item["payload"]["repository"] = {"full_name": repo}
        Collector(lines.append, plan_repo=self.plan_repo, merge_facts=True).ingest(item)
        q = more["queue"] or {}
        whole = bool(by) and more["tree"] is not None and more["files"] is not None and (by != MERGIFY_BOT or all(q.get(k) for k in ("head_sha", "tree", "conclusion")))
        return [merged.envelope(l) or l for l in lines], whole

    def _merges(self, facts):
        """facts with every merge read again: a MERGED line becomes, in its place, ledger envelopes (the merge, and what was read about it). A merge not read whole
        stays owed in state["merges"] ("<repo>#<PR>" -> the hour, by the clock, it was first seen) and is read again the next hours, its lines after this hour's.
        A state that is not of that shape (a damaged file) is dropped, never a stop."""
        hour, owed = int(self.now()) // 3600, self.state.get("merges")
        owed = self.state["merges"] = {k: v for k, v in owed.items() if isinstance(k, str) and type(v) is int and self._key(k)} if isinstance(owed, dict) else {}
        out, read = [], set()

        def again(key, named=None):
            repo, n = self._key(key)
            lines, whole = self._merge(repo, n)
            if whole or hour - owed.get(key, hour) >= MERGE_RETRY_HOURS:
                owed.pop(key, None)
            else:
                owed.setdefault(key, hour)
            read.add(key)
            return lines or ([merged.envelope(named) or named] if named else [])      # the PR was not read: the merge the event named is still handed on

        for f in facts:
            n, repo = f.get("pr"), f.get("repo")
            key = "%s#%s" % (repo, n)
            if f.get("name") != "MERGED" or type(n) is not int or not self._key(key):
                out.append(f)
            elif key not in read:
                out += again(key, f)
        for key in sorted(k for k in owed if k not in read):
            out += again(key)
        return out

    def _key(self, key):
        """ "<repo>#<PR>" -> (repo, PR) for a repo this script reads and a whole PR number, else None."""
        repo, _, n = key.rpartition("#")
        return (repo, int(n)) if repo in self.repos and n.isdigit() and len(n) < 10 and int(n) > 0 else None

    def github_facts(self, since):
        facts = live_reads.github_facts(self.poller, self.repos, since, plan_repo=self.plan_repo)      # the plan repo of THIS owner (the default names one owner)
        if facts is None:
            return None
        hour = int(since) // 3600
        facts = self._merges(facts)
        un = self.state.setdefault("unknown", {})
        for repo in self.repos:
            prs = self._open_prs(repo)
            if prs is None:
                return None      # the open-PR list could not be read in full: the whole GitHub read is NOT CHECKED this hour
            got = live_reads.mergeable_items(self.poller, repo, prs, hour, un.setdefault(repo, {}), dume_get=self.dume_get)
            c = Collector(facts.append)
            for item in got["items"]:
                c.ingest(item)
        return github_lines.handed_on(facts)


def read_keeper_rows(path, now):
    """{ticket: stage as text} from a `ledger.py list --json` file of the old ledger (seed.read_rows, seed.new_stage); None when there is no path, the file is missing, unreadable, older than KEEPER_ROWS_MAX_AGE, dated more than that ahead (clock skew up to 2h is read), or holds no row with a stage."""
    if not path:
        return None
    try:
        age = now - os.path.getmtime(path)
        if age < -KEEPER_ROWS_MAX_AGE or age > KEEPER_ROWS_MAX_AGE:      # up to 2h ahead is clock skew between the boxes (read); further ahead is not fresh: unread
            return None
        rows = seed.read_rows(path)
        got = {str(r["row"]).strip(): str(seed.new_stage(r)) for r in rows if isinstance(r, dict) and r.get("row") is not None and r.get("stage") is not None}
        return got or None      # no row with a stage = no Keeper read at all (else every ticket would be a shadow diff)
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def read_keeper_closed(path, now):
    """{ticket} of the Keeper rows whose own gh.issue_state is 'closed' (any case), from the same fresh file read_keeper_rows reads; the empty set when that file is unread. The src of a row is NOT used: the real values
    ('release.json', 'PR N merged', 'corrected ...') do not say old or new."""
    if read_keeper_rows(path, now) is None:
        return set()
    try:
        return {str(r["row"]).strip() for r in seed.read_rows(path) if isinstance(r, dict) and r.get("row") is not None and r.get("stage") is not None
                and isinstance(r.get("gh"), dict) and str(r["gh"].get("issue_state")).lower() == "closed"}
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def read_keeper_backlog(path, now):
    """{ticket} of the Keeper rows seed.plan skips for 'release is not a real release' (the seed's own skip list), from the same fresh file; not a ticket the plan also takes under that number; the empty set when the file is unread."""
    keeper = read_keeper_rows(path, now)
    if keeper is None:
        return set()
    try:
        todo, same, skipped = seed.plan(seed.read_rows(path), {})
    except (OSError, ValueError, AttributeError, TypeError):
        return set()
    taken = {w[0] for w in todo} | set(same)
    return {str(t).strip() for t, why in skipped if why.startswith("release ") and str(t).strip() in keeper and str(t).strip() not in taken}


def keeper_known(shadow, path, now):
    """{ticket: reason} for the diffs with a stated cause, for a ticket the shadow ledger does not hold: a backlog row the seed skips (BACKLOG_REASON), or a row closed on GitHub (CLOSED_REASON, wins when both).
    A ticket the shadow holds (stage differs), an open row with a real release and an in-work row the seed takes are not known (real gaps)."""
    known = {t: BACKLOG_REASON for t in read_keeper_backlog(path, now) if t not in shadow}
    known.update({t: CLOSED_REASON for t in read_keeper_closed(path, now) if t not in shadow})
    return known


def dume_pr_getter(transport, repos=None):
    """dume_get(repo, n) for Transport: ONE Dum-E pr.get through transport(op, args) -> the flat pr detail (what collector.dume_pr_item reads). A repo that is not served, a transport
    that raises or a reply that is not status done with a pr dict raises: the read is then NOT CHECKED (live_reads), never clean. Nothing is retried."""
    from .gh_dume import REPOS
    served = dict(REPOS if repos is None else repos)

    def dume_get(repo, n):
        if repo not in served:
            raise ValueError("repo %r is not one the Dum-E read serves" % (repo,))
        r = transport("pr.get", {"repo": served[repo], "target": str(n), "payload": {}})
        pr = r.get("detail", {}).get("pr") if isinstance(r, dict) and r.get("status") in ("done", "noop") and isinstance(r.get("detail"), dict) else None
        if not isinstance(pr, dict):
            raise ValueError("pr.get: Dum-E gave no pr")
        return pr
    return dume_get


def main(argv=None, http=urllib_http, env=None, now=time.time, make_dume_transport=None):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(prog="bifrost-hourly", description=__doc__.split("\n")[0])
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--drift-log", required=True)
    ap.add_argument("--shadow", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--repos", default="insyncalan/clark,insyncalan/clark-plan")
    ap.add_argument("--owner", default="insyncalan")
    ap.add_argument("--project", type=int, default=3)
    ap.add_argument("--keeper-rows", default=None, help="`ledger.py list --json` output of the old ledger, refreshed hourly by the owner (older than 2 hours = NOT CHECKED); without it the shadow compare is NOT CHECKED")
    ap.add_argument("--known-reasons", default=None, help="the known-reasons table (default: engine/rules/known_reasons.json when it exists)")
    ap.add_argument("--feed", action="store_true", help="make the shadow ledger follow the --keeper-rows file (bifrost.feed): off by default")
    ap.add_argument("--dume-conflicts", action="store_true", help="read the mergeable state of a queued PR through Dum-E (pr.get) instead of REST pulls/N: off by default")
    ap.add_argument("--replay", action="store_true", help="the shadow map is replayed from the shadow events through the engine (bifrost.shadow_replay): off by default")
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
    project_token = env.get("BIFROST_PROJECT_TOKEN")
    if not project_token:
        print("NOT CHECKED: BIFROST_PROJECT_TOKEN is not set: the board is not read", file=sys.stderr)
    dume_get = None
    if a.dume_conflicts:      # opt-in only: the real transport is the `dume` CLI (tick_cli.real_transport), built here and nowhere else
        from . import tick_cli
        dume_get = dume_pr_getter((make_dume_transport or (lambda: tick_cli.real_transport))())
    tr = Transport(http, token, a.repos.split(","), a.owner, a.project, state, now=now, project_token=project_token, **({"dume_get": dume_get} if dume_get else {}))
    logrotate.run(a.drift_log, a.shadow, now())      # P9b-07: once per run, before anything is written
    with shadow_sink.Sink(a.shadow) as sh:
        emit = sh.emit
        gw = dume.Gateway(a.ledger, now=lambda: int(now()), alert=emit)
        try:
            table = known_reasons.for_hour(a.known_reasons, a.drift_log, now())      # read once per run
            res = drift_job.run_hour(tr, gw, a.drift_log, now(), emit, after_outage=a.after_outage, causes=table["board"])
            keeper = read_keeper_rows(a.keeper_rows, now())
            if a.feed:      # the Keeper rows file is read once more as rows; unread (None) is a NOT CHECKED line and no event
                feed.run(gw, seed.read_rows(a.keeper_rows) if keeper is not None else None, a.drift_log, now())
            if a.replay:      # None = NOT CHECKED (compare_hour logs it), never an empty map
                rep = shadow_replay.fold(a.ledger)      # an empty stage map is NOT CHECKED too, its count line is still logged
                shadow = (rep["stages"] or None) if rep else None
                why = shadow_replay.note(rep) if shadow else None
                if rep is None and shadow_replay.LAST_FAULT:
                    print("NOT CHECKED: shadow replay fault: " + shadow_replay.LAST_FAULT, file=sys.stderr)
                if rep:
                    drift_job._append(a.drift_log, shadow_replay.log_lines(rep, int(now()) // drift_job.HOUR))
            else:
                rep, why = None, SHADOW_NOTE
                shadow = {t: r["stage"] for t, r in drift_job.ledger_rows(gw).items()}
            known = {t: shadow_replay.SEED_ONLY for t in (rep or {}).get("seed_only", [])}      # the engine's own seed-only fact is the weakest reason
            known.update(table["shadow"])      # P9b-06: a table reason beats seed-only
            known.update(keeper_known(shadow or {}, a.keeper_rows, now()))      # the Keeper-proven reasons win
            drift_job.compare_hour(shadow, keeper, a.drift_log, now(), known=known, note=why, cause=(shadow_replay.LAST_FAULT if a.replay else None))
            hour = int(now()) // drift_job.HOUR
            mine = [l for l in (json.loads(x) for x in open(a.drift_log, encoding="utf-8") if x.strip()) if l.get("kind") == "shadow" and l.get("hour") == hour]
            print(drift_job.summary_line(drift_job.counts_by_kind(mine) + res["kinds"]))
        finally:
            gw.close()
        sh.run_record(int(now()), 0)      # one line per run that finished (exit 0); a run that stopped on an error leaves none
    state["etags"] = tr.poller.state()
    tmp = a.state + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, a.state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
