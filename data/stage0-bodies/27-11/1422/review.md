# Stage-0 review, ticket 1422 (Mac probe read_resource under SharePoint), 27-11

1. DoD box: FIXED. DoD-1/2 stay "not checkable here" (live probe, evidence named); DoD-3 and new DoD-4 (no code diff) made checkable by command/fact.
2. Scope in/out: OK. Matches the row text and the 22-11 lint comment; the 24-11 approve comment adds nothing to scope. No Human order beyond the quoted row text.
3. No release number: FIXED. Removed "Release 1.4", "To do for 1.4", "shipped for 1.3.4" from header, quote and original-text block (marked as neutralised).
4. Five-item section: FIXED. Body had none; added `## Five items` (Size S, Split one piece, Risk security, 12 cases each with a named test, per ready.py format). Cases 9-11 are existing tests on main (read, not run); 1-8 and 12 are NEW probe names. The prior APPROVE of 24-11 predates this section as the lint needs it.
5. Person names/guesses: FIXED. Replaced Alan/Jarvis/Wanda with Human/Head/AI lead. Main sha updated to d7648cf07; NEVER_ALLOWED :47 and tests :79/:90/:103 re-read there and match. Marked NOT CHECKED: Row 1306 itself, test account existence, server log availability (case 6), CODEOWNERS on new main, any run.
6. Epic/child: OK. Not an epic; follow-up of Row 1306 (parent link named, not read). No children.

Ready for stage 1: NO. Reasons: the Ready lint was not run (the five-item hash is new, only the lint can confirm); open questions 1-3 are unanswered (who supplies the test account and Mac is the Human's), so the probe cannot be built yet; the Sonnet assessment has not run. Body is written but NOT posted (read only).
