# Stage 0 review, ticket 1471 (27-11)
1 DoD box: FIXED. DoD-5 added (cases 1-11 pass); DoD-1..4 each name a test, checkable by command.
2 Scope in/out: OK. Consistent with both comments (22-11 review, 24-11 approve); original quote kept.
3 No release number: FIXED. "Target v1.4" removed from the quoted original text (marked in the body).
4 Five items: FIXED. Added one "## Five items" section: Size M, Split one piece, Risk visible UI, 11 cases "statement | test: name". Ready lint: ok True, hash v90b2c55e.
5 Names/facts: FIXED. Person names replaced by roles (owner, Romanoff, Jarvis). Code cites re-checked on origin/main (GanttPage.jsx :52/:110/:163/:166, schema.sql:27, test :87). NOT CHECKED: Settings page code, CODEOWNERS this pass, owner on board, Size M basis (Settings files unread).
6 Epic/children: OK. Single ticket, no children; parent row 1197 only named as source.
Ready for stage 1: NO. Rulings open (see below); the 24-11 approval hash also no longer matches the changed body.
Open rulings blocking stage 1:
- Q1 which title ("project title" = project.name or gantt_title): Product Manager.
- Q2 does stored gantt_title stay as the field behind Settings: Product Manager.
- Q3 Settings label and help words: the Head (Product Manager and Head approve before build).
- Owner of the ticket (ledger shows none): the Head sets it on the board.
Note: five-item test cases 1-4 and 11 depend on Q1/Q2 answers (recommended answers assumed).
