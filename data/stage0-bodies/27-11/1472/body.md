**Feature (priority label not set on the ticket). Row 1472: update notes show a markdown link [words](url) as a clickable link, with a safety review. Ledger stage 0; no GitHub labels; owner empty. Classic only (Cards frozen), widths 1400 and 900.**

Code read on origin/main d7648cf07 (stage-0 review 27-11; `git show origin/main:path | grep`, nothing run). The earlier draft read 1e167e32; the cited lines below were re-read on d7648cf07 and are unchanged. Open question Q2 (link colour) is answered by a code fact (below).

## Five items

Size: M
Split: none, one piece (new link node in the parser, one renderer branch, one option from the notes box, a few CSS lines, one new test file). If the diff is over 5 test files or about 400 lines the Head splits it.
Risk: security (new link handling: scheme allow-list, escaping, new tab; the link look also needs a by-eye check at 1400 and 900)
Test cases:
1. A markdown link in the update notes shows its words in 1 anchor with the address as href and no brackets, at 1400 and 900 | test: tests/test_update_notes_links_1472.py::test_a_markdown_link_in_update_notes_is_an_anchor_with_its_words
2. The anchor has target _blank and rel noopener noreferrer | test: tests/test_update_notes_links_1472.py::test_the_anchor_opens_in_a_new_tab_with_noopener_noreferrer
3. A javascript: link and any unlisted scheme (http: too) stays the text as written, 0 anchors, no href | test: tests/test_update_notes_links_1472.py::test_javascript_and_unlisted_schemes_stay_text
4. An https: link and a mailto: link each become an anchor (the allowed list, Q1) | test: tests/test_update_notes_links_1472.py::test_https_and_mailto_links_become_anchors
5. Link words and markup in a note are escaped text: an img tag in the words shows as characters, 0 img elements, and a b tag stays text | test: tests/test_update_notes_links_1472.py::test_link_words_and_markup_are_escaped_text
6. The ask clark answer renderer still shows a markdown link as plain text (existing pin stays green) | test: tests/test_ask_format_logic.py::AskFormatLogic::test_markup_links_and_images_stay_text
7. An ask clark answer with a link still has 0 anchors after links are switched on for the notes | test: tests/test_update_notes_links_1472.py::test_ask_answers_still_show_links_as_text
8. Cards review panel notes stay a raw pre with no anchor at 1400 and 900 | test: tests/test_markdown_notes_1278.py::test_cards_review_panel_notes_stay_raw_at_1400_and_900
9. Cards newest release notes stay a raw pre with no anchor at 1400 and 900 | test: tests/test_markdown_notes_1278.py::test_cards_newest_release_notes_stay_raw_at_1400_and_900
10. Copy on the notes gives the original text with [words](url) written out, 0 characters changed | test: tests/test_update_notes_links_1472.py::test_copy_keeps_the_markdown_link_as_written
11. The link has the page link look, a visible focus ring and contrast of at least 4.5:1, light and dark, at 1400 and 900 | test: tests/test_update_notes_links_1472.py::test_link_contrast_and_focus_ring_at_both_widths_light_and_dark
12. A link with a 120-character address and long words wraps inside the notes box, 0 px of horizontal overflow, at 1400 and 900 | test: tests/test_update_notes_links_1472.py::test_a_long_link_wraps_inside_the_notes_at_both_widths

Checked by the Ready assessment (Sonnet) plus the Ready lint; result recorded as a ticket comment, not in the body.

## Scope in and out

Scope: in the update notes (the box `#update-notes` in `src/clark/page/src/edit/Update.jsx`: `:164` for a file's notes and `:261` for the review panel, drawn today by `FormattedAnswer`, `AskFormat.jsx:21`; `:147` is `copyNotes`), the text `[words](url)` shows as a link with the words, for the allowed schemes only. Out: the ask clark answers (they keep links as plain text); Cards (raw `pre`, frozen; Classic is chosen by `classicTheme()` at `Update.jsx:164` and `:261`); any new visible word; images; the other markdown marks (already built by the parent row 1278).
Original ticket order (kept): update notes accept [words](url) and show them as clickable links; a safety review covers allowed schemes (no javascript:), escaping and open-in-new-tab; tests for each; 1400 and 900; done-check in the merging PR and Product Manager APPROVE to close. Split from row 1278 (Product Manager ruling 20-11 14:22, relayed by the Head).
Parser fact: the parser is `src/clark/page/src/edit/askFormat.js` (`inline()` at `:13`; its header line 4 says links, images and any `<` `>` stay text), the renderer is `AskFormat.jsx` (`Nodes` and `FormattedAnswer`, text nodes only). A build that adds link nodes touches askFormat.js as well as AskFormat.jsx (the original row names only AskFormat.jsx; not decided here).
Mutation sweep: the scheme allow-list and the escaping are new non-UI validation logic (Human 23-11 21:15 rule): one hostile test per AP at most (AP3 and AP4), one killer round. The other APs are UI: mutation sweep: not run (UI). None of the touched files is in CODEOWNERS.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A markdown link in the update notes shows as its words in an anchor; the brackets and the address are not shown. | `[release guide](https://example.test/guide)` draws the words release guide in 1 `a` with href `https://example.test/guide`, 0 brackets shown | 1400 and 900 | Classic, light and dark | `Update.jsx:164`, `:261`; `AskFormat.jsx:21`; `askFormat.js:13` | NEW (to write): tests/test_update_notes_links_1472.py::test_a_markdown_link_in_update_notes_is_an_anchor_with_its_words |
| AP2 | The anchor opens in a new tab and the update page stays open. | `target="_blank"` and `rel="noopener noreferrer"` (as `src/clark/page/src/components/Documents.jsx:17`, which leaves target off for mail links; whether a mailto anchor here also omits target is not decided: NOT CHECKED, builder states it in the test) | 1400 and 900 | Classic, light and dark | `Documents.jsx:17` | NEW (to write): tests/test_update_notes_links_1472.py::test_the_anchor_opens_in_a_new_tab_with_noopener_noreferrer |
| AP3 | Only the allowed schemes become anchors; every other scheme stays the plain text as written, with no href. | `https:` and `mailto:` link; `http:`, `javascript:` and every other scheme stay text: `[words](javascript:alert(1))` stays that text, 0 anchors (Product Manager ruling, Q1) | 1400 and 900 | Classic, light and dark | Q1; `askFormat.js:4` | NEW (to write): tests/test_update_notes_links_1472.py::test_javascript_and_unlisted_schemes_stay_text and ::test_https_and_mailto_links_become_anchors |
| AP4 | The anchor is built from text nodes and attributes only (no innerHTML): markup in the link words or in a note is shown as characters and runs nothing. | `[<img src=x onerror=1>](https://example.test)` shows the characters of the tag as the link words, 0 `img` elements; `<b>x</b>` stays text, 0 `b` elements | 1400 and 900 | Classic, light and dark | `AskFormat.jsx:1` (text nodes only) | NEW (to write): tests/test_update_notes_links_1472.py::test_link_words_and_markup_are_escaped_text |
| AP5 | The ask clark answers keep today's behaviour: a markdown link in an answer stays plain text; links switch on only for the update notes, by an option passed from Update.jsx. | `[a link](http://example.test)` in an answer stays text, 0 anchors | no layout | no layout | `tests/test_ask_format_logic.py:68` | BUILT (name read on origin/main): tests/test_ask_format_logic.py::AskFormatLogic::test_markup_links_and_images_stay_text (stays green), plus NEW (to write): tests/test_update_notes_links_1472.py::test_ask_answers_still_show_links_as_text |
| AP6 | Cards keeps the raw notes: a `pre` with the text as written, no anchor. | `pre#update-notes` holds the marks as typed, 0 anchors | 1400 and 900 | Cards (frozen), no change | `Update.jsx:164`, `:261` | BUILT (names read on origin/main, assertions NOT CHECKED): tests/test_markdown_notes_1278.py::test_cards_review_panel_notes_stay_raw_at_1400_and_900 (`:110`) and ::test_cards_newest_release_notes_stay_raw_at_1400_and_900 (`:118`) |
| AP7 | Copy on the notes still gives the original text, with `[words](url)` written out, not the anchor words. | the copied text equals `f.notes` with 0 characters changed | no layout | no layout | `Update.jsx:147` copyNotes | NEW (to write): tests/test_update_notes_links_1472.py::test_copy_keeps_the_markdown_link_as_written |
| AP8 | The link has the page's link look and a visible keyboard focus ring, readable in light and dark (Q2, proposed from the code). | colour `var(--link)` (as `shell.css:574`, `:2131`, `:2361`), underline, focus ring `2px solid var(--focus)` (as `shell.css:2362`); contrast at least 4.5:1 on the notes background (NOT CHECKED: the ratio itself was not computed; `--link` and `--focus` are defined in `src/clark/brand/tokens.css:15` and `:43`) | 1400 and 900 | Classic, light and dark | `shell.css:1483`, `:2361-2362` | NEW (to write): tests/test_update_notes_links_1472.py::test_link_contrast_and_focus_ring_at_both_widths_light_and_dark |
| AP9 | The notes still wrap inside the panel: a long link does not push the panel wider. | a link with a 120-character address and long words stays inside `.update-notes` (`overflow-wrap: anywhere`, `shell.css:1483`), 0 px of horizontal overflow | 1400 and 900 | Classic, light and dark | `shell.css:1483` | NEW (to write): tests/test_update_notes_links_1472.py::test_a_long_link_wraps_inside_the_notes_at_both_widths |

## Words

No new visible words. The link words are the release author's own text; the tests use fixture strings only (release guide is test data, not a clark string).

## Source of truth

- The original ticket order above (split from row 1278) and the 9-point table.
- Code on origin/main d7648cf07: `Update.jsx:147`, `:164`, `:261`; `AskFormat.jsx`; `askFormat.js`; `shell.css:1483`, `:574`, `:2131`, `:2361-2362`; `src/clark/brand/tokens.css:15` and `:43`; `src/clark/page/src/components/Documents.jsx:17`.
- Pins read by name: tests/test_ask_format_logic.py:68 and tests/test_markdown_notes_1278.py:110 and :118. `tests/test_update_notes_links_1472.py` is not on main (`git ls-tree` shows nothing).
- No mock-up of a link in the notes was found by the earlier review (ledger comment 7084217126); not re-searched here.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d7648cf07 has no entry for `AskFormat.jsx`, `askFormat.js`, `Update.jsx` or `shell.css` (grep count 0). The ticket's own safety review (schemes, escaping, new tab) needs a read of the link code by one FDE who is not the author.

## Open questions

1. Which schemes open as links? owner: Product Manager; ruling: Product Manager word 22-11 03:03: "https and mailto open as links; http, javascript: and every other scheme stay plain text" (quoted from the earlier body; ledger comment id of that word not given; answered, AP3). ruling: Product Manager 27-11 16:25: stands as the 22-11 03:03 word (https and mailto links; everything else plain text).
2. Which link colour token do update-notes links use, and is there a mock-up? owner: FDE; ruling: answered by fact: the page's body links use `var(--link)` with an underline and a `var(--focus)` ring (`shell.css:574`, `:2131`, `:2361-2362`); no mock-up exists, so AP8 is proposed from that pattern and the Product Manager looks at it by eye at the done-check. Product Manager confirmation of this answer: NOT CHECKED (no ruling on the ticket). Product Manager 27-11 16:27: CONFIRMED, AP8 reuses the page pattern var(--link) with underline and a var(--focus) ring; no mock-up needed.

## Definition of done

DoD-1 | AP1: a markdown link in the notes is an anchor with its words at 1400 and 900 | tests/test_update_notes_links_1472.py::test_a_markdown_link_in_update_notes_is_an_anchor_with_its_words
DoD-2 | AP2: new tab, noopener noreferrer | tests/test_update_notes_links_1472.py::test_the_anchor_opens_in_a_new_tab_with_noopener_noreferrer
DoD-3 | AP3: javascript: and unlisted schemes stay text, no href | tests/test_update_notes_links_1472.py::test_javascript_and_unlisted_schemes_stay_text
DoD-4 | AP3: https and mailto become anchors | tests/test_update_notes_links_1472.py::test_https_and_mailto_links_become_anchors
DoD-5 | AP4: link words and markup are escaped text | tests/test_update_notes_links_1472.py::test_link_words_and_markup_are_escaped_text
DoD-6 | AP5: ask clark answers keep links as text | tests/test_update_notes_links_1472.py::test_ask_answers_still_show_links_as_text
DoD-7 | AP6: Cards notes stay raw at 1400 and 900 | tests/test_markdown_notes_1278.py::test_cards_review_panel_notes_stay_raw_at_1400_and_900
DoD-8 | AP7: Copy gives the link as written | tests/test_update_notes_links_1472.py::test_copy_keeps_the_markdown_link_as_written
DoD-9 | AP8: link look, focus ring, contrast 4.5:1 in light and dark | tests/test_update_notes_links_1472.py::test_link_contrast_and_focus_ring_at_both_widths_light_and_dark
DoD-10 | AP9: a long link wraps inside the notes box | tests/test_update_notes_links_1472.py::test_a_long_link_wraps_inside_the_notes_at_both_widths

Each new test fails when its change is reverted. Tests passed and Scan are green on the merged head; the Product Manager writes the done-check APPROVE naming the merged head. Not checked: any test was run; the ledger release label and owner are not set (the Head sets them).
