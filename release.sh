#!/bin/bash
# Release a new version of the VGC RAG API (Cloud Deployment Project).
# Builds, scans, and deploys it as a new revision with 0% of the traffic, so it can be tested
# at a private URL before any user sees it. Moving traffic over is a separate step (see docs/RUNBOOK.md).
# Usage: bash release.sh v3

VERSION=$1
if [ -z "$VERSION" ]; then echo "Usage: bash release.sh <version>"; exit 1; fi

# Course settings from the instructor
RG=rg-primary-unc-sdss-pilot-data-790-fall-26
ENVIRONMENT=grantg-data790-fall26
ACR_NAME=data790live412294
APP=rag-elixf
IMAGE=$ACR_NAME.azurecr.io/$APP:$VERSION

az account set --subscription unc-sdss-pilot-data-790-fall-26

# 1. Build the image in Azure (multi-stage Dockerfile, linux/amd64)
az acr build --registry $ACR_NAME --image $APP:$VERSION --platform linux/amd64 . || exit 1

# 2. Security scan gate: Trivy runs inside Azure and stops the release if it finds a CRITICAL issue that has a fix
az acr run --registry $ACR_NAME --cmd "aquasec/trivy:0.58.1 image --quiet --scanners vuln --severity CRITICAL --ignore-unfixed --exit-code 1 $IMAGE" /dev/null \
  || { echo "Scan found fixable CRITICAL vulnerabilities, release stopped"; exit 1; }

# 3. Keep the current revision serving 100% of users while the new one starts
az containerapp revision set-mode -n $APP -g $RG --mode multiple -o none
CURRENT=$(az containerapp show -n $APP -g $RG --query properties.latestRevisionName -o tsv)
az containerapp ingress traffic set -n $APP -g $RG --revision-weight $CURRENT=100 -o none

# 4. Deploy the new version as its own revision (same secrets and scale rules, new image and version label)
az containerapp update -n $APP -g $RG --image $IMAGE --revision-suffix $VERSION \
  --set-env-vars APP_VERSION=$VERSION -o none

# 5. Give it a private test URL with the "next" label
az containerapp revision label add -n $APP -g $RG --label next --revision $APP--$VERSION --yes -o none
DOMAIN=$(az containerapp env show -n $ENVIRONMENT -g $RG --query properties.defaultDomain -o tsv)
echo "Live revision: $CURRENT (100% of traffic)"
echo "New revision:  $APP--$VERSION (0% of traffic)"
echo "Test it at:    https://$APP---next.$DOMAIN"
