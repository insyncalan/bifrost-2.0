# Bifrost 2.0

Clean base (tag `old-28-11` holds the tree before it). Kept: the six reused files (engine/bifrost/db.py, replay.py, envelope.py; engine/tower/done_check.py, daily_cut.py; engine/release/check_release_assets.py), what they import (common.py, roles.py, dume_client.py), the migrations, the transition rows and decide.mjs, run_tests.py and CI.

Design: docs/design-v2.0.md. Plan: docs/plan-v2.0.md. Tests: `python3 engine/run_tests.py`.

## Live gates for stage 2 to 6 rows

A row with an OPEN PR carries its gate values in the optional KV row field `live_gates` = `{pr, head_sha, at, gates, basis}`, the same evidence pattern as `gh_state` (stage 7) and `read_record`. `engine/bifrost/live_gates.py` computes them (pure `open_gates(row, facts, now)`): Tests passed, Scan, bifrost-point-map and argos from the PR's check runs and statuses on the head, READ from the row's `read_record` and the READ comments, both only on the exact head, the newest by time wins (equal time: CHANGES; a read of another head alone = fail 'stale (head moved)'); a comment counts only when its commenter login is the named reader or a relay account (RELAY_LOGINS) and neither the named reader nor the commenter is the row owner or the PR author, merge from CI + READ + merge state CLEAN. A fact that is missing, a PR other than the row's or another head is `not checked`; there is never a pass without evidence.
`python3 tools/live_gates_write.py --kv --facts FILE [--apply]` writes it (dry by default, `--apply` through the guarded write with compare-and-set, nothing written when only `at` would change and the stored `at` is under 10 minutes old; older, the same facts renew `at`). facts file = `{ticket: {repo, pr, head_sha, merge_state, checks: {runs, statuses}, reads, pr_author}}`, made by the caller (the tool never calls GitHub). Exit 0 done or unchanged, 1 REFUSED (PR differs from the row's, stage not 2 to 6), 2 NOT CHECKED.
The feed shows these values only through `tower-patch/bifrost_feed_live_gates.patch` (apply with `patch`; test: `python3 tower-patch/test_bifrost_feed_live_gates.py`), and only while the record names the row's PR and the PR's current head and is under 1800 s old.
