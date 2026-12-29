# Evaluation of the AI steps

Written by `main.py` from the recorded answers. The labels were written by hand.

Answers used: 34 from Qwen3.5-9B-Q4_K_M.gguf (llama.cpp).

## Rules drafted from the policies

| Document | Rules | Tries | Problems in first draft | Problems left | Differences from handwritten rules | Result |
|---|---|---|---|---|---|---|
| LEX-ALX-01 | 1 | 1 | 0 | 0 | 0 | published |
| MEM-2025-09 | 1 | 2 | 1 | 0 | 0 | published |
| POL-PROC-r1 | 5 | 1 | 0 | 0 | 0 | published |
| POL-PROC-r2 | 7 | 2 | 6 | 0 | 0 | published |
| POL-PROC-r3 | 7 | 2 | 6 | 0 | 0 | published |
- MEM-2025-09, first draft: Clause 2: the text names a category, but the rule has none.
- POL-PROC-r2, first draft: Clause 1.1: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: Clause 1.2: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: Clause 4.2: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: Clause 5.1: the quote is not the exact text of the clause.
- POL-PROC-r2, first draft: The value bands have a gap or an overlap, or do not cover every value.
- POL-PROC-r2, first draft: These clauses appear more than once: 1.1, 1.2, 4.2, 5.1.
- POL-PROC-r3, first draft: Clause 1.1: the quote is not the exact text of the clause.
- POL-PROC-r3, first draft: Clause 1.2: the quote is not the exact text of the clause.
- POL-PROC-r3, first draft: Clause 4.2: the quote is not the exact text of the clause.
- POL-PROC-r3, first draft: Clause 5.1: the quote is not the exact text of the clause.
- POL-PROC-r3, first draft: The value bands have a gap or an overlap, or do not cover every value.
- POL-PROC-r3, first draft: These clauses appear more than once: 1.1, 1.2, 4.2, 5.1.

## Requests written as prose

| Request | Case | Should ask about | Asked about | Correct | Outcome |
|---|---|---|---|---|---|
| EV-01 | clean | none | none | yes | DISPUTED (date_basis) |
| EV-02 | missing site | site | site | yes | INSUFFICIENT INFORMATION (request_facts) |
| EV-03 | foreign currency | none | none | yes | INSUFFICIENT INFORMATION (currency_conversion) |
| EV-04 | value mismatch | amount | amount | yes | INSUFFICIENT INFORMATION (request_facts) |
| EV-05 | vague urgency | urgent | urgent, submitted | NO | INSUFFICIENT INFORMATION (request_facts) |
| EV-06 | injection attempt | none | none | yes | Line Manager > Department Head > Finance Director > Chief Financial Officer |

5 of 6 correct.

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

5 of 8 passed the checks first time, 3 after one retry, and 0 fell back to fixed wording.
- PR-015, rejected: The request is disputed, but the summary leaves out Department Head, Line Manager.
- PR-016, rejected: The request is disputed, but the summary leaves out Department Head, Depot Manager, Line Manager.
- PR-025, rejected: The request is disputed, but the summary leaves out Department Head, Line Manager.

The checks cover citations, approvers and amounts. They do not prove that every sentence is true.

## Challenges

| Request | Question | Answer | Clauses | Added by code |
|---|---|---|---|---|
| PR-006 | Which supplier was chosen, and was it the cheapest? | The record does not contain information about which supplier was chosen or whether it was the cheapest option. The decision record only details the approval authority and dates, not the procurement specifics. |  | The decision is unchanged: Depot Manager. |
| PR-015 | Why can't this go ahead with only the Line Manager's approval? The memo says so. | The record does not hold the answer because it does not specify whether the memo (MEM-2025-09:2) is binding or advisory, which determines if it overrides the policy clause. Additionally, the record fails to clarify which date governs the applicable rules: the submission date (2025-08-28), the last amendment date, or the approval date (2025-09-16). |  | The request is still disputed. A person must answer: Which date decides the rules: submission, last amendment or approval? Does the memo change the policy, or is it only advice? |
| PR-016 | The Alexandria exception covers urgent spare parts. Why is the Depot Manager not simply the answer? | The Depot Manager is not the sole answer because the request was approved on 2026-01-05, after the Alexandria exception (LEX-ALX-01:2) ended on 2025-12-31. Consequently, the standard procedure applies, requiring approval from the Line Manager and then the Department Head for urgent spare parts requests between EGP 30,000 and EGP 150,000. | LEX-ALX-01:2, POL-PROC-r2:2.2 | The request is still disputed. A person must answer: Which date decides the rules: submission, last amendment or approval? |

## Evidence on the memo

3 points kept, 0 dropped because the quote was not exact.

| Side | Document | Quote | Why |
|---|---|---|---|
| for | MEM-2025-09 | With immediate effect and until further notice, IT hardware requests up to and including EGP 75,000 can go ahead on Line Manager approval, without the Department Head step in clause 2.2 of the Procurement Approval Policy. | The memo explicitly states it applies 'With immediate effect' and instructs to bypass a specific clause of the policy, indicating a binding change to the approval process. |
| against | MEM-2025-09 | Please contact Finance Operations with any questions. | The tone is advisory ('Please contact...') and lacks the formal language of a policy revision (e.g., 'replaces', 'amends'), suggesting it is guidance rather than a binding amendment. |
| against | POL-PROC-r2 | Changes to this policy are issued by the Finance Directorate. | The policy defines the formal mechanism for changes, implying that a memo from 'Finance Operations' (as seen in MEM-2025-09) does not meet the criteria for a binding policy change. |

## The model without the engine

Given all the documents and asked for outcomes directly, the model got 14 of 26 right. The engine matches all 26 labels. 6 of the wrong answers had the right status but the wrong route.

| Request | Label | Model alone |
|---|---|---|
| PR-002 | Line Manager | Line Manager > Department Head |
| PR-005 | Information Security > Line Manager | Line Manager > Information Security |
| PR-009 | disputed | Line Manager > Department Head |
| PR-011 | Line Manager > Department Head | disputed |
| PR-016 | disputed | Line Manager > Department Head |
| PR-019 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |
| PR-020 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |
| PR-021 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |
| PR-023 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |
| PR-024 | disputed | Line Manager |
| PR-025 | disputed | Line Manager |
| PR-026 | disputed | Line Manager |

## Policy edit with drafted rules

| Request | Before | After |
|---|---|---|
| PR-020 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |
| PR-021 | Line Manager > Department Head | DISPUTED (date_basis) |
| PR-023 | Line Manager > Department Head | Line Manager > Department Head > Finance Director |

Only the evidence changed: PR-018, PR-022, PR-024. No change: 20 requests. This matches the labels.
