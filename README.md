# Bifrost 2.0

Clean base (tag `old-28-11` holds the tree before it). Kept: the six reused files (engine/bifrost/db.py, replay.py, envelope.py; engine/tower/done_check.py, daily_cut.py; engine/release/check_release_assets.py), what they import (common.py, roles.py, dume_client.py), the migrations, the transition rows and decide.mjs, run_tests.py and CI.

Design: docs/design-v2.0.md. Plan: docs/plan-v2.0.md. Tests: `python3 engine/run_tests.py`.
