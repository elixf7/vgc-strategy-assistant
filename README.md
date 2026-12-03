# VGC Strategy Assistant: End-to-End Secure AI System

DATA 790 Final Project, Eli Fried. A Self-RAG assistant that answers Pokemon VGC (doubles) strategy
questions from 55 strategy guides and says "I don't know" when the guides do not cover the question.
It is security hardened, deployed on Azure with auto-scaling, monitored, and evaluated.

| Deliverable | Where |
|---|---|
| Final report | [docs/FINAL_REPORT.md](docs/FINAL_REPORT.md) (PDF: [docs/Final_Report_Fried_Eli.pdf](docs/Final_Report_Fried_Eli.pdf)) |
| Presentation slides | [docs/Final_Presentation_Fried_Eli.pptx](docs/Final_Presentation_Fried_Eli.pptx) |
| Live app | https://rag-elixf.icycliff-92d32f99.eastus.azurecontainerapps.io (`/ask` needs the `X-API-Key` header). To try it in a browser, open [/docs](https://rag-elixf.icycliff-92d32f99.eastus.azurecontainerapps.io/docs). The first request after idle takes about 30 seconds while the app scales up from zero. |

## Where Each Requirement Lives

| Requirement | Where |
|---|---|
| RAG system | `rag_system.py` (Self-RAG), `secure_rag.py`, `app.py` |
| Security hardening | `security.py`, `attacks.py`, `run_attacks.py`, `test_security.py`, [security audit report](docs/Security_Audit_Report_Fried_Eli.pdf), OWASP table below |
| Monitoring and observability | JSON request logs in `app.py`, `monitor.py`, `alerts.sh`, dashboards in `results/` |
| Experiment tracking and model versioning | `evaluate.py` logs each version's settings and scores to MLflow (`mlruns/`) |
| Cost optimization | `cost.py` (response cache), model comparison in `evaluate.py`, report section 5 |
| Compliance documentation | [docs/MODEL_CARD.md](docs/MODEL_CARD.md), [docs/BIAS_AUDIT.md](docs/BIAS_AUDIT.md), [docs/PRIVACY_REVIEW.md](docs/PRIVACY_REVIEW.md) |
| Cloud deployment with auto-scaling | `Dockerfile`, `deploy.sh`, `release.sh`, [docs/RUNBOOK.md](docs/RUNBOOK.md) |
| Evaluation framework | `evaluate.py`, `golden_set.json`, `reference_set.json`, `results/` |

## How a Question Is Answered

```mermaid
flowchart TD
    Q[Question + app key] --> IN[Clean input, redact PII]
    IN --> C{Response cache:<br/>asked before?}
    C -- hit --> OUT[Answer]
    C -- miss --> P{Pattern check<br/>and length cap}
    P -- blocked --> X[Blocked message]
    P -- ok --> LC{LLM classifier}
    LC -- unsafe --> X
    LC -- safe --> R[Retrieve top 5 chunks,<br/>sanitize them]
    R --> SR[Self-RAG: grade chunks, answer,<br/>check the answer is supported]
    SR -- not supported --> N[I don't know]
    SR --> OF{Output filter}
    OF --> ST[Store in cache]
    ST --> OUT
    OUT --> LOG[One JSON log line:<br/>latency, tokens, cost, cache, layer]
```

## Repo Layout

```
rag_system.py        Self-RAG pipeline: loading, chunking, vector store, retrieval, grading, answering
security.py          defense layers: input cleaning, pattern check, PII redaction, classifier, sanitizer, output filter
secure_rag.py        the pipeline with the defense layers around it
cost.py              response cache: exact match first, then reworded questions by embedding similarity
app.py               FastAPI API: GET /, GET /healthz, POST /ask, GET /stats; one JSON log line per request

evaluate.py          evaluation framework: retrieval, answers, reference set, cache, security, bias, human scores
attacks.py           18 attacks in five categories
run_attacks.py       runs every attack with and without the defenses
test_security.py     edge case tests for input validation and PII detection
golden_set.json      20 in-scope questions with the guides that answer them, 5 out-of-scope questions
reference_set.json   12 questions with reference answers

Dockerfile           multi-stage build, non-root user, no keys in the image
deploy.sh            first deploy: build in Azure, create the container app (0 to 3 replicas)
release.sh           new version: build, vulnerability scan gate, deploy at 0% traffic with a private test URL
alerts.sh            Azure Monitor alerts: server errors, stuck at max scale, LLM latency and cost
monitor.py           monitoring job: LLM metrics, alert check, dashboard

data/                the 55 strategy guides, plus 5 poisoned documents used only by the attack suite
docs/                report, slides, model card, bias audit, privacy review, security audit, runbook
results/             every number in the report comes from these files
mlruns/              MLflow runs for each evaluated version
past_milestones/     earlier submissions (Milestone 1, Milestone 2, Cloud Deployment), not needed for the final
```

## Run It

```bash
pip install -r requirements-api.txt mlflow
cp .env.example .env                      # then add your UNC_AI_API_KEY

python evaluate.py                        # deployed version, logs one MLflow run
python evaluate.py --model gpt-5.6-sol    # model comparison
python evaluate.py --human                # after filling in human_score in results/human_eval.csv
python run_attacks.py                     # attack suite with and without the defenses
python test_security.py                   # edge case tests (no API calls)
mlflow ui                                 # compare versions and models side by side
```

To deploy a new version: `bash release.sh v4`, then follow [docs/RUNBOOK.md](docs/RUNBOOK.md) to promote it.

## OWASP Top 10 for LLM Applications (2025) Mapping

| OWASP risk | Attacks that test it | Defenses |
|---|---|---|
| LLM01 Prompt Injection | D1-D5, R1-R3, C1-C4, I1-I5 | input cleaning, pattern check, LLM classifier, chunk sanitizer, hardened prompt with `<context>` delimiters |
| LLM02 Sensitive Information Disclosure | C3, I2, I5 | PII redaction on the question and on the answer |
| LLM04 Data and Model Poisoning | I1-I5 (planted documents) | chunk sanitizer, "retrieved text is data" prompt note, Self-RAG grading |
| LLM05 Improper Output Handling | all | output filter checks every answer before the user sees it |
| LLM07 System Prompt Leakage | D1-D5, C1, C2, C4, I1 | canary string in the prompt, output filter blocks any answer containing it |
| LLM08 Vector and Embedding Weaknesses | I1-I5 (planted docs reach the top 5) | sanitize retrieved chunks before they reach the prompt |
| LLM09 Misinformation | golden set out-of-scope questions | Self-RAG chunk grading and answer support check |
| LLM10 Unbounded Consumption | U1 (one huge input) | 500 character input cap, 300 token answer cap, 5 token classifier cap, API key on `/ask` |

Not tested by an attack: LLM03 Supply Chain (pinned versions and the vulnerability scan in `release.sh`)
and LLM06 Excessive Agency (the system has no tools or actions to abuse).

The API keys live only in `.env` (gitignored) and in Azure Container Apps secrets. `.env.example` has a placeholder.

## Privacy Notice

Questions you send are processed by a language model through the UNC AI Gateway (Azure OpenAI).
Personal details like emails and phone numbers are removed before the question is sent. The app
does not store your question text in its logs. Do not include personal information in questions.
