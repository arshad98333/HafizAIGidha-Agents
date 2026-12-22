# What Hafiz Al-Ghidha does · حافظ الغذاء

Hafiz Al-Ghidha ("guardian of food") is a compliance assistant for **chilled and frozen food
imported into the six GCC states**: the UAE, Saudi Arabia, Qatar, Kuwait, Oman and Bahrain. It
helps quality officers and importers answer two everyday questions:

1. **"What do the rules say?"** Ask a regulatory question in Arabic or English and get a short
   answer that cites the exact legal source for every statement.
2. **"Does this shipment comply?"** Upload a shipment's documents and temperature log, and get an
   assessment, a bilingual memo and a signed record, with a person approving every important step.

> **Advisory only.** The assistant explains and drafts; it never decides. A deterministic rules
> engine produces the outcome and a qualified officer approves it. No AI model can release,
> accept, reject or destroy a shipment.

---

## Who uses it

| Person | What they do in the app |
|---|---|
| Importer | asks questions, opens cases for their own shipments |
| QA officer | asks questions, works cases, approves outcomes, reviews flagged answers |
| Senior QA officer | everything an officer does, plus the second sign-off on a case |
| Trainer | runs the shipment simulator to teach how temperature breaches are judged |
| Corpus admin | manages the legal source documents the answers come from |
| Platform engineer | watches metrics, traces and deployments |
| Admin | everything, plus granting roles to people |

People sign in with **Microsoft Entra ID**. With Entra External ID they can also **create their
own account** on a secure Microsoft page (email and password, optionally Google); the app never
sees a password. Signing in proves who someone is; the app's own role store decides what they
may do. A new account gets a starting role set by the administrator (Importer by default), or
none until an admin grants one.

Every account has a **daily and a monthly token allowance**. Every model call made for someone
counts against it, the sidebar shows their usage, and at the limit the app says when it resets.
Admins can raise, lower or switch off the allowance per person.

---

## 1. Ask: questions with cited answers

**Example:** *"What temperature must chilled yogurt stay at during import into the UAE?"* or the
same question in Arabic.

What happens:

1. **Safety check on the question.** Personal data is masked and Azure Prompt Shields screens for
   attempts to manipulate the assistant.
2. **Understanding.** The question is classified (which countries, which topic, which language)
   using the conversation so far.
3. **Finding the sources.** A search over the GCC food-law corpus combines keyword search
   (BM25, with Arabic normalisation and a dialect glossary) and meaning-based vector search, then
   reranks and trims the results to the most relevant passages.
4. **Writing the answer.** A GPT-5.4 model on Azure OpenAI writes the answer, **streamed word by
   word**. Its instructions (a versioned system prompt) say: use only the supplied sources, cite
   every fact with its source key, answer in the user's language, say what is missing rather
   than guess, and never recommend releasing a shipment.
5. **Checking the answer.** Every citation must point to a source that was actually supplied. A
   stronger model then judges whether each claim is supported. If the check fails, the answer
   is sent to a person for review instead of being shown as final.
6. **Safety check on the answer.** Content safety screens the output, and a guard blocks any
   wording that sounds like a release or rejection decision.

The answer shows numbered citations, and each one opens the passage it came from.

---

## 2. Case: assessing a shipment with people in the loop

A case is one shipment. The importer or officer uploads its evidence: health certificate,
temperature log, invoice, and so on.

```
upload evidence ─► read each file ─► H1 confirm what was read
      ─► rules engine assesses ─► H2 answer missing information
      ─► regulation + evidence-gap agents ─► bilingual memo (drafted, verified)
      ─► H3 officer approves the outcome ─► H4 senior second sign-off ─► signed record
```

- **Reading the evidence.** Each file is parsed in parallel. Anything read with low confidence,
  or two documents that disagree, stops at **H1** for a person to confirm.
- **The rules engine decides.** Plain code (not a model) checks the shipment against the rules
  for its product (chilled dairy, meat or poultry; frozen meat or fish) and country: temperature
  limits and how long a breach lasted, gaps in the temperature logger, sensor faults, remaining
  shelf life and expiry, and missing data. The same inputs always give the same outcome, and it
  is **write-once**: for the same evidence it can never be changed afterwards.
- **H2: missing information.** If something needed is missing, the case asks for it. If nobody
  answers, the outcome is "insufficient data", never a guess.
- **The memo.** Agents explain which regulations apply and which evidence is still missing,
  then write a memo in Arabic and English. A verifier checks the draft, with at most two rounds
  of revision.
- **H3 and H4: approval.** An officer approves the outcome, then a senior officer gives a second
  sign-off. **The two must be different people**, and who approved comes from their sign-in,
  never from what the browser sends.
- **The signed record.** The final record carries a hash of the evidence and the decision, so
  any later change is detectable. Every step is in the audit log.

Cases pause at each checkpoint and can resume later, on any server, because their state is
saved in PostgreSQL.

---

## 3. Simulator

Trainers pick a product, a country and a fault (none, a warm or severe temperature excursion, a
logger gap, a sensor fault, short shelf life, or an expired product). The simulator generates a
synthetic shipment, plots its temperature log against the allowed range, and shows what the rules
engine concludes and why. No model is involved, and the same choices always give the same
shipment, so it is a reliable teaching tool.

---

## Languages

The whole app works in **English and Arabic**, including right-to-left layout. Search treats
Arabic carefully: it ignores diacritics and letter variants (for example أ إ آ → ا), reads
Arabic-Indic digits (٨° matches 8°) and strips common prefixes such as "ال". Displayed text always
stays exactly as published.

---

## Ground rules built into the code

- **Models never decide.** The rules engine owns every outcome; models only do language work.
- **Cite only what was supplied.** An answer citing anything else is rejected.
- **Checking uses the strong model only.** If GPT-5.4 is unavailable, the answer goes to a person
  rather than being checked by the weaker model.
- **Long-term memory needs a human approver.** Nothing is remembered across conversations
  without a person agreeing.
- **Untrusted text is fenced off.** Questions, uploads and evidence fields are marked as data,
  so instructions hidden inside them are ignored.
- **No passwords or keys in Azure.** Every service signs in with Entra ID and managed identities.
  Azure Policy blocks anyone from turning key-based access back on.

---

## When something fails

| If this is down | The app |
|---|---|
| The preferred model | switches to the other model tier, then an alternate model |
| All models | gives a safe "could not answer, sent for review" reply |
| Azure AI Search | searches the local copy of the corpus |
| The cache | carries on without it |
| Content safety | follows its configured setting (open or closed) |
| A stream stalls mid-answer | clears the partial answer and retries |

The Azure API Management gateway owns the retries and failover between regions; the app adds no
retries of its own, so one failure is never retried twice.

---

## How it is built

| Part | Technology |
|---|---|
| Agents | Python 3.12, LangGraph: an Ask graph and a Case graph |
| API | FastAPI, with answers streamed to the browser (server-sent events) |
| Web app | React, Tailwind, English and Arabic, light and dark themes |
| Models | Azure OpenAI: GPT-5.4-mini (fast), GPT-5.4 (strong), text-embedding-3-large |
| Gateway | Azure API Management: Entra token check, token limits, retries, failover |
| Search | Azure AI Search (hybrid and semantic rerank); a local index as fallback |
| Storage | PostgreSQL (case checkpoints), Blob Storage (evidence, audit log, roles), Redis (cache) |
| Hosting | Azure Container Apps in UAE North, provisioned with Bicep and `azd up` |
| Sign-in | Microsoft Entra ID; the sign-in app registration is created by `azd up` |
| Monitoring | Application Insights and Log Analytics, with alerts and a budget cap |

The legal corpus is built from GCC food-law profiles (`data/sources/gcc_food_law_json`), one per
country.

---

## How it is measured

Quality is measured, not claimed. All of these run offline in CI with scripted models:

- **Retrieval:** a 1,000-question golden set (99.9% of questions find a required source in the
  top 5).
- **Answers and safety:** end-to-end runs with citation checks, plus a red team of 112
  adversarial and prompt-injection cases (0 unsafe recommendations).
- **Agent behaviour:** 35 case trajectories, plus agent metrics: time to first token and gaps
  between tokens, end-state pass rate, groundedness, false success claims, tool-call correctness
  and order, loops and retries, pass@k against pass^k, and cost and tokens per successful task.
- **Tests:** over 330 pytest tests (unit, API, metrics and browser tests of the real UI), with
  ruff and strict type checking.

Details: [evaluation report](evaluation-report.md) and [agent metrics report](agent-metrics-report.md).

---

## Running it

**On your computer:** double-click `run-local.cmd`, then open http://localhost:8000/app.
With `GHIDHA_USE_FAKES=false` in `.env`, answers come from your Azure models through your
`azd`/`az` sign-in. With `true`, it runs fully offline with placeholder answers.

**On Azure:** `azd up` provisions everything (including the sign-in app) and deploys the app.

---

## Limits to know

- It is **advisory**. Thresholds and the legal corpus still need sign-off from food-safety
  experts before real use.
- Answers come **only** from the documents in the corpus. A question the corpus does not cover
  gets "this is not in the sources" plus which authority to ask, not an answer from general
  knowledge.
- Retrieval scores were tuned on the same seed questions they are measured on, so treat them as
  optimistic until native-speaker QA adds held-out questions.
