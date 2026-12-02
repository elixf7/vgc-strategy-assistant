# Past Milestones

Earlier submissions for this project, kept for reference. The final project does not use anything in this folder.

| Stage | Files |
|---|---|
| Milestone 1: Self-RAG system | `Milestone1_Report_Fried_Eli.pdf`, `milestone1.ipynb` |
| Milestone 2: security hardening | `milestone2.ipynb`, `run_eval.py`, `results/attack_*.json`, `results/eval_*.json`. The audit report is `../docs/Security_Audit_Report_Fried_Eli.pdf`. |
| Cloud Deployment Project | `Cloud_Deployment_Report_Fried_Eli.pdf`, `cloud_deployment.ipynb`, `k8s/`, `results/scans/`, `results/cold_start.txt`, `results/k8s_validation.txt`, `mlruns/` |

The notebooks and `run_eval.py` were written to run from the repo root, next to `rag_system.py`.
To re-run one, copy it back to the root first.

To view the old MLflow runs: `mlflow ui --backend-store-uri past_milestones/mlruns`
