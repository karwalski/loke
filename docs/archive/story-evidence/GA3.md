# GA3 — story evidence

Full text of the Done rows of epic GA3, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## GA3.1

Status: **Done** — 2026-09-25

<!-- begin GA3.1 -->
**Accessibility overhaul** — Add ARIA labels to all interactive elements across all templates. Include: `aria-expanded` on collapsible panels, `aria-label` on icon buttons (thumbs, settings, nav), `role="dialog"` on modals, `aria-live="polite"` on dynamic content (typing indicator, pipeline console, loading states), skip navigation links, visible focus states, logical tab order. Currently only 2 ARIA labels in the entire app. Score: 2/10. **Re-verified by reading 2026-09-24 (RV1.4).** `aria-live` appears in seven moke templates, `role="dialog"` in `base.tkt` and `chat.tkt`, and icon buttons carry `aria-label`. Tab order, visible focus and skip links need a browser. It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Exercised 2026-09-25.** Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step. Passing: `aria-live` regions, `role=dialog`, an accessible name on every button, a skip-navigation link, `aria-expanded` on collapsible panels, and a `:focus-visible` outline in the loaded styles. **Not asserted:** logical tab order, which needs a keyboard walk through the page. **Tab order added 2026-09-25, so every item in this row is now asserted in a browser.** No element sets a positive `tabindex`. With real Tab key presses sent through the browser's input pipeline, the first Tab lands on the skip link and the next moves forward in document order.
<!-- end GA3.1 -->

## GA3.2

Status: **Done** — 2026-09-25

<!-- begin GA3.2 -->
**Graduated warning system** — Implement 4-level warning system per spec: Info (non-interruptive, shown in pipeline view), Advisory (subtle indicator, dismissible), Warning (clear banner, requires acknowledgement), Block (cannot proceed without decision). Currently all alerts display at the same level. Apply to: PII detection, cost thresholds, sensitivity changes, policy violations. **Reopened 2026-09-24 (RV1.4), by reading `packages/moke/templates/chat.tkt`.** (1) `showWarning` is called with four levels, but its `if` and `else` branches render the same dismiss button. So "warning (requires acknowledgement)" and "block (cannot proceed without decision)" are both dismissable banners, and neither gates anything. The code also uses `caution` where the spec says `warning`. (2) The RESTRICTED-data warning ("review before sending") is raised inside the RESPONSE handler, so it appears after the text has been sent. The user is asked to review something that has already left. The kill-switch `block` does stop the request, but that stop is the kill-switch check, not the warning level. To close: an acknowledgement step for warning, a decision gate for block, and the RESTRICTED check moved before dispatch. Moving it can use the pipeline's dry run (`rundry`), which scans without sending. It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Fixed and exercised 2026-09-25.** `showWarning` now distinguishes the levels. `info` and `advisory` are dismissable and expire. `warning` has no dismiss button, does not expire, and clears only on "I understand". `block` cannot be dismissed. The old `caution` maps to `warning`. The post-reply RESTRICTED banner no longer says "review before sending": it states that the prompt was anonymised before it left, and points to the pipeline view. The review before sending is the A4.4 confirmation step, which already intercepts sensitive prompts before dispatch. Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step. The info banner is watched expiring after about 5 s, and the warning is watched staying past that. With the warning branch restored to a plain dismiss button, the warning and caution checks FAILED.
<!-- end GA3.2 -->

## GA3.3

Status: **Done** — 2026-09-25

<!-- begin GA3.3 -->
**Progressive disclosure toggle** — Add "Simple View / Advanced View" toggle to chat page. Simple: just chat bubbles and send button. Advanced: schema panel, pipeline console, session stats, data preview. Currently all panels are visible (collapsed) which overwhelms new users. Spec: "Layer 0 (default) = 'Your prompt was processed and sent.'" **Re-verified by reading 2026-09-24 (RV1.4).** A Simple/Advanced toggle exists (`setViewMode`, `.simple-mode` hides the left panel). It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Exercised 2026-09-25.** Simple view hides `.left-panel`, measured by computed style, and advanced shows it again. Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step.
<!-- end GA3.3 -->

## GA3.4

Status: **Done** — 2026-09-25

<!-- begin GA3.4 -->
**Pre-send cost and token estimation** — Before sending a prompt, show estimated token count and cost based on selected model pricing. Allow user to see "This will cost ~$0.003 (245 tokens)" before confirming. Currently cost is only shown after the request completes. Spec: "Help users understand costs before spending, prevent accidental overspend." **Re-verified by reading 2026-09-24 (RV1.4).** `updateCostEstimate` shows "~N tokens, est. $X" before sending. N is `length/4` and X comes from a client-side `COST_PER_1K` table, which should be read as an estimate, not a price. It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Exercised 2026-09-25.** Typing a prompt and calling `updateCostEstimate` shows "~N tokens, est. $X" before anything is sent. Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step.
<!-- end GA3.4 -->

## GA3.5

Status: **Done** — 2026-09-25

<!-- begin GA3.5 -->
**Cancel in-flight request** — Add a "Cancel" button visible during LLM processing. Allow users to abort a request that's taking too long. Currently there is no way to cancel once a request is sent. Spec: "Speed is a feature — if slow, users will bypass it." **Re-verified by reading 2026-09-24 (RV1.4).** A Cancel button calls `abort()` on an `AbortController` whose `signal` is passed to the chat `fetch`. It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Exercised 2026-09-25.** A live request shows Cancel; `cancelRequest()` aborts it, hides the button, and says "Request cancelled". Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step.
<!-- end GA3.5 -->

## GA3.6

Status: **Done** — 2026-09-25

<!-- begin GA3.6 -->
**Feedback comment on thumbs-down** — When user clicks thumbs-down, show a lightweight text input with "What went wrong?" prompt. No required fields. Store comment alongside the rating. Spec: "Thumbs down always invites lightweight comment." Currently thumbs-down records rating but no comment field. **Re-verified by reading 2026-09-24 (RV1.4).** Thumbs-down renders a "What went wrong?" input that submits through `submitFeedback`. It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Exercised 2026-09-25.** A real reply arrives through moke, loke and the fake model; clicking thumbs-down shows the "What went wrong?" input. Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step.
<!-- end GA3.6 -->

## GA3.7

Status: **Done** — 2026-09-25

<!-- begin GA3.7 -->
**"Why this sensitivity?" tooltip** — Add tooltip/popover on sensitivity badges (PUBLIC/CONFIDENTIAL/RESTRICTED) explaining how sensitivity was inferred. E.g., "CONFIDENTIAL: dataset contains patient_name and medicare_number columns." Spec: "Every intervention MUST include what's happening, why it matters, what the user can do about it." **Re-verified by reading 2026-09-24 (RV1.4).** `sensitivityTooltip` is called when a dataset loads and sets the badge's `data-tooltip`. It has never been exercised: these features live in `packages/moke/templates/chat.tkt`, moke has no binary (MK21.16), so the page cannot be served, and no test drives it. It is Partial under the legend rule that a runtime **Done** names the evidence that exercised it. It closes when moke links and the behaviour is checked in a browser. **Exercised 2026-09-25.** With a CONFIDENTIAL dataset loaded, the badge reads CONFIDENTIAL and its tooltip names the PII column. Run in a real browser by `scripts/smoke_ui.sh`: headless Chrome, driven over the DevTools protocol by `scripts/lib/ui_check.mjs`, against moke, loke and a recording fake model, all on throwaway HOMEs. The checks are in `tests/ui/chat_ga3.json`, and the script is in the gate's test step.
<!-- end GA3.7 -->
