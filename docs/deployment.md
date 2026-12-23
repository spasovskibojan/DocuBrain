# Deployment

## Configuration

All settings live in [`backend/app/core/config.py`](../backend/app/core/config.py) and can be overridden with environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | – | Required for all LLM calls |
| `SECRET_KEY` | – | JWT signing key; the app does not start without it |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | empty | Tracing is enabled only when both are set |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 900 / 150 | Chunking, in characters |
| `TOP_K_RETRIEVAL` / `TOP_K_RERANK` | 50 / 8 | Candidates from hybrid search / passages sent to the LLM |
| `RELEVANCE_THRESHOLD` | -3.0 | Cross-encoder score below which the query is rewritten |
| `HYBRID_SEARCH` | true | `false` searches dense vectors only |
| `CHAT_HISTORY_TURNS` | 3 | Turns used to resolve follow-up questions |
| `RATE_LIMIT_REQUESTS` / `UPLOAD_RATE_LIMIT_REQUESTS` | 10 / 5 | AI requests / uploads per user per minute |
| `GROQ_ANSWER_FALLBACK` | true | Answer with `GROQ_MODEL` when `GROQ_ANSWER_MODEL` is out of quota or down |
| `CACHE_TTL_SECONDS` | 3600 | Lifetime of cached answers |
| `MAX_UPLOAD_SIZE_MB` | 20 | Upload size limit |
| `MAX_DOCUMENT_PAGES` / `MAX_DOCUMENT_CHUNKS` | 100 / 500 | Longest PDF that is accepted |
| `QDRANT_URL` / `QDRANT_API_KEY` | empty | Hosted Qdrant; when empty, `QDRANT_HOST` / `QDRANT_PORT` are used |
| `CORS_ORIGINS` | `["*"]` | Allowed frontend origins, as a JSON list |
| `REGISTRATION_ENABLED` | true | `false` leaves the demo as the only way in |
| `DAILY_AI_REQUEST_LIMIT` | none | AI requests per day across all users |
| `DEMO_TEMPLATE_EMAIL` | none | Account whose documents every demo guest gets; enables `POST /api/auth/demo` |
| `DEMO_GUEST_TTL_HOURS` / `DEMO_GUESTS_PER_DAY` | 24 / 100 | Guest lifetime and daily guest limit |
| `DEMO_GUESTS_PER_IP_PER_DAY` | 20 | New guests from one IP address |
| `DEMO_GUEST_AI_REQUESTS_PER_DAY` / `DEMO_GUEST_UPLOADS_PER_DAY` | 30 / 20 | Daily share of one guest |
| `INFERENCE_URL` / `INFERENCE_TOKEN` | empty | Service that runs the embedding and reranker models (`inference/`); without it they run in the API |

## Public demo

The hosted demo runs on free tiers:

| Part | Service | Free tier notes |
|---|---|---|
| API | Render, 0.1 CPU / 512 MB | 750 hours a month per workspace; stops after 15 idle minutes, so the API pings itself from 07:00 to 23:00 UTC |
| Models | Vercel Hobby (`inference/`) | 4 CPU hours a month; when it fails, the API runs the models itself |
| Frontend | GitHub Pages | Static Vite build with `VITE_DEMO_MODE=true`, served from `/DocuBrain/` |
| PostgreSQL | Neon | Suspends after 5 minutes idle and resumes in about a second |
| Redis | Upstash | Cache and rate limits |
| Qdrant | Qdrant Cloud, 1 GB | Suspended after a week without requests |
| LLM | Groq free plan | 100 requests a day and 8,000 tokens a minute per model; no card on file, so usage cannot be billed |

"Try the demo" creates a guest account with a copy of the template account's documents and vectors, so nothing is embedded again. Guests expire after `DEMO_GUEST_TTL_HOURS` and are deleted once a day or when the next guest starts. Registration is off, and `DAILY_AI_REQUEST_LIMIT` keeps all visitors together under the Groq daily quota.

```powershell
Copy-Item deploy\backend.env.example deploy\backend.env   # then fill it in
.\deploy\deploy.ps1 -ApiUrl https://<service>.onrender.com   # sample documents, GitHub Pages
```

Render deploys the API itself when `deploy-render` is pushed. The model service is deployed with the Vercel CLI from `inference/`.

Seeding skips files the template already has, so the script can be run again; `-RefreshAnswers` prepares the sample answers again. A scheduled GitHub Actions workflow (`keep-demo-awake.yml`) wakes the API every morning and reaches Qdrant, so the free cluster is never idle long enough to be suspended.

### When the demo fails

| Symptom | Cause | Fix |
|---|---|---|
| "The free AI quota is used up" | Both Groq models are out of quota | Wait; one request returns every 14 minutes |
| "The demo server is currently unavailable" | `/api/health/ready` shows which of Postgres and Qdrant is down | Resume the Qdrant cluster or check Neon in their consoles |
| Correct but slow answers | The model service is down; the log says "using the local model" | Check the Vercel usage page |
| "The demo documents have not been loaded yet" | The template account is missing | `deploy.ps1 -Only seed` |

## Kubernetes

The `k8s/` manifests run the full stack on a local [k3d](https://k3d.io) cluster. They are plain Kubernetes; only the image names and the hostPath volumes are specific to k3d.

```powershell
.\k8s\start.ps1   # builds images, creates the cluster, deploys, opens http://localhost:8080
.\k8s\stop.ps1    # deletes the cluster; data stays in a Docker volume
```

- The frontend is a static Vite build served by nginx that calls the API on a relative `/api` path, so a single Ingress serves the whole app.
- Backend and frontend run with two replicas each, with startup, readiness and liveness probes and resource limits.
- PostgreSQL, Qdrant and Redis run as StatefulSets with persistent volumes.
- Port 8080 does not clash with Docker Compose, so both can run side by side.
- The committed `01-secrets.yaml` contains placeholders only; `start.ps1` patches the real keys from `.env` into the cluster Secret.

| Manifest | Contents |
|---|---|
| `00-namespace.yaml` | `docubrain` namespace |
| `01-secrets.yaml` | API keys and passwords (placeholders) |
| `02-configmap.yaml` | Non-sensitive backend config |
| `03-statefulsets.yaml` | PostgreSQL, Qdrant, Redis with volumes and headless Services |
| `04-deployments.yaml` | Backend and frontend Deployments |
| `05-services.yaml` | ClusterIP Services |
| `06-ingress.yaml` | `/api` and Swagger docs → backend, `/` → frontend |

## CI/CD

GitHub Actions ([`.github/workflows/main.yml`](../.github/workflows/main.yml)):

1. **Test** on every push to `main` and `deploy-render` and on pull requests to `main`: backend tests with a PostgreSQL service container, frontend lint and build.
2. **Build and push** on `main` only: backend and frontend images go to Docker Hub tagged with `latest` and the commit SHA, using the GitHub Actions build cache.

Required repository secrets: `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`.
