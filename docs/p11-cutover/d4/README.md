# P11 D4: delete the old importer (R4 list, approved by Jarvis 27-11 09:32)
Approved list (DEV-RULES R4, approved first): `r4-list.tsv` (60 modules, exact test ids; md5 of the file now c0bb4a68; the md5 3dc1ce57 recorded earlier for the original file is NOT CHECKED) and `import-lines.txt` (36 import lines in kept modules, md5 023aa131). Made on head 376d355 (baseline: ran 3243, 0 failing; stub: ran 3236, 221 failing + 7 lost = 226 tests that need the importer in 45 modules: that 226 is the stub-run figure on that head and was not re-run; the list was changed after it, see the counts below).

Counts of the files in this folder (each from a command on this branch):
- `r4-list.tsv` columns: 1 module, 2 tests at baseline, 3 tests that need the importer, 4 tests that pass without it, 5 R4 action, 6 exact test ids. 60 modules (`awk -F'\t' 'NR>1{m++}END{print m}'`). Column sums: baseline 953, need 228, pass without 725 (`awk -F'\t' 'NR>1{b+=$2;n+=$3;p+=$4}END{print b,n,p}'`); 228 ids in column 6 (`awk -F'\t' 'NR>1{print $6}' | tr ';' '\n' | grep -c .`).
- 45 modules have need > 0 (`awk -F'\t' 'NR>1&&$3>0{m++}END{print m}'`). The need sum is 228, not 226: the list gained 2 ids after the stub run (the 28th id of the delete-module row that reads importer.py as a file, and one id of `test_cli_importer_25_11`).
- Actions (`awk -F'\t' 'NR>1{c[$5]++}END{for(k in c)print c[k],k}'`): 8 delete-module rows (7 + the one with 28 ids), 36 delete-the-listed-tests-only rows, 1 re-home row (`test_facts_9_5_26_11`), 15 keep-unchanged rows.
- `deleted-test-ids.txt`: 231 lines (`wc -l`), 231 unique (`sort -u | wc -l`), 46 modules (`cut -d. -f1 | sort -u | wc -l`). 231 = 228 from the tsv + 3 ids of `test_p11_01_reused_files`, a module new on main after the list was made, deleted whole with the importer; the 46 modules are the 45 above plus that one (`comm` of the two module lists shows only it).
- `import-lines.txt`: 36 lines (`wc -l`).

Cutover change (Stark builds, Jarvis reads): ONE change deletes `engine/bifrost/importer.py`, the 7 "delete module" modules, the listed test ids of the 37 "delete the listed tests only" modules and of `test_facts_9_5_26_11` (its 4 importer tests; its 8 guard tests stay), and the 36 import lines; nothing else.

Conditions: (3) suite count after = count before - 231 (the line count of `deleted-test-ids.txt`; count before is NOT CHECKED here: recompute it on the cutover head; a different number = stop). (5) the PR body lists every deleted test id. (6) before the delete, the failing list of a whole-suite stub run on the cutover head equals the deleted list, no more, no less.

How to run the stub check (scratch copy, never the real tree):
1. `cp -r <repo> /tmp/d4 && cd /tmp/d4/engine`
2. baseline: `python3 -W ignore docs/p11-cutover/d4/stub_run.py . /tmp/base.json` (about 10 min; use `bash ~/wo/loadgate.sh -p 70 --`)
3. replace `bifrost/importer.py` by a stub: `def __getattr__(name):` returning a function that raises (every name raises), run `stub_run.py . /tmp/stub.json`
4. need = ids that are `ok` in base.json and (`ERROR`/`FAIL` or absent) in stub.json; compare with the tsv.
LIMIT: the lists come from one run each on one head; not re-run since.
