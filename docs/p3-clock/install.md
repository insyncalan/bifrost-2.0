# P3 clock: the line a clock starts every hour
Nothing here is installed and nothing below has been run on a real box (NOT CHECKED). Installing a clock on a box is not the builder's part.

The command (from `engine/`, with the pinned Node first in PATH when the ledger decides with the state engine):
`python3 -m bifrost.tick <ledger file> --repo <clone> --bundles <folder> --tests <file> --facts <folder> --pre-ci <folder> --feeds <folder>`

Before it, the caller's part (not in this command): `git -C <clone> fetch`; write the tests file (a JSON object, ticket -> named tests passing); put the
gathered facts of each Build entry or exit check in `<facts>/entry/` or `<facts>/exit/` as one `.json` file each.

A cron line, one tick at a time, the summary line kept:
`7 * * * * cd <checkout>/engine && git -C <clone> fetch -q; flock -n <state>/tick.lock python3 -m bifrost.tick <state>/ledger.db --repo <clone> --bundles <state>/bundles --tests <state>/tests.json --facts <state>/facts --pre-ci <state>/pre-ci --feeds <state>/feeds >> <state>/tick.jsonl 2>> <state>/tick.err`

Reading it: each line of `tick.jsonl` is one tick; `"exit": 2` names the step that could not run in `steps`. The retro feed of a day is
`<feeds>/retro-<date>.jsonl`, written by the first tick after 04:00 Dubai.

QUEUE_AGAIN executor (P7 D2): OFF. `python3 -m bifrost.tick_cli <the arguments above>` is the tick as it is. Only the extra flag `--executor-live` together with `--gh-repo OWNER/NAME` gives it Dum-E's gh (DumeGh, the `dume` CLI; the login must be one of the two logins Dum-E allows for the edit (see its allow list)). That flag is not part of the cron line above and is set nowhere; adding it is a live change.
