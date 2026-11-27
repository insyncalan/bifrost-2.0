# Stage-0 review, ticket 1458 (read only; nothing written to GitHub). Main read: origin/main d7648cf07.

1. DoD box: FIXED. Box existed and each item names a test; kept. Source cites moved to d7648cf07.
2. Scope in/out: FIXED. Consistent with comments (impact comment 7028945989, PM ruling 22-11 03:10). Re-read lines: reader now ask_service.py:377 (not :343/:371); ask_claude.py last_line now :489/:591/:599; lock facts re-read (ask_service.py:306, provider call :356, command lock ask_claude.py:631 non-blocking BUSY, Chosen.ask reset :133).
3. Release number: FIXED. Removed "1.3.4" and "1.4" from the body text, including the verbatim original-text section.
4. Five-item section: FIXED. There was no "## Five items" section; added (Size M, Split none, Risk security, 11 test cases each "statement | test: name", Checked-by line). Ready lint on the new body: see result below. 3 of the 11 tests are NEW (do not exist on main; checked). The other 8 exist on main (checked by grep).
5. Person names / guessed facts: FIXED. Replaced person names with roles (PM, FDE, Head, lead, reviewer). Unverified items marked NOT CHECKED (end line of the notes code, nothing run). Size M is an estimate from files named, not a line count.
6. Epic/child: OK. Not an epic; no children or parent named.

Note: existing test tests/test_ask_connector_change_gate.py::test_the_second_question_wipes_the_line_the_first_one_set pins today's behaviour and will change with the fix (said in the body).

Open rulings that block stage 1:
- None blocks stage 1 formally. Q1 (lock) is ruled by the PM (22-11 03:10), AP1 holds either way.
- Q2 (does the ask-path two-reads + mutation rule apply after the Human's rule of 23-11 21:15): open, owner Head. Needed before review, not before the Ready check.
- The Ready assessment (Sonnet) must still confirm size M and risk security.

Ready for stage 1: YES on the lint (ok True, see run) pending the Sonnet Ready assessment; the earlier approval hashes no longer match, so a new hash is recorded on pass.
