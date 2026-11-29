---
name: work-while-graphql-is-limited
description: Keep working with GitHub when the GraphQL rate limit is used up, using the REST API and plain git. Use when gh says "GraphQL: API rate limit already exceeded".
---

# Work while GraphQL is limited

The limit is shared by every agent on the account. Do not wait and do not retry in a loop (rule: REST when GraphQL is limited).

1. Look at the budget once: `gh api rate_limit --jq .resources`. REST (`core`) has its own bucket and keeps working.
2. Use `gh api` instead of `gh pr`, `gh issue` and `gh repo`:
   - PR facts: `gh api repos/<owner>/<repo>/pulls/<n> --jq '{n:.number,head:.head.sha,state:.state,draft:.draft}'`
   - PR files: `gh api repos/<owner>/<repo>/pulls/<n>/files --jq '.[]|[.filename,.additions,.deletions]|@tsv'`
   - PR diff: `gh api repos/<owner>/<repo>/pulls/<n> -H 'Accept: application/vnd.github.diff'`
   - issue body: `gh api repos/<owner>/<repo>/issues/<n> --jq .body`
   - open a PR: `gh api repos/<owner>/<repo>/pulls -f title=... -f head=<branch> -f base=main -F draft=true -f body=...` (prints the number and head with `--jq '.number,.head.sha'`)
   - search: `gh api "search/issues?q=repo:<owner>/<repo>+<words>+in:title"`
3. Clone and fetch with plain git (`git clone https://github.com/<owner>/<repo>.git`, `git fetch origin pull/<n>/head:pr<n>`), never `gh repo clone`.
4. If REST is also limited, say so in one line with the reset time from `rate_limit`, and do the work that needs no GitHub (tests, scan, local commits). Use ScheduleWakeup for a poll, never a retry loop.
5. Do not write the limit down as "no change": a call that errored is NOT CHECKED.
