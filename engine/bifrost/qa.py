"""W5-3, QA (design v2.0, "Stage 3: QA"). Scripts only: nothing here asks a model, runs a check or writes the ledger. Computed size and risk at QA entry, which checks the
ticket needs, the newest result per check per head, and the verdict (QA_PASSED only when every required check passed on the same head).
Written without RISK_RAISED and without a Mac check (plan W5-3: the row is met by not writing them). If the computed size or risk is higher than the ticket declared,
the read and the by-eye become required; no event is made for that. Mac is a release-stage note, not a QA check.

Checks: test_honesty, scope and ci block every ticket; read is required for M or L tickets or any risk other than "none" (declared or computed); by_eye when the
risk says visible UI (declared or computed). QA_FAILED when a required check failed on the head; None while one is owed.
LIMIT: the size bands (399 and 800 changed lines) and the path words are the 27-11 ruling carried over as constants; the caller reads the lines and paths from git
and maps CI results to the check "ci"; a head that is not a full sha has no verdict."""
import re
from datetime import datetime

ALWAYS = ("test_honesty", "scope", "ci")
SIZES = ("S", "M", "L")
RISKS = ("none", "visible UI", "data", "security")
BAND_S, BAND_M = 399, 800
UI = {"html", "css", "js", "jsx", "tsx", "vue", "svelte", "htm", "scss"}
DATA = {"ledger", "db"}
SECURITY = {"auth", "secrets", "oauth", "password"}
SHA = re.compile(r"[0-9a-f]{40}\Z")


def computed(lines, paths):
    """Size from the changed lines, risk from the paths touched (whole parts of the path, so feedback.py is not "db"). -> {"size", "lines", "risk": [kinds]}."""
    if not isinstance(lines, int) or isinstance(lines, bool) or lines < 0 or paths is None:
        raise ValueError("not checked: the changed lines or the paths were not read")
    size = "S" if lines <= BAND_S else "M" if lines <= BAND_M else "L"
    risk = set()
    for p in paths:
        parts = [t for t in re.split(r"[/._-]", str(p).lower()) if t]
        if "." in str(p) and parts and parts[-1] in UI:
            risk.add("visible UI")
        if set(parts) & DATA:
            risk.add("data")
        if set(parts) & SECURITY:
            risk.add("security")
    return {"size": size, "lines": lines, "risk": sorted(risk)}


def required(declared, comp):
    """declared {"size", "risk"}, comp = computed(). The rules use the higher of the two. -> {check: bool} for every check."""
    if declared.get("size") not in SIZES or declared.get("risk") not in RISKS:
        raise ValueError(f"the ticket declares no size or risk from the lists: {declared.get('size')!r}, {declared.get('risk')!r}")
    said = [] if declared["risk"] == "none" else [declared["risk"]]
    size = max(declared["size"], comp["size"], key=SIZES.index)
    risk = set(said) | set(comp["risk"])
    raised = SIZES.index(comp["size"]) > SIZES.index(declared["size"]) or bool(set(comp["risk"]) - set(said))
    return {"test_honesty": True, "scope": True, "ci": True, "read": raised or size != "S" or bool(risk), "by_eye": raised or "visible UI" in risk}


def _when(r):
    at = r.get("finished_at")
    try:
        at = datetime.fromisoformat(at).timestamp() if isinstance(at, str) else float(at)
    except (TypeError, ValueError, OverflowError):
        at = float("-inf")
    if at != at or at == float("inf"):
        at = float("-inf")
    run = r.get("run_id")
    try:
        run = -1 if isinstance(run, bool) else int(run)
    except (TypeError, ValueError):
        run = -1
    return (at, run)


def latest(results):
    """Check result lines {check, head, result, run_id, finished_at} -> {head: {check: result}}: the newest line of a check on a head wins, so a late result of an
    older run never overwrites a rerun."""
    best = {}
    for r in results:
        key = (r.get("head"), r.get("check"))
        if key not in best or _when(r) > _when(best[key]):
            best[key] = r
    out = {}
    for (head, check), r in best.items():
        out.setdefault(head, {})[check] = r.get("result")
    return out


def verdict(need, by_head, head):
    """-> None when `need` is not a dict or does not require test_honesty, scope and ci (they block every ticket); "QA_FAILED" when a required check failed on this head, "QA_PASSED" when every required check passed on it, None while one is owed (or the head is no full sha)."""
    if not isinstance(head, str) or not SHA.match(head):
        return None
    if not isinstance(need, dict) or any(need.get(c) is not True for c in ALWAYS):
        return None      # a verdict made from nothing is never a pass: test_honesty, scope and ci are always required
    mine = by_head.get(head) or {}
    must = [c for c in ("test_honesty", "scope", "ci", "read", "by_eye") if need.get(c)]
    if any(mine.get(c) == "fail" for c in must):
        return "QA_FAILED"
    return "QA_PASSED" if all(mine.get(c) == "pass" for c in must) else None
