**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N10c): TOWER-SIDE row: the tower Dum-E gets the `publish`, `edit` (draft) and `git.ref.read` ops, so that the release executor (row NEW-N10b) can later publish and read a ref. The file is Jarvis's/owner's (tower dume_queue.py, NOT in this repo). The payloads below are an OPEN SPEC, not a decision. This repo ships no code in this row; row NEW-N10b stays REFUSED for publish until the ops exist.**

## Scope in and out

In: the tower file dume_queue.py (the three ops, their allow rule for the requester `release_exec`) and the tower STATE `dume-switch.json` entry for `release_exec`; both are Jarvis's/owner's, NOT in this repo and NOT read here. In this repo only one test is touched: the new test engine/tests/test_g11_v1_release_exec_ops_refused.py (row NEW-N10b keeps it green).
Facts (read on main c92ea03f, 03-12-2026): per the coordinator's ruling (WO-M42360, R8; the tower file was not read here) the Dum-E release ops that exist are `release.list`, `create_draft`, `delete_draft`, `assets`, `asset_upload`; there is NO publish op, NO edit op and NO `git.ref.read` op; the exact dotted op ids are NOT CHECKED. The repo side sends through `dume_client.send(op, repo, target, payload, requester, key, wait)` and the write side is OFF unless STATE `dume-switch.json` names the requester true (engine/tower/dume_client.py:6-9). The one ref write op used in this repo is `git.ref.create` with `{"ref", "sha"}` (engine/tower/daily_cut.py:209). Row NEW-N10b holds the table `OPS` with `publish: None` and refuses the step with the fixed line `REFUSED: no publish op exists; the release owner publishes by hand`.
Out: any code in this repo (no change to engine/tower/ or tools/); the signing key (stays the owner's, off the box); turning the Dum-E switch on; the decision to build the ops (the owner decides); the repo side use of the ops (a later row after the ops exist, which must add the names to the allowed set of row NEW-N10b AP2).
Rule used: a fact not read is NOT CHECKED, never a pass; a tower op is Jarvis's to build; this repo does not guess an op name.

## Numbered points

| AP1 | OPEN SPEC (not a decision) for `publish`: payload `{"tag": "<vX.Y.N>", "draft_id": <id>}`; flips ONE existing draft of a FULL release to published; refuses a pre-release, a tag with no draft, a draft id that is not the draft of that tag, and a draft whose assets the op cannot list; key = `release_exec:publish:<tag>:<id>`; reply `done` or `noop` (already published with that id) | "spec text in the tower file" | no layout | no layout | tests | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_publish_op_name_is_none_in_the_ops_table |
| AP2 | OPEN SPEC for `edit` (draft only): payload `{"draft_id": <id>, "title"?, "body"?}`; changes only title and body of a DRAFT; refuses a published release and any field other than these two; key = `release_exec:edit:<id>:<sha12 of the body>` | "spec text" | no layout | no layout | tests | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_edit_has_no_name_in_the_ops_table |
| AP3 | OPEN SPEC for `git.ref.read`: payload `{"ref": "refs/tags/<tag>"}` or `{"ref": "refs/heads/<branch>"}`; READ only; reply `{"sha": <40 hex>}` or `not found`; needs no go file | "spec text" | no layout | no layout | tests | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_git_ref_read_has_no_name_in_the_ops_table |
| AP4 | the allow rule: requester `release_exec` may send the three ops (and the five existing release ops) and nothing else; the `dume-switch.json` entry `release_exec` is false until a person sets it; the entry and the rule are Jarvis's/owner's, set on the tower, never by this repo | "rule text, switch off" | no layout | no layout | tests | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_ops_table_allows_only_the_ruled_names |
| AP5 | the repo side stays REFUSED: with the three ops absent from `OPS` of row NEW-N10b, `tools/release_exec.py --apply` prints the fixed refusal line for `publish` and sends 0 ops for it, with every switch on and a matching go file | 0 publish sends | no layout | no layout | tests | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_publish_stays_refused_in_the_repo_tool |

## Words

None new in this repo. The refusal line is the one of row NEW-N10b: `REFUSED: no publish op exists; the release owner publishes by hand`.

## Source of truth

The coordinator's ruling WO-M42360 R8 (the Dum-E op list; tower dume_queue.py NOT READ here), engine/tower/dume_client.py (:6-9), engine/tower/daily_cut.py (:209), the file of row NEW-N10b (the table `OPS`, AP2 and AP7).
First cited fact: engine/tower/dume_client.py:6 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). No file under .github/ is touched. The tower file dume_queue.py is Jarvis's/owner's and is outside this repo.

## Open questions

1. The exact dotted op ids and the real payload shapes of the existing release ops: NOT CHECKED (tower dume_queue.py not read here). Owner: the coordinator. Ruling: pending.
2. Whether the owner wants a publish op in Dum-E at all, or keeps publishing by hand: needs the release owner; this row is an open spec until then. Owner: the coordinator. Ruling: pending.
3. The three payloads above are proposals; Jarvis/the owner decides names, fields and the replies. Owner: the coordinator. Ruling: pending.
4. Existing-test edits that need a grant (a WO id): none. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the publish op has no name in the ops table | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_publish_op_name_is_none_in_the_ops_table
DoD-2 | AP2: edit has no name in the ops table | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_edit_has_no_name_in_the_ops_table
DoD-3 | AP3: git.ref.read has no name in the ops table | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_git_ref_read_has_no_name_in_the_ops_table
DoD-4 | AP4: the ops table allows only the ruled names | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_ops_table_allows_only_the_ruled_names
DoD-5 | AP5: the repo side sends 0 publish ops | engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_publish_stays_refused_in_the_repo_tool

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: the tower side (Jarvis's file) and the repo side are separate; this row is the spec and the repo-side refusal test only; row NEW-N10b must merge first.
Risk: data
Test cases:
1. the publish op has no name in the ops table | test: engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_publish_op_name_is_none_in_the_ops_table
2. edit has no name in the ops table | test: engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_edit_has_no_name_in_the_ops_table
3. git.ref.read has no name in the ops table | test: engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_git_ref_read_has_no_name_in_the_ops_table
4. the ops table allows only the ruled names | test: engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_ops_table_allows_only_the_ruled_names
5. publish stays refused in the repo tool | test: engine/tests/test_g11_v1_release_exec_ops_refused.py::Refused::test_publish_stays_refused_in_the_repo_tool
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
