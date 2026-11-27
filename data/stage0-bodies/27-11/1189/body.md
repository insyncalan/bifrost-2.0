**Epic (Design and Feature in kind; no labels on the ticket), Classic only (Cards frozen), widths 1400 and 900. The work sits in the child rows 1188, 1190, 1191, 1192, 1193, 1194 and 1195; this row is the checklist that every in-place Dashboard section comes from a library template. The release is set on the board and the ledger, not in this body. The review of 22-11 (comment 7084261219) found no numbered points: these are they.**

Code read on origin/main d7648cf07 (`git -C ... show|grep`, nothing run).

## Scope in and out

In: every section of the in-place Dashboard (Edit and View) comes from a template in `src/clark/page/src/logic/templates.js`, none from a hand-coded built-in branch in `src/clark/page/src/components/Section.jsx`. The Human's order (14-11, quoted in the row): "Important thing is that the Dashboard is template built. Modular from our library." The rule for every row (quoted from the body): a section moves to its template only when the template does everything the built-in does today (editing in place, View, Word, Excel, the published file, existing reports keep their words); until then the built-in stays; no row is removed before its replacement is built.
Out: the redesign of any section (comment 6881846510, 14-11: Milestones, At a glance and Use Cases are standalone templates that work exactly as today's sections, no redesign); the Work items list layout (child 1195); Cards.
Child rows (GitHub state read 27-11): 1188, 1190, 1191, 1192, 1193, 1194 and 1195 are all CLOSED. Stage and ledger values of the children: NOT CHECKED (the ledger was not read in this review); who closed them: NOT CHECKED.
Facts on main: `src/clark/default_sections.py` lists 11 default entries: a report headline (`reportheadline`), At a glance (`glancetemplate`), Header and This week and Next week as `text`; Milestones (`milestones`) and Use cases (`usecases`) as the older types; Risks and issues, Open actions and Decisions as `workitems` with a saved filter (row 1193); and Documents as `doclinks` (row 1194). `Section.jsx:68` still branches on `glance`, `usecases` and `milestones` and `:70` on `docs` before it looks for a template. `templates.js` (read, `:49`, `:62`, `:85`) has a `glance-template` entry (type glancetemplate), a `docs-links` entry (type doclinks) and a `current-state` entry named Header and Text, and no entry for Use Cases or Milestones. Whether the 4 old-type branches serve only reports made before the change: NOT CHECKED.
Mutation sweep: not run (UI); none of the files is guarded by CODEOWNERS.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A built-in branch is removed only when its template does all 6 things the built-in does: edit in place, View, Word, Excel, the published file, and existing reports keep their words. | 6 checks per section, 0 built-in branches removed before its replacement is built | 1400 and 900 | light and dark | row body, "Rule for every row"; `Section.jsx:68-70` | NEW (to write): tests/test_dashboard_template_built_1189.py::test_a_built_in_branch_is_removed_only_with_its_template |
| AP2 | Use Cases is a standalone library template that works exactly as today's Use case summary section (child 1191). | 1 template entry of type usecases in `TEMPLATES`; 0 changes to what the section shows | 1400 and 900 | light and dark | comment 6881846510; `Section.jsx:68`; `templates.js` | NEW (to write): tests/test_dashboard_template_built_1189.py::test_use_cases_comes_from_a_library_template |
| AP3 | Milestones is a standalone library template that works exactly as today's Milestones section (child 1192). | 1 template entry of type milestones in `TEMPLATES`; 0 changes to what the section shows | 1400 and 900 | light and dark | comment 6881846510; `Section.jsx:68`; `templates.js` | NEW (to write): tests/test_dashboard_template_built_1189.py::test_milestones_comes_from_a_library_template |
| AP4 | Supporting documents comes from the Documents and links template (child 1194, closed on GitHub). | `Section.jsx:70` `docs` branch removed in 1 step after the `doclinks` template does all of AP1's 6 checks | 1400 and 900 | light and dark | row body, table row 11; `Section.jsx:70`; `templates.js` doclinks entry | NEW (to write): tests/test_dashboard_template_built_1189.py::test_supporting_documents_comes_from_the_documents_and_links_template |
| AP5 | A new project's Dashboard has Risks and issues, Open actions and Decisions as Work items lists already filtered to their items (comment 6881867081, child 1193). | 3 `workitems` sections in `default_sections.py`, each with its saved filter, in a new project only; an existing report keeps its own sections | 1400 and 900 | light and dark | comment 6881867081; `default_sections.py` (read) | NEW (to write): tests/test_sections_store.py::test_default_sections_has_three_filtered_work_items_lists (the file exists on main; its test names are NOT CHECKED) |
| AP6 | The At a glance section comes from the glance template and the older built-in branch has no report left that needs it. | 1 template (`glance-template`); `Section.jsx:68` `glance` branch removed only when 0 reports still use type glance | 1400 and 900 | light and dark | `templates.js` glance-template entry; `Section.jsx:68` | NEW (to write): tests/test_dashboard_template_built_1189.py::test_at_a_glance_comes_from_the_glance_template |

## Five items

Size: L
Split: the work is already split into the child rows 1188, 1190, 1191, 1192, 1193, 1194 and 1195 (all closed on GitHub, read 27-11); this row holds only the check that no built-in branch is left, in one test file.
Risk: visible UI
Test cases:
1. A built-in branch is removed only when its template does all 6 checks (AP1) | test: tests/test_dashboard_template_built_1189.py::test_a_built_in_branch_is_removed_only_with_its_template
2. Use Cases comes from a library template entry (AP2) | test: tests/test_dashboard_template_built_1189.py::test_use_cases_comes_from_a_library_template
3. Milestones comes from a library template entry (AP3) | test: tests/test_dashboard_template_built_1189.py::test_milestones_comes_from_a_library_template
4. Supporting documents comes from the doclinks template (AP4) | test: tests/test_dashboard_template_built_1189.py::test_supporting_documents_comes_from_the_documents_and_links_template
5. A new project has 3 filtered Work items lists (AP5) | test: tests/test_sections_store.py::test_default_sections_has_three_filtered_work_items_lists
6. At a glance comes from the glance template (AP6) | test: tests/test_dashboard_template_built_1189.py::test_at_a_glance_comes_from_the_glance_template
7. Every type in `default_sections.py` has a `TEMPLATES` entry or is a listed older type kept for existing reports | test: tests/test_dashboard_template_built_1189.py::test_every_default_section_type_has_a_template
8. An existing report with an older section type still opens and shows its words | test: tests/test_dashboard_template_built_1189.py::test_existing_report_with_older_type_keeps_its_words
9. The published file draws the same sections as the in-place View for each templated section | test: tests/test_dashboard_template_built_1189.py::test_published_file_matches_view_for_templated_sections
10. Word and Excel exports of a templated section equal the export of the built-in it replaces | test: tests/test_dashboard_template_built_1189.py::test_word_and_excel_export_match_built_in
All 10 tests are NEW (to write) or, for case 5, an existing file with an unread test list; none run in this review. Checked by the Ready lint plus the Sonnet assessment (not by a lead or PM): result recorded by the gate, not here.

## Words

No string is added by this row. The names and descriptions of each template belong to its child row and need the Head's approval and a NEW-WORDS entry there. The Human's 14-11 answer (comment 6879454487) approved the Current state wording; it is not repeated here.

## Source of truth

- The row body and comments 6879454487 and 6881846510 (14-11), 6881867081 (14-11, 18:01), 7059528500 and 7059885878 (21-11, release moves, no release word kept here), 7084261219 (22-11 review), 7118956811 (24-11 approve, limited scope).
- Code on origin/main d7648cf07: `src/clark/default_sections.py`, `src/clark/page/src/components/Section.jsx:10`, `:68-70`, `src/clark/page/src/logic/templates.js:49`, `:62`, `:85`.
- The body's old cite `Section.jsx:51-66` had drifted: the built-in branches are at `:68-70`.
- Not checked: whether the old-type branches still serve existing reports; the child rows' own bodies; every test name (all NEW unless marked); any run.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d7648cf07 does not list `Section.jsx`, `templates.js` or `default_sections.py` (grep, no match).

## Open questions

1. A published file deliberately does not draw Current state (`Section.jsx:10`: "a product decision"); keep it out behind a flag or accept it in? owner: Human; ruling: open (recommended: keep it out, as today).
2. When is the epic done: when the children are closed, or only when AP2, AP3, AP4 and AP6 hold on main? owner: Head; ruling: open (recommended: when all of AP1 to AP6 hold, checked by the Product Manager).
3. Is a per-row test file the right place, or does each child row hold its own tests? owner: Product Manager; ruling: answered (recommended: the child rows hold the tests and this row's tests check only that no built-in branch is left). ruling: Product Manager 27-11 16:25: YES, the child rows hold their own tests; this row's tests only check that no built-in branch is left.

## Definition of done

DoD-1 | AP1: no built-in branch removed before its template does all 6 checks | tests/test_dashboard_template_built_1189.py::test_a_built_in_branch_is_removed_only_with_its_template (NEW)
DoD-2 | AP2: Use Cases comes from a library template | tests/test_dashboard_template_built_1189.py::test_use_cases_comes_from_a_library_template (NEW)
DoD-3 | AP3: Milestones comes from a library template | tests/test_dashboard_template_built_1189.py::test_milestones_comes_from_a_library_template (NEW)
DoD-4 | AP4: Supporting documents comes from the Documents and links template | tests/test_dashboard_template_built_1189.py::test_supporting_documents_comes_from_the_documents_and_links_template (NEW)
DoD-5 | AP5: a new project has 3 filtered Work items lists | tests/test_sections_store.py::test_default_sections_has_three_filtered_work_items_lists (NEW)
DoD-6 | AP6: At a glance comes from the glance template | tests/test_dashboard_template_built_1189.py::test_at_a_glance_comes_from_the_glance_template (NEW)
DoD-7 | `grep -nE 'section.type === "(glance|usecases|milestones|docs)"' src/clark/page/src/components/Section.jsx` returns 0 lines once DoD-1 to DoD-6 hold | command

Signed: AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim except: person names replaced by roles and the release line removed, as releases are set on the board):

> The Human 14-11-2026: "Important thing is that the Dashboard is template built. Modular from our library." Every section of the in-place Dashboard (the page clark serves in Edit and View) comes from a template in the library (logic/templates.js), none from a hand-coded built-in branch in `components/Section.jsx:51-66`.
>
> ## Today (checked in code, origin/main 14-11)
> Of the 11 default sections (`default_sections.py`) only Summary, This week and Next week are library templates (Text). Current state, At a glance, Use case summary, Milestones, Risks and issues, Open actions, Decisions and Supporting documents are built-in types, each with its own View and Edit component.
>
> ## The Human's plan, row by row
> | # | Section | The Human's order | Ticket |
> |---|---|---|---|
> | 1 | Current state | Replace the built-in with the library's Current state template; heading prefilled "Current State", text prefilled with a line guiding the user to write the project's current state at a high level | #1188 |
> | 2 | At a glance | Create a template "At a glance"; when built it becomes the in-place section | #1190 |
> | 3 | Use case summary | Create a template "Use Cases"; same | #1191 |
> | 4 | Milestones | Create a template "Milestones"; same | #1192 |
> | 5-7 | Summary, This week, Next week | The in-place Dashboard uses the templates, prefilled | #1193 |
> | 8 | Risks and issues | "Work items list" filtered to risks and issues: will it work? | #1193 (answer inside) |
> | 9, 10 | Open actions, Decisions | "Work items list" with filters | #1193 |
> | 11 | Supporting documents | Design how Documents and links is used by the editor and looks in View; once designed and built it becomes the in-place section, with its wording | #1194 |
>
> ## Rule for every row
> A section moves to its template only when the template does everything the built-in does today (editing in place, View, Word, Excel, the published file, existing reports keep their words). Until then the built-in stays. No row is removed before its replacement is built.
>
> ## Decisions waiting (the Human or the Head)
> - A published file today deliberately does not draw Current state (Section.jsx header: "a product decision"). A text section is drawn. Keep it out (a flag) or accept?
> - New wording (prefill line, template names and descriptions) needs the Head's approval and a NEW-WORDS.md entry.
