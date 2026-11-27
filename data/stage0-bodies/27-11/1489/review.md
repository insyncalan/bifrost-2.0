# Stage-0 review, ticket 1489 (read only; nothing written to GitHub)
Code re-read at origin/main d7648cf07. Tests were read, not run. The Ready assessment (Sonnet) is a separate step: NOT done here.
1. Definition of done: FIXED. DoD-1 and DoD-2 are checkable by a named test. Added DoD-3 for the new lock-release tests (cases 3 to 8).
2. Scope in/out: OK. It matches the one comment (a review APPROVE by a reader, mechanical, no ruling or amendment).
3. No release number: FIXED. The original-text quote carried "release v1.4" and "frozen in 1.3". Both removed and replaced by a marker. Also "Cap or Banner (Jarvis assigns)" became "a lead (the Head assigns)".
4. Five items: FIXED. The body had NO "## Five items" section. Added: Size S, Split one piece, Risk visible UI, 14 test cases ("statement | test: name"). Ready lint on the new body: ok True, hash v13dd2ea5, 14 cases. Cases 3 to 8 name tests that do not exist yet (marked NEW in DoD-3). Size S is NOT CHECKED against a diff; it follows from one component and one test file.
5. Person names / guessed facts: FIXED. The signature "Wanda" became "the AI lead". Code cites re-checked: Minimap.jsx:9 and :30, minimap.js:38-46, :43, :53, Contents.jsx:6 and :22, test_rail_click_1326.py:117-118, CODEOWNERS (no hit on Minimap, Contents or the test files). Dashboard.jsx moved to :121 and :134 (updated). NOT CHECKED: any test run, a by-eye check at 1400 and 900, whether any path still draws Cards.
6. Epic/child: OK. It is a single defect row with no children; parent row 1326 is named for context only.

Ready for stage 1: NO. The lint passes, but the open rulings below are not given, and the Sonnet assessment has not run.

Open rulings that block stage 1:
- Q1 "Is this row still wanted, since the app draws only Classic and Cards is frozen?" Who: the Human (Alan). Recommended: park the row. If parked, it does not go to stage 1 at all.
- Q2 "Reuse clickLock (minimap.js:53) in the Cards Minimap?" Who: the Product Manager (Romanoff). Recommended: yes. Cases 5 to 8 assume yes.
- Owner of the row: Who: the Head (Jarvis) assigns (ledger shows none). It does not block the lint, but it blocks the build start.
