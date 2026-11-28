**Tech Debt, low, PARKED (On hold). The public README source `docs/public/README.md` is missing on main, so the publishing tool refuses. Not a blocker for the first public release per the row. Release and owner are set on the board/ledger, not in this body. Stage 0 form; nothing is built. Code read on origin/main ece39f7b9 (read only, nothing run).**

## Scope in and out

Parked: the Head's comment 6661102825 (05-11 14:53 UTC, 18:53 Dubai; ledger created_at 2026-11-05T14:53:59Z): "PARKED (the Head, 05-11): State On hold; nobody builds it; the earlier draft stays as reference." No later order lifts it. The Product Manager ruled option A (22-11 03:30, as written in the row).
In (once un-parked): add `docs/public/README.md` to the private repo as a plain file, so `dev/tools/publish_public.py` puts it on the public copy as `README.md`; the tool is not changed.
Out: any change to `dev/tools/publish_public.py` or `tests/test_publish_public.py` (option B, not chosen); the private `README.md` (never published); the zip README; Cards; any UI.
Facts on main (ece39f7b9): `docs/public/README.md` does not exist (`git cat-file -e` fails, `git ls-tree origin/main docs/public/` is empty). `dev/tools/publish_public.py:82-83` holds `PUBLIC_README_SOURCE = "docs/public/README.md"` and `PUBLIC_README = "README.md"`; `:358-376` is `use_public_readme`, which refuses when the source is missing (the row title says `:355`: the function starts at `:358`). `docs/publishing-the-public-copy.md:26-28` says the snapshot README is that file byte for byte. `docs/zip/README.md:43` and `README.md:61` hold "This needs Python 3.9 or newer. Google Chrome works best." `README.md:94` is the run-tests line, `:104-106` the Licence section. Not superseded: the file is still missing.
Mutation sweep: not applicable (a text file and tests only).
Epic/child links: none named in the row (NOT CHECKED beyond the row text); original found in the Head's read of PR 682 (not read).

## Five items

Size: S
Split: one piece
Risk: none
Test cases:
1. `docs/public/README.md` exists on main as a plain file, not a link | test: tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain
2. The file's first line is `# clark` | test: tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain
3. The file holds the commands `python3 dev/run_tests.py` and `python3 -m clark --demo` | test: tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain
4. The file holds the heading `## Licence` and the name `LICENSE` | test: tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain
5. The file holds none of the 3 phrases `holds one snapshot`, `with no history`, `no licence yet` | test: tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain
6. The file carries the sentence "This needs Python 3.9 or newer. Google Chrome works best." word for word | test: tests/test_public_readme_740.py::test_public_readme_has_the_python_and_chrome_one_sentence_of_the_zip_readme
7. The file holds 0 ISO dates (YYYY-MM-DD) and 0 links to a file not in the public copy | test: tests/test_public_readme_740.py::test_public_readme_has_no_iso_date_and_no_link_to_a_private_file
8. The snapshot's `README.md` is the bytes of the source and the private README is left out | test: tests/test_publish_public.py::ThePublicReadme::test_the_snapshots_readme_is_the_public_one_and_its_source_folder_is_absent
9. A linked (non-plain) public README is refused | test: tests/test_publish_public.py::ThePublicReadme::test_a_linked_public_readme_is_not_accepted
10. `PUBLIC_README_SOURCE` stays "docs/public/README.md" and `PUBLIC_README` stays "README.md" | test: tests/test_public_readme_740.py::test_publish_public_tool_is_unchanged_by_this_row
11. The row changes 0 lines in `dev/tools/publish_public.py` and `tests/test_publish_public.py` | test: tests/test_public_readme_740.py::test_publish_public_tool_is_unchanged_by_this_row

Cases 6, 7, 10, 11 name NEW tests to write (none on main). The others are existing tests read by name on main (not run); 1-5 skip today because the file is absent. Case 3's phrases come from the existing test as written in the earlier draft; assertions NOT re-read line by line here.

## Numbered points

| # | What must be true | Exact value | Source | Test |
|---|---|---|---|---|
| AP1 | `docs/public/README.md` exists on main as a plain file, starting `# clark`, with none of the 3 old phrases | 1 file; first line `# clark`; 0 of the 3 phrases | cases 1, 2, 5 | cases 1, 2, 5; no layout |
| AP2 | It carries the zip README's Python and Chrome sentence word for word | 1 sentence, unchanged | case 6 | case 6; no layout |
| AP3 | It holds the run commands `python3 dev/run_tests.py` and `python3 -m clark --demo`, the `## Licence` heading and `LICENSE` | 2 commands; heading `## Licence` | cases 3, 4 | cases 3, 4; no layout |
| AP4 | It holds no ISO date and no link to a file that is not in the public copy | 0 dates; 0 links | case 7 | case 7; no layout |
| AP5 | The publishing tool takes it as the snapshot's `README.md` and refuses a linked one | 1 snapshot `README.md` equal to the source bytes; 1 linked source refused | cases 8, 9 | cases 8, 9; no layout |
| AP6 | The publishing tool and its test file are unchanged | tool diff 0 lines | cases 10, 11 | cases 10, 11; no layout |

## Words

No product words. The sentence in case 6 is existing text, copied from `docs/zip/README.md:43` and `README.md:61`; no new words. The rest of the README prose (what the project is, run from source, Licence) is [marker: NEEDS-HEAD-LINT-TOKEN]: the builder writes it from `README.md:94` and `:104-106` minus the 3 forbidden phrases, and the Head approves the words before it goes in (Q3).

## Source of truth

- The row text and the Head's park comment 6661102825; the Product Manager's ruling 22-11 03:30 (in the original text below).
- `dev/tools/publish_public.py:82-83`, `:358-376`; `docs/publishing-the-public-copy.md:26-28`; `docs/zip/README.md:43`; `README.md:61,94,104-106`; `tests/test_publish_public.py:266-343` on origin/main ece39f7b9.
- Not read: PR 682. Not run: any test.

## Guarded / ask

Guarded path listed: `dev/tools/publish_public.py` and `tests/test_publish_public.py` are in `.github/CODEOWNERS` (lines 7 and 11, read on ece39f7b9). Option A, as ruled, touches neither, and `docs/public/README.md` is not listed (grep on CODEOWNERS: no match). If option B were chosen both guarded files would be touched (two reads owed, mutation line); it is not chosen.

## Open questions

1. Which option, A or B? owner: Product Manager; ruling: 22-11 03:30 (as written in the row): option A, because the tool and the doc already expect the file; not guarded.
2. Is the public README a short repo README, not a copy of the zip README? owner: Product Manager; ruling: 22-11 03:30: yes, short; it may hold the run-tests and demo lines; the zip README must not.
3. Who writes the README prose (what the project is, run from source, Licence), and does it need the Head's word approval? owner: Product Manager; ruling: Product Manager 28-11 06:27: reuse `README.md:94` and `:104-106` minus the forbidden words; the builder writes the prose; the Head approves the words first.
4. When is the park lifted? owner: the Head; ruling: Head 06:27 28-11: keep on hold.

## Definition of done

DoD-1 | `docs/public/README.md` is on main as a plain file starting `# clark` | tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain passes and does not skip
DoD-2 | the file holds the Python 3.9 and Chrome sentence | tests/test_public_readme_740.py::test_public_readme_has_the_python_and_chrome_one_sentence_of_the_zip_readme passes (NEW)
DoD-3 | the file keeps the run-tests and demo commands, `## Licence`, `LICENSE` | tests/test_publish_public.py::ThePublicReadme::test_the_real_public_readme_in_this_repo_is_plain passes and does not skip
DoD-4 | no ISO date and no private-file link | tests/test_public_readme_740.py::test_public_readme_has_no_iso_date_and_no_link_to_a_private_file passes (NEW)
DoD-5 | the snapshot README.md is the source bytes | tests/test_publish_public.py::ThePublicReadme::test_the_snapshots_readme_is_the_public_one_and_its_source_folder_is_absent passes, and tests/test_publish_public.py::ThePublicReadme::test_a_linked_public_readme_is_not_accepted passes (case 9: a linked README is refused)
DoD-6 | the tool is unchanged | `git diff origin/main --stat -- dev/tools/publish_public.py tests/test_publish_public.py` is empty, and tests/test_public_readme_740.py::test_publish_public_tool_is_unchanged_by_this_row passes (NEW)

## Original ticket text

Neutralised: person names replaced by roles, release numbers removed. The stored body (earlier draft, "Acceptance points" form with its AP table and DoD1-6) said the same as the points above; its Original ticket text, verbatim apart from that, was:

> Found by the Head's read of PR 682 (README). Not a blocker for the first public release. Decide: create docs/public/README.md (the PUBLIC README, same Chrome/Python wording as the zip README) or change publish_public.py. publish_public.py is guarded, Unscheduled, Low.

The Product Manager's rulings 22-11 03:30 (as stored): "option A, create docs/public/README.md, because publish_public.py and docs/publishing-the-public-copy.md already expect that file; not guarded." and "yes, a short repo README, not a copy of the zip one; it may hold the run_tests and demo lines its existing test needs, the zip README must not."
Park comment (as stored, name replaced): "PARKED (the Head, 05-11): State On hold; nobody builds it; the earlier draft stays as reference."
Full stored text with names: 740-orig.md.

Signed: Cap (AI lead)
