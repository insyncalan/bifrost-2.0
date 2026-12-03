"""Row 2062 (G11): the merge done-check gate. PURE: no clock, no GitHub, no tower call; the caller hands in verdict_of(envelope), a seam like facts_of (wiring it to engine/tower/done_check.py is a later row).
The verdict is the tool's last-line text: "Closes allowed" passes, "Part of only" fails. Anything else (None, NOT_CHECKED, an exit code, a raise) is NOT CHECKED: nothing is written for that merge.
A pass writes the merge envelope as it is. A fail writes ONE MERGE_DONE_CHECK_FAILED envelope (source_id pr:N:done_check_failed:<sha>) and no merge envelope; `done` holds the source_ids already written, so a second run gives nothing."""
PASS_WORDS = "Closes allowed"
FAIL_WORDS = "Part of only"
ROLE = "Engine"


class GateNotChecked(RuntimeError):
    pass


def failed_envelope(env):
    """The MERGE_DONE_CHECK_FAILED envelope of a merge envelope: the same ticket, pr, sha and time."""
    ev = env["event"]
    sid = "pr:%s:done_check_failed:%s" % (ev.get("pr"), ev.get("sha"))
    body = {"type": "MERGE_DONE_CHECK_FAILED", "result": "fail", "head": None, "evidence": {"pr": ev.get("pr"), "sha": ev.get("sha")}, "pr": ev.get("pr"), "sha": ev.get("sha")}
    return {"ticket": env["ticket"], "source": "merge-done-check", "source_id": sid, "event": body, "actor": "engine", "role": ROLE, "ts": env["ts"]}


def judge(env, verdict_of):
    """-> "pass" | "fail"; raises GateNotChecked("NOT CHECKED: ...") when the verdict cannot be read."""
    who = "ticket %s pr %s" % (env.get("ticket"), (env.get("event") or {}).get("pr"))
    if verdict_of is None:
        raise GateNotChecked("NOT CHECKED: %s: no done-check seam was given, nothing written" % who)
    try:
        v = verdict_of(env)
    except Exception as e:
        raise GateNotChecked("NOT CHECKED: %s: the done-check was not read (%s: %s)" % (who, type(e).__name__, e))
    if isinstance(v, tuple) and len(v) == 2:
        v, head = v
        merged = (env.get("event") or {}).get("sha")
        if not isinstance(head, str) or head != merged:
            raise GateNotChecked("NOT CHECKED: %s: the done-check was for head %.8s, the merge is %.8s, nothing written" % (who, head, merged))
    else:
        raise GateNotChecked("NOT CHECKED: %s: the done-check gave no head to compare" % who)
    if not isinstance(v, str) or "NOT_CHECKED" in v or "NOT CHECKED" in v:
        raise GateNotChecked("NOT CHECKED: %s: the done-check gave no verdict" % who)
    last = v.strip().splitlines()[-1].strip() if v.strip() else ""
    if last.startswith(PASS_WORDS):
        return "pass"
    if last.startswith(FAIL_WORDS):
        return "fail"
    raise GateNotChecked("NOT CHECKED: %s: the done-check gave no verdict" % who)


def gated_writer(write, verdict_of, done, write_failed=None):
    """A writer for _drive: a pass goes to write(env); a fail writes the failed envelope to write_failed (default write) once and reports applied False; not checked raises."""
    def w(env):
        if judge(env, verdict_of) == "pass":
            return write(env)
        f = failed_envelope(env)
        if f["source_id"] in done:
            return {"applied": False, "notes": ["done-check failed event already written"]}
        out = write_failed if write_failed is not None else write
        if out is None:
            raise GateNotChecked("NOT CHECKED: ticket %s: the done-check failed and no writer for the failed event was given, the merge is held" % env.get("ticket"))
        out(f)
        done.add(f["source_id"])
        return {"applied": False, "notes": ["done-check failed event written"]}
    return w


def gate(envs, verdict_of, write, done=None):
    """Run the gate over merge envelopes. -> {"events": [envelope written], "not_checked": [line]}."""
    done = done if done is not None else set()
    rep = {"events": [], "not_checked": []}

    def keep(env):
        rep["events"].append(env)
        return write(env)
    for env in envs:
        try:
            if judge(env, verdict_of) == "pass":
                keep(env)
                continue
            f = failed_envelope(env)
            if f["source_id"] not in done:
                keep(f)
                done.add(f["source_id"])
        except GateNotChecked as e:
            rep["not_checked"].append(str(e))
    return rep
