# Cross-Document & Local Hybrid RAG (`cross-doc-rag`)

A production-style Python RAG application that dynamically routes incoming user queries between **Traditional Local RAG** (narrow, single-product lookups) and **Cross-Document Global RAG** (broad thematic synthesis, set intersections, filtered product discovery, market counts, and suite summarization), backed by **Supabase (`pgvector`)**, **FastAPI**, **OpenAI** (`text-embedding-3-small` + Pydantic v2 Structured Outputs), and pure `async` Python orchestration (`if/else` + `asyncio.gather`).

## Architecture Overview

1. **Ingestion (`app/ingestion.py`)**:
   - Section-aware Markdown chunker preserving section titles and keeping Markdown tables intact (never splitting mid-row).
   - Generates an ingestion-time structured overview chunk (`chunk_type="summary"`) per product capturing features, processing speed, regions, client segments, and benefits.
   - Supports idempotent re-ingestion (`doc_version` deactivation / replacement).
2. **Dynamic Query Router (`app/router.py`)**:
   - Hybrid deterministic + LLM Pydantic Structured Outputs (`RoutePlan`) classifying `mode` (`local` vs. `global`), `global_subtype` (`common_intersection`, `filtered_discovery`, `suite_summary`, `cross_cutting_pattern`), `target_entity`, and `target_suite`.
3. **Retrievers (`app/retrievers.py` & `db/schema.sql`)**:
   - **Local Path:** `match_chunks_local` metadata-filtered cosine similarity search.
   - **Global Path:** `match_chunks_per_entity` (`ROW_NUMBER() OVER (PARTITION BY entity_name ORDER BY embedding <=> query_embedding)`) plus each product's `summary` chunk so critical commercial fields are never missed or crowded out.
4. **Synthesis Engine (`app/synthesizer.py`)**:
   - **Local QA:** Grounded answers strictly from retrieved chunks with `[Product - Section]` citations.
   - **Global Map-Reduce:** Parallel `asyncio.gather` extraction of `ProductProfile` per entity, followed by subtype-tailored Reduce synthesis.

## Project Structure

```text
cross-doc-rag/
├── app/
│   ├── __init__.py
│   ├── config.py          # Pydantic settings & known entities/suites
│   ├── ingestion.py       # Section-aware chunker, summary generator, idempotent upsert
│   ├── llm.py             # Async OpenAI client + deterministic mock double
│   ├── main.py            # FastAPI server (/health, /ingest, /query)
│   ├── models.py          # Pydantic v2 schemas (RoutePlan, ProductProfile, API I/O)
│   ├── retrievers.py      # SupabaseVectorStore & MockVectorStore
│   ├── router.py          # Hybrid deterministic + LLM structured query router
│   └── synthesizer.py     # Local QA & parallel Map-Reduce synthesizer
├── data/
│   └── sample_docs/       # 6 complex payment & treasury product specs
├── db/
│   └── schema.sql         # Idempotent Supabase pgvector table, indexes & RPCs
├── tests/
│   └── test_rag_e2e.py    # Automated E2E evaluation suite
├── .env.example
├── pyproject.toml
└── README.md
```

## Setup & Installation

### 1. Create Virtual Environment & Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

- **Out-of-the-box local/mock evaluation:** Leave `USE_MOCK_DB=true` (and set `USE_MOCK_LLM=true` if running without an `OPENAI_API_KEY`).
- **Live OpenAI + Supabase mode:**
  1. Optionally run `db/schema.sql` in your Supabase SQL Editor (also auto-applied on `/ingest` when using `POSTGRES_URI`).
  2. Set `OPENAI_API_KEY`, plus either `POSTGRES_URI` (Supabase direct/pooler Postgres connection string) **or** `SUPABASE_URL` + `SUPABASE_KEY` (service role key recommended for `/ingest` writes). `USE_MOCK_DB` automatically switches to `false` when DB credentials are present.

### 3. Run the FastAPI Server + Gradio UI

```powershell
# With .venv activated:
python main.py

# Or without activating .venv:
.\.venv\Scripts\python.exe main.py
```

- **Interactive Gradio UI:** Open `http://127.0.0.1:8000/ui` (or `http://127.0.0.1:8000/`, which redirects to `/ui`).
- **FastAPI Swagger Docs:** `http://127.0.0.1:8000/docs`
- **Standalone Gradio UI (optional):** `.\.venv\Scripts\python.exe -m app.ui` (`http://127.0.0.1:7860`)

### 4. Example API Calls

```powershell
# Health check
curl http://127.0.0.1:8000/health

# Ingest the 6 sample product docs
curl -X POST http://127.0.0.1:8000/ingest -H "Content-Type: application/json" -d "{}"

# Local query
curl -X POST http://127.0.0.1:8000/query -H "Content-Type: application/json" -d "{\"query\": \"What is QuickLink's settlement window and does it support 3DS2?\"}"

# Global cross-document query
curl -X POST http://127.0.0.1:8000/query -H "Content-Type: application/json" -d "{\"query\": \"What are the common features across all payment products?\"}"

# Streaming SSE query (tokens + route + profiles)
curl -N -X POST http://127.0.0.1:8000/query/stream -H "Content-Type: application/json" -d "{\"query\": \"What are the common features across all payment products?\"}"
```

## Running the Automated Evaluation Suite

```powershell
pytest -v tests/test_rag_e2e.py
```

By default, if `OPENAI_API_KEY` and `SUPABASE_URL` are not configured in `.env`, the suite runs with `USE_MOCK_DB=true` and `USE_MOCK_LLM=true` so all chunking, retrieval, routing, Map-Reduce, and FastAPI endpoint tests execute cleanly offline. When live credentials are supplied in `.env` with `USE_MOCK_DB=false` and `USE_MOCK_LLM=false`, you can run against live OpenAI and Supabase.

## Deploying to Red Hat OpenShift (Helm + GitHub Actions)

The repository includes:
- [Dockerfile](Dockerfile) — Non-root, OpenShift `restricted-v2` SCC-compatible (`USER 1001`, group `0` permissions, writable `/tmp` caches, proxy-header aware `uvicorn`).
- [charts/cross-doc-rag/](charts/cross-doc-rag/) — Helm v2 chart creating `Secret`, `Deployment` (`/livez` liveness/startup + `/health` readiness), `ClusterIP` `Service`, and TLS edge-terminated OpenShift `Route`.
- [.github/workflows/ci-cd.yml](.github/workflows/ci-cd.yml) — Runs `pytest` + `helm lint`, pushes container images to `ghcr.io`, and deploys via `helm upgrade --install` to OpenShift.

### Required GitHub Repository Secrets
Add these under **GitHub Repo → Settings → Secrets and variables → Actions**:
- `OPENSHIFT_SERVER_URL` — OpenShift API server URL (e.g., `https://api.your-cluster.openshift.com:6443`)
- `OPENSHIFT_TOKEN` — ServiceAccount token with deploy permissions in your target project/namespace
- `OPENSHIFT_NAMESPACE` — Target OpenShift project/namespace (defaults to `cross-doc-rag`)
- `OPENSHIFT_INSECURE_SKIP_TLS` — Optional (`"true"` only for self-signed cluster API certs)
- `OPENAI_API_KEY` — OpenAI API key
- `POSTGRES_URI` — Supabase Postgres URI (`postgresql://...`)

### Manual Helm Install on OpenShift
```bash
oc new-project cross-doc-rag

helm upgrade --install cross-doc-rag charts/cross-doc-rag \
  --namespace cross-doc-rag \
  --set image.repository=ghcr.io/<owner>/cross-doc-rag \
  --set image.tag=latest \
  --set secrets.openaiApiKey="$OPENAI_API_KEY" \
  --set secrets.postgresUri="$POSTGRES_URI"

oc get route cross-doc-rag -n cross-doc-rag
```
*(If your `ghcr.io` container package is private, create an OpenShift `docker-registry` pull secret and pass `--set imagePullSecrets[0].name=<pull-secret>`.)*

