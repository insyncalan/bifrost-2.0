# P10 D8 runbook: views_build.py on the tower (live run, NOT run from a build box)

Status: written, not run. Whether a job calls this on the tower is NOT CHECKED.

Command (on the tower, from the engine folder of a checkout of this repo):

    python3 tower/views_build.py --db <LEDGER.db> --out <VIEWS_DIR>

Then check what it wrote:

    python3 tower/views_check.py --db <LEDGER.db> --views <VIEWS_DIR>

Expected output:

- views_build prints `views_build: <N> rows written to <VIEWS_DIR>` and exits 0; `<VIEWS_DIR>` holds exactly release.json and panel.json.
- views_check prints no FAIL line and exits 0.
- A missing or unreadable ledger prints `NOT CHECKED: ledger unreadable (...)`, exits 2 and writes nothing (the "not checked" result; never a pass).

D8 is met only when a page reads the two files from `<VIEWS_DIR>` after this run: that needs a person on the tower and is NOT CHECKED here.
