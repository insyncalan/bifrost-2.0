**Feature (storage), row 1453: Keep old versions of slash commands in a .history folder. Follow-up of row 1295 (ruling of the Product Manager, 20-11 06:0x, comment 7028064955 on issue 1295, clock time of the quote kept as given). The row says "Until then: Undo in Settings is the only history." Classic only (Cards frozen), widths 1400 and 900 for the Undo control. The ledger shows no owner and no labels. Base: clark main d63dc24307 (the cited files unchanged since d7648cf07). Code read only, nothing run.**

## Scope in and out

In: the row's lines, "When the files route is built: move the old file to <clark data folder>/ask-commands/.history/<name>-<date-time>.md on every change, keep the last 10 per command, back them up as ruled in that comment" and "Undo reads from there." The ruling (comment 7028064955) adds: "the old file moved there on every change, the last 10 kept per command, backed up with the data folder (it is inside it), one Undo per change."
The gate "when the files route is built" is met (ruling 4): on main the commands are already files. `src/clark/ask_commands.py:1-7` says one small JSON per command in an `ask-commands` folder of the data folder, `:13` FOLDER, `:110` `self.folder = Path(root) / FOLDER / sub` (a project's commands are in `ask-commands/<CODE>`), `:118-130` read() lists `*.json` (`:123`), `:182-216` write() replaces the file with `os.replace` (`:210`) and keeps no copy of the old one (a rename unlinks the old file, `:214-215`); `remove()` and `reset()` delete the file (`:218-229`). The history files are `.json` like the file they hold (ruling 1). No `.history` code exists on main (`git grep` for `.history` in `ask_commands.py` and `ask_commands_service.py`: none). The page's Undo after Remove keeps the removed record in the page's own state (`src/clark/page/src/edit/SlashEditor.jsx:174-176`: `setUndo(gone)`, `unremove()` saves it again); that is lost when the editor tab closes, which is why a history on disk is asked for.
Out: a version list or a Restore screen (the ruling gives one Undo per change and no list); the live test of row 1295 (other follow-up); Cards; slash commands of the built-in kind that the person has not changed.
Carried over from row 1447 (merged into this row on the Product Manager's word, relayed by Jarvis 27-11 13:0x; comment of 27-11 09:07 UTC): "Classic only, Cards unchanged", pinned in a test (AP5 and the Cards pin in AP3). "The files option" is already met: commands are one file each, so it needs no point (ruling 6).
Not in this row: the "from a file" tag on file commands. No words and no mock-up exist, so no tag point, no tag test and no mock-up are needed here; the tag stays on row 1447 until Jarvis approves words and a mock-up exists (ruling 7).
Size: one PR for the row if within 5 test files and about 400 lines; otherwise Jarvis splits it.
Mutation sweep: applies (new non-UI storage logic: moving and pruning files; one hostile test per AP at most, one killer round). `ask_commands.py` and `ask_commands_service.py` are not guarded by CODEOWNERS; the mutation rule still covers new storage and data-integrity logic.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | On every change of a saved slash command, the old file is moved to the history folder, not copied and not left in place. | 1 old file moved to `<clark data folder>/ask-commands/.history/<CODE>/<name>-<YYYYMMDD-HHMMSS UTC>.json` per change (rulings 1 to 3); a numeric suffix is added when the name already exists; a command outside a project uses `ask-commands/.history/` directly | no layout | no layout | comment 7028064955; rulings 1, 2, 3; `ask_commands.py:182-216` (write() today keeps no copy) | NEW (to write): tests/test_ask_commands_history_1453.py::test_a_change_moves_the_old_file_to_the_history_folder |
| AP2 | The last 10 versions of a command are kept; the 11th change removes the oldest of that command only. | 10 files kept per project per command; 11 changes leave 10; another command's or another project's history is untouched | no layout | no layout | comment 7028064955 ("last 10 kept per command"); ruling 3 | NEW (to write): tests/test_ask_commands_history_1453.py::test_only_the_last_10_versions_of_a_command_are_kept |
| AP3 | The history folder is not read as a command and cannot make a command appear in Settings or in the / menu. | 0 history files listed among the commands; `read()` lists only `*.json` files directly in the folder | 1400 and 900 | light | `ask_commands.py:118-130` (`glob("*.json")` at `:123` is not recursive: not run) | NEW (to write): tests/test_ask_commands_history_1453.py::test_history_files_are_not_listed_as_commands |
| AP4 | The history is inside the data folder, so a backup of the data folder holds it. | `.history` path starts with `<clark data folder>/ask-commands/`; 0 paths outside the data folder; whether `src/clark/backup.py` copies the `ask-commands` folder is not checked (a search of `src/clark/backup.py` on main for `ask-commands` finds no line) | no layout | no layout | comment 7028064955 ("backed up with the data folder (it is inside it)"); `ask_commands.py:110`, `:13` | NEW (to write): tests/test_ask_commands_history_1453.py::test_the_history_folder_is_inside_the_data_folder_and_in_a_backup |
| AP5 | Undo reads from the history: one Undo per change puts the previous version back, and the Undo after a Remove works after the editor was closed and opened again. | 1 Undo press restores the version in the newest history file; 1 press per change; 0 steps lost by closing the editor | 1400 and 900 | light and dark (the Undo button is the one that exists today; no new style) | comment 7028064955 ("one Undo per change"); `SlashEditor.jsx:174-176` (Undo today is page state), `:209` (the Undo button) | NEW (to write): tests/test_slash_editor_history_1453.py::test_undo_restores_the_previous_version_from_the_history |
| AP6 | A name is only a-z, 0-9 and hyphen, so the history file name cannot hold a path; a hostile name or date-time is refused. | 0 files written outside `ask-commands/.history`; the name rule is `ask_commands.py:_file` (`:113-116`) with `NAME_MIN, NAME_MAX` 2 to 24 (`:15`) and `NAME_RE` (`:21`); the project code `<CODE>` in the history path goes through the same refusal of a path | no layout | no layout | `ask_commands.py:15`, `:113-116` (`_file` refuses a name with a path) | NEW (to write): tests/test_ask_commands_history_1453.py::test_a_history_name_cannot_leave_the_history_folder |
| AP7 | A Remove, a Reset of a built-in and a rename each move the old file to the history too (ruling 5), so Undo can bring them back after the editor tab was closed. | 1 old file moved per Remove, per Reset and per rename; 0 files deleted without a copy in the history | no layout | no layout | ruling 5; `ask_commands.py:214-215` (rename unlinks the old file), `:218-223` (remove), `:225-229` (reset) | NEW (to write): tests/test_ask_commands_history_1453.py::test_remove_reset_and_rename_move_the_old_file_to_the_history |

## Words

No visible string is added by this row: the ticket gives none and the Undo control already exists (`SlashEditor.jsx:43` word "Undo"). A list of old versions, or any message about the history, is out of scope; if one is wanted it needs words approved by Jarvis before the build.

## Source of truth

- The row text (below) and comment 7028064955 on issue 1295 (the Product Manager, 20-11 06:0x; the `.md` in its words is `.json` by ruling 1): "When the files route is built: `<clark data folder>/ask-commands/.history/<name>-<date-time>.md`, the old file moved there on every change, the last 10 kept per command, backed up with the data folder (it is inside it), one Undo per change." (read from the copy on ledger row 1295; a release word in the ruling's sentence is left out of this quote).
- Code on clark main d63dc24307: `src/clark/ask_commands.py:1-7`, `:13`, `:15`, `:21`, `:110`, `:113-116`, `:118-130`, `:182-216`, `:214-215`, `:218-229`; `src/clark/page/src/edit/SlashEditor.jsx:174-176`, `:209`; `tests/test_slash_editor_1295.py:318` (class Editor): the test `test_a_new_command_is_saved_as_a_file_listed_and_removed_with_undo` reads the saved file as `monday.json` and the Undo after Remove (the page's own Undo; it does not read a history).
- Not checked: any test run; whether `backup.py` includes `ask-commands`; how the Settings list reads the folder.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on clark main d63dc24307 (read in full) does not list `src/clark/ask_commands.py`, `src/clark/ask_commands_service.py`, `src/clark/page/src/edit/SlashEditor.jsx` or the test files named. One non-author read owed; a mutation line owed (see Scope).

## Rulings

Seven questions put to the Product Manager; each ruled 28-11 02:33.
1. History file extension. ruling: Product Manager 28-11 02:33: `.json` (same as the file it holds; Undo restores it unchanged).
2. Name form. ruling: Product Manager 28-11 02:33: `YYYYMMDD-HHMMSS` in UTC, plus a numeric suffix when the name already exists.
3. Place. ruling: Product Manager 28-11 02:33: `ask-commands/.history/<CODE>/`, 10 per project per command.
4. Gate "when the files route is built". ruling: Product Manager 28-11 02:33: met, the row starts.
5. Remove, Reset and rename. ruling: Product Manager 28-11 02:33: yes, each moves the old file to the history (today a rename unlinks the old file at `ask_commands.py:214-215`, remove and reset delete it at `:218-229`).
6. "The files option from row 1447". ruling: Product Manager 28-11 02:33: already met, no point on this row (commands are one file each).
7. The "from a file" tag. ruling: Product Manager 28-11 02:33: NO tag in this row (no words or mock-up exist); it stays on row 1447 until Jarvis approves words and a mock-up exists.

## Open questions

none

## Definition of done

DoD-1 | AP1: a change moves the old file to the history folder | tests/test_ask_commands_history_1453.py::test_a_change_moves_the_old_file_to_the_history_folder
DoD-2 | AP2: only the last 10 versions of a command are kept | tests/test_ask_commands_history_1453.py::test_only_the_last_10_versions_of_a_command_are_kept
DoD-3 | AP3: history files are not listed as commands, at 1400 and 900 | tests/test_ask_commands_history_1453.py::test_history_files_are_not_listed_as_commands
DoD-4 | AP4: the history is inside the data folder and in a backup | tests/test_ask_commands_history_1453.py::test_the_history_folder_is_inside_the_data_folder_and_in_a_backup
DoD-5 | AP5: one Undo per change restores the previous version, at 1400 and 900 | tests/test_slash_editor_history_1453.py::test_undo_restores_the_previous_version_from_the_history
DoD-6 | AP6: a hostile name cannot write outside the history folder | tests/test_ask_commands_history_1453.py::test_a_history_name_cannot_leave_the_history_folder
DoD-7 | AP7: Remove, Reset and a rename move the old file to the history | tests/test_ask_commands_history_1453.py::test_remove_reset_and_rename_move_the_old_file_to_the_history

Each test fails when its change is reverted; Tests passed and Scan are green on the merged head; the Product Manager writes the done-check naming the merged head. Mutation sweep: one round on the new move and prune logic.

Signed: Cap (AI lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Row 1295 shipped [release word removed] with the old version of a changed slash command kept by the store's own Undo, one Undo per change ([Product Manager] ruling 20-11, #1295 comment 7028064955).
>
> To do [release word removed]:
> - When the files route is built: move the old file to <clark data folder>/ask-commands/.history/<name>-<date-time>.md on every change, keep the last 10 per command, back them up as ruled in that comment.
> - Undo reads from there.
>
> Until then: Undo in Settings is the only history.
