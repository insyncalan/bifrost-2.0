# P11 D4: delete the old importer (R4 list, approved by Jarvis 27-11 09:32)
Approved list (DEV-RULES R4, approved first): `r4-list.tsv` (60 modules, exact test ids; md5 of the original file 3dc1ce57) and `import-lines.txt` (36 import lines in kept modules, md5 023aa131). Made on head 376d355 (baseline: ran 3243, 0 failing; stub: ran 3236, 221 failing + 7 lost = 226 tests that need the importer in 45 modules).

Cutover change (Stark builds, Jarvis reads): ONE change deletes `engine/bifrost/importer.py`, the 7 "delete module" modules, the listed test ids of the 37 "delete the listed tests only" modules and of `test_facts_9_5_26_11` (its 4 importer tests; its 8 guard tests stay), and the 36 import lines; nothing else.

Conditions: (3) suite count after = count before - 226 (recompute the baseline on the cutover head; a different number = stop). (5) the PR body lists every deleted test id. (6) before the delete, the failing list of a whole-suite stub run on the cutover head equals the deleted list, no more, no less.

How to run the stub check (scratch copy, never the real tree):
1. `cp -r <repo> /tmp/d4 && cd /tmp/d4/engine`
2. baseline: `python3 -W ignore docs/p11-cutover/d4/stub_run.py . /tmp/base.json` (about 10 min; use `bash ~/wo/loadgate.sh -p 70 --`)
3. replace `bifrost/importer.py` by a stub: `def __getattr__(name):` returning a function that raises (every name raises), run `stub_run.py . /tmp/stub.json`
4. need = ids that are `ok` in base.json and (`ERROR`/`FAIL` or absent) in stub.json; compare with the tsv.
LIMIT: the lists come from one run each on one head; not re-run since.
