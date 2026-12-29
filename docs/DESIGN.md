# Design

## The approach

The hard part is not finding the right document. It is knowing which rule applies when the team has not settled two things: which date decides, and whether the memo changes the policy.

So the work is split three ways:

| Who | Does | Never does |
|---|---|---|
| AI model | Drafts rules, reads requests, labels amendments, explains | Chooses a request's route |
| Person | Approves rules and facts, fills in missing facts, settles questions | |
| Rule engine | Works out the route under every open reading | Guesses |

![From the incoming files to the audit record](images/full-flow.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart LR
    UP["Upstream system<br/>PDF to .md + .json"] --> P["Policy pair"] & R["Request pair"]
    P --> X["AI drafts rules"] --> C["Code checks"] --> H["Person adds facts<br/>and approves"] --> E["Rule engine"]
    C -- "problems, up to 2 retries" --> X
    R --> K["Compare .md and .json"] -- "missing or in conflict" --> Q["Ask a person"] --> E
    K --> A["Label amendments"] --> E
    E --> D["Decided, disputed or<br/>insufficient information"] --> T["AI explains"] --> V["Citation checks"] --> O["Audit record"]
```

</details>

## Input contract

An upstream system reads the PDFs and gives two files for every item. We assume this shape:

- `inbox/policies/<doc_id>.md` and `.json`. The JSON has `doc_id`, `kind`, `issued`, `effective_from` and `effective_to`. It has no approval rules.
- `inbox/requests/<request_id>.md` and `.json`. The JSON has the site, category, urgency, currency and dated events. A field may be `null`.

The `.md` is the text we quote. If the two files disagree, or one is missing, a person must resolve it. A request in the standard form is read by code. Only free text goes to a model.

## AI steps and their checks

| Step | Check in `ai/checks.py` | If it fails |
|---|---|---|
| Draft rules | Exact quotes. Amounts, sites, urgency and approvers match the clause. Value bands join up. Every clause is a rule or listed as skipped | Two retries with the problems, then a person corrects it |
| Read a request | The quote is in the text and holds the value. The value equals the JSON | A person confirms the fact |
| Label an amendment | A changed value is always material, decided by code. The quote must be in the description | Treated as unclear, so both views run |
| Evidence on the memo | The quote is in the document | The point is dropped |
| Explain or answer a challenge | Clauses, approvers and amounts are in the record | One retry, then fixed wording |

These checks prove that a source exists. They do not prove that every sentence is true, so a person should still read the explanation beside the evidence.

Text in documents and requests is passed to the model as data. An instruction hidden in a request cannot change a route, because no answer format has a field for one, and a changed value would not match the JSON.

## Models and replay

- **Order:** each OpenRouter key in turn, then a local llama.cpp server, then an error that lists what was tried.
- A rejected key or one out of credit (401, 402, 403) moves to the next key. A rate limit is waited for once, then llama.cpp is used. Extra keys are for when a key fails, not for avoiding OpenRouter's limits.
- Keys never appear in logs, recordings or outputs. Logs say "key 1".
- Every answer is saved in `recordings/`, named by a hash of the question. Replay reads only these files. If a prompt or document changes, its recording no longer matches and the run stops.

## Facts added by a person

A fact is something the documents do not say: an extra approver, a replacement route, an exchange rate, an answer to an open question, or a note.

- It is proposed, then approved or rejected, and an approved one can be revoked. Only approved facts reach the engine.
- The log keeps every step with a name and date. Names are typed in, not verified. If one person proposed and approved a fact, the citation says so.
- It is always cited as an added fact, never as policy text.
- It has no priority over a clause. If both replace the same clause, the engine declines.
- Two approved answers that contradict each other leave the question open.

## Choices made

- One date basis applies to all documents, including the exception and the memo.
- The route uses the latest value of the request. The date basis only selects the rules.
- With no amendment, the amendment dates are the submission date. With no approval yet, the approval date is `as_of`, 31 March 2026.
- **An amendment is material** if it changes the value, what is bought, the supplier, site, category or urgency. A spelling or formatting fix is not. This definition is ours. The policy does not give one.
- If the value rises after approval, clause 5.2 makes it a new request submitted on that date.
- "With immediate effect" in the memo means its issue date. If the memo is binding, it also applies to clause 2.2 of Revision 3.
- An exception, memo or fact replaces only the clause or section it names. Information Security review still applies.
- An exchange rate must cover every date being tried, or the request is still declined.

## The data

The company is the fictional Karnak Industrial Services, with a Cairo head office and an Alexandria depot.

![How the data files connect](images/data-files.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart LR
    subgraph IN["Inputs, one .md and one .json each"]
        PO["inbox/policies/<br/>5 policy documents"]
        RE["inbox/requests/<br/>26 requests"]
        EV["eval/requests/<br/>6 written as free text"]
    end
    subgraph APP["Rules in use"]
        RU["rules.json<br/>handwritten rules, also used<br/>to score the AI drafts"]
        PB["published.json<br/>which documents are in force"]
        WS["workspace/<br/>policies and facts approved<br/>in the interface, not committed"]
    end
    SE["settings.json<br/>open questions and as_of date"]
    ED["edits/r3-rules.json<br/>handwritten Revision 3 rules"]
    AP["approvals.json<br/>made-up approvals for the demo"]
    REC["recordings/<br/>saved AI answers"]
    PO & RE & EV --> AI["AI steps<br/>draft, read, label, explain"]
    REC -- "replayed offline" --> AI
    AI -- "facts read, amendment labels,<br/>approved drafts" --> E["Rule engine"]
    AI -- "explanations and scores" --> OUT
    PO & RE & RU & PB & SE --> E
    WS -. "interface only" .-> E
    ED -. "policy edit only" .-> E
    AP -. "demo run only" .-> E
    E --> OUT["outputs/<br/>decisions, AI results,<br/>evaluation.md"]
    X["expected/<br/>handwritten answers"] --> T["Tests and scoring only"]
    classDef person fill:#dff5e6,stroke:#2f9e5b,color:#123d24
    classDef code fill:#e2eefc,stroke:#257de0,color:#14233b
    classDef ai fill:#ede4ff,stroke:#7a4fd0,color:#2b1a55
    classDef test fill:#f3f3f3,stroke:#888,color:#333,stroke-dasharray:4 3
    class WS person
    class E code
    class AI ai
    class X,T test
```

</details>

In the repeatable run, the engine uses the handwritten rules, and the AI drafts are scored against them. A policy imported in the interface uses the drafted rules once a person approves them.

| Route | Revision 1, from 1 Jan 2025 | Revision 2, from 1 Jul 2025 | Revision 3 (edit), from 1 Feb 2026 |
|---|---|---|---|
| Line Manager | up to 50,000 | up to 30,000 | up to 30,000 |
| + Department Head | up to 250,000 | up to 150,000 | up to **120,000** |
| + Finance Director | above 250,000 | up to 500,000 | up to 500,000 |
| + Chief Financial Officer | not used | above 500,000 | above 500,000 |

- **Alexandria exception:** the Depot Manager alone approves urgent spare parts up to 100,000, from 10 March to 31 December 2025.
- **Memo, 10 September 2025:** IT hardware up to 75,000 can skip the Department Head. Nobody signed it and it is not a numbered revision.

| Purpose | Requests |
|---|---|
| Plain decisions, including a value exactly on a limit | PR-001 to PR-005 |
| Local exception: one match, two near misses | PR-006 to PR-008 |
| Disputed because of the date | PR-009, PR-010, PR-016 |
| Dates cross a revision but the route is the same | PR-011 |
| Memo: disputed, no effect, out of range | PR-012 to PR-014 |
| Both questions open at once | PR-015 |
| Missing currency rule | PR-017 |
| Value rises after approval | PR-018 |
| Policy edit: affected and unaffected | PR-003, PR-019 to PR-024 |
| Amendment that may not be material | PR-025, PR-026 |
| Free text, for the reading step | EV-01 to EV-06 in `data/eval/` |

`data/expected/` and `data/eval/expected.json` hold hand-written answers. Only tests and `evaluate.py` read them.

## Code

| File | Purpose |
|---|---|
| `engine.py` | Loads the inputs and decides requests. Standard library only |
| `review.py` | Runs the engine on every scenario |
| `main.py`, `evaluate.py` | Run the AI steps and score them |
| `ai/policy_graph.py`, `ai/request_graph.py` | The two LangGraph workflows |
| `ai/llm.py` | Model calls, fallbacks and recordings |
| `ai/checks.py`, `ai/facts.py` | Checks on AI output, and the log of added facts |
| `app.py`, `app_import.py`, `ui.py` | The Streamlit interface |
| `validate_data.py`, `tests/` | Data checks and tests |

What people approve in the interface is saved in `workspace/`, which is not committed. `main.py` never reads it, so a replay is the same for everyone.
