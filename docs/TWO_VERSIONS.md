# The two versions and how they differ

Both versions answer the same question: **who must approve this purchase, and why?** Both use the same rule engine idea, and both decline when the policy leaves the answer open.

- **Version 1, rules only** (`Procurement_DJED`): a person writes the rules and clean request data by hand. The engine decides.
- **Version 2, with AI** (`Procurement_DJED_AI`): a model reads the documents and drafts the rules, a person approves them, and the engine still decides.

The first 24 requests get the same result in both.

## The shared problem

![The documents, the request dates and the two open questions](images/shared-problem.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart LR
    subgraph DOCS["Documents"]
        R1["Policy Revision 1<br/>from 1 Jan 2025"] -- "replaced by" --> R2["Policy Revision 2<br/>from 1 Jul 2025"]
        EX["Alexandria exception<br/>10 Mar to 31 Dec 2025"]
        ME["IT hardware memo<br/>10 Sep 2025, unsigned"]
    end
    subgraph REQ["One purchase request"]
        S["Submitted"] --> A["Amended"] --> P["Approved"]
    end
    DOCS --> Q{"Which rule applies?"}
    REQ --> Q
    Q --> Q1["Open question 1<br/>Which date decides?"]
    Q --> Q2["Open question 2<br/>Is the memo binding?"]
```

</details>

The team has not answered either question. So both versions try every combination. If all give the same route, the request is decided. If not, it is disputed and a person must settle it.

## Version 1: rules only

![How version 1 works](images/version-1.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart TD
    D["Policy text"] -. "a person writes by hand" .-> J["rules.json"]
    J --> C{"Does every rule quote<br/>its clause exactly?"}
    C -- "no" --> STOP["Stop with an error"]
    C -- "yes" --> E["Rule engine<br/>tries 6 combinations:<br/>3 dates x 2 memo positions"]
    R["Request data<br/>clean JSON"] --> E
    E --> K{"Same route<br/>every time?"}
    K -- "yes" --> OK["Decided"]
    K -- "no" --> DIS["Disputed<br/>with the question to settle"]
    E -- "a case the documents<br/>do not cover" --> INS["Insufficient information"]
    OK & DIS & INS --> REC["Record: quotes, every combination,<br/>rejected rules, file hashes"]
```

</details>

**Good at:** simple, fast, exact, and needs no packages.

**Weak at:** someone must write every rule by hand, requests must already be clean, and a typo fix counts as a real amendment.

## Version 2: with AI

Purple is AI, green is a person, blue is plain code.

![How version 2 works, with AI, person and code steps](images/version-2.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart TD
    UP["Upstream system<br/>PDF to .md + .json"] --> PP["Policy pair"]
    UP --> RP["Request pair"]

    PP --> AI1["AI 1: draft the rules"]
    AI1 --> CH1["Check quotes, amounts,<br/>conditions and value bands"]
    CH1 -- "problems, up to 2 retries" --> AI1
    CH1 --> H1["Person corrects, adds facts,<br/>sees the impact, approves"]

    RP --> AI2["AI 2: read free text<br/>(standard forms are read by code)"]
    AI2 --> CH2["Compare .md with .json"]
    CH2 -- "missing or in conflict" --> H2["Person confirms the fact"]
    CH2 --> AI3["AI 3: was the amendment<br/>material?"]
    H2 --> AI3

    H1 --> E["Rule engine<br/>tries every date and memo position"]
    AI3 --> E
    E --> RES["Decided, disputed or<br/>insufficient information"]
    RES --> AI4["AI 4: evidence for and against the memo<br/>(only if the memo matters)"]
    RES --> AI5["AI 5: explain and<br/>answer challenges"]
    AI4 --> AI5
    AI5 --> CH3["Check clauses, approvers<br/>and amounts"]
    CH3 --> REC["Audit record"]

    classDef ai fill:#ede4ff,stroke:#7a4fd0,color:#2b1a55
    classDef person fill:#dff5e6,stroke:#2f9e5b,color:#123d24
    classDef code fill:#e2eefc,stroke:#257de0,color:#14233b
    class AI1,AI2,AI3,AI4,AI5 ai
    class H1,H2 person
    class CH1,CH2,CH3,E,RES,REC code
```

</details>

No AI step has an arrow that picks a route. The AI works before the engine, to prepare its inputs, and after it, to explain the result.

### If a model fails

![What happens if a model fails](images/model-fallback.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart LR
    Q["Question"] --> R{"Already recorded?"}
    R -- "yes" --> A["Use the saved answer<br/>no network needed"]
    R -- "no, replay mode" --> S["Stop with a clear error"]
    R -- "no, live mode" --> K1["OpenRouter key 1"]
    K1 -- "rejected or no credit" --> K2["Next key"]
    K1 -- "rate limit or server error,<br/>after one retry" --> L["Local llama.cpp"]
    K2 -- "no key works" --> L
    L -- "fails" --> X["Clear error listing<br/>what was tried"]
```

</details>

### A fact added by a person

![How an added fact is approved](images/added-fact.png)

<details><summary>Diagram source</summary>

```mermaid
stateDiagram-v2
    [*] --> Proposed: added with a reason
    Proposed --> Approved: a person approves
    Proposed --> Rejected
    Approved --> Revoked
    Rejected --> [*]
    Revoked --> [*]
    note right of Approved: Only here does the engine use it
```

</details>

## Side by side

| | Version 1 | Version 2 |
|---|---|---|
| **Who writes the rules** | A person, by hand | AI drafts, code checks, a person approves |
| **Request input** | Clean JSON | `.md` and `.json` pair, including free text |
| **Missing or conflicting facts** | Not handled | A person is asked |
| **Who decides the route** | Rule engine | Rule engine |
| **Dates tried** | Submitted, last amended, approved | The same, plus last *material* amendment |
| **Typo fix** | Counts as an amendment | Can be told apart from a real change |
| **Knowledge missing from the documents** | Edit the files | Add a fact, approve it, revoke it later |
| **Foreign currency** | Always declined | Declined until an exchange rate is approved |
| **Explanation** | Clauses and tables | The same, plus plain language and questions |
| **Workflow** | One Python call | Two LangGraph workflows that can pause for a person |
| **Needs to replay** | Python only | Python and packages. No key, model or network |
| **Requests in the sample** | 24 | 26, plus 6 in free text |

## The same request in both

PR-025 is for EGP 45,000. It was submitted on 20 June 2025, had a spelling mistake fixed on 3 July, and was approved on 8 July. Revision 2 began on 1 July.

![The same request in both versions](images/same-request.png)

<details><summary>Diagram source</summary>

```mermaid
flowchart LR
    T["Typo fixed on 3 July"] --> V1["Version 1's logic<br/>last amendment is 3 July"] --> R1["Revision 2 applies<br/>Line Manager, Department Head"]
    T --> V2["Version 2, material amendments only<br/>AI: not material, quoting the text"] --> R2["Revision 1 applies<br/>Line Manager"]
```

</details>

This is the result when the team chooses the amendment date. While the date is unsettled, PR-025 stays disputed, and version 2 does not pretend otherwise.

## Was the AI worth adding?

- **For reading, yes, with checks.** All 5 policies were drafted to match the handwritten rules, 3 of them after a retry. In the first run the model left out a clause and every automatic check passed, which is why a person approves.
- **For deciding, no.** The same model, asked for routes directly, got 14 of 26 right.
- **The cost:** more code, more packages, and text that can be misleading even when its citations are real.

The prompts were improved on these same documents, so expect lower results on new ones. Details are in [evaluation.md](../outputs/evaluation.md) and [first-ai-run.md](first-ai-run.md).

**Use version 1** when the rules are few and rarely change. **Use version 2** when documents change often or arrive as text.
