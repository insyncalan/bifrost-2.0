# Install the Stop hook (W10-3)

When an agent tries to stop, the hook runs `tools/pre_ci.py` on the session's repo. A failing step blocks the stop and names the step. Registering it is a hook-file edit: the owner of the settings file runs it, nobody else runs `--apply`.

What the hook does, in order:
1. It writes a `facts.json` from git into a private temporary folder: `head` = HEAD, `base_sha` = origin/main, `named_tests` = the test functions ADDED OR CHANGED under `engine/tests` since the merge base (the same rule as `pre_ci.py`, `exit_check.tests_changed`; a deleted test is not named, and the honesty step then blocks; none added or changed: the field is left out and the pre-CI says not checked). The folder is removed after the run.
2. It runs the command in the session's folder. Exit 0 = allow. Exit 1 with `FAIL <step>` lines = block and name every step (after 8 blocks in a row the stop is allowed with a note). Exit 2, a crash or a timeout = "not checked", allow. The timeout is `--timeout` seconds, default 330 (give `--timeout N` to the install command to change it).
3. GREEN means the tests changed on this branch pass. It does NOT mean the ticket's named tests pass: those belong to the PR flow (the exit check).

Needs, once, in the clone the session runs in: `cd engine/xstate && npm ci` (without it the smoke step is "not checked" and a green run exits 2). The session's folder must be a clone of this repo, with `tools/pre_ci.py` in it.

## Copy and paste
```
cd <your clone of insyncalan/bifrost-2.0> && git checkout main && git pull
(cd engine/xstate && npm ci)
ls tools/stop_hook_pre_ci.py tools/stop_hook_install.py tools/pre_ci.py

# 1. dry run: prints the settings it would write, changes nothing (a missing settings file needs --create)
python3 tools/stop_hook_install.py --settings .claude/settings.json --pre-ci "python3 tools/pre_ci.py {facts} --repo {repo} --no-gate"

# 2. if the print looks right: copies settings.json to settings.json.bak-<YYYYmmdd-HHMM> (the path is printed), then writes it
python3 tools/stop_hook_install.py --settings .claude/settings.json --pre-ci "python3 tools/pre_ci.py {facts} --repo {repo} --no-gate" --apply
```
The installed command carries absolute paths (the python and the script): re-run the install if the clone moves. Write `{facts}` and `{repo}` bare, never inside quotes. Running step 2 again changes nothing and writes no backup.

Undo: copy the `.bak-<...>` file back over `settings.json`, or delete the `hooks.Stop` entry whose command names `stop_hook_pre_ci.py`.

NOT CHECKED by anyone: that Claude Code accepts the hook shape (taken from its hooks documentation through a relay, the page was not read here). The owner's first real stop after the install is that check: if the stop is not blocked on a failing branch, undo as above; the load gate (`--no-gate` is on, the gate steps run in the PR flow).
