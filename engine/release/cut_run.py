"""Release cut run (P8 slice 2): carry out a cut plan (cut_plan.py) step by step, check the merge by done_check, and decide which rows are Released.
Steps are injected (an object with tag, mac_zip, draft, check_assets, publish), so this file makes no GitHub call, no git push, no macOS build and no real publish:
the release workflow (in the clark repository) supplies the real steps. Every step is logged as pass / fail / not run / not checked.

run_cut(plan, steps): tag the sha, build the Mac zip (never blocks), draft the release with the assets, run the asset check on the draft, publish as a FULL release
(never a pre-release) only when the asset check exits 0. A step that raises stops the run as "not checked" and nothing is published. -> {"published", "log", "mac_ticket"}.
merge_done_check(ticket, merge_sha, run): done_check at MERGED, exit 0 pass, 3 not checked (never a pass), any other exit fails: -> MERGE_DONE_CHECK_FAILED event.
release_events(rows, tag_sha, is_ancestor): per row `git merge-base --is-ancestor <merge_sha> <tag>`: inside the tag -> RELEASE_CHECK_PASSED (the engine makes it Released, or
Released with done-check failed and a P0 ticket when the merge done check failed), not inside -> RELEASE_CHECK_FAILED (stays Merged, listed).

LIMIT: a tag step that raises after the tag was pushed logs "not checked"; a retry must find the tag already there (the tag step of the workflow's hands must accept an existing tag on the same sha and refuse one on another sha: not built here).
Stubs only in the tests; the exit-code meaning of tower/done_check.py (0 / 3 / other) is read from its docstring, not run against a real merge commit."""


def _log(log, step, result, why=""):
    log.append({"step": step, "result": result, "why": why})


def exit_code(x):
    """A real exit code is an int and not a bool (False == 0 would read as a pass). Anything else is None: the answer is not an exit code."""
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def mac_ticket_for_run(plan, log, published):
    """The Mac ticket from what the run did (not from the snapshot before it): None unless the zip step is "not run"; its text says published yes or no."""
    step = next((e for e in log if e["step"] == "mac_zip"), None)
    if step is None or step["result"] != "not run":
        return None                                          # the zip passed, or the run never reached the zip step
    held = plan.get("mac_ticket")
    if published and held and step.get("why") == "no Mac zip was built":
        return held                                          # the zip step simply built nothing: the snapshot's text already says "published without the zip"
    tag, why = plan["tag"], step.get("why") or "the Mac zip step did not run"
    zip_name = "clark-%s-mac.zip" % tag.lstrip("v")
    first = ("Release %s was published without %s" % (tag, zip_name)) if published else \
            ("Release %s was not published and no Mac zip was built (%s)" % (tag, zip_name))
    return {"release": "Tech Debt - Priority", "ledger_release": "none", "title": "Mac zip not built for %s: not run" % tag,
            "body": "%s: %s. The Mac zip was not built and the Mac checks were not run. Mac never blocks a release; build and check it by hand." % (first, why)}


def run_cut(plan, steps):
    out = _run_cut(plan, steps)
    if plan.get("cut"):
        out["mac_ticket"] = mac_ticket_for_run(plan, out["log"], out["published"])
    return out


def _run_cut(plan, steps):
    log = []
    out = {"published": False, "log": log, "mac_ticket": plan.get("mac_ticket")}
    if not plan.get("cut"):
        return out
    tag = plan["tag"]
    assets = []
    try:
        steps.tag(plan["sha"], tag)
    except Exception as e:
        _log(log, "tag", "not checked", "%s: %s" % (type(e).__name__, e))
        return out
    _log(log, "tag", "pass")
    try:                                                    # the Mac never blocks: no zip, or a step that raised, is "not run"
        zip_name = steps.mac_zip(tag)
    except Exception as e:
        zip_name = None
        _log(log, "mac_zip", "not run", "%s: %s" % (type(e).__name__, e))
    else:
        if zip_name:
            assets.append(zip_name)
            _log(log, "mac_zip", "pass")
        else:
            _log(log, "mac_zip", "not run", "no Mac zip was built")
    try:
        steps.draft(tag, assets)
    except Exception as e:
        _log(log, "draft", "not checked", "%s: %s" % (type(e).__name__, e))
        return out
    _log(log, "draft", "pass")
    try:
        code = steps.check_assets(tag)
    except Exception as e:
        _log(log, "check_assets", "not checked", "%s: %s" % (type(e).__name__, e))
        return out
    code = exit_code(code)
    if code is None:
        _log(log, "check_assets", "not checked", "the asset check gave no exit code: nothing is published")
        return out
    if code != 0:
        _log(log, "check_assets", "fail", "exit %s: the draft stays, nothing is published" % code)
        return out
    _log(log, "check_assets", "pass")
    try:
        steps.publish(tag, prerelease=False)
    except Exception as e:
        _log(log, "publish", "not checked", "%s: %s" % (type(e).__name__, e))
        return out
    _log(log, "publish", "pass")
    out["published"] = True
    return out


def merge_done_check(ticket, merge_sha, run):
    """done_check on the merge commit. run(merge_sha) -> exit code. -> {"result": pass|fail|not checked, "event": engine event or None}."""
    try:
        code = exit_code(run(merge_sha))
    except Exception:
        return {"result": "not checked", "event": None}
    if code is None:
        return {"result": "not checked", "event": None}
    if code == 0:
        return {"result": "pass", "event": None}
    if code == 3:
        return {"result": "not checked", "event": None}
    return {"result": "fail", "event": {"type": "MERGE_DONE_CHECK_FAILED", "ticket": ticket, "merge_sha": merge_sha}}


def release_events(rows, tag_sha, is_ancestor):
    """rows: [{"ticket", "merge_sha"}] -> one engine event per row. A git error from is_ancestor propagates: not checked is never a pass."""
    out = []
    for r in rows:
        ok = is_ancestor(r["merge_sha"], tag_sha)
        out.append({"type": "RELEASE_CHECK_PASSED" if ok else "RELEASE_CHECK_FAILED", "ticket": r["ticket"], "merge_sha": r["merge_sha"], "tag_sha": tag_sha})
    return out
