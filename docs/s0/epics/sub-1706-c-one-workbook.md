**Data: several projects in one workbook, import by Project code. Sub-ticket (c) of the Epic row 1706 ("Settings: Defaults page, bulk actions bar, several projects in one workbook"); row to be filed. Parent points: AP9, AP10, AP11.**

Release: this sub is release none; parent row 1706 is release 1.4 (the Head ruling 28-11-2026 01:01 Dubai: row 1706 becomes an Epic parent with 3 subs: A Defaults page (AP2 to AP8), B bulk bar, sizes and dark tokens (AP1, AP12, AP13), C several projects in one workbook (AP9 to AP11)). Epics merge whole, only complete epics go to QA. Classic only (Cards is frozen); 1400 first, then 900.

Code read on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae (`git fetch origin main`, `git show origin/main:path | sed -n`, nothing run).

## Scope in and out

In: Settings, Data: the "Projects included" list and the multi-project Excel export, the import that routes rows by the Project code column, and the two refusals for an unknown or unticked project.
Scope ruling (Owner, comment 7190982700 on #1299, 26-11-2026 15:38 Dubai, verbatim): "Scope ruling by the owner, 26-11-2026 (answer 1299-A, option 1): AP16 to AP26, AP31 and AP32 (the Defaults page, the bulk actions bar, several projects in one workbook and import by Project code, the bulk bar and banner sizes, the dark tokens for tabs and amber tags) move to the new row #1706, release 1.4."
Out: sub A (Defaults page) and sub B (bulk bar, sizes, dark tokens); Word stays on the tab project (Q15, comment 7027444665); the other points of #1299.
Facts on main:
- Data today: `src/clark/page/src/edit/Data.jsx` (54 lines, Export workbook and Import workbook for the tab project, imports `exportExcel` from ProfileMenu.jsx); `src/clark/page/src/logic/dataCard.js:10` `export: "Export workbook"`; the import box is `src/clark/page/src/edit/ImportWorkbook.jsx`.
- `src/clark/excel_import.py` exists; a read of its function names found no Project code column (the parent read: 0 hits for a "Project" code column; not re-run here). The words "Nothing was imported. clark has no project called" have 0 hits in src (parent read, `git grep`; not re-run here).
- Existing words on main for a neighbour rule: row 831 put the same two boxes (export and import) in the profile menu and Settings (`Data.jsx` comment).
Size: 3 points, 3 new test files, 1 deliverable: within Rule 4.
Mutation sweep: AP2 is the guarded import path: full mutation sweep first, listed before the first push.

## Numbered points

| # | From parent | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP9 | Data: several projects in one workbook. | Heading "Projects included" with a row per project; the tab project ticked and disabled with "The project in the tab. Always included."; aria "Include <code>"; "Data for <code>" or "Data for <n> projects"; button "Export workbook (<n>)"; note "One workbook, a Project column on every sheet"; Excel only, Word stays on the tab project (Q15); files Data.jsx, dataCard.js | 1400, 900 | Classic light, Classic dark | comment 6956392773 (17-11 21:57 Dubai) S5 row; comment 7025027663 (20-11 03:22 Dubai) answer 6; comment 7027444665 (20-11 05:24 Dubai) Q15 | NEW (to write): tests/test_data_projects_included_1299.py::test_projects_included_list_and_export_button |
| AP2 | AP10 | Data import by Project code (no layout: server rule). | Rows route by the locked Project code column (not the name); an empty cell goes to the tab project; a several-project import is 1 step with 1 Undo; a single-project file still imports as it does today; guarded import path: full mutation sweep first; files excel_import.py, ImportWorkbook.jsx | no layout | no layout | comment 7027444665 (20-11 05:24 Dubai) Q10, Q11, Q14 | NEW (to write): tests/test_import_project_column_1299.py::test_rows_route_by_project_code_with_one_undo |
| AP3 | AP11 | Unknown or unticked project in the file (refusal words). | One line per name "Nothing was imported. clark has no project called <name>."; a named project not ticked: "Nothing was imported. <name> is not ticked."; both checked right after the file is chosen, before any preview; 0 hits on origin/main src for the first line; files ImportWorkbook.jsx, excel_import.py | 1400, 900 | Classic light, Classic dark | comment 6956422969 (17-11 21:58 Dubai) item 3; comment 7027444665 (20-11 05:24 Dubai) Q12, Q13 | NEW (to write): tests/test_import_unknown_project_1299.py::test_unknown_and_unticked_project_refusals |

## Words

APPROVED in NEW-WORDS (tower copy /home/creaite/wo/gates/NEW-WORDS.md, grepped 28-11): "Projects included", "Nothing was imported" and "is not ticked" (3 lines each, exact full sentences not re-matched).
Approved by the Head 28-11 00:56 Dubai, as written, tower NEW-WORDS.md line 2473: "The project in the tab. Always included." NEEDS JARVIS (recorded approval); "Export workbook (<n>)" NEEDS JARVIS (recorded approval); the button on a changed page is the old word, on main at `dataCard.js:10`; "One workbook, a Project column on every sheet" NEEDS JARVIS (recorded approval); aria "Include <code>" NEEDS JARVIS (recorded approval); "Data for <code>" NEEDS JARVIS (recorded approval); "Data for <n> projects" NEEDS JARVIS (recorded approval).
Approved: "Include other projects" and "default to" (the Head 28-11 01:01 Dubai, NEW-WORDS tower line 1603).

## Source of truth

- Cites: `src/clark/page/src/edit/Data.jsx:1`, `src/clark/page/src/logic/dataCard.js:10`, `src/clark/excel_import.py:181`; comments 7190982700, 7027444665, 7025027663, 6956422969, 6956392773.
- The parent row 1706 body, ledger copy fetched 28-11 00:52 Dubai (`dume_cli.py body 1706`), and the #1299 comments from the ledger store (times Dubai = created_at + 4h).
- Code on origin/main ee525fb5b as named in Scope.
- Not checked: any run; the Project column on any sheet of the export (the parent read only); the bodies of excel_import.py and ImportWorkbook.jsx; the ledger stage and board fields of the sub (row to be filed).

## Guarded / ask

Guarded: yes. AP2 is the guarded import path (full mutation sweep first). CODEOWNERS (`.github/CODEOWNERS`) was read for the first 20 lines only in the parent read: none of the files named here appeared; the rest NOT CHECKED. Owed for AP2: two reads (the Head's and another lead's) and the full mutation sweep before the first push (the parent body listed 1 read; two is the lint's rule for a guarded flag).

## Open questions

1. Words "Include other projects" and "default to". owner: the Head; ruling: approved (the Head 28-11 01:01 Dubai, NEW-WORDS tower line 1603); the six strings above are approved as written (the Head 28-11 00:56 Dubai, NEW-WORDS tower line 2473).
2. Does the export put a Project column on every sheet today? owner: the builder; ruling: open until the build reads the export code.

## Definition of done

DoD-1 | AP1: Projects included list and Export workbook (<n>) | tests/test_data_projects_included_1299.py::test_projects_included_list_and_export_button (NEW; 1 test)
DoD-2 | AP2: rows route by Project code, 1 Undo, single-project file as before | tests/test_import_project_column_1299.py::test_rows_route_by_project_code_with_one_undo (NEW; 1 test); mutation sweep listed before the first push
DoD-3 | AP3: 2 refusal lines before any preview | tests/test_import_unknown_project_1299.py::test_unknown_and_unticked_project_refusals (NEW; 1 test, 2 refusals)

Every new test file also runs tests/test_platform_source.py and every test that walks tests/ (rule of 26-11). Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head. The sub closes with its own done-check; the Epic row 1706 closes when all 3 subs are closed.

## Original ticket text

Parent row 1706 (Epic parent), the owner's ruling quoted in Scope; the parent's points AP9, AP10, AP11 are renumbered AP1 to AP3 here with the "From parent" column. The parent text for these points is the #1299 AP24 to AP26 text, carried over as written in the parent body (`dume_cli.py body 1706`).

Signed: the lead (AI lead), draft 28-11-2026, for Product Manager review.
