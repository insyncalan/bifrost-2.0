**Fault.** A new project has no built-in raid, actions or decisions sections (its default report uses Work items lists), so the Key figures live tiles vanish from the View and the published file (logic/publishable.js hiddenTypes), while Edit offered them with no sign. Of 4 figures, the live ones drop (checked 19-11: 3 live + 1 typed shows 1 of 4).

**Should be (Human 19-11).** For a new project, hide the Key figures live tiles: not shown and not offered in View, file and Edit. The user adds them later. No warning, no new UI. No mockup.

## Scope
- In: the Key figures live tiles for a new project, in View, the published file, Edit and the section-templates picker (logic/templates.js, Key figures four and three).
- Out: "This week cards" is dropped (Human 19-11 21:43: "This week cards is dropped. Scope is the Key figures live tiles only"; confirmed Human 20-11 08:35). Old projects keep their built-in sections and their saved live slots unchanged (PM ruling 19-11). Dark mode (separate dark audit). Fix ONLY the identified delta, no rework.
- Ruling Q2 (PM 19-11): offer a live metric in Edit only when its kind's section exists (per metric); hide the whole "Live from the project" option only when all three are absent.

## Already on origin/main (checked 27-11 at d7648cf07, code read, tests not run)
- View and file hide the live tiles: logic/publishable.js:43 and :50 (hiddenTypes), templates/figures.js:51 liveFigures.
- Edit offers a live metric only while its section exists: templates/figures.js:43 metricsOffered; edit/templates/FiguresEdit.jsx:25 and :51.
- Tests: tests/_tpl_figures.py test_edit_offers_a_live_figure_only_while_its_section_is_there (:293), test_a_hidden_section_leaves_its_live_figure_out (:327), test_edit_offers_no_live_source_for_a_new_project_and_all_three_for_one_with_the_sections (:433).

## Remaining delta (what this ticket still builds)
1. The section-templates picker entries Key figures four and three (logic/templates.js:43-46, `holds` lists "Figure · live") still describe live figures for a new project: make the picker not offer or list them there.
2. No test covers a saved live slot whose section is later hidden: FiguresEdit.jsx:57 keeps its metric (by the ruling); pin that with a test.
- Not in scope (separate next item, not blocking): a 900 px test.
- How the picker should drop the live wording (data-driven `holds` or other): NOT CHECKED, the builder reads logic/templates.js and its callers first.

## Five items
Size: S
Split: none, one coherent piece (templates.js picker entry plus one test file)
Risk: visible UI
Test cases:
1. For a new project the Key figures four picker entry lists no live figure | test: test_picker_key_figures_four_lists_no_live_for_a_new_project
2. For a new project the Key figures three picker entry lists no live figure | test: test_picker_key_figures_three_lists_no_live_for_a_new_project
3. For a project with all three built-in sections the picker still lists live figures on both entries | test: test_picker_lists_live_figures_when_all_sections_exist
4. A project with only one of the three sections lists live in the picker (per-metric rule, Q2) | test: test_picker_lists_live_when_one_section_exists
5. Edit offers no "Live from the project" source for a new project | test: test_edit_offers_no_live_source_for_a_new_project_and_all_three_for_one_with_the_sections
6. Edit offers a live metric only while its section is there | test: test_edit_offers_a_live_figure_only_while_its_section_is_there
7. A hidden section leaves its live figure out of the page and the file | test: test_a_hidden_section_leaves_its_live_figure_out
8. The file carries no live tile and no hidden item for a new project | test: test_a_hidden_section_is_not_in_the_file
9. A saved live slot whose section is later hidden keeps its metric in Edit (old-project rule) | test: test_a_saved_live_slot_keeps_its_metric_when_its_section_is_hidden
10. A typed figure stays offered and drawn for a new project | test: test_a_typed_figure_carries_its_words_and_its_as_of_date_and_nothing_else
11. View draws the typed figure and leaves an empty template out | test: test_view_draws_the_figures_and_leaves_an_empty_template_out
12. An old project with its built-in sections keeps live figures in View, file and Edit unchanged | test: test_live_figures_in_the_page_match_those_publish_works_out
Checked by Sonnet plus the lint: result recorded in a ticket comment.

## Definition of Done
- [ ] Remaining delta 1: `grep -n "Figure · live" src/clark/page/src/logic/templates.js` shows no live wording reaching a new project's picker (the new test in case 1 and 2 passes).
- [ ] Remaining delta 2: test_a_saved_live_slot_keeps_its_metric_when_its_section_is_hidden exists and passes.
- [ ] Test cases 1-12 pass via the project test runner (tests/_tpl_figures.py via test_tpl_figures3.py and test_tpl_figures4.py).
- [ ] No "This week cards" change in the diff (`git diff origin/main --stat` shows only templates.js and tests).
- [ ] No new UI and no warning text in the diff.
- [ ] By-eye check of the picker and Edit on a new project at 1400 (Classic): no live figure offered; old project unchanged. Human verifies (label needs-alan).

## Open questions
- none open (Q1-Q3 ruled; the missing audit folder dev.env/comms/audit-132-visual-motion-19-11 was not seen: NOT CHECKED).
