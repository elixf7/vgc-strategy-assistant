"""Monitoring job for the deployed VGC RAG API (DATA 790 Cloud Deployment Project).

Pulls the app's JSON log lines from Log Analytics and the platform metrics from Azure Monitor,
computes LLM-specific metrics, checks alert thresholds, draws a dashboard, and logs it all to
MLflow. Run it from the repo folder after `az login`:

    python monitor.py            # last 24 hours
    python monitor.py 6          # last 6 hours
"""

# imports
import json
import subprocess
import sys

import matplotlib.pyplot as plt
import mlflow
import pandas as pd

RG = "rg-primary-unc-sdss-pilot-data-790-fall-26"
APP = "rag-elixf"
WORKSPACE = "56037cfa-07ec-4a5d-9a9d-f0844157ace3"  # Log Analytics workspace of the course environment

# When someone should look at the app (same thresholds as the Azure alert rules in alerts.sh)
ALERT_THRESHOLDS = {
    "p95_latency_s": 15,        # answers too slow for a user
    "error_rate_pct": 1,        # model calls failing
    "cost_per_hour_usd": 1,     # token spend running away
    "refusal_rate_pct": 50,     # retrieval or grading broke, most questions get "I don't know"
}


def az(command):
    """Run an Azure CLI command and return what it prints. Errors are raised, not hidden."""
    result = subprocess.run(f"az {command}", shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip()[-500:])
    return result.stdout.strip()


def fetch_logs(hours=24):
    """App logs: one row per /ask request or error, from Log Analytics."""
    kql = (f'ContainerAppConsoleLogs_CL | where ContainerAppName_s == "{APP}" and TimeGenerated > ago({hours}h) '
           '| project TimeGenerated, Log_s')
    rows = json.loads(az(f"monitor log-analytics query -w {WORKSPACE} --analytics-query '{kql}' -o json"))
    events = []
    for row in rows:
        # Keep only my JSON lines (uvicorn's own access lines aren't JSON)
        if row["Log_s"].startswith("{"):
            event = json.loads(row["Log_s"])
            event["time"] = pd.to_datetime(row["TimeGenerated"])
            events.append(event)
    logs = pd.DataFrame(events)
    # Only requests and errors matter for the summary (startup lines are counted separately)
    return logs[logs["event"].isin(["ask", "error"])].sort_values("time") if len(logs) else logs


def fetch_platform_metrics(hours=24):
    """Platform metrics per minute from Azure Monitor: requests, 5xx errors, replicas, CPU, memory."""
    app_id = az(f"containerapp show -n {APP} -g {RG} --query id -o tsv")
    data = json.loads(az(f"monitor metrics list --resource {app_id} --offset {hours}h --interval PT1M "
                         "--metric Requests Replicas CpuPercentage MemoryPercentage "
                         "--aggregation Total Maximum Average -o json"))
    rows = []
    for metric in data["value"]:
        name = metric["name"]["value"]
        # Requests is a count, Replicas a max, CPU and memory are averages
        field = {"Requests": "total", "Replicas": "maximum"}.get(name, "average")
        for point in metric["timeseries"][0]["data"] if metric["timeseries"] else []:
            if point.get(field) is not None:
                rows.append({"time": pd.to_datetime(point["timeStamp"]), "metric": name, "value": point[field]})
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).pivot_table(index="time", columns="metric", values="value")


def llm_summary(logs, hours):
    """LLM-specific metrics: latency, tokens, model calls, cost, refusals, blocks, errors."""
    asks = logs[logs["event"] == "ask"]
    errors = logs[logs["event"] == "error"]
    return {
        "requests": len(asks) + len(errors),
        "error_rate_pct": len(errors) / max(len(logs), 1) * 100,
        "p50_latency_s": asks["seconds"].median(),
        "p95_latency_s": asks["seconds"].quantile(0.95),
        # Tokens drive the cost; most of them are the retrieved chunks pasted into the prompt
        "avg_prompt_tokens": asks["prompt_tokens"].mean(),
        "avg_completion_tokens": asks["completion_tokens"].mean(),
        "avg_llm_calls": asks["llm_calls"].mean(),  # Self-RAG makes several model calls per question
        "avg_cost_usd": asks["cost_usd"].mean(),
        "total_cost_usd": asks["cost_usd"].sum(),
        "cost_per_hour_usd": asks["cost_usd"].sum() / hours,
        # Quality and safety signals
        "refusal_rate_pct": asks["refused"].mean() * 100,
        "blocked_rate_pct": asks["blocked"].mean() * 100,
    }


def check_alerts(summary):
    """Compare each metric to its threshold. Returns a list of (metric, value, limit, status)."""
    results = []
    for metric, limit in ALERT_THRESHOLDS.items():
        status = "ALERT" if summary[metric] > limit else "OK"
        results.append((metric, round(summary[metric], 3), limit, status))
    return results


def draw_dashboard(logs, platform, path):
    """Monitoring dashboard: latency, tokens, cost, replicas, CPU, and outcomes."""
    asks = logs[logs["event"] == "ask"].copy()
    fig, axes = plt.subplots(2, 3, figsize=(17, 8))

    # Latency per request, colored by version, with the alert threshold
    for version, group in asks.groupby("version"):
        axes[0, 0].scatter(group["time"], group["seconds"], s=10, label=version)
    axes[0, 0].axhline(ALERT_THRESHOLDS["p95_latency_s"], color="#C44E52", linestyle="--", label="alert")
    axes[0, 0].set_title("Latency per request (s)")
    axes[0, 0].legend()

    # Tokens per request: prompt tokens dominate
    axes[0, 1].hist([asks["prompt_tokens"], asks["completion_tokens"]], bins=20,
                    label=["prompt", "completion"], color=["#4C72B0", "#DD8452"])
    axes[0, 1].set_title("Tokens per request")
    axes[0, 1].legend()

    # Cumulative token cost over time
    axes[0, 2].plot(asks["time"], asks["cost_usd"].cumsum(), color="#55A868")
    axes[0, 2].set_title("Cumulative token cost ($)")

    # Replicas and requests per minute from Azure Monitor
    if len(platform):
        axes[1, 0].step(platform.index, platform.get("Replicas", 0), where="post", color="#4C72B0")
        axes[1, 0].set_title("Replicas (Azure Monitor)")
        axes[1, 1].plot(platform.index, platform.get("CpuPercentage", 0), label="CPU %", color="#C44E52")
        axes[1, 1].plot(platform.index, platform.get("MemoryPercentage", 0), label="memory %", color="#8172B2")
        axes[1, 1].set_title("CPU and memory used (% of allocation)")
        axes[1, 1].legend()

    # Outcomes: answered, refused (I don't know), blocked by a security layer
    refused, blocked = int(asks["refused"].sum()), int(asks["blocked"].sum())
    outcomes = pd.Series({"answered": len(asks) - refused - blocked, "refused": refused, "blocked": blocked})
    axes[1, 2].bar(outcomes.index, outcomes.values, color=["#55A868", "#DD8452", "#C44E52"])
    axes[1, 2].set_title("Request outcomes")

    for ax in axes.flat:
        ax.tick_params(axis="x", labelrotation=30, labelsize=8)
    plt.tight_layout()
    plt.savefig(path, dpi=110)
    return fig


def log_to_mlflow(run_name, summary, params, artifacts):
    """Save one monitoring or load test run to MLflow so runs can be compared over time."""
    mlflow.set_tracking_uri("file:./mlruns")
    mlflow.set_experiment("vgc-rag-cloud-monitoring")
    with mlflow.start_run(run_name=run_name):
        mlflow.log_params(params)
        mlflow.log_metrics({k: float(v) for k, v in summary.items()})
        for path in artifacts:
            mlflow.log_artifact(path)


if __name__ == "__main__":
    hours = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    logs = fetch_logs(hours)
    if logs.empty:
        print(f"No /ask requests in the last {hours} hours")
        sys.exit(0)
    platform = fetch_platform_metrics(hours)
    summary = llm_summary(logs, hours)

    print(f"LLM metrics, last {hours} hours:")
    for name, value in summary.items():
        print(f"  {name:22s} {value:.4f}")
    print("\nAlert check:")
    for metric, value, limit, status in check_alerts(summary):
        print(f"  {metric:22s} {value:10} (limit {limit})  {status}")

    draw_dashboard(logs, platform, "results/monitoring_dashboard.png")
    logs.to_csv("results/monitoring_logs.csv", index=False)
    log_to_mlflow(f"monitor-last-{hours}h", summary, {"hours": hours, "app": APP},
                  ["results/monitoring_dashboard.png", "results/monitoring_logs.csv"])
    print("\nSaved results/monitoring_dashboard.png and logged the run to MLflow (mlflow ui)")
