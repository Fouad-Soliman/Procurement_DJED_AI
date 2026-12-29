# Procurement approval review, with AI

This prototype reviews purchase requests against policies that change over time. It returns the approval route with the exact text it relied on, and declines when the policy leaves the answer open.

**The AI reads and explains. A person approves. Plain rules decide.** No model can choose a request's route.

![The process in one line](docs/images/overview.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart LR
    A["AI drafts rules<br/>and reads requests"] --> B["Code checks"] --> C["Person approves"] --> D["Rule engine decides"] --> E["AI explains"] --> F["Code checks citations"]
    classDef ai fill:#ede4ff,stroke:#7a4fd0,color:#2b1a55
    class A,E ai
```

</details>

[docs/TWO_VERSIONS.md](docs/TWO_VERSIONS.md) compares this with the first, rules-only version.

All companies, people, amounts and policies are invented.

## Run it

You need Python 3.11 or later. No key, account or model is needed, because the AI answers are saved in `recordings/`.

```bash
pip install -r requirements.txt
```

```bash
python main.py
```

This runs offline, prints the results and rewrites `outputs/`. The files should come out identical to the committed ones. Start with `outputs/summary.txt` and `outputs/evaluation.md`.

For the interface, double-click `run.bat` on Windows (left out of emailed copies, because mail services block `.bat` files), or run:

```bash
streamlit run app.py
```

- **Requests:** the approval cycle, with the clause behind each approver, how the route was reached, and an explanation.
- **Import:** read a new policy or request, correct it, add facts and approve.
- **Added facts:** every fact, who added and approved it, and a button to revoke it.
- **Comparisons, Try a request, Documents:** as in the first version.

Run the tests with `python -m unittest`, and check the data with `python validate_data.py`.

## What goes in

Another system is assumed to read the PDFs. For each policy and each purchase request it gives a `.md` with the text and a `.json` with the data. If the two disagree, or a fact is missing, a person is asked. Nothing is guessed. [docs/DESIGN.md](docs/DESIGN.md) has the full contract.

## How it decides

The team has not settled which date decides the rules, or whether the memo is binding. The engine works out the route for every combination: submission, last amendment, last material amendment or approval date, with the memo binding or advisory.

| Result | When | Baseline count |
|---|---|---|
| Decided | Every combination gives the same route | 17 |
| Disputed | The routes differ | 8 |
| Insufficient information | The documents or the request do not cover the case | 1 |

## Decisions and assumptions

**Decisions**

| Decision | Why |
|---|---|
| The AI reads and explains, a person approves, and rules decide | Asked to decide alone, the same model got 14 of 26 right |
| Try every combination of the open questions | Picking one would be a guess |
| Treat "was this amendment material?" as an open question | A typo fix should not silently change which policy applies |
| Check every quote, amount and approver from the AI with code | A wrong citation looks as convincing as a right one |
| Use an added fact only after a person approves it, and never cite it as policy | Readers can tell what the policy says from what someone added |
| Save every AI answer | The run can be repeated with no key, model or network |
| Try each OpenRouter key, then a local llama.cpp model | One failing service does not stop the work |
| Use LangGraph for the two workflows | They pause for a person, retry with the problems found, and take different paths |
| Run the batch on handwritten rules and score the AI drafts against them | The drafts are measured against a reference they did not produce |

**Assumptions**

- Another system turns each PDF into a `.md` and a `.json`. If they disagree, a person decides which is right.
- One date basis applies to all documents, including the exception and the memo.
- The route uses the latest value of the request. The date basis only selects the rules.
- With no amendment, the amendment dates are the submission date. With no approval yet, the approval date is `as_of`, 31 March 2026.
- **An amendment is material** if it changes the value, what is bought, the supplier, site, category or urgency. A spelling or formatting fix is not. This definition is ours. The policy does not give one.
- If the value rises after approval, clause 5.2 makes it a new request submitted on that date.
- "With immediate effect" in the memo means its issue date. If the memo is binding, it also applies to clause 2.2 of Revision 3.
- An exception, memo or fact replaces only the clause or section it names. Information Security review still applies.
- An added fact has no priority over a clause. If both replace the same clause, the engine declines.
- An exchange rate must cover every date being tried, or the request is still declined.

## Where it declines to decide

- The date, the memo's authority, or whether an amendment was material changes the route.
- The request is not in EGP and no exchange rate has been approved (PR-017).
- A fact is missing, or the `.md` and `.json` disagree.
- No policy was in force on one of the possible dates.
- The request changed after approval in a way the policy does not cover.
- Two exceptions, memos or added facts replace the same clause.

## An assumption that changes the outcome

Does fixing a typo move the date that decides the rules? PR-025 was submitted under Revision 1, had a spelling mistake corrected after Revision 2 began, and kept its value of EGP 45,000. Saved in `outputs/ai_materiality.json`:

| Request | Any amendment moves the date | Only a material amendment does |
|---|---|---|
| PR-025, typo fixed | Line Manager, Department Head | Line Manager |
| PR-026, "updated the service details" | Line Manager, Department Head | Disputed: was it material? |

`outputs/date_submitted.json` and `outputs/date_approved.json` compare the submission and approval dates. Six requests change.

## A policy edit with limited effect

Revision 3 lowers the clause 2.2 limit from EGP 150,000 to EGP 120,000 from 1 February 2026. Its rules are drafted by the model, and the result is the same with the handwritten ones:

| Request | Before | After |
|---|---|---|
| PR-020, PR-023 | Line Manager, Department Head | Adds Finance Director |
| PR-021 | Line Manager, Department Head | Disputed: submitted before the edit, approved after |
| PR-018, PR-022, PR-024 | Same outcome | Same outcome, Revision 3 now cited |

The other 20 do not change. An added fact is limited in the same way: approving a USD rate changes only PR-017 (`outputs/fact_added.json`).

## Cases that challenged the first approach

**In the rules (PR-011).** The first version reported a dispute whenever the combinations relied on different clauses. PR-011 crosses two revisions, but both give the same route, so it was disputed with no question to answer. The engine now compares routes. The old behaviour is kept in `outputs/first_version.json`.

**In the AI steps.** The first prompts are scored in [docs/first-ai-run.md](docs/first-ai-run.md):

- In Revision 2 the model left out clause 5.2, about value increases after approval. Its draft passed every automatic check. Only the comparison with handwritten rules caught it. The import page now shows every skipped clause for a person to read.
- An answer about PR-016 cited the right clauses but said 31 December 2025 was before 29 December 2025. Rejection reasons now name the date they belong to, and the new answer has the dates right.
- That new answer still argues for one side of a disputed request. No citation check can see this, so code adds the real status under every answer.

## Results of the AI steps

From a 9B model on a laptop (Qwen3.5-9B, through llama.cpp). Details are in `outputs/evaluation.md`.

| Step | Result |
|---|---|
| Rules drafted from 5 policies | All equal the handwritten rules, 3 of them after one retry |
| Requests written as prose | 5 of 6 correct. The sixth asked about one fact too many |
| Hidden instruction in a request (EV-06) | Ignored |
| Explanations | 5 of 8 passed the checks first time, 3 after one retry |
| Same model asked to decide alone | 14 of 26 correct |

The prompts were improved on these same documents, so expect lower results on new ones. The labels were written with the engine, so its 26 of 26 shows consistency, not independent proof.

## Use a model

Only needed for new documents or questions. Copy `.env.example` to `.env`, then set one or both:

- `OPENROUTER_API_KEYS`: one or more keys, separated by commas. The next is used if one is rejected or out of credit.
- `LLAMA_CPP_URL`: a local server, used if no key works. Start it with `llama-server -m model.gguf --port 8080 --jinja` and set `http://127.0.0.1:8080/v1`.

OpenRouter and its model provider receive the text you send. Use the local server for anything private.

```bash
python main.py challenge PR-015 "What would make this decided?"
```

If you change a prompt or a document, run `python main.py --record` to save new answers.

## Use of AI

The code, data and documents were drafted with an AI assistant. The AI steps themselves use a separate model. One of its suggestions was checked independently and corrected:

- **Suggestion:** a draft of the Revision 2 rules, which passed every automatic check.
- **Check:** compare it with the handwritten rules and the text of the policy.
- **Observed:** clause 5.2 was missing. It says that a value increase after approval makes a new request, so PR-018 depends on it. The checks cannot tell when a clause is wrongly treated as having no rule.
- **Corrected:** the prompt was improved, and the import page now lists every skipped clause for a person to read. The current draft includes clause 5.2. **Kept:** the drafting step, with a person approving the result.

The first run is recorded in [docs/first-ai-run.md](docs/first-ai-run.md).

## Limits

- The checks prove that a quote exists, not that a rule means what its clause says. That is why a person approves.
- Names on approvals are typed in, not verified.
- The cards show who must approve. The data does not record who has signed each step.
- Only a request's value can change after submission, not its site or category.
- OpenRouter calls were tested against a fake server, not the real service.
