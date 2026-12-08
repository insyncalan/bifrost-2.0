#!/usr/bin/env python3
"""G13 F4 caller (row 1826): ONE release tick, for cron. Reads the ledger, builds the inputs of bifrost.release_trigger.release_tick and, with --apply, lets it move stage-5 tickets of the newest published tag to 6.

    python3 tools/release_tick.py --db LEDGER --state FILE [--repo GITDIR] [--lock-file FILE] [--apply] [--json]

Inputs, all from the ledger (read-only unless --apply): tickets = every ticket_state row with its events (kind, evidence); events = the NEWEST RELEASE_PUBLISHED only (event_log, and the feed's inbox: the ledger refuses it, it has no ticket row) (an older tag is never re-checked: a ticket merged after it would be written as failed);
newest_tag_fact = the same row, so the backstop and the event path agree. checked_for = engine/release/in_tag.check_tag on --repo (default: the repo this file is in), git injected (`git=`).
DRY is the default: nothing is written, the state file is not touched, the ledger is opened read-only. --apply: live=True, the writer sends the "ledger" step (RELEASE_CHECK_PASSED) through Collector -> feed.envelope -> ledger.submit;
the "board" and "issue_close" steps go to the injected board= / close= callables. No --board-cmd exists in the tree, so by default they raise "not wired: NOT CHECKED": the ledger event lands, the ticket is listed as moved, board and close are NOT CHECKED.
--state: json {"done": [[ticket, tag]], "moved": [[ticket, tag]]}, rewritten after an --apply so a second run repeats nothing. A missing file is empty; an unreadable one is exit 2.
One line is printed (with --json the report json first). Exit 0 ran (also a no-op), 1 something is NOT CHECKED or failed (git unreadable, a write failed, board/close not wired, a ticket not in the tag), 2 the ledger or state could not be read, or a crash.
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('release-tick'); tower python) instead of --db, DRY by default: --kv with --db is REFUSED (exit 2, nothing opened). --kv --apply is live only for the cut tick and needs --cut, --state and --send (row 1890 piece B, see below); without all three it is "NOT CHECKED: --kv --apply needs --cut, --state and --send FILE, nothing opened" (exit 2). Tickets and their engine stage come from the KV rows by name (kv_ledger.row_engine_stage: engine 5 Merged = KV 7); only engine 5 is wired.
The merge sha is NOT in the KV row: it is read as a plain dict field row["gh_state"]["merge_sha"] when the row has one, else the ticket is "NOT CHECKED: no merge sha" (release_wire says it). The published tag is NOT in the KV: --published FILE (json {tag, actor, when}, made by the caller; the tool never calls GitHub), absent or unreadable = NOT CHECKED, exit 2.
--state is optional with --kv (read for done/moved, never written); without it done/moved are taken as empty and the line says so. A key whose read failed and a row with a stage outside 0..8 or a pair outside the rules are NOT CHECKED (listed, exit 2). The tag-in-git check (--repo) is unchanged.
--cut FILE (with --kv, the C10 cut tick, SHADOW): json {tag "vN.N.N", ubuntu, macos, published, skipped} (optional actor, when: the read time of the cut; without it the events are NOT CHECKED), made by the caller. The tickets {ticket: {stage, merge_sha}} come from the KV rows (KV 7 = engine 5, merge_sha = row gh_state.merge_sha), the in-tag check is in_tag.check_tag on --repo, then release_cut_tick.tick -> release_driver.drive_release (never live). Printed as WOULD lines: event, request (board release, board status, issue_close), publish, filing, alert; plus not_checked lines; writes 0.
--kv --cut FILE --state FILE --send FILE --apply (row 1890 piece B, LIVE): the same facts, release_driver.drive_release with live=True. A Merged row (KV 7) of a ticket released in the tag moves to Released (KV 8) with ONE guarded write,
kvl.move(ticket, "6", cmd="release-tick", reason="RELEASE_CHECK_PASSED <tag>", apply=True), only when the cut's ubuntu is "pass" and the merge sha is in the tag; the row is re-read first and must still be Merged. A ticket not in the tag or without a merge sha writes nothing and stays at Merged.
The publish request, the macOS filing (board Release "Tech Debt - Priority", release none, never blocks) and the alert are NOT executed: each is appended as one json line to the --send file for the head. The cut needs a read time (when), else NOT CHECKED, exit 2, nothing opened.
--state is rewritten after the run: {"done": [[ticket, tag]], "moved": [...], "decided": [[kind, tag]]}; a rerun of the same cut writes nothing. A write that failed is NOT CHECKED, listed, not marked done, taken again next run.
--kv with neither --cut nor --published, or an unreadable cut file, is NOT CHECKED exit 2 and nothing is opened or evaluated. A row at engine 5 without merge_sha is NOT CHECKED (exit 2), never released. --cut with --published is NOT CHECKED exit 2.
LIMIT: the live KV path is NOT CHECKED here (no NATS access in the build); the live board, the issue close and the real git tag are NOT CHECKED here (tests stub them). The moved tickets leave stage 5, so release_tick does not redrive their board/close: the daily drift's release_fix covers the board."""
import argparse
import datetime
import errno
import fcntl
import io
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import db, feed, kv_ledger, ledger, release_trigger  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
from bifrost import release_cut_tick, release_driver  # noqa: E402
from release import in_tag  # noqa: E402
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402      # the one open_regular + _load: a FIFO input file is refused, never opened


def not_wired(item):
    raise RuntimeError("not wired: NOT CHECKED (%s)" % item["kind"])


def read_inputs(path):
    """-> (events, tickets, newest_tag_fact) from a read-only ledger."""
    con = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(path), uri=True)
    con.row_factory = sqlite3.Row
    try:
        tickets = {}
        for r in con.execute("SELECT ticket, stage FROM ticket_state ORDER BY ticket"):
            tickets[r["ticket"]] = {"stage": r["stage"], "events": []}
        for r in con.execute("SELECT ticket, kind, evidence FROM event_log WHERE kind = 'MERGED' ORDER BY id"):
            if r["ticket"] in tickets:
                tickets[r["ticket"]]["events"].append({"kind": r["kind"], "evidence": r["evidence"]})
        pubs = [(r["ts"], r["id"], r["evidence"], r["actor"], r["time_dubai"]) for r in con.execute(
            "SELECT id, ts, evidence, actor, time_dubai FROM event_log WHERE kind = 'RELEASE_PUBLISHED' AND evidence IS NOT NULL")]
        for r in con.execute("SELECT id, payload FROM inbox WHERE payload LIKE '%RELEASE_PUBLISHED%'"):      # the ledger refuses it (no ticket row): the feed's inbox still holds the envelope
            try:
                e = json.loads(r["payload"])
                ev = e["event"]
                if ev.get("type") == "RELEASE_PUBLISHED" and isinstance(ev.get("evidence"), str) and ev["evidence"]:
                    pubs.append((int(e["ts"]), r["id"], ev["evidence"], e.get("actor"), datetime.datetime.fromtimestamp(int(e["ts"]), DUBAI).isoformat()))
            except (ValueError, KeyError, TypeError):
                continue
        p = max(pubs, key=lambda x: (x[0], x[1])) if pubs else None
    finally:
        con.close()
    if not p:
        return [], tickets, None
    return ([{"type": "RELEASE_PUBLISHED", "evidence": p[2], "actor": p[3], "when": p[4]}], tickets, {"tag": p[2], "published": True, "actor": p[3], "when": p[4]})


def kv_tickets(rows):
    """PURE. rows = {ticket: KV row dict} -> ({ticket: {"stage": engine stage, "events": [MERGED event when gh_state.merge_sha is there]}}, [NOT CHECKED line]).
    A row outside the stage rules is NOT CHECKED and left out; a non-dict row is no row. A row without gh_state.merge_sha has no MERGED event (release_wire then says "no merge sha")."""
    tickets, nc = {}, []
    split, outside = kv_ledger.engine_stages_split(rows)
    nc.extend(kv_ledger.outside_lines(outside))
    for t in sorted(split, key=lambda x: (len(str(x)), str(x))):
        gh = kv_ledger.field_of(rows[t], "gh_state")
        sha = gh.get("merge_sha") if isinstance(gh, dict) else None
        tickets[str(t)] = {"stage": split[t], "events": [{"kind": "MERGED", "evidence": sha}] if isinstance(sha, str) and sha else []}
    return tickets, nc


def kv_published(pub):
    """PURE. The caller's published-tag json {tag, actor, when} -> (events, newest_tag_fact, NOT CHECKED line or None). None or a bad shape is NOT CHECKED."""
    if pub is None:
        return [], None, "NOT CHECKED: no --published file: the published tag is not in the KV"
    if not isinstance(pub, dict) or not isinstance(pub.get("tag"), str) or not pub["tag"]:
        return [], None, "NOT CHECKED: the --published file has no tag"
    if is_rc(pub["tag"]):
        return [], None, "NOT CHECKED: the --published tag %s is an rc tag, not a published release" % pub["tag"]
    when = pub.get("when")
    return ([{"type": "RELEASE_PUBLISHED", "evidence": pub["tag"], "actor": pub.get("actor"), "when": when}],
            {"tag": pub["tag"], "published": True, "actor": pub.get("actor"), "when": when}, None)


def run_kv(kvl, pub, done, checked_for):
    """I/O wrapper: the one read is kvl.rows(). DRY: live is never True and no writer exists. -> (report, [NOT CHECKED line of the read])."""
    rows = kvl.rows()
    tickets, nc = kv_tickets(rows)
    events, fact, why = kv_published(pub)
    nc = kvl.failed_lines() + nc + ([why] if why else [])
    rep = release_trigger.release_tick(events, tickets, fact, done, checked_for, live=False)
    return rep, nc


def kv_cut_tickets(rows):
    """PURE. rows = {ticket: KV row} -> ({ticket: {"stage": engine stage, "merge_sha": gh_state.merge_sha or None}}, [NOT CHECKED line]). A row outside the stage rules is NOT CHECKED and left out; an engine 5 row without a merge sha is NOT CHECKED too (the driver does not release it)."""
    tickets, nc = {}, []
    split, outside = kv_ledger.engine_stages_split(rows)
    nc.extend(kv_ledger.outside_lines(outside))
    for t in sorted(split, key=lambda x: (len(str(x)), str(x))):
        gh = kv_ledger.field_of(rows[t], "gh_state")
        sha = gh.get("merge_sha") if isinstance(gh, dict) else None
        sha = sha if isinstance(sha, str) and sha else None
        tickets[str(t)] = {"stage": split[t], "merge_sha": sha}
        if split[t] == 5 and sha is None:
            nc.append("NOT CHECKED: ticket %s: no merge sha" % t)
    return tickets, nc


CUT_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc[0-9]+)?")      # no leading zeros (row 2185)
WHEN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-9]{2})")      # a full ISO time with a zone (the same shape as tools/release_tick_run.py)


def is_rc(tag):
    """PURE. True for a vN.N.N-rcN tag: a pre-release cut, never a published release (clark-plan #2114)."""
    return isinstance(tag, str) and CUT_TAG.fullmatch(tag) is not None and "-rc" in tag


def read_cut(path):
    """-> (cut dict or None, NOT CHECKED line or None). The file is the caller's: json {tag, ubuntu, macos, published, skipped}."""
    try:
        c = exit_tick._load(path)
    except (OSError, ValueError):
        return None, "NOT CHECKED: the --cut file is not readable"
    skipped = isinstance(c, dict) and c.get("skipped") is True
    if not isinstance(c, dict) or not (skipped or (isinstance(c.get("tag"), str) and CUT_TAG.fullmatch(c["tag"]))):
        return None, "NOT CHECKED: the --cut file has no tag vN.N.N or vN.N.N-rcN and is not skipped"
    return c, None


def cut_dry_text(c):
    """The text of the daily cut's dry run that release_cut_tick.cut_of_dry_run reads, made from the caller's cut facts."""
    if c.get("skipped") is True:
        return "(no cut) below this run's minimum"
    return "would cut %s: branch main (cut possible)" % c["tag"]


def request_text(r):
    return "%s %s" % (r["kind"], " ".join("%s=%s" % (k, r[k]) for k in sorted(r) if k != "kind"))


def would_lines(rep):
    ls = []
    for e in rep["events"]:
        ls.append("WOULD event: %s %s %s" % (e["ticket"], e["event"]["type"], e["event"]["tag"]))
    for r in rep["requests"]:
        ls.append("WOULD request: %s" % request_text(r))
    if rep["publish"]:
        ls.append("WOULD publish: %s" % rep["publish"]["tag"])
    for f in rep["filings"]:
        ls.append("WOULD filing: %s" % json.dumps(f, sort_keys=True))
    for al in rep["alerts"]:
        ls.append("WOULD alert: %s" % json.dumps(al, sort_keys=True))
    return ls


def request_items(ticket, tag):
    """The three requests of one released ticket, as drive_release builds them (board Release, board Status 6 Released, issue close), each wrapped as a send file item of kind request."""
    rs = [{"kind": "board", "ticket": ticket, "field": "release", "value": tag}, {"kind": "board", "ticket": ticket, "field": "status", "value": release_driver.RELEASED},
          {"kind": "issue_close", "ticket": ticket, "tag": tag, "comment": "Released in %s." % tag}]
    return [{"kind": "request", "tag": tag, "request": r} for r in rs]


def owed_key(it):
    """The decided key of a send file item: (kind, tag), or ("request", ticket, tag) for the requests of one ticket."""
    if it.get("kind") == "request":
        r = it.get("request") or {}
        return ("request", str(r.get("ticket")), it.get("tag"))
    return (it.get("kind"), it.get("tag"))


def dedupe_owed(items):
    """One owed entry per (kind, tag) for publish and filing (blocked wins when either entry is blocked); one per identical request. Order kept."""
    out, seen = [], {}
    for it in items:
        if not isinstance(it, dict):
            continue
        if it.get("kind") == "request":
            j = json.dumps({k: v for k, v in it.items() if k != "blocked"}, sort_keys=True)
            if j in seen:
                continue
            seen[j] = it
            out.append(it)
            continue
        key = owed_key(it)
        if key in seen:
            if it.get("blocked") and not seen[key].get("blocked"):
                seen[key]["blocked"] = True
            continue
        seen[key] = dict(it)
        out.append(seen[key])
    return out


def filing_item(tag, macos):
    """The Tech Debt filing of a cut whose macOS shard failed or did not run (never blocks the release)."""
    return {"kind": "filing", "tag": tag, "macos": macos or "not run", "board_release": release_driver.BOARD_RELEASE, "release": "none"}


def is_refusal(err):
    """True for an explicit refusal of the write (nothing was written): a NotChecked (plan or compare-and-set refusal) or the store's stale-revision error (wrong last sequence). Any other error may be a lost reply."""
    return isinstance(err, kv_ledger.NotChecked) or "wrong last sequence" in str(err).lower() or "wronglast" in type(err).__name__.lower()


def kv_writer(kvl, send_path, counts, tickets=None):
    """The live writer of drive_release on the KV. event RELEASE_CHECK_PASSED: read the row ONCE (row, rev); it must still be Merged (engine 5) with the merge sha the in-tag check used (tickets), then ONE guarded kvl.move to Released compare-and-set on that revision.
    After the move the three requests of that ticket (board release, board status, issue close) are appended to the send file; if that append fails they go to counts["owed"] (sendable at once) and the ticket is not in counts["req_sent"].
    A row that changed, left Merged, could not be read, was refused (NotChecked, numbering 2) or whose move was not applied: nothing is written for it, it raises (listed NOT CHECKED, not done) and counts["failed"] goes up.
    RELEASE_CHECK_FAILED: nothing is written to the row. publish, filing: sent only when counts["failed"] == 0 and counts["block"] is 0 (the first read had no not-checked line), else RuntimeError (NOT CHECKED, not decided) and the item goes to counts["blocked_items"] (kept, never dropped).
    publish, filing, alert: appended as one json line to the send file, never executed; a publish or filing whose append fails with OSError is put in counts["owed"] (sent first on the next --apply run) and raises. counts is filled: moves, sent, requests, failed, owed, blocked_items, req_sent."""
    for k, v in (("failed", 0), ("block", 0), ("requests", 0)):
        counts.setdefault(k, v)
    for k in ("owed", "blocked_items"):
        counts.setdefault(k, [])
    counts.setdefault("req_sent", set())
    counts.setdefault("send_failed", set())
    counts.setdefault("tried", set())
    counts.setdefault("rtags", {})
    counts.setdefault("ttried", {})
    counts.setdefault("unknown_tags", set())
    counts.setdefault("moved_lost", [])
    counts.setdefault("sent_keys", set())

    def save():
        """The state file is rewritten (fsync) after every step that landed: a kill never loses a record and never repeats a line."""
        if counts.get("persist"):
            try:
                counts["persist"]()
            except OSError:
                counts["state_failed"] = True

    def settle_after_error(item, ev, want_sha, err):
        """The move write raised. A refusal before any write (NotChecked) leaves the row alone. Any other error may be a lost reply after the write landed: re-read the row.
        Stage 6 with the same merge sha = applied, reply lost (counted as released by this tool). Still Merged = not applied (no longer tried). Re-read failed = unknown: the tag's publish is kept owed."""
        t, tag = str(item["ticket"]), ev["tag"]
        refused = is_refusal(err)      # an explicit refusal: the write did NOT land, whatever the row looks like now

        def untry():
            counts["ttried"].get(tag, set()).discard(t)
            if counts.get("persist"):
                counts["persist"]()
        try:
            got2 = kvl.get(item["ticket"])
        except Exception:      # noqa: BLE001
            if refused:
                untry()
                return False
            counts["unknown_tags"].add(tag)      # tried stays recorded: a rerun that finds the row Released credits it
            counts["lost_nc"] = counts.get("lost_nc", []) + ["NOT CHECKED: ticket %s: move reply lost and the row could not be re-read: publish kept owed" % t]
            counts["blocked_items"].extend({**r, "blocked": True} for r in request_items(t, tag))
            return False
        gh = kv_ledger.field_of(got2[0], "gh_state") if got2 else None
        try:
            at6 = got2 is not None and kv_ledger.engine_view(got2[0])[0] == 6 and isinstance(gh, dict) and gh.get("merge_sha") == want_sha
        except kv_ledger.NotChecked as e:      # the row is outside the numbering now (row 1878 step 6b): not read as Released, said; the first error stays the error
            counts["lost_nc"] = counts.get("lost_nc", []) + ["NOT CHECKED: ticket %s: the row could not be re-read as a stage after the move error: %s" % (t, e)]
            at6 = False
        if at6 and not refused:
            counts["moved_lost"].append((t, tag, "applied, reply lost"))
            return True
        untry()
        if at6:
            counts["lost_nc"] = counts.get("lost_nc", []) + ["NOT CHECKED: ticket %s: released by another writer, not by this tool: no publish, no requests for it" % t]
        return False

    def move_event(item, ev):
        got = kvl.get(item["ticket"])
        try:
            at5 = got is not None and kv_ledger.engine_view(got[0])[0] == 5
        except kv_ledger.NotChecked as e:
            raise RuntimeError("NOT CHECKED: ticket %s: %s, nothing written" % (item["ticket"], e)) from None
        if not at5:
            raise RuntimeError("the row is no longer at Merged, nothing written")
        if tickets is not None:
            want = (tickets.get(str(item["ticket"])) or {}).get("merge_sha")
            gh = kv_ledger.field_of(got[0], "gh_state")
            if not want or not isinstance(gh, dict) or gh.get("merge_sha") != want:
                raise RuntimeError("the merge sha of the row changed since the in-tag check, nothing written")
        counts["ttried"].setdefault(ev["tag"], set()).add(str(item["ticket"]))      # recorded (fsync) BEFORE the write: a lost reply is known on a rerun
        gh_in = kv_ledger.field_of(got[0], "gh_state")
        counts.setdefault("tsha", {}).setdefault(ev["tag"], {})[str(item["ticket"])] = gh_in.get("merge_sha") if isinstance(gh_in, dict) else None      # the sha this tool saw: a row Released with another sha is not ours
        counts.setdefault("cuts", {})[ev["tag"]] = counts.get("cut_macos") or "not run"      # with the intent: the filing a rerun may owe for this tag
        if counts.get("persist"):
            counts["persist"]()
        try:
            res = kvl.move(item["ticket"], "6", cmd="release-tick", reason="RELEASE_CHECK_PASSED %s" % ev["tag"], apply=True, if_rev=got[1])
        except Exception as err:      # noqa: BLE001
            gh0 = kv_ledger.field_of(got[0], "gh_state")
            if not settle_after_error(item, ev, gh0.get("merge_sha") if isinstance(gh0, dict) else None, err):
                raise
            res = {"applied": True}
        if not res["applied"]:
            counts["ttried"].get(ev["tag"], set()).discard(str(item["ticket"]))
            if counts.get("persist"):
                counts["persist"]()
            raise RuntimeError("the move was not applied")
        counts["moves"] += 1
        counts["rtags"].setdefault(ev["tag"], set()).add(str(item["ticket"]))
        save()      # the move landed (rtags saved); tried stays until the requests of the row are sent or owed

    def send_requests(ticket, tag):
        reqs = request_items(str(ticket), tag)
        try:
            append_send(send_path, reqs)
        except OSError:
            counts["owed"].extend(reqs)
            save()
            return
        counts["requests"] += len(reqs)
        counts["req_sent"].add((str(ticket), tag))
        save()

    def write(item):
        k = item["kind"]
        if k == "event":
            ev = item["event"]
            if ev["type"] != "RELEASE_CHECK_PASSED":
                return
            try:
                move_event(item, ev)
            except Exception:
                counts["failed"] += 1
                raise
            send_requests(item["ticket"], ev["tag"])
        elif k in ("publish", "filing", "alert"):
            if k != "alert" and (counts["failed"] > 0 or counts["block"] > 0):
                if counts["rtags"].get(item.get("tag")) or item.get("tag") in counts["unknown_tags"]:      # kept owed only when a ticket of the tag was released by this tool (or may have been: reply lost)
                    counts["blocked_items"].append({**item, "blocked": True})
                if counts["failed"] > 0:
                    raise RuntimeError("%s not sent: %d event writes not done" % (k, counts["failed"]))
                raise RuntimeError("%s not sent: the first read has %d not checked lines" % (k, counts["block"]))
            if k != "alert" and not counts["rtags"].get(item.get("tag")):      # no ticket of this tag was released by this tool: nothing to publish or file
                raise RuntimeError("no ticket of tag %s released: %s not asked" % (item.get("tag"), k))
            key = owed_key(item)
            if key in counts["send_failed"]:      # the send file was not writable for this item earlier in this run: one owed entry, no second attempt
                raise RuntimeError("%s not sent: the send file was not writable earlier in this run" % k)
            try:
                append_send(send_path, item)
            except OSError:
                if k != "alert":
                    counts["owed"].append(item)
                    counts["send_failed"].add(key)
                    counts["tried"].add(key)
                raise
            counts["sent"] += 1
            counts["sent_keys"].add(key)
            save()
        else:
            raise RuntimeError("unknown item kind %r" % k)
    return write


def append_send(send_path, items):
    """Append one item (or a list of items) as json lines to the send file and fsync. ONE helper for every line (requests, publish, filing, alert).
    A partial last line (a kill or a full disk in the middle of a write) is cut off first, so a fragment never stays and never glues to the next line.
    A line that is already in the file is not written again (a kill between the append and the state save never repeats it). If the write fails, the file is cut back to its size before the write: whole lines or nothing."""
    items = items if isinstance(items, list) else [items]
    size, have = 0, set()
    if os.path.lexists(send_path):
        fd = exit_tick.open_regular(send_path, os.O_RDONLY)      # a FIFO or symlink is refused (OSError), never opened blocking
        with open(fd, "rb") as f:
            raw = f.read(exit_tick.MAX_INPUT + 1)
        if len(raw) > exit_tick.MAX_INPUT:
            raise OSError("%s is too big" % os.path.basename(send_path))
        if raw and not raw.endswith(b"\n"):
            raw = raw[:raw.rfind(b"\n") + 1]
            os.truncate(send_path, len(raw))
        size, have = len(raw), set(raw.decode("utf-8", "replace").split("\n"))
    lines = []
    for item in items:
        j = json.dumps(item, sort_keys=True)
        if j not in have and j not in lines:
            lines.append(j)
    if not lines:
        return
    fd = exit_tick.open_regular(send_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)     # never blocks on a FIFO; refused
    try:
        with open(send_path, "a", opener=lambda _p, _flags: fd) as f:      # the one checked fd (no second open of the path)
            f.write("".join(j + "\n" for j in lines))
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        try:
            os.truncate(send_path, size)
        except OSError:
            pass
        raise


def resend_owed(owed, send_path, decided, counts, blocked_ok=None):
    """-> (still owed list, decided set, NOT CHECKED lines). An owed item whose key is already decided is dropped, never sent twice. A blocked item is sent only when blocked_ok(key) is true (None: never).
    The requests of a ticket are sent only when the row read this run is Released and this tool released it for that tag; a readable row that is not Released clears them (the read proves the move did not land), a row Released by another writer clears them too (not ours); an unreadable row keeps them.
    A failed send puts the key in counts["send_failed"] (the NOT SENT line is made once by the caller). Every line sent is recorded in the state file at once."""
    left, nc, decided = [], [], set(decided)
    groups, order = {}, []
    for it in owed:
        key = owed_key(it)
        if key not in groups:
            order.append(key)
        groups.setdefault(key, []).append(it)
    for key in order:
        grp = groups[key]
        if key in decided:
            continue
        if key in counts["tried"]:      # one attempt per key and run
            left.extend(grp)
            continue
        if key[0] == "request":
            st = (counts["tickets"].get(key[1]) or {}).get("stage") if counts.get("tickets") is not None else 6
            if st is None:
                left.extend(grp)
                continue
            if st != 6 or key[1] not in counts["rtags"].get(key[2], ()):
                continue
        elif not counts["rtags"].get(key[-1]):      # nothing of this tag was released by this tool: the item stays owed
            left.extend(grp)
            continue
        if any(x.get("blocked") for x in grp) and not (blocked_ok is not None and blocked_ok(key)):
            left.extend(grp)
            continue
        grp = grp if key[0] == "request" else grp[:1]      # one line per publish or filing key
        try:
            append_send(send_path, [{k: v for k, v in x.items() if k != "blocked"} for x in grp])
        except OSError:
            left.extend(grp)
            counts["tried"].add(key)
            if key[0] == "request":
                nc.append("NOT CHECKED: owed %s not sent: the send file is not writable, kept owed" % " ".join(str(y) for y in key))
            else:
                counts["send_failed"].add(key)
            continue
        decided.add(key)
        if key[0] == "request":
            counts["requests"] += len(grp)
            counts["req_sent"].add((key[1], key[2]))
        else:
            counts["sent"] += len(grp)
            counts["sent_keys"].add(key)
        if counts.get("persist"):
            try:
                counts["persist"]()
            except OSError:
                counts["state_failed"] = True
    return left, decided, nc


def drive_live(c, tickets, checked, done, decided, write):
    """release_driver.drive_release with live=True on the cut file's facts (release_cut_tick.tick has no live parameter and stays dry)."""
    gates = {"ubuntu": c.get("ubuntu"), "macos": c.get("macos"), "published": c.get("published")}
    got = release_cut_tick.cut_of_dry_run(cut_dry_text(c), gates)
    cut = dict(got["cut"]) if got["state"] == "cut" else None
    if cut is not None:
        cut["actor"], cut["when"] = c.get("actor"), c.get("when")
    return release_driver.drive_release(tickets, cut, checked, live=True, write=write, done=done, skipped=got["state"] == "skip", decided=decided)


class NotRegular(OSError):
    """A temp path that is not a plain file (a FIFO, a symlink, a folder): never opened."""


def open_tmp(tmp):
    """The temp file for a state write: a stale REGULAR one is removed, anything else is refused; O_EXCL never blocks on a FIFO. Mode 0o666 (umask applies) as open(tmp, "w") gave."""
    try:
        if stat.S_ISREG(os.lstat(tmp).st_mode):
            os.unlink(tmp)
        else:
            raise NotRegular(os.path.basename(tmp))
    except FileNotFoundError:
        pass
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o666)
    except (FileExistsError, NotADirectoryError, IsADirectoryError) as err:
        raise NotRegular(os.path.basename(tmp)) from err
    return open(fd, "w")


def save_state(path, done, moved, decided, owed=(), requests_sent=(), released_tags=None, tried=None, cuts=None, tsha=None):
    """The whole state file, written through a temp file and fsynced."""
    tmp = path + ".tmp"
    with open_tmp(tmp) as f:
        json.dump({"tried": {t: sorted(v) for t, v in (tried or {}).items() if v}, "done": sorted(done), "moved": sorted(moved), "decided": sorted(decided), "owed": list(owed), "requests_sent": sorted(requests_sent), "released_tags": {t: sorted(v) for t, v in (released_tags or {}).items()}, "cuts": dict(cuts or {}), "tsha": {g: {t: v for t, v in d.items() if t in (tried or {}).get(g, ())} for g, d in (tsha or {}).items()}}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def main_kv_rc(a, c, kvl, out, git):
    """An rc cut tag (clark-plan #2114): the in-tag check runs against the rc tag and is printed per ticket; it is NEVER a published release: no event, no stage move, no request, no publish, no filing, no state or send write (also with --apply). -> exit code."""
    try:
        tickets, nc = kv_cut_tickets(kvl.rows())
        nc = list(kvl.failed_lines()) + nc
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    finally:
        kvl.close()
    want = [{"ticket": t, "merge_sha": v["merge_sha"]} for t, v in tickets.items() if v["stage"] == 5 and v["merge_sha"]]
    res = {"released": [], "not_in_tag": [], "not_checked": []}
    try:
        res = in_tag.check_tag(want, c["tag"], a.repo, run=git)
    except Exception as e:      # noqa: BLE001  (not gathered = NOT CHECKED, never a guess)
        nc.append("NOT CHECKED: the in-tag check was not gathered (%s)" % type(e).__name__)
    for t in res["released"]:
        out("rc in tag: %s released in %s" % (t, c["tag"]))
    for n in res["not_in_tag"]:
        out("rc in tag: %s not in tag %s" % (n["ticket"], c["tag"]))
    for n in res["not_checked"]:
        out("rc in tag: %s not checked: %s" % (n["ticket"], n["reason"]))
    for x in nc:
        out(x)
    out("release_cut kv rc-check tag=%s (rc tag, not a published release) released=%d not_in_tag=%d not_checked=%d kv_not_checked=%d writes=0 events=0 requests=0 publish=none filings=0" % (
        c["tag"], len(res["released"]), len(res["not_in_tag"]), len(res["not_checked"]), len(nc)))
    return 2 if nc else (1 if res["not_checked"] else 0)


def main_kv_cut(a, out, git, done, decided=(), moved=(), owed=(), rsent=(), rtags=None, tried=None, cuts=None, tsha=None):
    """The cut tick on the KV rows. Without --apply SHADOW: one kvl.rows() read, writes 0. With --apply (needs --state and --send, checked by main_kv): live. -> exit code."""
    rtags = rtags or {}
    owed = dedupe_owed(owed)
    c, why = read_cut(a.cut)
    if why:
        out(why)
        return 2
    if a.apply and c.get("skipped") is not True and not (isinstance(c.get("when"), str) and WHEN.fullmatch(c["when"])):
        out("NOT CHECKED: the --cut file has no read time (when): nothing written")
        return 2
    kvl = kv_ledger.cli_open("release-tick")
    if kvl is None:
        return 2
    if is_rc(c.get("tag")) and c.get("skipped") is not True:
        return main_kv_rc(a, c, kvl, out, git)
    try:
        rows = kvl.rows()
        nc = list(kvl.failed_lines())
        tickets, more = kv_cut_tickets(rows)
        nc += more
        checked = None
        if c.get("skipped") is not True and c.get("ubuntu") == "pass":
            want = [{"ticket": t, "merge_sha": v["merge_sha"]} for t, v in tickets.items() if v["stage"] == 5 and v["merge_sha"]]
            try:
                checked = in_tag.check_tag(want, c["tag"], a.repo, run=git)
            except Exception as e:      # noqa: BLE001  (not gathered = NOT CHECKED, never a guess)
                nc.append("NOT CHECKED: the in-tag check was not gathered (%s)" % type(e).__name__)
        gates = {"ubuntu": c.get("ubuntu"), "macos": c.get("macos"), "published": c.get("published")}
        counts = {"moves": 0, "sent": 0, "requests": 0, "failed": 0, "block": 0, "owed": [], "blocked_items": [], "req_sent": set(), "send_failed": set(), "tried": set(), "rtags": {t: set(v) for t, v in rtags.items()}, "ttried": {t: set(v) for t, v in (tried or {}).items()}, "unknown_tags": set(), "moved_lost": [], "sent_keys": set(), "tickets": tickets, "cuts": dict(cuts or {}), "cut_macos": c.get("macos"), "tsha": {g: dict(d) for g, d in (tsha or {}).items()}}
        owed_left = []
        if a.apply:
            decided, rsent = set(decided), set(rsent)
            done, moved = set(done), set(moved)

            def snapshot():
                """The state as it stands now: what is done, sent, owed and tried (the intent is saved BEFORE each KV write and every line sent is recorded AFTER its append)."""
                dd = decided | counts["sent_keys"]
                rs = rsent | {("request", t, g) for t, g in counts["req_sent"]}
                ow = [x for x in dedupe_owed(list(owed) + counts["owed"] + counts["blocked_items"]) if owed_key(x) not in dd | rs]
                save_state(a.state, done, moved | set(counts["moved_lost"]), dd, ow, rs, counts["rtags"], counts["ttried"], counts["cuts"], counts["tsha"])
            counts["persist"] = snapshot
            untried = set()
            if c.get("published") is True and c.get("skipped") is not True and isinstance(c.get("tag"), str):      # the cut file proves the publish is done: recorded and saved FIRST, so a kill later in this run never lets a later tag ask for it again
                decided.add(("publish", c["tag"]))
                if c.get("macos") == "pass":
                    decided.add(("filing", c["tag"]))
                snapshot()
            for tg, ts in counts["ttried"].items():
                for t in sorted(ts):
                    stg = (tickets.get(str(t)) or {}).get("stage")
                    seen_sha = counts["tsha"].get(tg, {}).get(str(t))
                    if stg == 6 and seen_sha is not None and (tickets.get(str(t)) or {}).get("merge_sha") != seen_sha:      # Released with ANOTHER sha than this tool saw: not ours, no publish, no requests
                        ts.discard(t)
                        untried.add(tg)
                        nc.append("NOT CHECKED: ticket %s: released with another merge sha than this tool saw, not by this tool: no publish, no requests for it" % t)
                    elif stg == 6:      # a tried move whose row is now Released: this tool wrote it (killed or reply lost last run)
                        counts["rtags"].setdefault(tg, set()).add(str(t))
                        counts["moved_lost"].append((str(t), tg, "applied, reply lost"))
                        ts.discard(t)
                        new = request_items(str(t), tg) if ("request", str(t), tg) not in rsent else []
                        if ("publish", tg) not in decided:
                            new.append({"kind": "publish", "tag": tg})
                        known = tg == c.get("tag") or tg in counts["cuts"]
                        fact = c.get("macos") if tg == c.get("tag") else counts["cuts"].get(tg)
                        if known and fact != "pass" and ("filing", tg) not in decided:
                            new.append(filing_item(tg, fact))
                        owed = dedupe_owed(list(owed) + [{**x, "blocked": True} for x in new])
                    elif stg is not None:      # a readable row that is not Released: the move did not land, it is not tried any more (a later foreign release is never ours)
                        ts.discard(t)
                        untried.add(tg)
            for tg in untried:      # a tag whose every tried row proved not released has no ticket: its kept publish and filing are cleared, never held for ever
                if not counts["rtags"].get(tg) and not counts["ttried"].get(tg):
                    owed = [x for x in owed if not (x.get("kind") in ("publish", "filing") and x.get("tag") == tg and x.get("blocked"))]
            tag = c.get("tag")
            counts["block"] = len(nc)      # the first read had not-checked lines: no publish or filing is sent this run, they are kept owed as blocked
            owed_left, dall, more = resend_owed(owed, a.send, decided | rsent, counts)
            decided |= dall - rsent
            nc += more
            rep = drive_live(c, tickets, checked, done, decided, kv_writer(kvl, a.send, counts, tickets))
            decided |= set(map(tuple, rep["decided"]))
            done |= set(map(tuple, rep["checked"]))
            rsent |= {("request", t, g) for t, g in counts["req_sent"]}
            clean = counts["block"] == 0 and counts["failed"] == 0
            asked = c.get("skipped") is not True and c.get("ubuntu") == "pass" and isinstance(checked, dict) and not checked.get("not_checked") and c.get("published") is not True      # this run itself would ask for a publish
            owed_left, dall, more = resend_owed(owed_left, a.send, decided | rsent, counts)      # a sendable owed item whose tag had nothing released before this run's moves
            decided |= {k for k in dall if k[0] != "request"}
            rsent |= {("request", t, g) for t, g in counts["req_sent"]}
            nc += more
            if asked and counts["block"] > 0 and counts["moves"] > 0 and rep["publish"] is None:      # rows were released but the publish was not asked (a no-sha row): kept owed, blocked
                for it in ([{"kind": "publish", "tag": tag}] + ([{"kind": "filing", "tag": tag, "macos": c.get("macos") or "not run", "board_release": release_driver.BOARD_RELEASE, "release": "none"}] if c.get("macos") != "pass" else [])):
                    if owed_key(it) not in decided and not any(owed_key(x) == owed_key(it) for x in owed_left):
                        counts["blocked_items"].append({**it, "blocked": True})
            if c.get("published") is True and c.get("skipped") is not True and isinstance(tag, str):
                # the cut file proves the publish is done: its owed line is cleared. A macOS failure never blocks: the Tech Debt row is filed once and recorded sent.
                decided.add(("publish", tag))
                fkey = ("filing", tag)
                if c.get("macos") == "pass":
                    decided.add(fkey)
                elif fkey not in decided and counts["rtags"].get(tag):
                    fil = next((x for x in owed_left + counts["blocked_items"] if x.get("kind") == "filing" and x.get("tag") == tag), None) or {**filing_item(tag, c.get("macos")), "blocked": True}
                    if not any(owed_key(x) == fkey for x in owed_left + counts["blocked_items"]):
                        counts["blocked_items"].append(fil)      # the intent: saved BEFORE the line is appended, kept for a later tag when the read is not clean
                    if clean:
                        try:
                            counts["persist"]()
                            append_send(a.send, {k: v for k, v in fil.items() if k != "blocked"})
                            decided.add(fkey)
                            counts["sent_keys"].add(fkey)
                            counts["sent"] += 1
                            counts["persist"]()
                        except OSError:
                            counts["send_failed"].add(fkey)
            old_blocked = [owed_key(x) for x in owed_left if x.get("blocked")]
            if clean:      # a blocked item is released by a clean read and clean event writes; one of the cut's own tag also needs this run to ask for the publish itself
                owed_left, dall, more = resend_owed(owed_left, a.send, decided | rsent, counts, blocked_ok=lambda key: key[0] == "request" or key[-1] != tag or asked)
                decided |= {k for k in dall if k[0] != "request"}
                rsent |= {("request", t, g) for t, g in counts["req_sent"]}
                nc += more
            for key in old_blocked:
                if key not in decided and key not in rsent and any(owed_key(x) == key for x in owed_left):
                    nc.append("NOT CHECKED: owed %s %s is held, not sent: %s" % (" ".join(key[:-1]) if key[0] == "request" else key[0], key[-1], "this run does not ask for the publish itself with a clean read" if key[-1] == tag else "the read of this run is not clean"))
            for t in sorted({owed_key(x)[-1] for x in owed_left if x.get("kind") != "request" and owed_key(x) not in decided and not counts["rtags"].get(owed_key(x)[-1])}):
                nc.append("NOT CHECKED: no ticket of tag %s released: publish not asked" % t)
            for key in sorted(counts["send_failed"]):
                if key not in decided:
                    nc.append("NOT CHECKED: NOT SENT %s %s: the send file is not writable, kept owed" % key)
            nc += counts.get("lost_nc", [])
            moved |= set(counts["moved_lost"])
            keep = []
            for x in dedupe_owed(owed_left + counts["owed"] + counts["blocked_items"]):
                if owed_key(x) not in decided | rsent:
                    keep.append(x)
            owed_left = keep
            okeys = {owed_key(x) for x in owed_left}
            for tg, ts in counts["ttried"].items():      # a row leaves `tried` only when ALL its lines (requests, publish, filing) are sent or owed-and-saved (the same state write)
                known = tg == c.get("tag") or tg in counts["cuts"]
                fact = c.get("macos") if tg == c.get("tag") else counts["cuts"].get(tg)
                lines_ok = (("publish", tg) in decided or ("publish", tg) in okeys) and (not known or fact == "pass" or ("filing", tg) in decided or ("filing", tg) in okeys)
                if lines_ok:
                    for t in sorted(ts):
                        if t in counts["rtags"].get(tg, ()) and (("request", t, tg) in rsent or ("request", t, tg) in okeys):      # only a move the read proved
                            ts.discard(t)
            tag_of = {str(e["ticket"]): e["event"]["tag"] for e in rep["events"]}
            for r in rep["requests"]:
                if (str(r["ticket"]), tag_of[str(r["ticket"])]) not in counts["req_sent"]:
                    nc.append("NOT CHECKED: NOT SENT request: %s" % request_text(r))
        else:
            rep = release_cut_tick.tick(cut_dry_text(c), gates, tickets, checked, actor=c.get("actor"), when=c.get("when"), done=done, decided=decided)
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    finally:
        kvl.close()
    if a.apply:
        try:
            save_state(a.state, done, moved, decided, owed_left, rsent, counts["rtags"], counts["ttried"], counts["cuts"], counts["tsha"])
        except OSError:
            nc.append("NOT CHECKED: the --state file was not written: a rerun may repeat the send file items")
    elif not a.state:
        nc.append("NOT CHECKED: --state not given: done/moved taken as empty")
    if a.json:
        out(json.dumps(rep, sort_keys=True, default=list))
    for x in nc:
        out(x)
    for x in would_lines(rep):
        if a.apply and x.startswith("WOULD request:"):
            continue
        out(x.replace("WOULD ", "DONE ", 1) if a.apply else x)
    if a.apply:
        tag_of = {str(e["ticket"]): e["event"]["tag"] for e in rep["events"]}
        for r in rep["requests"]:
            if (str(r["ticket"]), tag_of[str(r["ticket"])]) in counts["req_sent"]:
                out("SENT request: %s" % request_text(r))
    for n in rep["not_checked"]:
        out("not_checked: %s %s" % (n.get("ticket"), n.get("why")))
    if a.apply:
        out("release_cut kv applied tag=%s writes=%d moves=%d sent=%d requests=%d events=%d publish=%s filings=%d alerts=%d not_checked=%d kv_not_checked=%d" % (
            c.get("tag"), rep["writes"], counts["moves"], counts["sent"], counts["requests"], len(rep["events"]), rep["publish"]["tag"] if rep["publish"] else "none",
            len(rep["filings"]), len(rep["alerts"]), len(rep["not_checked"]), len(nc)))
        return 2 if nc else (1 if rep["not_checked"] else 0)
    out("release_cut kv dry-run tag=%s writes=%d events=%d requests=%d publish=%s filings=%d alerts=%d not_checked=%d kv_not_checked=%d" % (
        c.get("tag"), rep["writes"], len(rep["events"]), len(rep["requests"]), rep["publish"]["tag"] if rep["publish"] else "none",
        len(rep["filings"]), len(rep["alerts"]), len(rep["not_checked"]), len(nc)))
    return 2 if nc else (1 if rep["not_checked"] else 0)


def main_kv(a, out, git):
    if a.send and not a.apply:
        print("NOT CHECKED: --send is only used with --apply", file=sys.stderr)
        return 2
    if a.apply and not (a.cut and a.state and a.send):
        print("NOT CHECKED: --kv --apply needs --cut, --state and --send FILE, nothing opened", file=sys.stderr)
        return 2
    if a.cut and a.published:
        out("NOT CHECKED: --cut and --published are not used together")
        return 2
    if not a.cut and not a.published:
        out("NOT CHECKED: no --cut file (and no --published file): the cut and the published tag are not in the KV, nothing evaluated")
        return 2
    done = moved = decided = set()
    owed, rsent, rtags, tried, cuts, tsha = [], set(), {}, {}, {}, {}
    pub = None
    try:
        if a.state and os.path.lexists(a.state):
            st = exit_tick._load(a.state)
            if not isinstance(st, dict):
                raise ValueError("state")
            done, moved = {tuple(x) for x in st.get("done", [])}, {tuple(x) for x in st.get("moved", [])}
            decided = {tuple(x) for x in st.get("decided", [])}
            owed = [x for x in st.get("owed", []) if isinstance(x, dict)]
            rsent = {tuple(x) for x in st.get("requests_sent", [])}
            rtags = {str(t): {str(x) for x in v} for t, v in (st.get("released_tags") or {}).items()}
            tried = {str(t): {str(x) for x in v} for t, v in (st.get("tried") or {}).items()}
            cuts = {str(t): str(v) for t, v in (st.get("cuts") or {}).items()}
            tsha = {str(g): {str(t): v for t, v in d.items()} for g, d in (st.get("tsha") or {}).items()}
    except (OSError, ValueError, TypeError):
        out("release_tick not_checked (the state file is not readable)")
        return 2
    if a.cut:
        return main_kv_cut(a, out, git, done, decided, moved, owed, rsent, rtags, tried, cuts, tsha)
    if a.published:
        try:
            pub = exit_tick._load(a.published)
        except (OSError, ValueError) as e:
            if "is not a regular file" in str(e):
                out("NOT CHECKED: %s" % e)
                return 2
            pub = {}
    kvl = kv_ledger.cli_open("release-tick")
    if kvl is None:
        return 2
    try:
        rep, nc = run_kv(kvl, pub, done, lambda tag, rows: in_tag.check_tag(rows, tag, a.repo, run=git))
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    finally:
        kvl.close()
    if not a.state:
        nc.append("NOT CHECKED: --state not given: done/moved taken as empty")
    if a.json:
        out(json.dumps(rep, sort_keys=True, default=list))
    for x in nc:
        out(x)
    for n in rep["not_checked"]:
        out("not_checked: %s %s" % (n.get("ticket"), n.get("why")))
    out(line(rep, False).replace("dry-run", "kv dry-run") + " kv_not_checked=%d" % len(nc))
    return 2 if nc else (1 if rep["not_checked"] or rep["failed"] else 0)


def ledger_writer(path, board, close):
    state = {}

    def write(item):
        if item["kind"] == "ledger":
            if "con" not in state:
                state["con"] = db.migrate(db.connect(path))
            evs = Collector().ingest(item["item"])
            if not evs:
                raise RuntimeError("the collector took no event from the release check")
            for e in evs:
                res = ledger.submit(state["con"], feed.envelope(e), 1)
                if res["status"] not in ("accepted", "duplicate"):
                    raise RuntimeError("ledger refused: %s" % (res,))
        elif item["kind"] == "board":
            board(item)
        elif item["kind"] == "issue_close":
            close(item)
        else:
            raise RuntimeError("unknown step %r" % item["kind"])
    return write, state


def line(rep, applied):
    return "release_tick trigger=%s tag=%s writes=%d done=%d moved=%d listed=%d not_checked=%d %s" % (
        rep["trigger"], rep["tag"], rep["writes"], len(rep["done"]), len(rep["moved"]), len(rep["listed"]), len(rep["not_checked"]), "applied" if applied else "dry-run")


def main(argv=None, out=print, git=subprocess, board=not_wired, close=not_wired):
    ap = argparse.ArgumentParser(description="G13 F4: one release tick")
    ap.add_argument("--db")
    ap.add_argument("--state")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; dry unless --cut --state --send --apply; tower python only")
    ap.add_argument("--published", help="with --kv: json {tag, actor, when} of the published release, made by the caller")
    ap.add_argument("--cut", help="with --kv: json {tag, ubuntu, macos, published, skipped} of the cut, made by the caller; runs the cut tick in shadow")
    ap.add_argument("--send", help="with --kv --cut --apply: the file the publish request, macOS filing and alert are appended to (json lines), for the head; nothing of them is executed here")
    ap.add_argument("--repo", default=os.path.join(HERE, ".."))
    ap.add_argument("--lock-file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv and not (a.db and a.state):
        ap.error("--db and --state are required (or --kv)")
    if (a.published or a.cut) and not a.kv:
        ap.error("--published and --cut are for --kv")
    lock = None
    if a.lock_file:
        try:
            lock = open(exit_tick.open_regular(a.lock_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT), "a")
        except OSError as e:
            if e.errno not in (errno.ENXIO, errno.ELOOP) and "not a regular file" not in str(e):
                raise
            out("NOT CHECKED: %s is not a regular file" % os.path.basename(a.lock_file))
            return 2
    try:
        if lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                out("release_tick skipped: another run holds the lock")
                return 0
        if a.kv:
            return main_kv(a, out, git)
        if not os.path.isfile(a.db):
            out("release_tick not_checked (the ledger file is not there)")
            return 2
        try:
            st = {}
            if os.path.lexists(a.state):
                st = exit_tick._load(a.state)
            if not isinstance(st, dict):
                raise ValueError("state")
            done, moved = {tuple(x) for x in st.get("done", [])}, {tuple(x) for x in st.get("moved", [])}
        except (OSError, ValueError, TypeError):
            out("release_tick not_checked (the state file is not readable)")
            return 2
        events, tickets, fact = read_inputs(a.db)
        write, wstate = ledger_writer(a.db, board, close) if a.apply else (None, {})
        rep = release_trigger.release_tick(events, tickets, fact, done, lambda tag, rows: in_tag.check_tag(rows, tag, a.repo, run=git), live=a.apply, write=write, moved=moved)
        if a.apply:
            done |= set(map(tuple, rep["done"]))
            moved = (moved | set(map(tuple, rep["moved"]))) - done
            tmp = a.state + ".tmp"
            with open_tmp(tmp) as f:
                json.dump({"done": sorted(done), "moved": sorted(moved)}, f)
            os.replace(tmp, a.state)
        if a.json:
            out(json.dumps(rep, sort_keys=True, default=list))
        for n in rep["not_checked"]:
            out("not_checked: %s %s" % (n.get("ticket"), n.get("why")))
        out(line(rep, a.apply))
        return 1 if rep["not_checked"] or rep["failed"] else 0
    except NotRegular as e:
        out("NOT CHECKED: %s is not a regular file" % e)
        return 2
    except Exception as e:      # noqa: BLE001  (a crash is not_checked, never "no change")
        out("release_tick not_checked (crash: %s)" % type(e).__name__)
        return 2
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("release_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
