"""Row NEW-N10a (G11): the pure part of tools/release_exec.py, no I/O (reader and assets check are passed in). DRY ONLY: the publish step is always `held`; a fact not read is `not checked`."""
import json
import re

KINDS = ("publish", "filing", "alert", "request")
STEPS = ("request", "cut", "release", "assets", "macos", "publish")
TAG_RE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
READ_PAYLOAD = {"n": 200, "max_pages": 5}
HELD = "held for the release owner (row NEW-N10b)"
DETAIL_MAX, MAX_DEPTH = 300, 64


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
    s = "release-exec %s step %d %s %s" % (rec["tag"], rec["step"], rec["name"], rec["result"])
    return s + (": " + clean(rec["detail"]) if rec.get("detail") else "")


def alert_line(item):
    """`release-exec alert <reason>: <text>`, control characters replaced by a space, at most 300 characters in all of the text. Printed, never sent."""
    return "release-exec alert %s: %s" % (clean(item.get("reason"), 80), clean(item.get("text")))
