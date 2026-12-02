# Container image for the VGC Self-RAG API (Lab 11, upgraded for the Cloud Deployment Project)
# Multi-stage build: stage 1 installs packages, stage 2 copies only the finished install into a clean image

# ---------- Stage 1: builder ----------
FROM python:3.11-slim AS builder

# Install everything into a virtual environment so it can be copied as one folder
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy only the requirements first so Docker reuses this layer when only the code changes (layer caching)
COPY requirements-api.txt ./
# Upgrade the build tools first so the old pip/setuptools/wheel the scan flagged don't end up in the venv
RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    pip install --no-cache-dir -r requirements-api.txt

# ---------- Stage 2: runtime ----------
FROM python:3.11-slim

# Security patches the Trivy scan found: OS packages with fixes, and the base image's old setuptools/wheel
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir --upgrade pip setuptools wheel

# Take the installed packages from the builder; pip and the download leftovers stay behind
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1

WORKDIR /app

# Copy only what the API needs: the pipeline code and the strategy guides (no .env, no results)
COPY rag_system.py security.py secure_rag.py cost.py app.py ./
COPY data/vgc_docs ./data/vgc_docs

# Run as a regular user instead of root, a basic container security practice
RUN useradd --create-home appuser
USER appuser

# The API key is NOT baked in; it is passed in as an environment variable when the container runs
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
