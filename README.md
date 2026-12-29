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

Another system is assumed to read the PDFs. For each policy and each purchase request it gives a `.md` with the text and a `.json` with the data. If the two disagree, or a fact is missing, a person is asked. Nothing is guessed. [docs/DESIGN.md](docs/DESIGN.md) has the full contract and every assumption.

## How it decides

The team has not settled which date decides the rules, or whether the memo is binding. The engine works out the route for every combination: submission, last amendment, last material amendment or approval date, with the memo binding or advisory.

| Result | When | Baseline count |
|---|---|---|
| Decided | Every combination gives the same route | 17 |
| Disputed | The routes differ | 8 |
| Insufficient information | The documents or the request do not cover the case | 1 |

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

The code, data and documents were drafted with an AI assistant.

**TODO before submitting:** describe one AI suggestion you checked yourself, what you observed, and what you kept or corrected.

## Limits

- The checks prove that a quote exists, not that a rule means what its clause says. That is why a person approves.
- Names on approvals are typed in, not verified.
- The cards show who must approve. The data does not record who has signed each step.
- Only a request's value can change after submission, not its site or category.
- OpenRouter calls were tested against a fake server, not the real service.
