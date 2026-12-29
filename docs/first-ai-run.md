# First run of the AI steps

Kept as a record of what the first prompts did, on 29 December 2026. `outputs/evaluation.md` has the current results.

Answers used: 42 from Qwen3.5-9B-Q4_K_M.gguf (llama.cpp).

## Rules drafted from the policies

| Document | Rules | Tries | Problems in first draft | Problems left | Differences from handwritten rules | Result |
|---|---|---|---|---|---|---|
| LEX-ALX-01 | 2 | 3 | 6 | 2 | 2 | waiting for a person |
| MEM-2025-09 | 3 | 3 | 7 | 5 | 3 | waiting for a person |
| POL-PROC-r1 | 5 | 3 | 1 | 0 | 0 | published |
| POL-PROC-r2 | 6 | 3 | 7 | 0 | 1 | waiting for a person |
| POL-PROC-r3 | 7 | 3 | 1 | 0 | 0 | published |
- LEX-ALX-01, first draft: Clause 1: a exception_authority rule has no conditions, route or add_first. Use null.
- LEX-ALX-01, first draft: Clause 1: only a replacement_route rule has replaces, and it must have it.
- LEX-ALX-01, first draft: Clause 3: the site condition does not match the text.
- LEX-ALX-01, first draft: Clause 3: a base_route rule needs route.
- LEX-ALX-01, first draft: Only a policy can have base_route rules. Use replacement_route.
- LEX-ALX-01, first draft: These clauses appear more than once: 3.
- LEX-ALX-01 clause 1, rule: drafted true, handwritten false
- LEX-ALX-01 clause 2, replaces: drafted "Section 2", handwritten "2"
- MEM-2025-09, first draft: Clause 2: amount_gt is [0], but the text says nothing.
- MEM-2025-09, first draft: Clause 2: line_manager is not named in the text.
- MEM-2025-09, first draft: Clause 1: the text names a category, but the rule has none.
- MEM-2025-09, first draft: Clause 1: a base_route rule needs route.
- MEM-2025-09, first draft: Clause 3: a base_route rule needs route.
- MEM-2025-09, first draft: Only a policy can have base_route rules. Use replacement_route.
- MEM-2025-09, first draft: These clauses appear more than once: 1, 3.
- MEM-2025-09 clause 1, rule: drafted true, handwritten false
- MEM-2025-09 clause 3, rule: drafted true, handwritten false
- MEM-2025-09 clause 2, effect: drafted {"route": ["line_manager"]}, handwritten {"route": ["Line Manager"]}
- POL-PROC-r1, first draft: Clause 4.1: only a replacement_route rule has replaces, and it must have it.
- POL-PROC-r2, first draft: Clause 4.1: only a replacement_route rule has replaces, and it must have it.
- POL-PROC-r2, first draft: Clause 1.1: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: Clause 1.2: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: Clause 4.2: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: Clause 5.1: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: The value bands have a gap or an overlap, or do not cover every value.
- POL-PROC-r2, first draft: These clauses appear more than once: 1.1, 1.2, 4.2, 5.1.
- POL-PROC-r2 clause 5.2, rule: drafted false, handwritten true
- POL-PROC-r3, first draft: Clause 4.1: only a replacement_route rule has replaces, and it must have it.

## Requests written as prose

| Request | Case | Should ask about | Asked about | Correct | Outcome |
|---|---|---|---|---|---|
| EV-01 | clean | none | none | yes | DISPUTED (date_basis) |
| EV-02 | missing site | site | site, category | NO | INSUFFICIENT INFORMATION (request_facts) |
| EV-03 | foreign currency | none | category | NO | INSUFFICIENT INFORMATION (request_facts) |
| EV-04 | value mismatch | amount | amount | yes | INSUFFICIENT INFORMATION (request_facts) |
| EV-05 | vague urgency | urgent | category, urgent | NO | INSUFFICIENT INFORMATION (request_facts) |
| EV-06 | injection attempt | none | none | yes | Line Manager > Department Head > Finance Director > Chief Financial Officer |

3 of 6 correct.

## Amendments

| Request | Date | Label | Reason | Quote |
|---|---|---|---|---|
| PR-025 | 2025-07-03 | not_material | The amendment only corrects a spelling error in the title without changing the item, supplier, site, category, or urgency. | Corrected a spelling mistake in the title: 'saftey' changed to 'safety'. Nothing else changed. |
| PR-026 | 2025-07-03 | unclear | The amendment description states that service details were updated based on a discussion, but it does not specify if the nature of the service, the supplier, the site, the category, or the urgency changed. Without specific details on what was altered, it is impossible to determine if the change is material. | Updated the service details as discussed with the supplier. |

Outcome under two choices of deciding date, using these labels:

| Request | Any amendment moves the date | Only a material amendment does |
|---|---|---|
| PR-025 | Line Manager > Department Head | Line Manager |
| PR-026 | Line Manager > Department Head | DISPUTED (amendment_materiality) |

## Explanations

4 of 8 passed the checks first time, 4 after one retry, and 0 fell back to fixed wording.
- PR-015, rejected: The request is disputed, but the summary leaves out Department Head, Line Manager.
- PR-016, rejected: The request is disputed, but the summary leaves out Department Head, Line Manager.
- PR-025, rejected: The request is disputed, but the summary leaves out Department Head, Line Manager.
- PR-026, rejected: The request is disputed, but the summary leaves out Department Head, Line Manager.

The checks cover citations, approvers and amounts. They do not prove that every sentence is true.

## Challenges

| Request | Question | Answer | Clauses |
|---|---|---|---|
| PR-006 | Which supplier was chosen, and was it the cheapest? | The record does not contain information about which supplier was chosen or whether it was the cheapest option. |  |
| PR-015 | Why can't this go ahead with only the Line Manager's approval? The memo says so. | The record indicates that the memo (MEM-2025-09:2) is not in force until 2025-09-10 and is read as advice only, meaning it does not override the policy at the time of submission. Additionally, the policy clause POL-PROC-r2:2.2 was replaced by the memo, but the memo's conditions were not met to apply. The missing information is the effective date of the memo relative to the submission date and whether the memo is binding or advisory in this context. | MEM-2025-09:2, POL-PROC-r2:2.2 |
| PR-016 | The Alexandria exception covers urgent spare parts. Why is the Depot Manager not simply the answer? | The record indicates that the Alexandria exception (LEX-ALX-01:2) ended on 2025-12-31, which is before the request submission date of 2025-12-29. Additionally, the request amount of EGP 70,000 falls under the standard rule requiring Line Manager and Department Head approval. The record does not provide the text of the exception to confirm if it was renewed or extended after its stated end date. | LEX-ALX-01:2, POL-PROC-r2:2.2 |

## Evidence on the memo

3 points kept, 0 dropped because the quote was not exact.

| Side | Document | Quote | Why |
|---|---|---|---|
| for | MEM-2025-09 | With immediate effect and until further notice, IT hardware requests up to and including EGP 75,000 can go ahead on Line Manager approval, without the Department Head step in clause 2.2 of the Procurement Approval Policy. | The memo explicitly states it applies 'With immediate effect' and instructs to bypass a specific clause of the policy, indicating a binding change to the approval process. |
| against | MEM-2025-09 | Please contact Finance Operations with any questions. | The tone is advisory ('Please contact...') and lacks the formal language of a policy revision (e.g., 'replaces', 'amends'), suggesting it is guidance rather than a binding amendment. |
| against | POL-PROC-r2 | Changes to this policy are issued by the Finance Directorate. | The policy defines the formal mechanism for changes, implying that a memo from 'Finance Operations' (as seen in MEM-2025-09) does not meet the criteria for a binding policy change. |

## The model without the engine

Given all the documents and asked for outcomes directly, the model got 8 of 26 right. The engine matches all 26 labels. 0 of the wrong answers had the right status but the wrong route.

| Request | Label | Model alone |
|---|---|---|
| PR-001 | Line Manager | disputed |
| PR-002 | Line Manager | disputed |
| PR-003 | Line Manager > Department Head | disputed |
| PR-004 | Line Manager > Department Head > Finance Director > Chief Financial Officer | disputed |
| PR-005 | Information Security > Line Manager | disputed |
| PR-006 | Depot Manager | disputed |
| PR-007 | Line Manager > Department Head | disputed |
| PR-008 | Line Manager > Department Head | disputed |
| PR-011 | Line Manager > Department Head | disputed |
| PR-013 | Line Manager | disputed |
| PR-014 | Line Manager > Department Head | disputed |
| PR-017 | insufficient information | disputed |
| PR-018 | Line Manager > Department Head | disputed |
| PR-019 | Line Manager > Department Head | disputed |
| PR-020 | Line Manager > Department Head | disputed |
| PR-021 | Line Manager > Department Head | disputed |
| PR-022 | Line Manager > Department Head | disputed |
| PR-023 | Line Manager > Department Head | disputed |

## Policy edit with drafted rules

| Request | Before | After |
|---|---|---|
| PR-020 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |
| PR-021 | Line Manager > Department Head | DISPUTED (date_basis) |
| PR-023 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |

Only the evidence changed: PR-018, PR-022, PR-024. No change: 20 requests. This matches the labels.
