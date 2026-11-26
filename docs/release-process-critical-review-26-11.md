# Release process (Merged -> Released): critical review for Bifrost Lite
26-11-2026, read-only review (So release critical-review). Sources read on origin/main of clark, the tower (~/wo, read-only ssh), gh release list, SHIELD gates. Unread = NOT CHECKED.
Short names: RCP = S.H.I.E.L.D/delivery/gates/release-cut-procedure.md, RT = release-train.md, PB = ticket-to-release-playbook.md, REL = clark dev/RELEASING.md, CRA = clark dev/tools/check_release_assets.py.

## 1. How it works today
1. **Trigger.** A tower cron at `0 8,20 * * *` (12:00/00:00 Dubai) sends Jarvis "DAILY CUT STARTING" and runs `daily_cut.py --apply --head-any --min 1`. The crontab has a hard-coded skip for one date (`!= 2026-11-25`).
2. **Candidate.** daily_cut.py reads the Keeper snapshot. It does not call GitHub, and writes go through Dum-E. It takes the newest main head, which does not have to be green (daily_cut.py:14, "option D"), creates `cut-vX.Y.N` and tag `vX.Y.N-rc1`, and never publishes (daily_cut.py:5).
3. **Freeze.** Jarvis freezes main and cancels queued PR Tests (RCP:41).
4. **Main green.** Jarvis waits for Ubuntu Tests on the freeze head, about 55 min. If it is red, he reverts the culprit and loops, 40-70 min per round (RCP:42-43).
5. **Cut commit.** Jarvis adds version, notes, hand-check sheet and README line on the cut branch, then reopens main (RCP:44-45).
6. **Second gate.** Jarvis dispatches Tests on the cut branch by hand. A push to cut-v* starts nothing (tests.yml:54-55, :119). The Mac smoke set runs and is reported but never gates (tests.yml:119). Jarvis tags rc1, or rc2 after a fix (RCP:46-47).
7. **Mac.** The Mac shards run but never block; failures and "not run" go to "Tech Debt - Priority". Cap builds the zip from a clean clone and does the Chrome download, Finder unzip, doctor, launch and /health by hand (RCP:48, REL steps 5-18 at REL:19-34).
8. **Publish.** Jarvis drafts the release, pastes the digest, attaches the zip, publishes, tags vX.Y.N and runs CRA (RCP:50, REL:23-36).
9. **Board and stage 8.** Wanda and Jarvis set the Release field, post the release row and hand over the sheet (RCP:51). The ledger raises a row to stage 8 when the PR is merged, the issue is closed and a tag with the row's release name exists (tower facts_build.py:35, ledger_cmds.py:23).
10. **Nightly.** The 02:00 nightly decides promote or patch (RCP:52).

Evidence from gh, times in Dubai: 1.3.0 (18-11 07:12) to 1.3.14 (26-11 17:10) gives **14 published in 9 days, 1-2 per day**. On 26-11 only 1.3.13 (13:02) and 1.3.14 (17:10) were published, not 15. **v1.3.11 was cut and tagged rc1 but never published.** Re-cuts: 1.3.1 went to rc3; 1.3.8, 1.3.9 and 1.3.10 went to rc2; there are extra branches cut-v1.3.5-r2 and cut-v1.3.10-rc2. The Pre-release flag is mixed: 1.3.4, 1.3.7, 1.3.10 and 1.3.12-14 are full releases, the rest are pre-releases. 1.3.13 took about 1 h from cut to publish and 1.3.14 about 53 min from the 16:17 freeze (comms/REPORT-half-1630.md:9). RCP:54 still estimates 1 h 45 to 2 h 15.

## 2. Findings
| # | Finding | Evidence | Sev | Action |
|---|---|---|---|---|
| F1 | **Stage 8 "Released" is inferred from closed + a matching tag name, not from the code being in the tag tree.** The 1350/1351 failure (on main, missing from v1.3.4) can still happen. TAG.json is report-only for the first two cuts. | facts_build.py:35; ledger_cmds.py:23-29; PB:303-311; rulesets/TAG.json "approves" | high | fix |
| F2 | **Four procedures disagree.** RCP uses branch cut-vX.Y.N, a pre-release, and the cron as report-only. REL uses release-X.Y.Z, a release PR, a full release and "only the release branch is frozen". The crontab runs `--apply`. comms/pipeline/RELEASE-CUT-PROCEDURE.md differs from the SHIELD copy. | RCP:14,20,24; REL:8,10,15,17,23; RT:36,38; tower crontab; `diff -q` | high | cut to one |
| F3 | **The Ubuntu suite runs twice per cut.** It runs on the freeze head and again on a cut branch that differs only by version and notes. Each run is about 40-55 min, plus one revert loop per red. | RCP:42-46 | med | cut |
| F4 | **Build, attach, sign and publish are all manual.** REL:3 says "A release has no workflow". REL has 24+ hand steps. Any rc2/rc3 repeats them. | REL:3, :15-40 | med | fix (one script/workflow) |
| F5 | **Pre-release versus full release flips by person.** RCP says "pre-release, no questions asked"; REL and CRA expect a full release from 1.2.0; gh shows a mix. The installer's `/releases/latest` depends on this. | RCP:14; REL:8,35; CRA FIRST_FULL; gh list | med | fix |
| F6 | **Signing docs conflict.** RT says sign from 1.3.5; the code says from 1.4.0. The key is the Human's alone and lives in the Keychain, so 1.4.0 cannot publish without the Human at every cut. | RT:34; updates.py:84; sign_release.py; REL:22 | high (for 1.4) | fix (decide who signs) |
| F7 | **The cut depends on fragile tower plumbing.** The 24-11 12:00 cut failed on a Dum-E/NATS error. train.json says next_patch 9 while 1.3.14 is out. A one-off skip is hard-coded in the crontab. | ~/wo/state/daily_cut.out (24-11 12:00); ~/wo/state/train.json; crontab | med | fix |
| F8 | **A cut every 12 h at any size is too much.** Batches run 11-64 merged PRs per cut, and one cut (1.3.11) was abandoned. There are 15 cut branches and about 35 old release-* branches. Many rc re-cuts. | daily_cut.out; git ls-remote | med | fix |
| F9 | **Mac by-hand checks have no recorded owner or result.** The checks (Finder, Gatekeeper dialog) cannot run on the Linux tower. Whether they ran for 1.3.13 and 1.3.14 is NOT CHECKED. | RCP:48; REL:31 | med | fix (record or drop) |
| F10 | **Old rules still in force.** "Measure, then tune" was never done. The release-label step is still manual, and a Jarvis-only label (v1.3.x) is still required. | RT:50,80-91 | low | cut |
| F11 | **Some parts are good and should stay.** These are: revert, not fix-forward; main reopens at once; macOS never blocks; the CRA zip, digest, order and signature checks; the clean-clone reproducible build (package.py builds twice). | RCP:11-16; CRA; REL:20 | n/a | keep |

## 3. Proposed lean G3 DONE/RELEASE (Merged -> Released)
- **Entry:** the row is Merged on main (a fact from GitHub) and Tests passed on the merge head. No partial rows exist in Lite, so a merged row is a whole row.
- **Done-check, script only and no model:** run `done_check.py --ref <merge sha>` at merge. It reuses tower pipeline/gates/done_check.py, which already takes `--ref`. Each criterion's named test must exist and pass in CI on that sha. A by-eye criterion is listed for the Human and never blocks. The Product Manager signs by hand only for guarded files (Lite proposal:17).
- **Cut, one script and no freeze:** one GitHub workflow or one script, `release.py X.Y.Z <green main sha>`. Main is already green on that exact sha because Mergify and G2 require it, so there is no freeze, no second Ubuntu run and no cut branch. The script then:
  1. tags vX.Y.Z on the sha;
  2. runs package.py from a clean checkout of the tag (in CI on macos-latest);
  3. records the digest;
  4. drafts the release with the notes, digest and zip;
  5. runs CRA;
  6. publishes.
  A red main means revert and take the next green sha; there is no branch-side fix.
- **Released check, script only:** after the tag, run the same done_check against `vX.Y.Z` for every row merged since the previous tag. Pass sets ledger stage 7 (Released) and the release field. A miss is listed and the row stays Merged. This replaces the closed-plus-tag-name inference and the hand label.
- **Human:** signs (7a) from 1.4.0 while the key stays in the Keychain. The hand install and launch on a Mac runs after publishing and never holds the release (RT:32). The Mac shards run in the same workflow and file Tech Debt if red.
- **How often:** once a day, at one fixed time, and only if there are 1 or more user-visible merged rows. Jarvis or the Human can say "cut now" for a hotfix. No rc tags: the tag is the green sha.
- **Exit:** the release is published and CRA passes. Every row in it shows Released with the tag check on that tag; misses are listed.
- **One document:** REL (in the repo, next to the script) is the only procedure. RCP and RT shrink to "see REL plus G3", and the comms copy is retired.

## 4. Open questions for the Human
1. Should releases move to one cut a day, from a green main sha with no freeze and no cut branch, instead of two cuts a day with freeze and re-gate?
2. Should every release from 1.3.14 on be a full (Latest) release, retiring the "pre-release, no questions asked" rule?
3. From 1.4.0, should the release signing run in CI with a GitHub secret, or stay in your Keychain so that every cut waits for you?
4. Should the Mac hand checks (Finder unzip, Gatekeeper, double-click) become a post-publish check that never blocks, with Cap named to record the result?
