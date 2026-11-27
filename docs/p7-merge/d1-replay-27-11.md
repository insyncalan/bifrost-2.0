# P7 D1 replay of merge_path.engine_events (27-11-2026, 17:01 Dubai)

## real events not on disk: NOT CHECKED, needs Dum-E read of the commit checks and the queue facts
The raw collector events of clark#2507 and #2515 are not in the repo (engine/tests/fixtures, docs/p7-merge, docs/p9a-merge-facts-wire) and not in ~/ag/handover (searched for the merge shas and for MERGE_FACTS events; nothing). Only the values recorded by hand in docs/p7-merge/done.json D1 exist. No live call was made.

So the output below is a replay of a SYNTHETIC event file built from those recorded values (engine/tests/fixtures/p7_d1/synthetic_from_done_json.jsonl). It proves the script and the engine path, not the real events.

A person with a Dum-E login must do exactly two reads, for each of clark#2507 and #2515, and save them as JSON lines in collector-event form:
1. Commit checks: the "Tests passed" check-run on the merge-queue draft head (2507: draft #2510 head cdaca924, check-run 140414510208; 2515: draft #2518 head 0e3ea802, check-run 140488431679) -> MERGIFY_RESULT events.
2. Queue facts: the draft's head, tree and conclusion, and the merge commit and its tree (2507: 3c797b05; 2515: d7648cf0) -> MERGE_FACTS and MERGED events.
Then run the command below on those files.

## Command
python3 tools/replay_p7_d1.py engine/tests/fixtures/p7_d1/synthetic_from_done_json.jsonl

## Output (Fri Nov 27 05:01:14 PM +04 2026, TZ=Asia/Dubai date)
{"pr": "2507", "merge_sha": "3c797b05f32c7c3c7d83bc17eddf58d6f0bc548a", "tree": "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4", "tested_sha": "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c", "outside_pipeline": false, "sha_mismatch": false}
{"pr": "2515", "merge_sha": "d7648cf079a957ca855059f7174f4d2deffa1a8c", "tree": "334c4f9bb453575174833b12482e80d38cde7c86", "tested_sha": "0e3ea8027ca1ab60f708b33f5ab2685792160354", "outside_pipeline": false, "sha_mismatch": false}

Tests: `cd engine && python3 -m unittest tests.test_p7_d1_replay tests.test_p7_d1_tree` Ran 8 tests OK. docs/p7-merge/done.json not edited; the checker flips D1 with `python3 -m unittest tests.test_p7_d1_tree`, run from engine.
