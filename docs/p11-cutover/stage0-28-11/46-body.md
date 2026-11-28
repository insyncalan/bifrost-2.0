**Backlog (low), ON HOLD by the Human's decision of 28-10-2026: the report has one layout, Boxed, and no layout choice in Settings. Release and priority live on the board/ledger, not in this body. Code read on clark origin/main ece39f7b9 (read only, nothing run). This ticket is only worth building if the Human reverses that decision; the Head may not close it as declined: the Product Manager ruled it stays on hold (see Open questions).**

## Scope in and out

In (only if the Human reverses the hold): Settings shows three layout cards (Boxed standard, Health spine, Cover-led), the choice is saved through the one writer and `/api/change` with Undo, the dashboard and the published file draw it, and the Health tile and verdict sit in the spine or the cover.
Out now: everything. The Human's words (28-10-2026 16:48 UTC (20:48 Dubai)), in full: "Let's remove 'Report layout · Data Platform Pilot' completely and only have boxed as default - not in settings for selection. Move this to backlog low priority." Product ruling that followed: what the partial PR #49 put on a branch may stay as unexposed code; do NOT wire the Settings layout cards and do NOT write a `data-layout` marker; Boxed is the only layout drawn.
Epic/children: no epic. Depends (named in the old readiness comment, none read as open or closed here): the layout column, shell and tokens, publish (boxed), At a glance tiles, sections View/Edit, dark mode, the team-changes item. Related: PR #49 (partial, unmerged as far as main shows; state NOT CHECKED, no gh), the AI lead's review of 29-10 saying it must be rebuilt on the current Dashboard (`report_sections`, `slots`, `Glance`, `tools`).
Guarded paths if ever built: `store.py` (the layout value list at :132), `schema.sql` (CHECK at :19), `publish.py` (layout in published data, :101). A change to who may set the layout would raise Review from Light.

Facts on main (ece39f7b9, read): `schema.sql:19` keeps `layout ... CHECK (layout IN ('boxed','spine','cover'))`; `store.py:132` lists the same three; `publish.py:23` says spine and cover "render boxed in v0.1"; `publish.py:101` publishes the `layout` column. No `Spine.jsx`, no `LayoutCards.jsx`, no layout test file for spine or cover on main, and no `layOf` / `data-layout` marker for a report layout (the only `data-layout` hit is the board/list toggle in `WorkItems.jsx:327`). `Cover.jsx` on main is a different, existing component (not read here).

## Open questions

1. Close as declined (the Human removed the feature), or keep parked as Backlog low? owner: Product Manager; ruling: On hold, not declined (Product Manager ruling). The plan is to keep the row on hold, Backlog low; reopen work only if the Human reverses the decision.
2. Is PR #49 to be closed by the Head (the 28-10 comments say so)? owner: the Head; ruling: Head 06:27 28-11: yes, close PR #49 with the stated reason once its state is read (the Head reads it and tells Cap). Its state is NOT CHECKED here.
3. Keep the unused `spine` and `cover` values in the schema CHECK, or remove them? owner: the Head; ruling: Head 06:27 28-11: leave the spine/cover values, no migration
4. If reversed one day: Spine and Boxed with a plain header, or the prototype's navy cover over every layout? owner: Product Manager; ruling: moot while the hold stands (Product Manager).

## Numbered points

Held: the points are the row's own statements; AP3 is void while the hold stands.

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The row stays on hold: no build, no Settings layout cards, no `data-layout` marker | 0 PRs for this row; 0 layout cards in Settings | no layout | no layout | the Human's words of 28-10-2026 (comment of 28-10 16:48 UTC (20:48 Dubai)); `publish.py:23` | none, because the board is read by the Head |
| AP2 | The report keeps one layout, Boxed, and the schema CHECK is unchanged | 1 layout drawn (Boxed); CHECK still lists 3 values at `schema.sql:19` | no layout | no layout | `schema.sql:19`; `store.py:132` | none, because the check is a git grep |
| AP3 | Only if the hold is reversed: Settings shows 3 layout cards (Boxed, Health spine, Cover-led) saved with Undo, drawn on the dashboard and in the published file | 3 cards; 12 test cases below (cases 1 to 12); Spine stacked at 900 px, sticky at 1400 px | 1400 and 900 | light and dark, 4.5:1 text | Five items cases 1 to 12 (old readiness comment, brought up to the current Dashboard) | cases 1 to 12 (all NEW names) |

## Words

No words are written by this row now (on hold). If it is ever un-held, these new words go to the Head for approval before the build: "Boxed" [marker: NEEDS-HEAD-LINT-TOKEN]; "Health spine" [marker: NEEDS-HEAD-LINT-TOKEN]; "Cover-led" [marker: NEEDS-HEAD-LINT-TOKEN]; the Undo text for a layout pick, wording not written yet, [marker: NEEDS-HEAD-LINT-TOKEN].

## Source of truth

- The Human's words of 28-10-2026 and the hold decision (comment of 28-10 16:48 UTC (20:48 Dubai)), quoted under Scope.
- `schema.sql:19`, `store.py:132`, `publish.py:23` and `:101` on origin/main ece39f7b9 (read only).
- Not checked: PR #49's current state; whether the board still shows this row as Backlog low; CODEOWNERS on this sha.

## Definition of done

DoD-1 | AP1: the row stays on hold with no build and 0 PRs; the board/ledger shows Backlog low and no open PR names this row | NOT CHECKABLE HERE (a board and PR read by the Head, no test file; PR state NOT CHECKED, no gh)
DoD-2 | AP2: the report keeps one layout, Boxed; `git grep -n "'boxed','spine','cover'" origin/main -- src/clark/schema.sql` still shows the CHECK unchanged (no migration) | NOT CHECKABLE HERE (a git grep on origin/main, no test file)
DoD-3 | AP3: if un-held, cases 1 to 12 below pass as tests | NOT CHECKABLE HERE (on hold)

Signed: Cap (AI lead)

## Five items

Size: M
Split: one piece
Risk: visible UI
Test cases:
1. Settings shows three layout cards: Boxed, Health spine, Cover-led | test: test_settings_three_layout_cards
2. Picking a card saves `projects.layout` through `/api/change` and shows one Undo | test: test_layout_pick_saves_with_undo
3. A new project starts with layout 'boxed' | test: test_new_project_layout_boxed
4. The value is still there after a restart (the test reads `projects.layout`) | test: test_layout_survives_restart
5. The dashboard redraws in the chosen layout without a reload | test: test_layout_redraws_without_reload
6. Spine: a sticky column holds the At a glance tiles and the contents at 1400 px, stacked at 900 px | test: test_spine_sticky_1400_stacked_900
7. Cover-led: the tiles overlap the cover foot by 46 px without covering the first section title | test: test_cover_tiles_overlap_46px
8. At a glance appears exactly once in each of the three layouts and the other sections are all still present | test: test_glance_once_every_layout
9. A published file in each layout carries the layout marker and structure matching `projects.layout`, with no Edit parts | test: test_publish_three_layouts_marker
10. Hidden and non-client rows are absent in all three published layouts | test: test_publish_layouts_no_hidden_rows
11. A teammate file carrying `layout` is ignored on import | test: test_teammate_layout_ignored
12. Light and dark: text in each layout is at least 4.5:1 at 1400 and 900 px | test: test_layouts_contrast_light_dark

All 12 test names are NEW (none exist on main; names not read as existing). Cases are the old readiness-comment Done-when, brought up to the current Dashboard; they are void while the hold stands.

## Original ticket text (names and release words neutralised)

The two alternatives to Boxed (standard), chosen in Settings.
Done when: to be written at the readiness check, before the build starts.
Original sizing: M; review: Light. Team: a named lead (Human, 28-10-2026, time not checked: "team will be the two named leads"; the Head may rebalance).
From: BRD FR-4. Filed by the Product Manager, 28-10-2026.
(Comments, 14, are kept in 46-orig.md: readiness check, partial branch and PR #49 reviews, the Human's hold decision of 28-10 16:48 UTC (20:48 Dubai), the AI lead's review of 29-10 asking for a rebuild on the current Dashboard.)
