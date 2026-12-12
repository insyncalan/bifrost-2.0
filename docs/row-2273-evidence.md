# Row 2273: evidence (tower-only change, no code)

The line `REPORT LOCAL WORK` is removed from four lead start-up package files on the tower (`~/wo/packages/*.txt`). These files are not in this repository and no engine code reads them, so this page holds only the commands and the results pasted from the tower. It changes no code and no test.

Status of each result below: NOT CHECKED until the tower output is pasted under it.

## Facts read from the ticket (09-12 11:25 Dubai, checked on the tower)

- `grep -c 'REPORT LOCAL WORK'` was 0 in all four files on 09-12.
- Line counts that day: 9, 7, 7 and 4. The `.bak-0920` copies had 8 lines for the first file and the same counts for the other three. Lines were added after the removal, so "one line fewer" cannot be shown from sizes alone.
- Not checked on the tower: who removed the line, and whether audit items 1, 2 and 4 are live.

## AP1 to AP4: no REPORT LOCAL WORK line (run on the tower)

    cd ~/wo/packages
    grep -c 'REPORT LOCAL WORK' *.txt

Expect: every package file prints 0, in particular the four lead files (ticket Done line).

Result: NOT CHECKED (paste the output here).

## AP5: nothing else changed (run on the tower)

    cd ~/wo/packages
    for f in *.txt.bak-0920; do b=${f%.bak-0920}; echo "$b: lines $(wc -l < $b), backup $(wc -l < $f), diff $(diff $f $b | wc -l)"; done

Expect, when nothing was added since the backup: each file has one line fewer than its `.bak-0920` copy and `diff` prints exactly 2 lines (a `Nd(N-1)` header and `< ` plus the removed REPORT LOCAL WORK line). A diff of 0 would mean the line was never removed. If a package changed after 08-12 09:20 the diff is not 0 for that reason; then compare against the pre-removal file minus the one line (the pre-removal copies are made before the edit with `cp -p` into /tmp):

    for f in /tmp/pre-2273-*.txt; do b=${f#/tmp/pre-2273-}; grep -v 'REPORT LOCAL WORK' $f | diff - ~/wo/packages/$b | wc -l; done

Expect: 0 for every file.

Result: NOT CHECKED (paste the output here).

## Precondition

Audit items 1, 2 and 4 are live: NOT CHECKED (the tooling owner states this in the ticket with the link and time).
