"""Check the Kubernetes files against the official Kubernetes JSON schemas (strict: unknown fields fail).

Run from the repo folder:  python k8s/validate_k8s.py
"""

# imports
import json
import urllib.request
from pathlib import Path

import jsonschema
import yaml

# Strict schemas for Kubernetes 1.30, published from the Kubernetes OpenAPI spec
K8S_SCHEMAS = "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/master/v1.30.0-standalone-strict"
# KEDA is an add-on, so its schema comes from the community CRD catalog instead
KEDA_SCHEMA = "https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/keda.sh/scaledobject_v1alpha1.json"


def schema_url(doc):
    """Build the schema URL for a manifest from its kind and apiVersion."""
    if doc["apiVersion"].startswith("keda.sh"):
        return KEDA_SCHEMA
    # e.g. apps/v1 Deployment -> deployment-apps-v1.json, v1 Service -> service-v1.json
    group_version = doc["apiVersion"].replace("/", "-").replace(".k8s.io", "")
    return f"{K8S_SCHEMAS}/{doc['kind'].lower()}-{group_version}.json"


all_valid = True
for path in sorted(Path(__file__).parent.glob("*.yaml")):
    doc = yaml.safe_load(path.read_text())
    schema = json.loads(urllib.request.urlopen(schema_url(doc)).read())
    try:
        jsonschema.validate(doc, schema)
        print(f"VALID    {path.name:24s} {doc['kind']}")
    except jsonschema.ValidationError as e:
        all_valid = False
        print(f"INVALID  {path.name:24s} {doc['kind']}: {e.message}")

print("\nAll manifests valid" if all_valid else "\nSome manifests failed")
