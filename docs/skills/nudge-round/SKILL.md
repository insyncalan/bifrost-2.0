---
name: nudge-round
description: Ask each builder for a status when it has gone quiet, without repeating itself. Use for the team nudge, not for starting new work.
---

# Nudge round

1. Look first: the last report time of each builder, and its open PRs and branches on GitHub. A builder with a report in the last 10 minutes is not asked again (POLICY "no re-asking").
2. Ask each quiet lead with a Part 1 or Part 2 word: `idle-report` to one lead (COMMANDS Part 1, reply `IDLE-REPORT <id> agents N/<max> | done60 ... | waiting ...`), or `all-report` for every lead at once (COMMANDS Part 4). `nudge` is not that word: it is Alan's word to the head (COMMANDS Part 6). One question per order id; an order already given under the same id is not sent again, and nobody is asked again within 10 minutes of their last report (POLICY "no re-asking").
3. The reply line of the word is the format (COMMANDS Part 5 "required"). Ask for facts, not promises: the active row, the PR number and the head sha, what is waiting and on whom. The reply format is the table's reply line.
4. Wait for the answer on the reply channel. A non-answer is "no answer", not "idle": say who was asked and when.
5. Write the round in one line each: builder, row, PR and head, blocked by. Anything a builder says it cannot check stays NOT CHECKED in your line.
6. Stop conditions: the round has a count (one nudge per builder), a time (the 10 minute window) and ends when each builder has answered once. A repeat nudge needs a new reason.
