#!/bin/bash
# Build and deploy the VGC RAG API to Azure Container Apps (Lab 11, updated for the Cloud Deployment Project).
# Run from the repo folder after `az login`. Creates the app the first time; later versions go out with release.sh.

# Course settings from the instructor
RG=rg-primary-unc-sdss-pilot-data-790-fall-26
ENVIRONMENT=grantg-data790-fall26
ACR_NAME=data790live412294
ONYEN=elixf
APP=rag-$ONYEN
VERSION=v2
IMAGE=$ACR_NAME.azurecr.io/rag-$ONYEN:$VERSION

az account set --subscription unc-sdss-pilot-data-790-fall-26

# Load UNC_AI_API_KEY from .env without printing it
set -a; source .env; set +a

# Make up an app key that callers must send in the X-API-Key header
APP_KEY=$(openssl rand -hex 16)

# 1. Build the image in Azure (linux/amd64, so no local Docker needed). .dockerignore keeps .env out.
az acr build --registry $ACR_NAME --image rag-$ONYEN:$VERSION --platform linux/amd64 .

# 2. Create the container app
#    - 0.5 vCPU / 1 GiB, right-sized from the load test (under 0.1 vCPU and about 250 MB used)
#    - auto-scaling: 0 to 3 copies (scale to zero when idle), add one when a copy has more than 2 requests at once
#    - keys go in as secrets, never into the image
az containerapp create \
  --name $APP --resource-group $RG --environment $ENVIRONMENT \
  --image $IMAGE \
  --ingress external --target-port 8000 \
  --cpu 0.5 --memory 1Gi \
  --min-replicas 0 --max-replicas 3 \
  --scale-rule-name http-load --scale-rule-type http --scale-rule-http-concurrency 2 \
  --secrets unc-ai-api-key="$UNC_AI_API_KEY" app-api-key="$APP_KEY" \
  --env-vars UNC_AI_API_KEY=secretref:unc-ai-api-key APP_API_KEY=secretref:app-api-key OWNER=$ONYEN APP_VERSION=$VERSION \
  --tags onyen=$ONYEN course=data790 \
  --query properties.configuration.ingress.fqdn -o tsv
