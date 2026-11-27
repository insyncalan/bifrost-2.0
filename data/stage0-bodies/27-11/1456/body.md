**Defect (wrong words shown; no priority set (no label on the ticket; the ledger shows no owner)). The Feedback tag still names Settings pages with the old words, for example "Settings, Appearance"; it must use the new page names, with the test that pins them. Classic only (Cards frozen), widths 1400 and 900.**

Code read on origin/main d7648cf07 (`git -C ... show|grep`, nothing run).

## Five items

Size: S
Split: none, one piece (one const and one test file: `src/clark/page/src/logic/feedbackTag.js`, `tests/test_feedback_tag_node.py`)
Risk: visible UI
Test cases:
1. On the page "claude" the tag reads "Settings, ask clark", and "Claude and AI" is gone | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
2. On the page "data" the tag reads "Settings, Data" (already so on main; stays pinned), and "Export and import" is not used | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
3. On the page "appearance" the tag reads "Settings, Look", and "Appearance" is gone | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
4. On the page "reports" the tag reads "Settings, Reports and pages" | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
5. On the page "brand" the tag reads "Settings, Brand and publishing" | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
6. The old slugs "theme" and "folder" read "Settings, Look" and "Settings, Brand and publishing" as the menu opens them (proposed, Open question 1) | test: tests/test_feedback_tag_node.py::test_page_words_old_slugs_follow_the_menu
7. The first page (empty page) and "projects" read "Settings, Projects overview" | test: tests/test_feedback_tag_node.py::test_page_words_first_page_is_projects_overview
8. The pages whose name did not change read "Settings, Profile", "Settings, People", "Settings, Backups", "Settings, Logs and diagnostics", "Settings, Version and updates" | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
9. Every page name of the Classic Settings menu (`GROUPS_CLASSIC` in `Views.jsx`) equals the name the tag writes for that slug, so the tag and the menu cannot drift | test: tests/test_feedback_tag_node.py::test_page_words_match_the_classic_menu
10. None of "Claude and AI", "Appearance", "Export and import" is left in `SETTINGS_NAMES` | test: tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names
11. An unknown page still reads "Settings, zzz" and no page reads the first page's name | test: tests/test_feedback_tag_node.py::test_page_words_unknown_page_and_no_page
12. Help still reads "Help and about" | test: tests/test_feedback_tag_node.py::test_page_words
13. The existing test `test_page_words_every_settings_page_name` asserts the new names, not the old ones (changed in the PR, said in the PR) | test: tests/test_feedback_tag_node.py::test_page_words_every_settings_page_name

## Scope in and out

In: the page names the Feedback tag writes after "Settings, " (the added "Page:" line of the message and `pageWords` in `src/clark/page/src/logic/feedbackTag.js`), and the tests that pin them. The ledger label and owner are not set: the Head sets them.
Out: the Settings menu itself (row 1299 S1a, shipped per the ticket); which pages show the tag (`tagShown`); the dialog words; Cards.
Mutation sweep: not run (UI, the Human 19-11, time not checked); neither `feedbackTag.js` nor `tests/test_feedback_tag_node.py` is guarded by CODEOWNERS.

Facts on main (origin/main d7648cf07, read):
- `feedbackTag.js:30` `SETTINGS_NAMES` maps 14 keys to: "" and projects "Projects", people "People", profile "Profile", folder "Folder", brand "Brand", theme "Theme", appearance "Appearance", reports "Reports", backups "Backups", data "Data", claude "Claude and AI", logs "Logs and diagnostics", version "Version and updates". The data entry is already "Data" (commit bdd0d4bc7). `:45` builds `Settings, <name>`. `pageWords` has no Classic or Cards check (`classicTheme` is not used in the file).
- `Views.jsx:124-130` `GROUPS_CLASSIC` (Classic menu) holds the new names: profile "Profile", appearance "Look", projects "Projects overview", backups "Backups", reports "Reports and pages", brand "Brand and publishing", people "People", claude "ask clark", data "Data", version "Version and updates", logs "Logs and diagnostics". `OLD_SLUGS` (`:131`) opens folder as brand and theme as appearance. `GROUPS` (`:116-123`) is the Cards menu and keeps the old names. So S1a IS on main now (the earlier note that it was not is out of date).
- `tests/test_feedback_tag_node.py`: `test_page_words` (113-115) asserts "Settings, Appearance" and "Settings, Projects"; `test_page_words_every_settings_page_name` (153-158) asserts the old names for 12 slugs; line 85-86 passes the text 'Settings, Appearance' to `contextLines` as an input string and does not read `SETTINGS_NAMES`. `test_page_words_use_the_new_settings_names` is absent on main (0 hits), so it is NEW.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | On the page that was "Claude and AI", the tag names the new page name. | `pageWords({view:'settings',page:'claude'})` returns "Settings, ask clark" (joined form: Open question 2; the name "ask clark" is approved); "Claude and AI" appears 0 times | 1400 and 900 | light and dark | `feedbackTag.js:30`, `:45`; `gates/NEW-WORDS.md:1661` | NEW (to write): tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names |
| AP2 | On the page "data" the tag names "Data". | `pageWords({view:'settings',page:'data'})` returns "Settings, Data" (joined form: Open question 2; the name "Data" is approved); "Export and import" appears 0 times | 1400 and 900 | light and dark | `feedbackTag.js:30`; `NEW-WORDS.md:1661` | NEW (to write): same test |
| AP3 | On every other renamed page the tag names the page by the name the Classic Settings menu shows. | appearance "Look", reports "Reports and pages", brand "Brand and publishing", projects and the first page "Projects overview"; theme and folder as Open question 1 | 1400 and 900 | light and dark | `Views.jsx:124-130`; `NEW-WORDS.md:1531`, `:1661` | NEW (to write): same test, and test_page_words_old_slugs_follow_the_menu, test_page_words_first_page_is_projects_overview |
| AP4 | One test pins the names to the Classic menu, so the tag and the menu cannot drift again; the existing tests that assert the old words are changed to the new ones. | the test checks every slug of `GROUPS_CLASSIC`; 0 old names left in the tests | no layout | no layout | `tests/test_feedback_tag_node.py:113-115`, `:153-158` | test_page_words and test_page_words_every_settings_page_name (BUILT, changed in the PR, said in the PR); test_page_words_match_the_classic_menu (NEW) |

## Words

Names approved in `gates/NEW-WORDS.md`: "ask clark" and "Data" (line 1661, 20-11 06:3x), "Projects overview", "Look", "Reports and pages" and "Brand and publishing" (lines 1531 and 1661, 20-11 03:2x). The joined forms "Settings, ask clark" and "Settings, Data" are not written out in the log; the form Settings, then a comma, then the page name is the one built today (Open question 2). People, Profile, Backups, Logs and diagnostics, Version and updates keep their names in the Classic menu.

## Source of truth

- The ticket text (below); `NEW-WORDS.md:1305` (17-11 22:02: group names "You", "All projects", "Project settings", "Help and about"; "Not built in 1a: Defaults page, Feedback page, Look rename, Projects overview rename"), `:1531`, `:1661`.
- Code on origin/main d7648cf07: `feedbackTag.js:30`, `:45`; `Views.jsx:116-131`; `tests/test_feedback_tag_node.py:85-86`, `:113-115`, `:153-158`.
- The Product Manager's comment on row 1299 that lists the page names (not on this box, not read).
- Not checked: by eye at 1400 and 900, light and dark; nothing was run.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d7648cf07: 0 hits for `feedbackTag` and `test_feedback_tag`.

## Open questions

1. Do the old slugs "theme" and "folder" read "Look" and "Brand and publishing" (as the menu opens them through `OLD_SLUGS`)? owner: Product Manager; ruling: answered. Recommended: yes, as in case 6. Product Manager 27-11 16:25: YES, theme = Look, folder = Brand and publishing.
2. Joined forms "Settings, ask clark" and "Settings, Data" (the page name after "Settings, ", as built today). owner: Head; ruling: answered. Recommended: approve the form as built. Head 27-11 16:22: YES, joined forms as built.
3. The tag has no Classic check, and the Cards menu keeps the old names (`Views.jsx:116-123`). Should the tag write the new names in Cards too? owner: Product Manager; ruling: answered. Recommended: yes, the ticket says Classic only and Cards is frozen, so the tag writes the new names everywhere. Product Manager 27-11 16:27: YES, the tag writes the new names in every theme, no Classic check; the Cards menu itself stays untouched (frozen).
4. Priority label and owner of this defect. owner: Head; ruling: open (not a build blocker).

## Definition of done

DoD-1 | AP1: the tag names the "claude" page "Settings, ask clark" | tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names (NEW)
DoD-2 | AP2: the tag names the "data" page "Settings, Data" | tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names (NEW)
DoD-3 | AP3: each renamed page uses the name its Classic Settings menu entry shows | tests/test_feedback_tag_node.py::test_page_words_use_the_new_settings_names (NEW)
DoD-4 | AP4: every Classic menu slug is pinned; the old-words tests are changed | tests/test_feedback_tag_node.py::test_page_words_match_the_classic_menu (NEW)
DoD-5 | 0 old words in the code: `git grep -n -e "Claude and AI" -e "Appearance" -e "Export and import" -- src/clark/page/src/logic/feedbackTag.js` prints nothing | command

Signed: AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim; the two release words in the first and second lines are removed, as a body holds no release number):

> Row 1299 S1a shipped with the Settings sidebar regrouped and renamed (Look, Reports and pages, Brand and publishing, Data, ask clark ...).
>
> To do:
> - The Feedback tag (feedbackTag.js) still names pages with the old words, for example 'Settings, Appearance'. Use the new page names, with the test that pins them.
>
> Until then: the tag names the old pages.
