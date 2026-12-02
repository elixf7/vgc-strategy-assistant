# Runbook: VGC Strategy RAG on Azure Container Apps

How to deploy, release, roll back, and respond when something goes wrong.
All commands run from the repo folder after `az login`.

```bash
RG=rg-primary-unc-sdss-pilot-data-790-fall-26
APP=rag-elixf
URL=https://rag-elixf.icycliff-92d32f99.eastus.azurecontainerapps.io
APP_KEY=$(az containerapp secret show -n $APP -g $RG --secret-name app-api-key --query value -o tsv)
```

## Quick Reference

| Task | Command |
|---|---|
| Is it up? | `curl $URL/healthz` |
| Which version is live? | `curl $URL/` |
| Ask a question | `curl -X POST $URL/ask -H "Content-Type: application/json" -H "X-API-Key: $APP_KEY" -d '{"question": "What is Trick Room?"}'` |
| Revisions and traffic | `az containerapp revision list -n $APP -g $RG -o table` |
| Live logs | `az containerapp logs show -n $APP -g $RG --tail 50 --format text` |
| LLM metrics, alert check, dashboard | `python monitor.py 24` (then `mlflow ui` to see the history) |
| Fired alerts | Azure portal > Monitor > Alerts, filter on `rag-elixf` |

## First Deploy

```bash
bash deploy.sh      # builds the image in Azure and creates the app (only once)
bash alerts.sh      # creates the three Azure Monitor alert rules
```

## Release a New Version

1. **Build, scan, deploy at 0% traffic:** `bash release.sh v3`. The release stops if Trivy finds a fixable CRITICAL vulnerability.
2. **Test privately** at the `next` URL it prints: `curl https://rag-elixf---next.icycliff-92d32f99.eastus.azurecontainerapps.io/`, then a few `/ask` calls.
3. **Canary:** send half the users to it and watch the logs and `python monitor.py 1` for 15 minutes.
   ```bash
   az containerapp ingress traffic set -n $APP -g $RG --revision-weight $APP--v2-small=50 $APP--v3=50
   ```
4. **Promote** if latency, errors, and refusals look the same or better:
   ```bash
   az containerapp ingress traffic set -n $APP -g $RG --revision-weight $APP--v3=100
   az containerapp revision label remove -n $APP -g $RG --label next
   ```
5. Leave the old revision active for a day, then deactivate it (it stays listed, so it can come back).

## Roll Back

Bad release? Send everything back to the last good revision. Takes effect in seconds, no rebuild.

```bash
az containerapp revision activate -n $APP -g $RG --revision $APP--v2-small    # only if it was deactivated
az containerapp ingress traffic set -n $APP -g $RG --revision-weight $APP--v2-small=100
```

## Change Scaling

```bash
# Replica range and the request-based scale rule (add a replica above 2 requests in flight)
az containerapp update -n $APP -g $RG --min-replicas 0 --max-replicas 3 \
  --scale-rule-name http-load --scale-rule-type http --scale-rule-http-concurrency 2
```

- `--min-replicas 0` saves money but the first request after ~5 quiet minutes waits for a cold start. Set it to 1 before a demo or a busy period.
- `--max-replicas` is also the spending cap. Raise it only if the `at-max-scale` alert fires because of real traffic.

## Rotate Keys

```bash
# App key (what callers send in X-API-Key)
az containerapp secret set -n $APP -g $RG --secrets app-api-key=$(openssl rand -hex 16)
# Gateway key (after getting a new one from the instructor)
az containerapp secret set -n $APP -g $RG --secrets unc-ai-api-key=<new key>
# Secrets only reach running replicas after a restart
az containerapp revision restart -n $APP -g $RG --revision $(az containerapp show -n $APP -g $RG --query properties.latestRevisionName -o tsv)
```

## Incident Procedures

For every incident: (1) check `curl $URL/healthz` and `curl $URL/`, (2) read the last logs, (3) fix or roll back, (4) write down what happened.

| Symptom / alert | Likely cause | What to do |
|---|---|---|
| **`rag-elixf-5xx-errors` fires**, `/ask` returns 502 "The model call failed" | Gateway is down or rate limiting, or the gateway key is wrong/expired | Logs show `"event": "error"` with the error type. `AuthenticationError`: rotate the gateway key (above). `RateLimitError`: lower `--max-replicas` so fewer copies hammer the gateway, wait, tell the instructor. Gateway outage: nothing to fix on my side, post a notice. |
| **`rag-elixf-llm-latency-cost` fires** for latency (p95 over 15s) | Gateway is slow, or replicas are overloaded | Check `python monitor.py 1`: if `avg_llm_calls` is normal and every replica is slow, it is the gateway. If replicas are at max, see the next row. |
| **`rag-elixf-llm-latency-cost` fires** for cost (over $1/hour) | Traffic spike, abuse with a leaked app key, or a release that made answers longer | Compare `avg_prompt_tokens` and `avg_llm_calls` by version in `monitor.py`. A release: roll back. Unknown callers: rotate the app key. |
| **`rag-elixf-at-max-scale` fires** | Sustained load at 3 replicas | If it is real users, raise `--max-replicas` (watch cost). If it looks like abuse, rotate the app key. |
| `/ask` returns 401 for real users | App key was rotated and callers still have the old one, or replicas were not restarted | Restart the revision after `secret set`; send callers the new key. |
| First request takes about 30s | Cold start: the app scaled to zero, so a replica has to pull the image and rebuild the vector index (measured 28s) | Expected with min-replicas 0. Before a demo, set `--min-replicas 1`. |
| Refusal rate jumps (most answers are "I don't know") | Retrieval broke (bad release, empty index) or the gateway's grading calls are failing | Check the `startup` log line: `chunks` should be 290. If a release caused it, roll back. |
| Container keeps restarting | Missing secret, crash at startup | `az containerapp logs show ... --type system`; check both secrets exist with `az containerapp secret list -n $APP -g $RG`. |

## Shut It Down

```bash
az containerapp update -n $APP -g $RG --min-replicas 0      # sleep, costs nothing while idle
az containerapp delete -n $APP -g $RG --yes                  # remove completely (alerts stay until deleted)
```

## Kubernetes (any cluster)

```bash
kubectl create secret generic vgc-rag-secrets --from-literal=UNC_AI_API_KEY=... --from-literal=APP_API_KEY=...
cd past_milestones
kubectl apply -f k8s/configmap.yaml -f k8s/deployment.yaml -f k8s/service.yaml -f k8s/hpa.yaml
kubectl get hpa vgc-rag --watch
kubectl rollout undo deployment/vgc-rag     # roll back a bad release
```
