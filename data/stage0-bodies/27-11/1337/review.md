# Stage-0 review, ticket 1337 (27-11, origin/main d7648cf07, code read only; ready lint not run, no wiring on this box)
1. Definition of done: FIXED. No DoD box existed; added six checkable items (grep, named tests, diff stat, by-eye).
2. Scope in/out: FIXED. Scattered over comments; now one Scope section quoting Human 19-11 21:43 and 20-11 08:35, plus PM rulings Q2/Q3.
3. No release number: FIXED. Removed "v1.3.2" and the "Released in" line; kept only the 27-11 commit sha as a checked fact.
4. Five items: FIXED. Absent; added in one "## Five items" section: Size S, Split none, Risk visible UI, 12 test cases each with a named test, Sonnet+lint line. Cases 1-4 and 9 name NEW tests; the rest are existing tests on origin/main (checked by name for 5-8, 10-11; case 12 name exists at :279).
5. Names/facts: FIXED. Persons replaced by roles (Human, PM). Built vs open state checked on origin/main (templates.js:43-46 still has "Figure · live"; no test for hidden-section saved slot). NOT CHECKED: audit evidence folder (absent), how the picker should drop live wording, tests not run.
6. Epic/child: OK. Single ticket, no children or parent named.
Ready for stage 1: yes, once the lint passes (it was not run). Caveat: label needs-alan (Human verifies) is a gate for the by-eye item, not for build; the body's comments say Cap builds.
