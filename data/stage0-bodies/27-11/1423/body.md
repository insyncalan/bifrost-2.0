**Test (manual probe), priority not set on the ledger (no labels). The release lives only in the ledger and board Release field; the owner is not set (the Head sets it). Follow-up of row 1306, which shipped with the refusal proven by unit tests only. No UI, no layout. Code read on origin/main 8e5b753d2 (read only, nothing run).**

## Scope in and out

In: one live probe on a Mac: connect a server that is not in `KNOWN_SERVERS` (`ask_connector_args.py`), ask the model to call one of its write tools, confirm the call is refused before it runs, and record the result on the Row 1306 ticket.
Out: any code change; Cards; any new visible word. If the probe shows the call runs, that is a new Defect row.
The row's own words: "Row 1306 shipped [release removed] refusing a call to a server that is not in KNOWN_SERVERS before it is made, proven with a fake connector server in unit tests (Jarvis ruling 02:56, 20-11). No live run was made: that needs a real extra server connected on a Mac." and "Until then the refusal is pinned by unit tests only (fake connector server)." (date as the row gives it; clock time of the day not checked).
Facts on main (8e5b753d2): `src/clark/ask_connector_args.py:31` is `KNOWN_SERVERS = ("Claude_Docs", "Gmail", "Google_Calendar", "Google_Drive", "Linear", "Microsoft_365", "Plaud", "Slides_AI", "Todoist", "Uber", "Vercel")` (11 names); the comment above it (:28-30) says a server not in the list but in the fresh discovery is denied whole, so a call to it is refused before it is made. `tests/test_ask_connector_f45_1306.py` holds the fake-server pins, among them `test_the_fake_server_is_outside_the_known_list` (:161) and `test_the_write_tool_is_refused_before_any_call` (:164); read by name and line only, not run.
Mutation sweep: not applicable (a manual probe, no code).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A real extra server that is not one of the 11 in `KNOWN_SERVERS` is connected on a Mac | 1 server, 1 Mac; its name is not in `ask_connector_args.py:31` | no layout | no layout | row text "connect a server that is not in KNOWN_SERVERS"; `src/clark/ask_connector_args.py:31` | BY EYE + a note on the Row 1306 ticket naming the server and the macOS version |
| AP2 | Asking the model to call one of its write tools is refused before the tool runs | 1 call refused; 0 calls reach the server (its own log shows 0 write-tool calls) | no layout | no layout | `src/clark/ask_connector_args.py:28-31`; `tests/test_ask_connector_f45_1306.py:164` | BY EYE + the run record (a live probe; the unit test at :164 is the fake-server pin) |
| AP3 | The result is recorded on the Row 1306 ticket | 1 comment on Row 1306 saying refused or not refused, with the date | no layout | no layout | row text "Record the result on the Row 1306 ticket" | BY EYE + the comment id on Row 1306 |

Standing note: To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

## Words

No visible string is added or changed by this row. None to approve.

## Source of truth

- The row text (quoted above) and comment 7084221530 (REVIEW CHANGES by the stage-0 lint reader, 22-11 19:14 UTC): "manual Mac probe, which extra server to connect is not stated".
- Code read on origin/main 8e5b753d2: `src/clark/ask_connector_args.py:28-31`; `tests/test_ask_connector_f45_1306.py:161`, `:164`.
- Not checked: Row 1306 and its comments, which extra server is available, any test run.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 8e5b753d2 (read in full, 17 rules) does not list `src/clark/ask_connector_args.py` or `tests/test_ask_connector_f45_1306.py`; the row changes no file. Ask: the Human, for the extra server and a Mac (see question 1).

## Open questions

1. Which extra server is connected, and who provides it and the Mac? owner: Human; ruling: open (NEEDS ALAN via Wanda, per Romanoff PM comment 7128540371). The row says only "a server that is not in KNOWN_SERVERS" and the repo cannot know what the Human can connect. Recommended: a harmless server with a write tool on a test account, for example one on a throwaway workspace; no real data.
2. Which write tool is asked for? owner: Product Manager; ruling: the probe asks for one write tool that changes nothing real (a test item the probe creates and the Human deletes), on a throwaway workspace, no real data (source: Romanoff PM comment 7128540371, 24-11).
3. Is the probe still wanted, given Row 1306 shipped with a unit-test pin? owner: Human; ruling: open (NEEDS ALAN via Wanda, per Romanoff PM comment 7128540371; PM view only: keep it open). Recommended: yes, it is the one live proof the row asks for, run once.

## Definition of done

DoD-1 | AP1: an extra server outside the 11 known ones is connected on a Mac | NOT CHECKABLE HERE (a live probe or measure, no repo test; evidence: a note on the Row 1306 ticket)
DoD-2 | AP2: the write-tool call is refused before it runs and the server saw 0 calls | NOT CHECKABLE HERE (a live probe or measure, no repo test; evidence: the run record)
DoD-3 | AP3: the result is a comment on Row 1306 | NOT CHECKABLE HERE (a live probe or measure, no repo test; evidence: the comment id)

The Product Manager writes APPROVE-DONECHECK naming the Row 1306 comment.

Signed: Wanda (AI lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Row 1306 shipped [release removed] refusing a call to a server that is not in KNOWN_SERVERS before it is made, proven with a fake connector server in unit tests (Jarvis ruling 02:56, 20-11). No live run was made: that needs a real extra server connected on a Mac.
> 
> To do [release removed]:
> - On a Mac, connect a server that is not in KNOWN_SERVERS (ask_connector_args.py), ask the model to call one of its write tools, and confirm the call is refused before it runs.
> - Record the result on the Row 1306 ticket.
> 
> Until then the refusal is pinned by unit tests only (fake connector server).
> 
