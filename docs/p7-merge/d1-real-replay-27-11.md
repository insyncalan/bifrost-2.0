# P7 D1 replay on the raw Dum-E reads (27-11-2026, Fri Nov 27 05:06:42 PM +04 2026, TZ=Asia/Dubai date)

## Command
python3 -I tools/replay_p7_d1_raw.py ~/ag/handover/d1-real-27-11

## Raw output (verbatim)
{"pr": "2507", "merge_sha": "3c797b05f32c7c3c7d83bc17eddf58d6f0bc548a", "tree": "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4", "tested_sha": "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c", "outside_pipeline": false, "sha_mismatch": false}
{"pr": "2515", "merge_sha": "d7648cf079a957ca855059f7174f4d2deffa1a8c", "tree": "334c4f9bb453575174833b12482e80d38cde7c86", "tested_sha": "0e3ea8027ca1ab60f708b33f5ab2685792160354", "outside_pipeline": false, "sha_mismatch": false}

## Inputs (md5sum, read only, not altered)
698cbfe9265fe6c736ee7eefb0273afb  commit_checks_0e3ea802.out
9e082dde1f164d49442db790474a3b12  commit_checks_cdaca924.out
aed53fe591dbb423ba506d77049db3a6  commit_get_0e3ea802.out
5887e6e46e9beabc63ccf6f64106101f  commit_get_3c797b05.out
582c5e342f6390fb3665f81110c761a8  commit_get_cdaca924.out
3a90c7909efb9fa4d7630816e4fd1ba7  commit_get_d7648cf0.out
0d9f327797a29026822d6a6bdf486bb2  pr_get_2510.out
5d321f2f8b021680c185c95b68fde252  pr_get_2518.out
58d8e9cc9d7fc073677f91d0a09b5788  trees.json

## Tree-sha source (trees.json "source", copied)
git rev-parse <sha>^{tree} in the clark clone ~/dev.env/clark (remote origin = insyncalan/clark), after git fetch origin refs/pull/2510/head and refs/pull/2518/head (read-only fetch); run by the P7 lead 27-11 17:04 Dubai

## What the raw files carry, and what the script took from where
- Draft head, title ("merged #N"), draft flag: pr_get_2510 / pr_get_2518. Draft commit message "Merge of PR N" and its two parents: commit_get_cdaca924 / commit_get_0e3ea802.
- Merge commit sha, message "Merge pull request #N" and parents: commit_get_3c797b05 / commit_get_d7648cf0. The merge commit is tied to the draft only by equal parents (same base, same PR head) plus that message.
- "Tests passed" check run on the draft head: status completed, conclusion success, one entry per checks reply (commit_checks_cdaca924 / commit_checks_0e3ea802). The pass event is built only for completed + success.
- Trees: only trees.json (the replies carry none). Draft tree equals merge-commit tree for both PRs (95fa41b5... and 334c4f9b...).

## NOT CHECKED
- The queue facts. The raw files carry NO queue record (no MERGE_FACTS.queue, no collector event). The script BUILDS MERGE_FACTS.queue {head_sha, tree, conclusion} from the draft head (pr.get), the tree (trees.json) and the check run's conclusion. So the engine's step "draft tree == merge tree" ran on values assembled from raw replies, not on a record the collector wrote. This is a replay of real raw reads through the engine, NOT proof that the collector's MERGE_FACTS.queue path produces these facts. That stays NOT CHECKED until the collector's own events for these two merges are read.
- Check-run ids 140414510208 and 140488431679: present in the details_url of the "Tests passed" entries, but the script does not test them (it needs exactly one "Tests passed" entry on the draft head sha).
- Who merged, when, and the PR's own head: actor is the merge commit's author field ("mergify[bot]"); the PR head is taken as the draft commit's second parent. Mergify's queue log was not read.
- Not read: whether Tests passed is the check Mergify's rule required (the check run is the one named "Tests passed"; the red Scan and Argos entries in the same replies are not counted).
- No live call was made; docs/p7-merge/done.json not edited.

Tests: `cd engine && python3 -m unittest tests.test_p7_d1_raw` (8 tests; hostile: check run not success, draft head differing, missing tree, malformed line).
