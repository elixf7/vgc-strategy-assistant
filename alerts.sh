#!/bin/bash
# Azure Monitor alert rules for the VGC RAG API (Cloud Deployment Project). Run once after deploy.sh.
# Fired alerts show up in the Azure portal under Monitor > Alerts (add an action group to also get emails).

RG=rg-primary-unc-sdss-pilot-data-790-fall-26
APP=rag-elixf
APP_ID=$(az containerapp show -n $APP -g $RG --query id -o tsv)
WORKSPACE_ID=$(az monitor log-analytics workspace list -g $RG --query "[?name=='law-data790'].id" -o tsv)
TAGS="onyen=elixf course=data790"

# 1. Platform alert: the app is failing (more than 5 server errors in 5 minutes)
az monitor metrics alert create -n $APP-5xx-errors -g $RG --scopes $APP_ID \
  --condition "total Requests > 5 where statusCodeCategory includes 5xx" \
  --window-size 5m --evaluation-frequency 1m --severity 1 --tags $TAGS \
  --description "More than 5 server errors (5xx) in 5 minutes: check logs for model call failures" -o none

# 2. Capacity/cost alert: stuck at the max replica count for 15 minutes (at the scaling limit and paying for all copies)
az monitor metrics alert create -n $APP-at-max-scale -g $RG --scopes $APP_ID \
  --condition "max Replicas >= 3" \
  --window-size 15m --evaluation-frequency 5m --severity 3 --tags $TAGS \
  --description "At max replicas for 15 minutes: traffic spike or abuse, check cost and raise max-replicas if real" -o none

# 3. LLM alert from the app's own JSON logs: answers too slow (p95 over 15s) or token spend over $1 in an hour
KQL='ContainerAppConsoleLogs_CL
| where ContainerAppName_s == "rag-elixf" and Log_s startswith "{\"event\": \"ask\""
| extend e = parse_json(Log_s)
| summarize p95_seconds = percentile(todouble(e.seconds), 95), cost_usd = sum(todouble(e.cost_usd))
| where p95_seconds > 15 or cost_usd > 1'
az monitor scheduled-query create -n $APP-llm-latency-cost -g $RG --scopes $WORKSPACE_ID \
  --condition "count 'LLMCheck' > 0" --condition-query LLMCheck="$KQL" \
  --window-size 1h --evaluation-frequency 15m --severity 2 --tags $TAGS \
  --description "p95 answer latency over 15s or more than \$1 of tokens in the last hour" -o none

az monitor metrics alert list -g $RG --query "[?starts_with(name, '$APP')].{name:name, severity:severity, enabled:enabled}" -o table
az monitor scheduled-query list -g $RG --query "[?starts_with(name, '$APP')].{name:name, severity:severity, enabled:enabled}" -o table
