"""Row NEW-N10a (G11): the pure part of tools/release_exec.py, no I/O in the plan (reader and assets check are passed in); a fact not read is `not checked`.
Row NEW-N10b adds OPS, step_key, cut_record, go_ok and write_steps: the writes (tag, draft) behind a go file; the publish step is always refused."""
import json
import os
import re
import stat

KINDS = ("publish", "filing", "alert", "request")
STEPS = ("request", "cut", "release", "assets", "macos", "publish")
TAG_RE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")      # no leading zeros (row 2185)
READ_PAYLOAD = {"n": 200, "max_pages": 5}
HELD = "held for the release owner (row NEW-N10b)"
DETAIL_MAX, MAX_DEPTH = 300, 64
# Row NEW-N10b: the Dum-E op names, as the ruling gave them (the exact dotted ids are NOT CHECKED). publish has no op: it is REFUSED.
OPS = {"tag": "git.ref.create", "draft": "create_draft", "draft_delete": "delete_draft", "assets": "assets", "publish": None}
ALLOWED_OPS = frozenset({"git.ref.create", "create_draft", "delete_draft", "assets"})
REFUSE = "REFUSED: no publish op exists; the release owner publishes by hand"
GO_BAD = "go file does not match the cut record"
STATE_LOST = "the state file was not written: a rerun reads before it writes"
SHA_RE = re.compile(r"[0-9a-f]{40}")
NOT_FOUND = "No published release named"
MAX_REC_BYTES = 1024 * 1024
MAX_GO_BYTES = 4096
WRITE_STEPS = ("tag", "draft", "assets", "publish")


class Unreadable(Exception):
    """The whole file cannot be trusted (NaN or Infinity, nesting too deep): NOT CHECKED, never guessed."""


def _const(name):
    raise Unreadable("holds %s" % name)


def load_json(text):
    """json.loads refusing NaN and Infinity; nesting over MAX_DEPTH is Unreadable (one linear pass, no regex)."""
    depth, instr, esc = 0, False, False
    for c in text:
        if instr:
            instr, esc = c != '"' or esc, c == "\\" and not esc
        elif c in '"[{]}':
            instr = c == '"'
            depth += (c in "[{") - (c in "]}")
            if depth > MAX_DEPTH:
                raise Unreadable("is too deeply nested")
    try:
        return json.loads(text, parse_constant=_const)
    except RecursionError:
        raise Unreadable("is too deeply nested")


def clean(text, limit=DETAIL_MAX):
    """Control characters and newlines become a space; at most `limit` characters."""
    text = str(text).encode("utf-8", "backslashreplace").decode("utf-8")      # a lone surrogate prints as \\udXXX, never raises
    return "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in text)[:limit]


def valid_tag(tag):
    return isinstance(tag, str) and len(tag) <= 64 and TAG_RE.fullmatch(tag) is not None


def parse_send(text):
    """-> {"items", "bad": [(line, why)], "not_mine", "kinds"}. Pure. Bad: not json, not an object, no known kind, bad or missing tag (an alert needs none). `blocked` is ignored; a request line is kept and counted not mine."""
    items, bad, kinds = [], [], {}
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            v = load_json(line)
        except ValueError:
            bad.append((n, "not json"))
            continue
        if not isinstance(v, dict):
            bad.append((n, "not an object"))
        elif v.get("kind") not in KINDS:
            bad.append((n, "no known kind"))
        elif "tag" in v and not valid_tag(v["tag"]):
            bad.append((n, "bad tag"))
        elif "tag" not in v and v["kind"] != "alert":
            bad.append((n, "no tag"))
        else:
            items.append(v)
            kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
    return {"items": items, "bad": bad, "not_mine": kinds.get("request", 0), "kinds": {k: kinds[k] for k in sorted(kinds)}}


def cut_ok(cut, tag):
    """Step 2 -> (result, detail): the cut file names this tag, ubuntu is pass and it is not published yet."""
    if not isinstance(cut, dict):
        return "not checked", "the cut file was not read"
    if cut.get("tag") != tag:
        return "fail", clean("cut.json tag is %s, not %s" % (cut.get("tag"), tag))
    if cut.get("ubuntu") != "pass":
        return "fail", clean("ubuntu is %s" % (cut.get("ubuntu"),))
    if cut.get("published") is True:
        return "fail", "cut.json says published"
    return "ok", "cut.json tag %s ubuntu pass" % tag


def step_release(reader, tag):
    """Step 3: ONE reader call. -> (result, detail, state) with state absent|draft|published|None."""
    try:
        rl = reader("release.list", "", dict(READ_PAYLOAD))
    except Exception as e:      # noqa: BLE001  (a reader that raises is not checked, never a traceback)
        return "not checked", "release.list raised %s" % type(e).__name__, None
    rows = rl.get("releases") if isinstance(rl, dict) else None
    count = rl.get("count") if isinstance(rl, dict) else None
    if (rl.get("complete") if isinstance(rl, dict) else None) is not True or not isinstance(rows, list) or not isinstance(count, int) or isinstance(count, bool) or count < len(rows) or not all(isinstance(r, dict) for r in rows):
        return "not checked", "release.list was not read or is not complete", None
    mine = [r for r in rows if r.get("tag_name") == tag]
    if not mine:
        return "ok", "no release yet", "absent"
    if len(mine) > 1:
        return "not checked", "two releases for this tag", None
    if mine[0].get("draft") is True:
        return "ok", "draft found", "draft"
    return "fail", "already published", "published"


def step_assets(assets, tag):
    """Step 4: ONE assets(tag) call returning (exit code, printed text). 0 ok, 1 fail with the printed lines kept, anything else not checked."""
    try:
        code, text = assets(tag)
    except Exception as e:      # noqa: BLE001
        return "not checked", "the assets check raised %s" % type(e).__name__
    if code == 0:
        return "ok", "the draft's assets pass"
    if code == 1:
        return "fail", clean(" | ".join(ln for ln in str(text).splitlines() if ln.strip()))
    return "not checked", clean("the assets check did not read (exit %s)" % (code,))


def step_macos(cut, tag, filings):
    """Step 5: cut macos pass, or a filing line for the tag (macOS never blocks; the filing is listed, never executed)."""
    val = cut.get("macos") if isinstance(cut, dict) else None
    if val == "pass":
        return "ok", "macos pass"
    f = filings.get(tag)
    if f is None:
        return "fail", clean("macos %s but no filing line" % (val,))
    return "ok", clean("macos %s, filing listed: board Release \"%s\", ledger release %s" % (val, f.get("board_release"), f.get("release")))


def plan(items, cut, release=None, assets=None, on_step=None):
    """Run the six steps for each distinct publish tag; the first step not ok stops that tag (rest `skipped`), the next tag still runs.
    release(tag) -> (result, detail, state), assets(tag) -> (result, detail), None = not checked. Step 4 runs only for a draft, else `skipped` (no stop).
    on_step(record) runs after each step, skipped too; its exceptions propagate. -> [{tag, step, name, result, detail}]."""
    tags = list(dict.fromkeys(it["tag"] for it in items if it["kind"] == "publish"))
    filings = {}
    for it in (i for i in items if i["kind"] == "filing"):
        filings.setdefault(it["tag"], it)
    out = []

    def emit(tag, n, result, detail):
        rec = {"tag": tag, "step": n, "name": STEPS[n - 1], "result": result, "detail": detail}
        out.append(rec)
        if on_step is not None:
            on_step(rec)
        return rec
    for tag in tags:
        stop, state = None, None
        for n in range(1, 7):
            if stop is not None:
                emit(tag, n, "skipped", "skipped by step %d" % stop)
                continue
            if n == 1:
                r = ("ok", "publish request for %s" % tag)
            elif n == 2:
                r = cut_ok(cut, tag)
            elif n == 3:
                r3 = release(tag) if release else ("not checked", "no reader", None)
                r, state = r3[:2], r3[2]
            elif n == 4:
                if state != "draft":
                    emit(tag, n, "skipped", "no draft in the release list")
                    continue
                r = assets(tag) if assets else ("not checked", "no assets check")
            elif n == 5:
                r = step_macos(cut, tag, filings)
            else:
                r = ("held", HELD)
            emit(tag, n, r[0], r[1])
            if r[0] in ("fail", "not checked"):
                stop = n
    return out


def step_line(rec):
    """`release-exec <tag> step <n> <name> <result>`, then `: <detail>` when there is one."""
    if rec.get("raw"):
        return rec["raw"]
    s = "release-exec %s step %d %s %s" % (rec["tag"], rec["step"], rec["name"], rec["result"])
    return s + (": " + clean(rec["detail"]) if rec.get("detail") else "")


def alert_line(item):
    """`release-exec alert <reason>: <text>`, control characters replaced by a space, at most 300 characters in all of the text. Printed, never sent."""
    return "release-exec alert %s: %s" % (clean(item.get("reason"), 80), clean(item.get("text")))


def by_hand(tag, draft_id):
    return "by hand: the release owner reads the draft check, then publishes draft %s of %s" % (draft_id if draft_id else "(id not stored)", tag)


def draft_body(tag, sha):
    return "Release %s. Full release. Built from the merged main sha %s. Assets are checked by check_release_assets.py before publish." % (tag, sha[:12])


def step_key(step, tag, sha=None, ref=None):
    """The queue key of one write: the same call has the same key, so Dum-E de-duplicates a retry."""
    if step == "tag":
        return "release_exec:tag:%s:%s" % (tag, sha[:12])
    if step == "draft":
        return "release_exec:draft:%s" % tag
    return "release_exec:draft_delete:%s:%s" % (tag, ref)


def _small_file(path, limit):
    """-> text of a regular, non-symlink file of at most `limit` bytes, else None. Never opens a FIFO or a symlink."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return None
        with open(path, "rb") as f:
            return f.read(limit + 1).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def cut_record(path, tag):
    """The 40-hex sha of the cut record last_cut.json for this tag, else None (missing, another version, short sha, not a regular file)."""
    text = _small_file(path, MAX_REC_BYTES)
    if text is None:
        return None
    try:
        rec = load_json(text)
    except (Unreadable, ValueError):
        return None
    if not isinstance(rec, dict) or not valid_tag(tag) or rec.get("version") != tag[1:]:
        return None
    sha = rec.get("sha")
    return sha if isinstance(sha, str) and SHA_RE.fullmatch(sha) else None


def go_ok(path, tag, sha):
    """The go file holds exactly one line `<tag> <sha40>` equal to the tag and the cut record sha."""
    text = _small_file(path, MAX_GO_BYTES)
    return text is not None and sha is not None and text.rstrip("\n") == "%s %s" % (tag, sha) and text.count("\n") <= 1


def reply_ok(reply):
    return isinstance(reply, dict) and reply.get("status") in ("done", "noop")


def dangling(events, tag, name):
    """True when the last logged event of this write is an intent with no result (a tag write also when its result was not ok)."""
    last = [e for e in events if e.get("tag") == tag and e.get("name") == name and e.get("result") in ("intent", "result")]
    if not last:
        return False
    e = last[-1]
    return e["result"] == "intent" or (name == "tag" and e.get("status") not in ("done", "noop"))


def do_write(step, tag, payload, key, io, ref=None):
    """ONE write: intent line, the call, result line. -> (result, detail, reply). A step with no op name is refused and sends nothing.
    A writer that raises (Exception only) is `not checked`. A log that cannot be written raises before the call."""
    op = OPS.get(step)
    if op is None or op not in ALLOWED_OPS:
        return "held", "REFUSED: the op for %s has no name" % step, None
    io.log({"tag": tag, "step": 0, "name": step, "result": "intent", "detail": "key %s" % key, "key": key})
    try:
        reply = io.writer(op, payload, key)
    except Exception as e:      # noqa: BLE001
        io.log({"tag": tag, "step": 0, "name": step, "result": "result", "detail": "writer raised %s" % type(e).__name__, "key": key, "status": "raised"})
        return "not checked", "the writer raised %s" % type(e).__name__, None
    status = reply.get("status") if isinstance(reply, dict) else None
    io.log({"tag": tag, "step": 0, "name": step, "result": "result", "detail": "status %s" % clean(status, 40), "key": key, "status": clean(status, 40)})
    return ("ok" if reply_ok(reply) else "not checked"), "Dum-E answered %s" % clean(status, 40), reply


def _draft_id(reply):
    d = reply.get("detail") if isinstance(reply, dict) else None
    v = d.get("id") if isinstance(d, dict) else None
    return str(v) if (isinstance(v, (int, str)) and not isinstance(v, bool) and str(v).strip()) else None


def write_steps(tag, prior, sha, go, st, io, on_step):
    """The write steps of one tag after steps 1-3 were ok: tag, draft, assets, then publish (always refused, last). First step not ok stops the tag.
    prior = {"state": "absent"|"draft", "assets": plan record of step 4 or None}; sha = cut_record sha or None; go = go file matches; st = state dict (changed here);
    io: writer(op, payload, key), assets(tag) -> (exit code, text), log(rec), save(st) -> bool, events (list). on_step(rec) per step, skipped too."""
    stop, fresh = False, False

    def emit(n, name, result, detail, raw=None):
        on_step({"tag": tag, "step": n, "name": name, "result": result, "detail": detail, "raw": raw})
        return result

    def landed(name, n):
        key = "%s:%s" % (tag, name)
        return key in st and emit(n, name, "ok", "done earlier")

    def saved(name, ref):
        st["%s:%s" % (tag, name)] = {"at": io.now, "ref": ref}
        if not io.save(st):
            emit(8, name, "not checked", STATE_LOST, "NOT CHECKED: " + STATE_LOST)
            return False
        return True
    if dangling(io.events, tag, "draft"):
        emit(8, "draft", "not checked", "", "NOT CHECKED: draft of %s may have landed, read first" % tag)
    if landed("tag", 7):
        pass
    elif prior["state"] == "draft":
        emit(7, "tag", "skipped", "a draft exists")
    elif dangling(io.events, tag, "tag"):
        stop = True
        emit(7, "tag", "not checked", "", "NOT CHECKED: tag of %s may have landed, read first" % tag)
    elif sha is None:
        stop = True
        emit(7, "tag", "not checked", "no cut record for %s" % tag)
    elif not go:
        stop = True
        emit(7, "tag", "held", GO_BAD)
    else:
        r, d, reply = do_write("tag", tag, {"ref": "refs/tags/%s" % tag, "sha": sha}, step_key("tag", tag, sha), io)
        if r == "not checked" and isinstance(reply, dict) and reply.get("status") == "conflict":
            d = "tag %s exists: the release owner reads its sha by hand" % tag
        stop = r != "ok" or not saved("tag", sha[:12])
        if r == "ok":
            emit(7, "tag", "ok", "tag written")
        else:
            emit(7, "tag", r, d)
    if stop:
        emit(8, "draft", "skipped", "skipped by step 7")
    elif landed("draft", 8):
        pass
    elif prior["state"] == "draft":
        emit(8, "draft", "skipped", "a draft exists")
    elif sha is None:
        stop = True
        emit(8, "draft", "not checked", "no cut record for %s" % tag)
    elif not go:
        stop = True
        emit(8, "draft", "held", GO_BAD)
    else:
        try:
            code, text = io.assets(tag)
        except Exception as e:      # noqa: BLE001
            code, text = None, type(e).__name__
        if code == 0 or (code == 1 and NOT_FOUND not in str(text)):
            emit(8, "draft", "ok", "a release for the tag exists, no write")
        elif code != 1:
            stop = True
            emit(8, "draft", "not checked", clean("the draft read did not answer (%s)" % (code if code is not None else text)))
        else:
            r, d, reply = do_write("draft", tag, {"tag": tag, "name": tag, "body": draft_body(tag, sha), "draft": True, "prerelease": False}, step_key("draft", tag), io)
            did = _draft_id(reply) if r == "ok" else None
            if r == "ok" and did is None:
                r, d = "not checked", "the reply has no draft id"
            stop = r != "ok" or not saved("draft", did)
            fresh = r == "ok"
            if r == "ok":
                emit(8, "draft", "ok", "draft %s written" % did)
            else:
                emit(8, "draft", r, d)
    if stop:
        emit(9, "assets", "skipped", "skipped by an earlier step")
    elif fresh:
        emit(9, "assets", "skipped", "draft written in this run, read next run")
    else:
        rec = prior.get("assets")
        r = (rec["result"], rec["detail"]) if rec else step_assets(io.assets, tag)
        stop = r[0] != "ok"
        emit(9, "assets", r[0], r[1])
    # 10 publish: always refused, with or without a go file
    ent = st.get("%s:draft" % tag)
    emit(10, "publish", "held", REFUSE)
    on_step({"tag": tag, "step": 10, "name": "publish", "result": "info", "detail": "", "raw": by_hand(tag, ent.get("ref") if isinstance(ent, dict) else None)})


def delete_draft(tag, sha, go, st, io, on_step):
    """--delete-draft: ONE delete_draft, only for a draft this tool made (its id is in the state file) and only with a matching go file. -> result."""
    def emit(result, detail, raw=None):
        on_step({"tag": tag, "step": 8, "name": "draft_delete", "result": result, "detail": detail, "raw": raw})
        return result
    ent = st.get("%s:draft" % tag)
    ref = ent.get("ref") if isinstance(ent, dict) else None
    if dangling(io.events, tag, "draft_delete"):
        return emit("not checked", "", "NOT CHECKED: draft_delete of %s may have landed, read first" % tag)
    if sha is None:
        return emit("not checked", "no cut record for %s" % tag)
    if not go:
        return emit("held", GO_BAD)
    if not ref:
        return emit("held", "no draft of this tool is stored for %s" % tag)
    state = io.release_state(tag)
    if state != "absent" and state != "draft":
        return emit("not checked", "release.list did not show a draft for %s" % tag)
    r, d, _ = do_write("draft_delete", tag, {"tag": tag, "id": ref}, step_key("draft_delete", tag, ref=ref), io)
    if r == "ok":
        del st["%s:draft" % tag]
        if not io.save(st):
            return emit("not checked", STATE_LOST, "NOT CHECKED: " + STATE_LOST)
        return emit("ok", "draft %s deleted" % ref)
    return emit(r, d)
