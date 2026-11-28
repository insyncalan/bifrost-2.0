# Builder goals (W10-2)

Each builder gets ONE `/goal` line with a checkable end instead of a 30-minute nudge. The line is TYPED into the builder's own session by the person at that session: a message relayed by the tower or another agent does not set a goal.
A goal ends when its check passes or when its turn cap is reached; the turn cap is part of the line. The lines below are proposals; the Head may amend them.

Check: `python3 tools/check_goal_lines.py` lists every goal and fails a row that cannot be checked (see that script for the rules).

| Seat | Claude Code | Goal line (typed) | Done when (command) | Turn cap |
|---|---|---|---|---|
| builder-1 | 2.1.325 | `/goal my open PR is merged and run_tests exits 0 on main, or stop after 60 turns` | `gh pr view --json state` (run on the PR's branch) is MERGED and `cd engine && python3 run_tests.py` exits 0 on main | 60 |
| builder-2 | 2.1.325 | `/goal my open PR is merged and run_tests exits 0 on main, or stop after 60 turns` | `gh pr view --json state` (run on the PR's branch) is MERGED and `cd engine && python3 run_tests.py` exits 0 on main | 60 |
| builder-3 | 2.1.332 | `/goal my open PR is merged and run_tests exits 0 on main, or stop after 60 turns` | `gh pr view --json state` (run on the PR's branch) is MERGED and `cd engine && python3 run_tests.py` exits 0 on main | 60 |
| builder-nomerge | any | `/goal my PR has a read APPROVE on its head and CI green, or stop after 60 turns` | the newest `READ <PR> <sha8> APPROVE` line names the PR's head sha and `gh pr checks` passes | 60 |

Notes
- builder-nomerge is the goal for a seat that does not merge its own PR (the merge train does); its version column is any.
- A builder with no open PR types the goal for its next row instead: the goal line names that row's end the same way (`... row <id> merged ...`).
- NOT CHECKED: that `/goal` works on 2.1.325 (a single box was only asked for its version); the versions in the table are as reported by the lead, not read from the boxes.
