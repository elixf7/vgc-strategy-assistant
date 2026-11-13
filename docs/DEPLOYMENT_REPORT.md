# Cloud Deployment Report: VGC Strategy RAG on Azure

**Eli Fried (730465100), DATA 790 Cloud Deployment Project**

**Repo:** https://github.com/elixf7/vgc-rag-milestone1 
**Live app:** https://rag-elixf.icycliff-92d32f99.eastus.azurecontainerapps.io (`/ask` needs an app key)

## 1. What I Deployed

My project is a Self-RAG chatbot that answers Pokemon VGC (doubles) strategy questions from 55 guides and says "I don't know" when the guides don't cover something. Milestone 2 implemented security layers (input checks, an LLM classifier, chunk sanitizing, an output filter). For this project I turned that notebook code into a real service: a FastAPI app in a Docker container, running on Azure Container Apps in the course resource group, with auto-scaling, monitoring, alerts, and a release process. The evidence for everything below is in `cloud_deployment.ipynb`.

## 2. Architecture

![Architecture](architecture.png)

A request comes in over HTTPS with an app key, the Container Apps routes it to whichever revision has traffic, and one of up to 3 replicas runs the defended Self-RAG. Each question makes about 8 calls to the UNC AI Gateway (a safety classifier, grading each retrieved chunk, the answer, and a check that the answer is supported). Every request writes one JSON log line that ends up in Log Analytics, Azure Monitor tracks the platform side, and `monitor.py` pulls both together into MLflow.

| Choice | Why |
|---|---|
| **Azure** (vs AWS/GCP) | My model already runs on Azure: the UNC gateway is Azure OpenAI behind API Management. Same cloud means one bill and no cross-cloud network hops. Bedrock would only make sense if I needed Claude or Llama. |
| **Container Apps** (vs AKS or App Service) | It is Kubernetes but I don't manage nodes. I get HTTP-based scaling, scale to zero, revisions with traffic splitting, secrets, and Log Analytics out of the box. AKS would cost me a node running 24/7 even with no users. |
| **Course environment + registry** | Already set up the environment (already wired to Log Analytics) and a registry, so I deploy into those like the in-class demo. |
| **In-memory Chroma index** | The corpus is realtively small, so each replica builds its own index at startup in 3 to 7 seconds. Simple, and no extra database to pay for. The tradeoff is cold start time. |
| **Secrets + app key** | The gateway key is a Container Apps secret injected at runtime. `/ask` requires an `X-API-Key` header so strangers can't spend my gateway quota. |
| **Revisions for releases** | New versions go out at 0% traffic, get tested at a private URL, then take a 50/50 canary before 100%.  |

## 3. Containerization

The `Dockerfile` is a **multi-stage build**: a builder stage installs the packages into a virtual environment, and the runtime stage copies only that folder into a clean image. `requirements-api.txt` is copied before the code, so changing `app.py` only rebuilds the last small layer. Images are built in Azure with `az acr build`.

**Security scanning:** `release.sh` runs **Trivy** inside Azure right after each build and stops the release if there's a CRITICAL vulnerability that has a fix. The first scan:

| Image | OS packages | Python packages |
|---|---|---|
| v1 (Lab 11) | 49 HIGH | 17 (15 HIGH, 2 CRITICAL) |
| v2 | 47 HIGH | 5 (4 HIGH, 1 CRITICAL) |
| v2, only issues with a fix available | 0 | 2 HIGH |

I patched by bumping the langchain packages to their latest 0.3 releases, moving to a newer FastAPI, and running `apt-get upgrade` in the image. What's left is accepted for now.

## 4. Kubernetes Configuration

- `k8s/` has the same deployment in plain Kubernetes so it could move to AKS, EKS, or GKE. A `Deployment` (startup/readiness/liveness probes on `/healthz`, resource requests sized from my load test, keys from a `Secret`, rolling updates with no downtime), 
- a `LoadBalancer` `Service`, a `ConfigMap`, and an `HorizontalPodAutoscaler` (CPU and memory, with a 5 minute scale-down window so it doesn't flap). 
- Plain HPA can only use CPU and memory, which is a bad fit for this app, so there's also an optional KEDA `ScaledObject` that scales on request rate and can scale to zero, which is exactly what Container Apps does for me. 
- All five files pass validation against the official Kubernetes 1.30 schemas. I didn't run them on a live cluster: Container Apps is my cloud platform

## 5. Auto-scaling

**Config:** 0 to 3 replicas, adding a replica whenever one has more than 2 requests in flight.

**Why requests and not CPU:** This was my biggest takeaway from Lab 11. An LLM app spends almost all its time waiting on the model, so CPU stays near zero even when it's swamped. In my load tests, replicas peaked under 0.1 vCPU while handling 10 users at once. A CPU rule would never fire. Requests in flight is the metric that actually tracks how busy an LLM app is.

**Load test** (120 golden set questions, 10 users at once, run against each size):

| | 1 vCPU / 2 GiB | 0.5 vCPU / 1 GiB |
|---|---|---|
| Scaled from 1 to 3 replicas | about 11s in | about 11s in |
| p50 / p95 latency | 5.9s / 7.5s | 5.8s / 8.8s |
| Errors | 0% | 0% |
| Throughput | 88 per minute | 89 per minute |
| Peak CPU / memory per replica | under 0.01 vCPU / 195 MB | 0.06 vCPU / 250 MB |

Scaling kicked in fast and nothing failed. Latency stayed flat because the bottleneck is the gateway not my containers, so more replicas means more users at once, not faster answers.

**Cost optimizations in the scaling setup:**

- **Right-sizing:** the half-size replica performed the same. That cuts compute cost in half.
- **Scale to zero:** no traffic means no replicas and no compute bill.
- **Max replicas = 3** works as a spending cap if someone floods the app.
- **Cold start tradeoff:** after the app had scaled to zero, the first request took **28 seconds** (pull the image, start Python, rebuild the index), and the next one took 0.09s. For a class project with a handful of users that's an easy trade for a \$0 idle bill. For real users I'd set min replicas to 1 during busy hours.

## 6. Monitoring and Observability

| Layer | What it covers |
|---|---|
| **App logs** (Log Analytics) | One JSON line per request: latency, prompt and completion tokens, number of model calls, cost, whether it was refused or blocked, which security layer acted, version, replica.  |
| **Platform metrics** (Azure Monitor) | Requests by status code, replica count, CPU %, memory %. |
| **Alerts** (Azure Monitor, `alerts.sh`) | `5xx-errors` (over 5 server errors in 5 min, severity 1), `llm-latency-cost` (a log query: p95 over 15s or over $1 of tokens in an hour, severity 2), `at-max-scale` (3 replicas for 15 min, severity 3). |
| **Monitoring job + MLflow** (`monitor.py`) | Pulls the logs and metrics, computes LLM metrics, runs the alert checks, draws a dashboard, and logs a run to MLflow so everything can be compared. |

**LLM-specific metrics from 242 requests:**

| Metric | Value |
|---|---|
| Prompt / completion tokens per question | 2,640 / 126 |
| Model calls per question | 7.7 |
| Cost per question | $0.0013 |
| p50 / p95 latency | 5.8s / 8.1s |
| Refusal rate | 16.5% (the golden set is 20% out-of-scope on purpose) |
| Errors / blocked | 0% / 0% |

![Monitoring dashboard](../results/monitoring_dashboard.png)

The token split was the most useful thing monitoring showed me. Prompt tokens outnumber output tokens about 20 to 1. Almost all the cost is the retrieved chunks being pasted into the grading and answer prompts, not the answers themselves. So if I wanted to cut token cost, I'd grade chunks in one call instead of five, or retrieve fewer chunks. A shorter answer wouldn't save much.

## 7. Cost Analysis

Two things cost money: **tokens** (measured: 0.0013 per question) and **compute** about 0.000024 per vCPU-second and 0.000003 per GiB-second. Monthly estimates:

| Scenario | 1 vCPU / 2 GiB | 0.5 vCPU / 1 GiB (deployed) |
|---|---|---|
| Class use: 20 questions a day, scale to zero (~2 replica-hours a day) | $7.23 | $3.99 |
| Steady: 1,000 a day, 1 replica always on | $115.48 | $76.60 |
| Busy: 10,000 a day, 3 replicas all day | $610.44 | $493.80 |

The monthly free grantcovers about 100 replica-hours at 0.5 vCPU, so class-level use is basically free and the only real cost is tokens. At low traffic, compute is the bigger cost, so right-sizing and scale to zero matter most. At high traffic tokens take over, and the token ideas from section 6 would matter more than anything about the containers. The whole project cost about $0.30 in tokens.

**Optimizations made:** right-sized to 0.5 vCPU (-50% compute), scale to zero, 3-replica cap, injection attempts blocked by the free pattern check before any model call.
**Next ones I'd make:** grade chunks in one call, bake the index into the image (faster cold starts, no embedding calls at startup), and try 0.25 vCPU, since memory peaked at only 250 MB.

## 8. Operations

`docs/RUNBOOK.md` covers first deploy, the release and canary process, rollback, scaling changes, key rotation, and an incident table that maps each alert to its likely cause and what to do. I used the release process for real: v2 went out at 0% traffic, got tested at the private URL, took a 50/50 canary, and was promoted. Then the 0.5 vCPU revision was tested the same way and promoted, with the older revisions kept for rollback.

## 9. Takeaways

- **Going from working in a notebook to service changes what complete means.** In a notebook I rebuild the index every run without thinking. In the cloud, that same step is a cold start every time a replica starts.
- **Scale on the signal that matches the workload.** For LLM apps it's requests in flight, not CPU.
- **Monitoring needs LLM metrics, not just uptime.** Tokens and model calls per question explained my costs better than any infrastructure chart did.
- **Measure before you size.** I started at 1 vCPU because it sounded safe. The data suggested that half of that was plenty.
