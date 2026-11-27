**Settings: Defaults page, defaults rule and brand default store. Sub-ticket (a) of the Epic row 1706 ("Settings: Defaults page, bulk actions bar, several projects in one workbook"); row to be filed. Parent points: AP2, AP3, AP4, AP5, AP6, AP7, AP8.**

Release: this sub is release none; parent row 1706 is release 1.4 (the Head ruling 28-11-2026 01:01 Dubai: row 1706 becomes an Epic parent with 3 subs: A Defaults page (AP2 to AP8), B bulk bar, sizes and dark tokens (AP1, AP12, AP13), C several projects in one workbook (AP9 to AP11)). Epics merge whole, only complete epics go to QA. Classic only (Cards is frozen); 1400 first, then 900.

Code read on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae (`git fetch origin main`, `git show origin/main:path | sed -n`, nothing run).

## Scope in and out

In: the Defaults page under All projects (between Projects overview and Backups), the defaults rule, the sub-lines, the Copy my backups to row, the brand default store step, the amber override tag. The page is an install-level screen on a store that is already on main (row 1300).
Scope ruling (Owner, comment 7190982700 on #1299, 26-11-2026 15:38 Dubai, verbatim): "Scope ruling by the owner, 26-11-2026 (answer 1299-A, option 1): AP16 to AP26, AP31 and AP32 (the Defaults page, the bulk actions bar, several projects in one workbook and import by Project code, the bulk bar and banner sizes, the dark tokens for tabs and amber tags) move to the new row #1706, release 1.4."
Out: sub B (bulk bar, overview sizes, dark tokens) and sub C (several projects in one workbook); the two ask clark rows (they left Defaults, ruling H6); Backups gets no project tabs; the other points of #1299.
Facts on main:
- `install_defaults` exists: `src/clark/schema.sql:455-462` (columns id, review_days `:457` DEFAULT 14, gantt_editor, gantt_client, gantt_name, updated_at; no brand column); frozen copy `INSTALL_DEFAULTS_DDL` opens at `src/clark/store.py:3225`; `SCHEMA_VERSION = 39` at `store.py:42`; step `migrate_install_defaults` at `store.py:3237`; the pin test is `tests/test_install_defaults_store.py:112` (`test_the_frozen_statements_match_schema_sql`). The row text cite "schema.sql:450" is stale: review_days is at `schema.sql:457`.
- No Defaults page file on main: `src/clark/page/src/edit/Defaults.jsx` is NEW. `src/clark/page/src/edit/settingsDefaults.js` and `settingsDefaults.json` exist (the values). The page list file is `src/clark/page/src/components/Views.jsx` (308 lines; the parent text cites it without the folder, which is `components/`, not `edit/`).
- The read-only overview exists (row 1299 S3): `src/clark/page/src/edit/ProjectsOverview.jsx:1-15` (columns Project, Asking, Brand, Read folders, Review days, Client folder, Last backup at `:8`; `brandWords` at `:15` gives "clark default" for brand "generic"), mounted at `src/clark/page/src/edit/Projects.jsx:77`; server side `src/clark/projects_overview.py:131` reads `install_defaults.review_days`.
- Review days refusal: `src/clark/changes.py:184` `BAD_REVIEW_DAYS` and `src/clark/page/src/edit/ReviewDays.jsx:13` `REFUSED` both read "Choose a whole number of days from 1 to 365. Nothing was changed."
- Copy my backups to: `src/clark/settings.py:171` `BACKUP_COPY_FOLDER = "backup_copy_folder"`, reader `settings.py:212` (`backup_copy_folder`), writer `:219` (`set_backup_copy_folder`); read at `src/clark/backup.py:452`; the input sits today in `src/clark/page/src/edit/Safety.jsx` (comment at `:13`, row 622).
- Amber: the Classic amber text token on main is `--status-amber-text` (used at `src/clark/page/shell.css:116`, `:174`, `:291`); the dark amber ground `#352A10` is `--tone-amber-tint` in `src/clark/themes/prototype-2.0/tokens.css:26` and `:43` (pinned by `tests/test_theme_prototype_pinned.py:80`). The parent text said 0 hits for the hex; that was a case-sensitive search, the hex is on main in upper case.
- The mock-up `FINAL-settings-A7` lives in the clark-plan repo (`mockups/1299-settings-restructure/html/`), not in this tree: its line cites (`:36`, `:82-83`) are NOT CHECKED here; they are quoted from ruling comment 7055248031 (21-11 05:36 Dubai).
Size: 7 points, 5 new test files, 1 deliverable: within Rule 4 (5 test files).
Mutation sweep: AP7 is a guarded store step; the mutation table is listed before the first push (see Guarded).

## Numbered points

| # | From parent | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP2 | Defaults page under All projects between Projects overview and Backups. | Group "Defaults for new and existing projects" with rows in order Brand, Not reviewed after (days), Copy my backups to; group "When something differs" with the row "Show overrides in the Projects overview" (help "The amber override tag next to a value", switch default on); the 2 ask clark rows are not here; NEW file Defaults.jsx, files components/Views.jsx | 1400, 900 | Classic light, Classic dark | comment 7055248031 (21-11 05:36 Dubai) H6; mock-up FINAL-settings-A7.html:82-83 (NOT CHECKED here) | NEW (to write): tests/test_settings_defaults_1299.py::test_defaults_page_groups_and_rows |
| AP2 | AP3 | Defaults rule (no layout: server rule). | A project value wins; a value equal to the default counts as following it; Reset on a project writes the default back; 1 default, no override table; files changes.py and the install_defaults store | no layout | no layout | comment 7055248031 (21-11 05:36 Dubai) H1, H2 (H1 replaces the 20-11 03:22 line "Reset removes the project's value") | NEW (to write): tests/test_defaults_resolution_1299.py::test_project_wins_equal_follows_reset_writes_default |
| AP3 | AP4 | Not reviewed after (days) on the Defaults page. | whole number 1 to 365, default 14 from `install_defaults.review_days` (`schema.sql:457`), input 70px wide, refusal `ReviewDays.jsx:13` REFUSED "Choose a whole number of days from 1 to 365. Nothing was changed."; files ReviewDays.jsx, Defaults.jsx | 1400, 900 | Classic light, Classic dark | comment 7055248031 (21-11 05:36 Dubai) H6; mock-up line 82 `inp(...,70)` (NOT CHECKED here) | NEW (to write): tests/test_settings_defaults_1299.py::test_review_days_default_70px_and_refusal |
| AP4 | AP5 | Sub-line on the Brand and Not reviewed rows. | "Used by N of M projects; K override it"; "Used by 1 of 1 project"; "1 overrides it", "2 override it", "none override it" (K = 0); file Defaults.jsx | 1400, 900 | Classic light, Classic dark | comment 7055248031 (21-11 05:36 Dubai) H6, H7; comment 7054117972 (21-11 04:27 Dubai) (2) | NEW (to write): tests/test_defaults_usedby_1299.py::test_used_by_line_and_singulars |
| AP5 | AP6 | Copy my backups to on the Defaults page. | 1 input for the computer, help "One place for every project's backups", no Used by line, no override tag; reads and writes settings.json `backup_copy_folder` (`settings.py:212`, `:219`; `backup.py:452`); not moved into install_defaults; files Defaults.jsx, settings.py | 1400, 900 | Classic light, Classic dark | comment 7055248031 (21-11 05:36 Dubai) H3 | NEW (to write): tests/test_settings_defaults_backup_1299.py::test_backup_copy_folder_row |
| AP6 | AP7 | Brand default (no layout: store step). | A brand id in install_defaults through a guarded store step (new column, `SCHEMA_VERSION` 39 bumped, 2 named reads); a new project starts with it; "generic" shows as "clark default" (`ProjectsOverview.jsx:15`); files schema.sql, store.py (`INSTALL_DEFAULTS_DDL` `:3225`, new step after `:3237`), `tests/test_install_defaults_store.py:112` must still match schema.sql; the line in store.py where a project is created is NOT FOUND on main by this read (ruling H4: the builder's to find) | no layout | no layout | comment 7055248031 (21-11 05:36 Dubai) H4; comment 7054117972 (21-11 04:27 Dubai) (1) | NEW (to write): tests/test_defaults_brand_store_1299.py::test_brand_default_column_and_new_project_start |
| AP7 | AP8 | Amber override tag on the Defaults and overview values. | Uses the Classic amber text token (`--status-amber-text`, `shell.css:116`) on the dark amber ground `--tone-amber-tint` #352A10 (`tokens.css:26`, `:43`); shows only when "Show overrides in the Projects overview" is on, hidden when off; files shell.css, Defaults.jsx | 1400, 900 | Classic light, Classic dark | comment 7055248031 (21-11 05:36 Dubai) H6; mock-up line 36 (NOT CHECKED here) | NEW (to write): tests/test_settings_defaults_1299.py::test_amber_tag_on_and_off |

## Words

APPROVED in NEW-WORDS (tower copy /home/creaite/wo/gates/NEW-WORDS.md, grepped 28-11): "Defaults for new and existing projects", "When something differs", "Show overrides in the Projects overview", "The amber override tag next to a value", "Not reviewed after (days)", "Copy my backups to", "One place for every project's backups", "Used by N of M projects", "Used by 1 of 1 project", "override it", "clark default".
Approved by the Head 28-11 00:56 Dubai, as written, tower NEW-WORDS.md line 2473: "1 overrides it", "2 override it", "none override it".
No other new words in this sub.

## Source of truth

- Cites: `src/clark/schema.sql:455`, `src/clark/store.py:3225`, `src/clark/changes.py:184`, `src/clark/page/src/edit/ReviewDays.jsx:13`, `src/clark/settings.py:212`, `src/clark/backup.py:452`, `src/clark/themes/prototype-2.0/tokens.css:26`; comments 7190982700, 7055248031, 7054117972.
- The parent row 1706 body, ledger copy fetched 28-11 00:52 Dubai (`dume_cli.py body 1706`), and the #1299 comments read from the ledger store (all times Dubai = created_at + 4h).
- Code on origin/main ee525fb5b as named in Scope.
- Not checked: any run; the mock-up lines (repo clark-plan); the ledger stage and board fields of the sub (row to be filed).

## Guarded / ask

Guarded: yes. AP6 is a guarded store step (schema.sql, store.py, version bump; needs 2 named reads and a mutation table per decision 21-11 04:27, comment 7054117972). CODEOWNERS (`.github/CODEOWNERS`) was read for the first 20 lines only in the parent read: none of the files named here appeared; the rest NOT CHECKED. Reads owed: 2 for AP6 (the Head's and another lead's).

## Open questions

1. Reset rule: the 20-11 03:22 answer 4 says Reset removes the project's value; ruling H1 (21-11 05:36 Dubai) says Reset writes the default back; AP2 uses the later one. owner: Product Manager; ruling: 21-11 05:36 Dubai (comment 7055248031) H1: "Reset on a project writes the default value back".
2. AP6: where a new project is created in `store.py` is not cited. owner: the builder; ruling: open until the build (ruling H4 names it the builder's to find).

## Definition of done

DoD-1 | AP1: Defaults page groups and rows in order | tests/test_settings_defaults_1299.py::test_defaults_page_groups_and_rows (NEW; 1 test, 2 groups, 4 rows)
DoD-2 | AP2: project wins, equal follows, Reset writes the default | tests/test_defaults_resolution_1299.py::test_project_wins_equal_follows_reset_writes_default (NEW; 1 test)
DoD-3 | AP3: days 1 to 365, default 14, 70px input, refusal | tests/test_settings_defaults_1299.py::test_review_days_default_70px_and_refusal (NEW; 1 test, refusal text exactly as `ReviewDays.jsx:13`)
DoD-4 | AP4: Used by line and 3 override forms | tests/test_defaults_usedby_1299.py::test_used_by_line_and_singulars (NEW; 1 test, 4 forms)
DoD-5 | AP5: Copy my backups to reads and writes backup_copy_folder | tests/test_settings_defaults_backup_1299.py::test_backup_copy_folder_row (NEW; 1 test)
DoD-6 | AP6: brand column, version bump, new project starts with it | tests/test_defaults_brand_store_1299.py::test_brand_default_column_and_new_project_start (NEW; 1 test) and tests/test_install_defaults_store.py::test_the_frozen_statements_match_schema_sql still passes (def at `:112`; class name NOT CHECKED); mutation table listed before the first push
DoD-7 | AP7: amber tag on 1, off 0 | tests/test_settings_defaults_1299.py::test_amber_tag_on_and_off (NEW; 1 test)

Every new test file also runs tests/test_platform_source.py and every test that walks tests/ (rule of 26-11). Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head. The sub closes with its own done-check; the Epic row 1706 closes when all 3 subs are closed.

## Original ticket text

Parent row 1706 (Epic parent), the owner's ruling quoted in Scope; the parent's points AP2 to AP8 are renumbered AP1 to AP7 here with the "From parent" column. The parent text for these points is the #1299 AP17 to AP23 text, carried over as written in the parent body (`dume_cli.py body 1706`).

Signed: the lead (AI lead), draft 28-11-2026, for Product Manager review.
