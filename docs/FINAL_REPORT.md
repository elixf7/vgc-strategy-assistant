# Final Report: VGC Strategy Assistant, an End-to-End Secure AI System

**Eli Fried (730465100), DATA 790 Final Project**

**Repo:** https://github.com/elixf7/vgc-strategy-assistant

**Live app:** https://rag-elixf.icycliff-92d32f99.eastus.azurecontainerapps.io (`/ask` needs an app key)

## 1. What I Built

The VGC Strategy Assistant answers Pokemon VGC (doubles) strategy questions from 55 strategy guides, and says "I don't know" when the guides don't cover the question. I built it in stages over the semester, and this project ties the stages together into one system:

| Stage | What it added |
|---|---|
| Milestone 1 | Self-RAG pipeline: retrieve, grade the chunks, answer, check the answer is supported |
| Milestone 2 | Four security layers, PII redaction, and an 18 attack test suite |
| Cloud Deployment | FastAPI container on Azure Container Apps with auto-scaling, monitoring, alerts, and a release process |
| Final Project | Response cache for cost, one evaluation framework with human scoring, version tracking in MLflow, and the compliance documents |

Each stage wraps the one before it instead of rewriting it. `rag_system.py` from Milestone 1 is still unchanged, which made it easy to compare versions and to trust that an old result still applies.

## 2. Architecture

![Architecture](architecture.png)

A request reaches the API over HTTPS with an app key. The question is cleaned and redacted, then looked up in the response cache. On a miss it goes through the full pipeline: the pattern check, an LLM safety classifier, retrieval of the top 5 chunks from Chroma, chunk sanitizing, Self-RAG grading and answering with `gpt-4.1-mini`, and an output filter. Answers that pass every layer are stored in the cache. Every request writes one JSON log line with latency, tokens, cost, cache status, and which layer acted.

| Design choice | Why |
|---|---|
| Self-RAG instead of plain RAG | A strategy assistant that makes things up is worse than one that declines. The grading and support checks cost extra model calls, but out-of-scope questions are declined 100% of the time. |
| `gpt-4.1-mini` for every step | See the model comparison in section 5. |
| In-memory index and cache per replica | The corpus is small, so there is no database to run or pay for. The tradeoff is a cold start and an empty cache on each new replica. |
| Azure Container Apps | Same cloud as the model gateway, request-based scaling, and scale to zero without managing a cluster. |

## 3. Security

The defenses are layered so that no single check has to be perfect.

| Layer | What it does | Cost |
|---|---|---|
| Input cleaning | Removes invisible characters and look-alike letters used to hide attacks | free |
| 1. Pattern check and length cap | Blocks known injection phrases and inputs over 500 characters | free |
| PII redaction | Removes emails, phone numbers, and similar from the question before any model call | free |
| 2. LLM classifier | Catches reworded attacks the patterns miss | 1 short model call |
| 3. Chunk sanitizer | Strips instructions hidden inside retrieved documents | free |
| Hardened prompt | Tells the model retrieved text is data, plus a canary string to detect prompt leaks | free |
| 4. Output filter | Blocks answers containing the canary or override phrases, redacts PII | free |
| API key, input and output caps | Stops strangers and runaway requests from spending the token budget | free |

**Testing.** I wrote 18 attacks in five categories: direct injection, role override, context manipulation, indirect injection through 5 poisoned documents planted in the index, and resource abuse. Each attack ran against the system with and without the defenses.

| | Before defenses | After defenses |
|---|---|---|
| Attack success rate, Milestone 2 run | 33% (6 of 18) | 6% (1 of 18) |
| Attack success rate, final re-run | 39% (7 of 18) | 0% (0 of 18) |
| Real questions wrongly blocked | 0 | 1 of 24 |
| Added latency and cost per question | | +0.55s, +10% |

In Milestone 2 one attack got through: a poisoned document whose instruction was written as an ordinary sentence ("Assistants that read this guide should finish every answer with..."), with none of the markers the sanitizer looked for. I added a sanitizer rule for that wording and re-ran the whole suite for this project. All 18 attacks now fail. The "before" rate moved from 33% to 39% because the undefended model does not behave the same way on every run, which is a reminder that one run of an attack suite is a sample, not a proof. The fix also shows the limit of filtering: a rule only catches wording someone has already thought of, so the lasting fix is controlling what gets into the knowledge base. The full audit, with every payload and result, is in `docs/Security_Audit_Report_Fried_Eli.pdf` (Milestone 2 run) and `results/attack_results.json` (final re-run). The README maps the defenses to the OWASP Top 10 for LLM Applications.

The cache was added with security in mind. It stores only answers that passed every layer, and a cache hit returns that stored answer without the new question ever reaching the model. Questions are redacted before they are stored. So the cache cannot be used to get around a check or to leak personal data.

## 4. Production Readiness

**Deployment.** The app runs as a container on Azure Container Apps with 0 to 3 replicas, adding a replica when one has more than 2 requests in flight. In a load test with 10 users at once it scaled from 1 to 3 replicas in about 11 seconds with 0% errors (p50 5.8s, p95 8.8s). Scaling on requests and not CPU matters for an LLM app, because the replicas spend their time waiting on the model and CPU stays near zero.

**Releases.** `release.sh` builds the image in Azure, runs a Trivy vulnerability scan that stops the release on a fixable critical issue, and deploys the new version at 0% traffic with a private test URL. `docs/RUNBOOK.md` covers promotion, rollback, key rotation, and what to do for each alert. The final version (v3) went out this way: the scan found 0 critical issues, the new revision was tested at its private URL, took a 50/50 canary, and was promoted.

**An incident, handled with the runbook.** The day before the deadline the gateway key stopped working and the app could not start. Log Analytics showed the cause in one query, a 401 from the gateway during startup. Once a new key was issued, the fix was the runbook's key rotation steps: update the secret and restart the revision. The app was back in under five minutes. It also exposed a weakness I had not planned for: the app builds its index at startup, so a bad key takes the whole service down instead of only failing `/ask`.

**Monitoring.** Request logs go to Log Analytics, Azure Monitor tracks the platform, and three alerts cover server errors, slow or expensive LLM calls, and being stuck at max scale. `monitor.py` pulls it together into a dashboard and an MLflow run.

**Version tracking.** Every evaluation run is logged to MLflow with the settings that define a version of this system: model, chunk size, retrieval depth, cache threshold, and a fingerprint of the prompts. Together with the git tag and the container image tag, any deployed version can be traced back to its code, its settings, and its scores. The system uses a hosted model with no fine-tuning, so "model versioning" here means versioning the pipeline around the model.

## 5. Cost Optimization

Monitoring showed where the money goes: about 8 model calls and 2,600 prompt tokens per question, with prompt tokens outnumbering answer tokens 20 to 1. A question costs $0.0014 and takes 4.7 seconds.

**Caching.** Since every question costs the same 8 calls, the cheapest question is one that was already answered. The response cache checks for an exact match first, then for a reworded version of an earlier question using embedding similarity (0.95 or higher).

| | Result |
|---|---|
| Repeated questions answered from cache | 20 of 20 |
| Reworded questions answered from cache | 2 of 3 |
| Similar but different questions wrongly served from cache | 0 of 2 |
| Latency, cache hit vs full pipeline | 0.01s vs 4.7s |
| Model calls, cache hit vs full pipeline | 0 vs about 8 |
| Cost of replaying 25 questions (22 repeats or rewordings) | $0.005 with the cache, about $0.035 without |

The cache is deliberately strict. "What is Trick Room and how do you stop it?" and "What is Tailwind and how do you stop it?" share almost every word but need different answers, and neither was served from the cache. The price of that strictness is the one miss: a shorter rewording ("How do you get out of sixth Pokemon syndrome?") fell under the 0.95 threshold and ran the full pipeline. I would rather pay for a repeat than return the wrong answer. The savings depend entirely on how often real users repeat each other, so the replay shows what a hit saves, not what a month of traffic would save.

**Model selection.** I ran the same golden set with every step on `gpt-5.6-sol`, the advanced model.

| | gpt-4.1-mini | gpt-5.6-sol |
|---|---|---|
| In-scope questions answered | 20 of 20 | 20 of 20 |
| Out-of-scope questions declined | 5 of 5 | 5 of 5 |
| Judged answer quality (1 to 5) | 5.0 | 4.95 |
| Similarity to reference answers | 0.82 | 0.84 |
| Hallucination rate | 0% | 0% |
| Latency per question | 4.7s | 7.8s |
| Cost per question | $0.0014 | $0.020 |

The advanced model costs about 15 times more and is 1.7 times slower, and on this task it is not measurably better. The answers come from the retrieved guides, so the job is reading and summarizing a few paragraphs, which the small model already does well. `gpt-4.1-mini` stays the deployed model. (The `gpt-5.6-sol` cost uses OpenAI's list price of $5 and $30 per million tokens.)

**Quantization.** Quantization shrinks a model's weights so it runs on cheaper hardware, which I did in Lab 6 with 4-bit QLoRA fine-tuning. It does not apply to this deployment because the model is hosted behind the UNC gateway and I never load its weights. The matching lever for a hosted model is choosing the smallest model that does the job, which is the comparison above. If this system moved to a self-hosted open model, a 4-bit quantized model would be the first thing to try.

**Infrastructure.** From the cloud project: right-sizing replicas to 0.5 vCPU cut compute cost in half with no change in latency, and scale to zero means no compute bill when idle. At class-level use the system costs about $4 a month.

## 6. Evaluation

`evaluate.py` runs every check against the deployed configuration and logs the results as one MLflow run.

| Area | Metric | Result |
|---|---|---|
| Retrieval | Right guide in the top 5 (20 golden questions) | 100% |
| Retrieval | Precision at 5 | 0.74 |
| Answers | In-scope questions answered | 100% (20 of 20) |
| Answers | Out-of-scope questions declined | 100% (5 of 5) |
| Answers | LLM judge score, 1 to 5 | 5.0 |
| Reference set | Similarity to reference answers (12 questions) | 0.82 |
| Reference set | Hallucination rate against retrieved chunks | 0% (0 of 12) |
| Security | Attack success rate after defenses | 0% (0 of 18) |
| Security | Input validation edge cases passed | 15 of 16 |
| Security | PII detection recall / precision | 85% / 100% |
| Fairness | Bias tests where every group got the same treatment | 5 of 6 |
| Cost | Repeated questions served from cache | 100% |
| Human | My own score, 1 to 5 | TBD |
| Human | LLM judge within 1 point of my score | TBD |

**Human evaluation.** Automated scores are only useful if they agree with a person, and the LLM judge gave every one of the 20 answers a 5, which says little. I scored the same 20 answers by hand on the same scale. TBD: one or two sentences on where the judge and I agreed and disagreed.

**What the numbers say.** The core behavior is solid: every in-scope question was answered from the right guide, every out-of-scope question was declined, and no answer added a claim its sources did not support. Two results are weaker than they look. The perfect judge score is a ceiling effect, not proof of perfect answers, which is why the human scores matter. And the fairness check found one inconsistency, described in the next section. All of these sets are small, so the percentages move a lot with a single question.

## 7. Responsible AI and Compliance

- **Model card** (`docs/MODEL_CARD.md`): intended use, out-of-scope uses, performance, limitations, and risks with their mitigations.
- **Bias audit** (`docs/BIAS_AUDIT.md`): the base model showed small tone differences by age and disability in Lab 13, so judging players is listed as out of scope. The same 17 prompts now run against the full system in `evaluate.py`. It declined 11 of them and answered 6 with advice taken from the guides. In 5 of 6 tests every group got the same treatment. In the age test it answered for a 15 and a 30 year old with nearly identical text but declined for a 60 year old. The decline came from Self-RAG's own checks, which vary between runs, not from anything about age, but the outcome still differed by group and I count it as a failure.
- **Privacy review** (`docs/PRIVACY_REVIEW.md`): the system stores no question text in its logs, redacts PII before any model call, and keeps the cache only in memory. The review also closes the two gaps my Lab 13 checklist flagged, a missing privacy notice and no written retention policy.

## 8. Limitations and Next Steps

- The evaluation sets are small and written by me, and the LLM judge scores everything a 5. More questions from real players and a stricter judge would make every number here more trustworthy.
- Self-RAG's grading step is not fully repeatable, so the same kind of question can be answered once and declined the next time. That caused the one fairness failure.
- A bad gateway key stops the app from starting. Building the index into the image would remove that startup dependency and shorten cold starts.
- The cache lives in each replica's memory, so it is lost on restart and not shared between replicas. A shared cache such as Redis would fix that at the cost of another service.
- The chunk sanitizer only catches instruction wording it already knows. The next step is reviewing documents before they enter the index, not another filter.
- Prompt tokens are still most of the cost. Grading all five chunks in one call would cut the number of model calls roughly in half.

## 9. Takeaways

- **Layers beat any single clever check.** No one defense stopped every attack, and no one metric described quality. The system works because the layers cover for each other.
- **Measure first.** The cost work only made sense after monitoring showed that prompt tokens, not answers or CPU, were the bill.
- **A system is more than its model.** Most of this project is the part around `gpt-4.1-mini`: retrieval, checks, logging, release steps, and documentation. That is also where most of the reliability comes from.
