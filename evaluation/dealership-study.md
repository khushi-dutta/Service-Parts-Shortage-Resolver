# Dealership workflow validation

Status: awaiting participants. No interviews or operational results have been collected.

Run a 30-minute exploratory session with **3–5 service advisors and 1 service manager**. Use anonymized repair orders. Record participant role, store size, and consent to retain notes. Avoid customer names, phone numbers, and full VINs.

## Pre-task interview (before showing the tool)

Ask each participant to describe their **most recent parts shortage** and the actions they took:
- How did they verify OEM fitment?
- Who authorized inter-store or expedited transfers (and at what dollar threshold)?
- How did they check technician certifications, lift compatibility, and breaks?
- Whether waiting vehicles can be moved off a lift, and how long staging takes.
- When and how the customer was notified.
- Which system owns availability and reservation truth.

## Uncoached tasks in the Recovery Workspace

Give the participant these 4 tasks without coaching:
1. **Routine shortage:** Select *Routine shortage (Bay 04)*, review the recommendation card, and explain why the selected store was chosen.
2. **Expensive transfer:** Select *Expensive transfer (> $75)*, explain what is blocked, inspect *Compare alternatives*, and complete the manager approval gate.
3. **Uncertain reservation:** Select *Uncertain reservation*, explain why stock is held rather than retried blindly, and use *Check provider status* / *Diagnostics* to reconcile or release the hold.
4. **Infeasible schedule:** Select *Infeasible schedule* (or tighten the promise/movability constraint in Custom Shortage Lab), explain why no safe plan exists, and choose the next advisor action.

## Observation & iteration protocol

For each task, record in `evaluation/feedback.csv`:
- `completed` (`yes`/`no`), `elapsed_seconds`, `assistance` (none/prompted), and any wrong actions or confusion (e.g., confusing reservation with courier dispatch).
- The participant's explanation of the outcome and any missing information they looked for.

After the first cohort, **fix the two most consequential observed usability or constraint problems**, document the change in `feedback.csv` (`implemented_change`), and retest the affected tasks (`followup_result`). Leave `implemented_change` and `followup_result` empty until real observations are collected.
