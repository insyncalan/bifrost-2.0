"""A1 diagnosis helper (read-only on the live files: works on a COPY it makes). Usage, from the bifrost-2.0 clone at main + #217:
  python3 a1-diag.py --src ~/bifrost-shadow --keeper-rows KEEPER.json --tickets 1712,1720,1734 [--engine ~/bifrost-2.0/engine]
It copies the files in --src to a temp dir, prints for each ticket the ledger row and its last event_log rows and the inbox status counts BEFORE,
runs one `bifrost.hourly ... --feed` on the copy, prints the same AFTER (the stage, new events, inbox), then the shadow lines for those tickets.
Prints no ledger file content beyond these few fields. Nothing is written to the --src files."""
import argparse, glob, json, os, shutil, sqlite3, subprocess, sys, tempfile

ap = argparse.ArgumentParser()
ap.add_argument("--src", required=True)
ap.add_argument("--keeper-rows", required=True)
ap.add_argument("--tickets", required=True)
ap.add_argument("--engine", default=os.path.expanduser("~/bifrost-2.0/engine"))
a = ap.parse_args()
tk = a.tickets.split(",")
tmp = tempfile.mkdtemp(prefix="a1diag-")
for f in glob.glob(os.path.join(os.path.expanduser(a.src), "*")):
    if os.path.isfile(f):
        shutil.copy2(f, tmp)
print("copy in", tmp, sorted(os.listdir(tmp)))
db = os.path.join(tmp, "ledger.db")


def show(tag):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    print("==", tag)
    print("tables:", [r[0] for r in con.execute("select name from sqlite_master where type='table'")])
    for t in tk:
        for r in con.execute("select ticket, seq, stage, sub_state from ticket_state where ticket=?", (t,)):
            print("ticket_state", dict(r))
        cols = [c[1] for c in con.execute("pragma table_info(event_log)")]
        want = [c for c in ("seq", "ticket", "type", "event_id", "ts", "source") if c in cols]
        for r in con.execute("select %s from event_log where ticket=? order by 1 desc limit 3" % ",".join(want), (t,)):
            print("  event_log", tuple(r))
    try:
        print("inbox by status:", [tuple(r) for r in con.execute("select status,count(*) from inbox group by 1")])
    except Exception as e:
        print("inbox:", e)
    con.close()


show("BEFORE run 1")
cmd = [sys.executable, "-m", "bifrost.hourly", "--ledger", db, "--drift-log", os.path.join(tmp, "drift.jsonl"),
       "--shadow", os.path.join(tmp, "shadow.jsonl"), "--state", os.path.join(tmp, "state.json"),
       "--keeper-rows", os.path.expanduser(a.keeper_rows), "--feed"]
r = subprocess.run(cmd, cwd=a.engine, capture_output=True, text=True)
print("run 1 exit", r.returncode, "\n", r.stdout[-1500:], r.stderr[-800:])
show("AFTER run 1")
for l in open(os.path.join(tmp, "drift.jsonl")):
    d = json.loads(l)
    if str(d.get("ticket")) in tk:
        print("drift", {k: d.get(k) for k in ("ticket", "kind", "field", "shadow", "keeper", "explained", "reason", "hour")})
