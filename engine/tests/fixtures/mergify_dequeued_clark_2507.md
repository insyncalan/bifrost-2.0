<!---
DO NOT EDIT
-*- Mergify Payload -*-
{"version": 1, "state": "dequeued", "queue_rule_name": "default", "queued_at": "2026-11-27T08:33:14.061124+00:00", "estimated_time_of_merge": null, "speculative_check_pr": null, "required_conditions": [], "left_at": "2026-11-27T08:34:02.616981+00:00", "dequeue_reason": {"code": "CHECKS_INTERRUPTED", "label": "checks interrupted", "message": "The merge conditions cannot be satisfied: the checks were interrupted before producing a result", "checks": ["Tests passed"], "checks_count": 1}}
-*- Mergify Payload End -*-
-->

### ❌ Left the queue · checks interrupted

1 min in the queue, with no time running CI.

**So far**

- ✅ **Entered the queue** Fri 27 Nov, 08:33 · rule `default` · triggered by rule `Queue PRs labelled queue`
- ❌ **Checks interrupted** · draft [#2508](/OWNER/clark/pull/2508)
- 🚫 **Left the queue** 08:34 · `a04c467`

**Reason**

The merge conditions cannot be satisfied: the checks were interrupted before producing a result

- [`Tests passed`](https://github.com/OWNER/clark/actions/runs/45966485690/job/140396668379)

**To get back in the queue**

- Look at the check run to find out why it stopped: a reclaimed runner or a cancelled workflow run are the usual causes.
- Then tick the box below to queue the pull request again as it is: an interrupted check reported no result, so it says nothing about this pull request.

**Merge conditions not met when it left the queue**

- [ ] `check-success = Tests passed`
- [ ] `check-success = bifrost-closes-guard`
- [ ] `check-success = bifrost-point-map`
- [ ] `check-success = bifrost-test-exists`
- [ ] any of · required by GitHub repository ruleset rule `protect main`:
  - [ ] `check-neutral = @github-actions/Tests passed`
  - [ ] `check-skipped = @github-actions/Tests passed`
  - [ ] `check-success = @github-actions/Tests passed`
- [ ] any of · required by GitHub repository ruleset rule `protect main`:
  - [ ] `check-neutral = @github-actions/bifrost-closes-guard`
  - [ ] `check-skipped = @github-actions/bifrost-closes-guard`
  - [ ] `check-success = @github-actions/bifrost-closes-guard`
- [ ] any of · required by GitHub repository ruleset rule `protect main`:
  - [ ] `check-neutral = @github-actions/bifrost-point-map`
  - [ ] `check-skipped = @github-actions/bifrost-point-map`
  - [ ] `check-success = @github-actions/bifrost-point-map`
- [ ] any of · required by GitHub repository ruleset rule `protect main`:
  - [ ] `check-neutral = @github-actions/bifrost-test-exists`
  - [ ] `check-skipped = @github-actions/bifrost-test-exists`
  - [ ] `check-success = @github-actions/bifrost-test-exists`

Tick the box to put this pull request back in the merge queue (same as `@mergifyio queue`).

- [ ] Requeue this pull request <!-- mergify:queue-control:requeue -->

<details>
<summary>1 merge condition met</summary>

- [x] [`github-review-approved`](https://docs.mergify.com/configuration/conditions/#pull-request-attributes-github-review-approved) · required by GitHub repository ruleset rule `protect main`

</details>

<sub>Times in UTC · [dashboard](https://dashboard.mergify.com/orgs/OWNER/repos/clark/queues/status?branch=main&pull=2507) · [how the merge queue works](https://docs.mergify.com/merge-queue/)</sub>