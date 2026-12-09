# clark-plan #2124: heartbeat watches every lead listener (Cap, Hawkeye, Stark, Parker).
import ast, json, os, subprocess, time
SRC = os.path.expanduser("~/wo/heartbeat.py")
_tree = ast.parse(open(SRC).read())
ns = {"json": json, "os": os, "subprocess": subprocess, "time": time, "H": os.path.expanduser("~")}
for n in _tree.body:
    if isinstance(n, ast.FunctionDef) and n.name in ("listener_word", "parse_show", "listener_probe", "track"):
        exec(compile(ast.Module([n], []), "hb", "exec"), ns)
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "LISTENERS":
        exec(compile(ast.Module([n], []), "hb", "exec"), ns)
LISTENERS, listener_word, parse_show, track = ns["LISTENERS"], ns["listener_word"], ns["parse_show"], ns["track"]
def lines(probe):   # what heartbeat builds for each lead: (name, state, detail) from a probe answer {lead: (load, active)}
    out = []
    for name, lead, ip in LISTENERS:
        st, wd = listener_word(*probe.get(lead, (None, None))); out.append((name + " listener", st, wd))
    return out
ALL_OK = {l: ("loaded", "active") for _, l, _ in LISTENERS}

def test_every_lead_and_reader_has_a_listener_line():
    got = [n for n, _, _ in lines(ALL_OK)]
    assert got == ["Cap listener", "Hawkeye listener", "Stark listener", "Parker listener"]
    assert all(wd == "ok" for _, _, wd in lines(ALL_OK))
    assert 'add(_n + " listener"' in open(SRC).read()   # the loop that emits them is in the script

def test_a_stopped_listener_shows_down():
    p = dict(ALL_OK); p["stark"] = ("loaded", "inactive")
    d = {n: (s, w) for n, s, w in lines(p)}
    assert d["Stark listener"] == ("down", "down") and d["Cap listener"] == ("ok", "ok")
    assert parse_show("LoadState=loaded\nActiveState=failed\n") == ("loaded", "failed")
    assert listener_word("loaded", "failed")[0] == "down"

def test_a_lead_with_no_unit_shows_no_listener():
    p = dict(ALL_OK); p["parker"] = ("not-found", "inactive")
    d = {n: (s, w) for n, s, w in lines(p)}
    assert d["Parker listener"][1] == "no listener" and d["Parker listener"][0] != "ok"
    assert sum(1 for _, s, _ in lines(p) if s == "ok") == 3          # the missing one is not counted ok
    for unchecked in ((None, None), ("loaded", None), (None, "active")):   # ssh failed: never ok
        assert listener_word(*unchecked) == ("warn", "not checked")

def test_a_listener_down_three_minutes_escalates_once():
    item = [{"name": "Cap listener", "state": "down", "detail": "down"}]
    prev = {}; told = []
    for minute in range(6):
        prev, tell, _ = track(item, prev, 1000 + 60 * minute); told.append(len(tell))
    assert told == [0, 0, 1, 0, 0, 0]                                # once, after 3 runs, no repeats
    up = [{"name": "Cap listener", "state": "ok", "detail": "ok"}]
    prev, tell, _ = track(up, prev, 2000); assert tell == []
    told = []
    for minute in range(4):                                          # a new incident tells again, once
        prev, tell, _ = track(item, prev, 3000 + 60 * minute); told.append(len(tell))
    assert told == [0, 0, 1, 0]

def test_a_unit_file_exists_for_each_lead_and_reader():
    # The units live on the lead boxes (wo-sub-<lead>.service), not the tower; heartbeat must ask for exactly those names.
    assert [(n, l) for n, l, _ in LISTENERS] == [("Cap", "cap"), ("Hawkeye", "hawkeye"), ("Stark", "stark"), ("Parker", "parker")]
    assert '"systemctl show -p LoadState -p ActiveState wo-sub-" + lead' in open(SRC).read()
    # live unit check is in the report (ssh to the four boxes), not here: a unit test must not need the network.
