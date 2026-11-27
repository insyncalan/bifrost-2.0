Tower half of the gh-null handling (the tower tree is not in this repo, so the change is kept here as patches and a test).

- `bifrost_feed.py.patch` and `stage7.py.patch`: unified diffs against the tower copies (md5 of the originals: bifrost_feed.py e5f3a2bc, stage7.py 9d186ba9), apply on the tower with `patch -p1`.
- `test_feed_gh_null.py`: 13 cases; `FEEDPATCH_DIR` names the directory holding bifrost_feed.py and stage7.py under test (original or patched). Red on the originals: "Ran 13 tests, FAILED (failures=3, errors=4)"; green on the patched files: "Ran 13 tests, OK".
- What changes: a stage-0 row with a null GitHub state is kept and marked `gh_not_read` ("github state not read" in its basis); a stage-7 row with a null GitHub state goes into an explicit `not_read` group and the split is reported as not checked; real values behave as before.
- LIMIT: not run on the real tower tree or the live /bifrost page; the page's script was not read for a fourth group.
