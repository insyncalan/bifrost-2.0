**Box plumbing (infrastructure), priority not set (no labels). Release is set on the board/ledger, not in this body; the owner is the AI lead (owns the boxes). Not a clark product row: code read on origin/main ece39f7b9 holds no `CREAITE_BROWSER_SLOTS` (grep of the whole tree, 0 hits; read only, nothing run). No UI, no layout.**

## Scope in and out

In: find out why `CREAITE_BROWSER_SLOTS`, exported in the launcher process (`/etc/profile.d/creaite.sh`, sourced by `~/claude-restart.sh`), is unset in the session process and tool shell on the team boxes; record the answer; until then ONE browser file at a time under the Chrome lock and nobody edits shell files.
Out: any change to clark code; Cards; any new visible word; edits to shell files before the answer is ruled.
The row's own words (names replaced by roles, release words removed): "After the restarts on 07-11, CREAITE_BROWSER_SLOTS is =5 in the launcher process of one box but UNSET in its session process and tool shell; two other boxes show it unset too. Question: why does a launcher export not reach the tool shell? ... Owner AI lead (infrastructure, owns the boxes)."
Owner's words in the comments: 07-11 "moved out of the earlier release ... holds only what the owner puts in it"; 08-11 18:54 moved by the owner's order to let a release reach the cut (release words removed). AI lead 14-11: "box plumbing, not a clark product row, so off the release. Check now: set (6) in /etc/profile.d/creaite.sh on three boxes, and present in the claude process of each box (some child shells still lack it). Left open, Unscheduled."
Facts on main (ece39f7b9): grep for `BROWSER_SLOTS`, `chrome lock` finds nothing; the only browser variable in the tree is `CLARK_BROWSER` (docs/REUSE-FROM-CREAITE.md:53). Mutation sweep: not applicable (no code).

## Five items

Size: S
Split: one piece
Risk: none
Test cases:
1. The value in /etc/profile.d/creaite.sh is the same number on each of the 3 boxes | test: box-969-profile-value
2. The value in the launcher process of each box matches the profile value | test: box-969-launcher-env
3. The value in the claude session process of each box is recorded (set or unset) | test: box-969-session-env
4. The value in a new tool shell (`echo $CREAITE_BROWSER_SLOTS`) of each box is recorded | test: box-969-toolshell-env
5. The cause of any box where the tool shell lacks the value is named in 1 sentence | test: box-969-cause-note
6. The fix is a named change (file and line) or "none needed" | test: box-969-fix-named
7. After the fix, a new tool shell on each of the 3 boxes shows the same number | test: box-969-toolshell-after-fix
8. The shell-file edit ban is lifted by a recorded ruling before any edit | test: box-969-edit-ruling
9. The one-browser-file-at-a-time rule is kept until case 7 passes, then ruled on | test: box-969-chrome-lock-rule
10. The row changes no file in the clark repo (diff empty) | test: box-969-no-code-diff

All 10 cases are NEW manual box checks (no repo test; evidence is the command output pasted on this ticket). Not run.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The variable value is known on 3 boxes at 3 levels | profile, launcher, session, tool shell: 4 readings x 3 boxes | no layout | no layout | row text; AI lead 14-11 comment | BY COMMAND + output pasted on the ticket (cases 1-4) |
| AP2 | The cause is named and fixed or ruled "none needed" | 1 sentence + 1 named change | no layout | no layout | row question "why does a launcher export not reach the tool shell?" | BY COMMAND (cases 5-7) |
| AP3 | No code change in clark | 0 files | no layout | no layout | Scope Out | `git diff origin/main --stat` empty (case 10) |

## Words

No visible string is added or changed. None to approve.

## Source of truth

- The row text and 4 comments (quoted above), stored body_sha e8fba306.
- Code read on origin/main ece39f7b9: whole-tree grep, 0 hits for the variable.
- Not checked: the boxes themselves (nothing run), /etc/profile.d/creaite.sh, ~/claude-restart.sh, the Chrome lock tool, whether the value is still 6 or the ticket is already answered, CODEOWNERS beyond the first 30 lines.

## Guarded / ask

Guarded: no, no clark file is touched. Shell files on the boxes are not repo files; editing them needs the AI lead's ruling (row text). Ask: the Head, whether this stays on the clark board (question 1).

## Open questions

1. Does a box-plumbing row belong on the clark board at all, or is it closed here and tracked in the infrastructure notes? owner: Head; ruling: open. The AI lead said 14-11 it is "not a clark product row". Recommended: close as not a clark product row (no code on main), with the open question copied to the AI lead's infrastructure notes.
2. Is the variable still unset in the tool shell today? owner: AI lead; ruling: open. Last check 14-11 said present in the claude process, some child shells lack it. Recommended: one command per box, paste output, then close.
3. Is the "one browser file at a time" rule still in force? owner: Head; ruling: open. Recommended: keep until case 7.

## Definition of done

DoD-1 | AP1: 4 readings on each of 3 boxes are pasted | NOT CHECKABLE HERE (box commands, no repo test; evidence: pasted output)
DoD-2 | AP2: cause sentence and fix (file:line) or "none needed" are on the ticket | NOT CHECKABLE HERE (box change; evidence: the comment id)
DoD-3 | AP3: no clark code change | `git diff origin/main --stat` for the row's work is empty

The Product Manager writes APPROVE-DONECHECK naming the comment.

Signed: AI lead

## Original ticket text

The live body, every line prefixed with "> " (verbatim except release words and person/box names neutralised):

> After the restarts, CREAITE_BROWSER_SLOTS is =5 in the launcher process of one box (/etc/profile.d/creaite.sh is sourced by ~/claude-restart.sh) but UNSET in its claude session process and tool shell; two other boxes show it unset too. Question: why does a launcher export not reach the tool shell? Until answered: ONE browser file at a time under the Chrome lock, and nobody edits shell files. Owner AI lead (infrastructure, owns the boxes). After a release; not a review blocker. Head.
