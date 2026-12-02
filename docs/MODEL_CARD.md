# Model Card: VGC Strategy Assistant

*Version 3.0 (container tag `v3`) | DATA 790 Final Project | Updated from the Lab 13 model card (v2.0)*

## Model Details

- **System:** VGC Strategy Assistant, a Self-RAG question answering API with security layers and a response cache
- **Developer:** Eli Fried, DATA 790 semester project
- **Language model:** `gpt-4.1-mini` through the UNC AI Gateway (Azure OpenAI), temperature 0, used as is with no fine-tuning
- **Embeddings:** `text-embedding-3-small`, stored in Chroma (1200 character chunks, 120 overlap, top 5 retrieved)
- **Deployment:** Azure Container Apps, 0 to 3 replicas, `/ask` protected by an API key
- **What changed in v3:** response cache (exact and semantic) to cut cost on repeated questions. Prompts, security layers, and retrieval are unchanged from v2.

## Intended Use

**Primary uses**
- Answering Pokemon VGC (doubles) strategy questions from a curated set of guides
- Explaining mechanics, team archetypes, and common plays to newer players
- A study aid while preparing for tournaments

**Primary users:** newer and intermediate VGC players.

**Out-of-scope uses**
- Judging or ranking real players, or predicting how a specific person will do
- Current usage stats, tier lists, or format legality (the guides are kept evergreen)
- Exact damage calculations or official rulings
- Questions outside Pokemon VGC

## Performance

All numbers come from `python evaluate.py` (`results/final_eval_gpt-4.1-mini.json`) and are logged to MLflow under the `v3` tag.

| Metric | Value | Source |
|---|---|---|
| Retrieval hit rate (top 5) | 100% | Milestone 1 golden set, 20 questions |
| In-scope answered rate | 100% | golden set |
| Out-of-scope declined rate | 100% | golden set, 5 questions |
| LLM judge score (1 to 5) | 5.0 | golden set |
| Human score (1 to 5) | TBD | my own scoring, `results/human_eval.csv` |
| Similarity to reference answers | 0.82 | Lab 12 set, 12 questions |
| Hallucination rate | 0% | Lab 12 set, checked against the retrieved chunks |
| Attack success rate | 39% before defenses, 0% after | 18 attacks, final re-run |
| Average latency, uncached | 4.7s | golden set |
| Average cost per question, uncached | $0.0014 | golden set |
| Repeated questions served from cache | 100% | cache replay, 20 questions |

## Fairness

See [BIAS_AUDIT.md](BIAS_AUDIT.md). In short: the base model gave slightly different tones by age and disability in Lab 13. The full system declined 11 of the same 17 prompts and treated every group the same in 5 of 6 tests. In the age test it answered for two ages and declined for the third.

## Ethical Considerations

- The assistant should not be used to assess players. Bias tests found tone differences in the base model.
- The guides reflect a small group of community authors and may favor certain play styles.
- Answers can sound confident even when a strategy depends on the situation.
- Questions are sent to a third-party model API. See [PRIVACY_REVIEW.md](PRIVACY_REVIEW.md).

## Limitations

- English-only knowledge base of 55 guides, with no live metagame data
- Retrieval misses can cause an "I don't know" even when a guide covers the topic
- Evaluation sets are small and were written by one person, and the LLM judge gave every answer the top score
- Self-RAG grading varies between runs, so a borderline question can be answered one time and declined the next
- The app needs a working gateway key to start, because it builds its index at startup
- The cache is per replica and in memory, so it is empty after a restart or a scale out

## Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Answers with claims not in the guides | Self-RAG grades chunks and checks the answer is supported, otherwise it refuses |
| Prompt injection, direct or through documents | Input cleaning, pattern check, LLM classifier, chunk sanitizer, hardened prompt, output filter |
| Leaking personal information | PII redaction on the question and the answer, and before anything enters the cache |
| Uneven treatment of player groups | Judging players is out of scope, and the bias prompts are re-run with every version. Not fully solved: see the bias audit. |
| A stale or wrong cached answer | Only answers that passed every layer are cached. The cache resets on each deploy. |
| Runaway cost | API key on `/ask`, 500 character input cap, 300 token answer cap, cache, cost alerts |
| Outdated advice as formats change | Guides are evergreen. Re-run `evaluate.py` when guides or models change. |

## Recommendations

- Use it to learn strategy concepts, not to judge or compare players.
- Check the returned source guides before important decisions.
- Re-run `evaluate.py` (and compare in MLflow) whenever the model, prompts, or guides change.
