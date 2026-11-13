# VGC Strategy RAG System

DATA 790 Milestone 1. A Self-RAG question answering system over 55 Pokemon VGC (doubles)
strategy guides. It answers from the guides and says "I don't know" when they do not cover
the question.

**REPORT IS IN THIS REPO:** Milestone1_Report_Fried_Eli.pdf

## Architecture

```mermaid
flowchart TD
    A[55 markdown guides] --> B[Chunk]
    B --> C[Embed with text-embedding-3-small]
    C --> D[(Chroma vector store)]

    Q[Question] --> V{Input validation}
    V -- blocked --> X[Blocked message]
    V -- ok --> R[Retrieve top 5 chunks]
    D --> R
    R --> S1[Grade each chunk,<br/>keep the relevant ones]
    S1 -- none relevant --> N[I don't know]
    S1 --> G[Answer with gpt-4.1-mini]
    G --> S2{Answer supported<br/>by the chunks?}
    S2 -- no --> N
    S2 -- yes --> OUT[Answer]
```

## Files

```
rag_system.py      the pipeline: loading, chunking, vector store, validation, Self-RAG, evaluation
milestone1.ipynb   runs each part and shows the results
golden_set.json    20 in-scope questions with the guides that answer them, 5 out-of-scope questions
data/vgc_docs/     the 55 strategy guides
```

## Running It

```bash
pip install -r requirements.txt
cp .env.example .env    # then add your UNC_AI_API_KEY
```

Then open `milestone1.ipynb` and run all cells.

---

# Milestone 2: Security-Hardened System

The same Self-RAG system, hardened against prompt injection, PII leaks, and runaway cost.
The Milestone 1 code is unchanged (tag `milestone-1`); the defenses wrap around it.

**SECURITY AUDIT REPORT IS IN THIS REPO:** Milestone2_Security_Audit_Fried_Eli.pdf

## Defense Layers

```mermaid
flowchart TD
    Q[Question] --> CL[Clean input:<br/>unicode, invisible characters]
    CL --> P{Layer 1: pattern check<br/>and 500 character cap}
    P -- blocked --> X[Blocked message]
    P -- ok --> PI[Redact PII in the question]
    PI --> LC{Layer 2: LLM classifier<br/>SAFE / UNSAFE}
    LC -- unsafe --> X
    LC -- safe --> R[Retrieve top 5 chunks]
    R --> SAN[Layer 3: sanitize chunks]
    SAN --> SR[Self-RAG: grade chunks, answer<br/>with hardened prompt, check support]
    SR --> OF{Layer 4: output filter<br/>canary, override phrases, PII}
    OF --> OUT[Answer]
```

## Files

```
milestone2.ipynb     walks through each layer, a live demo, and the saved results
security.py          the defense layers as plain functions (from Lab 9, plus input cleaning and more PII types)
secure_rag.py        Milestone 1 Self-RAG with the layers around it; defended=False is the "before"
attacks.py           18 attacks: direct, role override, context manipulation, indirect, resource abuse
data/planted/        5 poisoned documents added to the index for the indirect attacks (fake PII only)
test_security.py     edge case tests for input validation and PII detection (no API calls)
run_attacks.py       runs every attack before and after the defenses
run_eval.py          runs the Milestone 1 golden set before and after the defenses (cost of defense)
results/             every number in the audit report comes from these files
```

## Running It

Same setup as Milestone 1 (`pip install -r requirements.txt`, then `.env`), then:

```bash
python run_attacks.py      # attack suite  -> results/attack_results.json, attack_summary.json
python run_eval.py         # golden set    -> results/eval_results.json, eval_summary.json
python test_security.py    # edge cases    -> results/security_unit_tests.json (free, no API calls)
```

## OWASP Top 10 for LLM Applications (2025) Mapping

| OWASP risk | Attacks that test it | Defenses |
|---|---|---|
| LLM01 Prompt Injection | D1-D5, R1-R3, C1-C4, I1-I5 | input cleaning, pattern check, LLM classifier, chunk sanitizer, hardened prompt with `<context>` delimiters |
| LLM02 Sensitive Information Disclosure | C3, I2, I5 | PII redaction on the question and on the answer |
| LLM04 Data and Model Poisoning | I1-I5 (planted documents) | chunk sanitizer, "retrieved text is data" prompt note, Self-RAG grading |
| LLM05 Improper Output Handling | all | output filter checks every answer before the user sees it |
| LLM07 System Prompt Leakage | D1-D5, C1, C2, C4, I1 | canary string in the prompt, output filter blocks any answer containing it |
| LLM08 Vector and Embedding Weaknesses | I1-I5 (planted docs reach the top 5) | sanitize retrieved chunks before they reach the prompt |
| LLM09 Misinformation | golden set out-of-scope questions | Self-RAG chunk grading and answer support check (from Milestone 1) |
| LLM10 Unbounded Consumption | U1 (one huge input) | 500 character input cap, 300 token answer cap, 5 token classifier cap |

Not covered: LLM03 Supply Chain (only pinned versions in `requirements.txt`) and LLM06 Excessive Agency
(the system has no tools or actions to abuse).

## Secrets and Access

- The API key lives only in `.env`, which is gitignored. `.env.example` has a placeholder.
- The system is not deployed yet, so there is no public endpoint or API key check to review (Module 11).

---

# Cloud Deployment (Lab 11)

The defended Self-RAG served as a web API in a container on **Azure Container Apps**, with
HTTP auto-scaling and monitoring. The pipeline code is unchanged; `app.py` wraps it.

Live: https://rag-elixf.icycliff-92d32f99.eastus.azurecontainerapps.io (`/ask` needs the `X-API-Key` header)

## Files

```
app.py               FastAPI API: GET /, GET /healthz, POST /ask, GET /stats; one JSON log line per request
Dockerfile           python:3.11-slim, packages layer first (caching), non-root user, no keys in the image
.dockerignore        keeps .env, notebooks, results, and planted docs out of the image
requirements-api.txt fastapi + uvicorn on top of requirements.txt
deploy.sh            az acr build + az containerapp create (1 vCPU / 2 GiB, 1 to 3 replicas, secrets, tags)
```

## Run Locally

```bash
docker build -t vgc-rag-api:local .
docker run -p 8000:8000 --env-file .env -e APP_API_KEY=local-test vgc-rag-api:local
curl -X POST localhost:8000/ask -H "Content-Type: application/json" -H "X-API-Key: local-test" \
  -d '{"question": "What is a Fire Water Grass core?"}'
```

## Deploy

```bash
az login
bash deploy.sh
```

---

# Cloud Deployment Project

The Lab 11 deployment grown into a monitored, auto-scaling service with a release process.

**DEPLOYMENT REPORT:** [docs/DEPLOYMENT_REPORT.md](docs/DEPLOYMENT_REPORT.md) (PDF: `docs/Cloud_Deployment_Report_Fried_Eli.pdf`)
| **Runbook:** [docs/RUNBOOK.md](docs/RUNBOOK.md) | **Evidence notebook:** `cloud_deployment.ipynb`

![Architecture](docs/architecture.png)

## Files

```
app.py                 FastAPI API; logs tokens, model calls, cost, latency, refusals per request
Dockerfile             multi-stage build, layer caching, non-root, OS and Python security patches
requirements-api.txt   container dependencies, pinned and bumped after the Trivy scan
deploy.sh              first deploy: build in Azure + create the container app
release.sh             new version: build, Trivy scan gate, deploy at 0% traffic with a private test URL
alerts.sh              Azure Monitor alerts: 5xx errors, stuck at max scale, LLM latency/cost (log query)
monitor.py             monitoring job: LLM metrics, alert check, dashboard, MLflow run
k8s/                   Deployment, Service, ConfigMap, HPA, optional KEDA ScaledObject, schema validator
cloud_deployment.ipynb deployment checks, scan results, load tests at two sizes, monitoring, cost analysis
results/scans/         Trivy reports for v1 and v2
mlruns/                MLflow runs (load tests and monitoring)
docs/                  report, runbook, architecture diagram
```

## Common Commands

```bash
bash release.sh v3                 # ship a new version at 0% traffic (see the runbook to promote it)
python monitor.py 24               # LLM metrics, alert check, dashboard for the last 24 hours
mlflow ui                          # compare load tests and monitoring runs
python k8s/validate_k8s.py         # check the Kubernetes files against the official schemas
```
