<p align="center">
  <img src="frontend/public/favicon.svg" alt="DocuBrain logo" width="72" height="72" />
</p>

<h1 align="center">DocuBrain</h1>

<p align="center">
  Chat with your PDFs, extract invoice data, compare documents and summarize them.<br/>
  Answers are grounded in your documents and cite the exact passages they came from.
</p>

<p align="center">
  <a href="https://spasovskibojan.github.io/DocuBrain/"><b>Live demo</b></a> · <a href="https://www.youtube.com/watch?v=r9romrPRgfE"><b>Demo video</b></a>
</p>

<p align="center">
  <a href="https://github.com/spasovskibojan/DocuBrain/actions/workflows/main.yml"><img src="https://github.com/spasovskibojan/DocuBrain/actions/workflows/main.yml/badge.svg" alt="CI/CD" /></a>
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white" alt="Python 3.11" />
  <img src="https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/LangGraph-RAG-1C3C3C" alt="LangGraph" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black" alt="React 19" />
  <img src="https://img.shields.io/badge/Kubernetes-k3d-326CE5?logo=kubernetes&logoColor=white" alt="Kubernetes" />
</p>

---

## Features

**Document chat**
- Ask questions across all your documents or scope the chat to a single one.
- Answers carry inline `[n]` citations; clicking one opens the source passage with its file name and page number. Every citation is checked against the text of the passage before the answer is returned.
- If retrieval finds nothing relevant, the assistant says so instead of answering from general knowledge.
- Follow-up questions work: "what about the second one?" is rewritten into a standalone question using the last turns of the conversation, and requests like "make it shorter" reformat the previous answer without a new search.

**Workflows**
- **Invoice extractor** returns vendor, date, total and tax as JSON validated against a Pydantic schema. Invalid output is sent back to the model with the validation error for one retry.
- **Contract diff** compares two versions of a contract clause by clause and shows the old and new text side by side with page numbers. The AI explains each change: what it means, who it favors and how big the impact is.
- **Executive brief** produces a three-point summary of a document.

**Platform**
- JWT authentication; every user has an isolated vector collection and can only read or delete their own documents.
- Per-user rate limiting on AI endpoints and uploads, per-IP limiting on login and registration, and daily caps for the public demo.
- Uploaded PDFs are parsed in a child process with memory and time limits, so a malicious file cannot take the server down.
- When the answer model is out of quota, the smaller model answers instead; if both are, the user is told when to try again.
- Repeated questions are answered from a Redis cache, invalidated when the user's documents change.
- Langfuse tracing of every AI request (pipeline steps, prompts, latency, token usage), enabled by setting the Langfuse keys.

---

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>React SPA] -->|/api, JWT| B

    subgraph B[FastAPI backend]
        direction TB
        API[Routers<br/>auth · documents · query · workflows]
        G[LangGraph RAG pipeline]
        M[Local models<br/>MiniLM embeddings<br/>MS MARCO cross-encoder]
        API --> G --> M
    end

    B --> PG[(PostgreSQL<br/>users, documents,<br/>chat history)]
    B --> Q[(Qdrant<br/>dense + BM25 vectors<br/>one collection per user)]
    B --> R[(Redis<br/>answer cache,<br/>rate limits)]
    B --> LLM[Groq API<br/>gpt-oss-120b / 20b]
    B -.-> LF[Langfuse]
```

### Ingestion

```mermaid
flowchart LR
    UP([PDF upload]) --> V{extension, size,<br/>%PDF- header}
    V -->|invalid| X([400 / 413])
    V -->|valid| P[pdfplumber<br/>text per page]
    P --> CH[chunks<br/>900 chars, 150 overlap]
    CH --> EMB[MiniLM embedding<br/>+ BM25 sparse vector]
    EMB --> Q[(Qdrant<br/>user collection)]
    Q --> OK([document saved,<br/>cache version bumped])
    P -.->|any step fails| RB[delete document row]
    EMB -.-> RB
```

1. The upload is checked for extension, size and the `%PDF-` header.
2. `pdfplumber` extracts text page by page; each page is split into 900-character chunks with 150 overlap, so every chunk keeps its page number. For normal English text that fits the 256-token input limit of the embedding model; in chunks full of numbers the end can be cut from the dense vector, while BM25 still sees all of it.
3. Each chunk is stored in Qdrant with two vectors: a 384-dim `all-MiniLM-L6-v2` embedding and a BM25 sparse vector computed by the Qdrant server.
4. If any step fails, the document row is removed so the database never lists a document without vectors.

### Question answering

```mermaid
flowchart LR
    S([question]) --> C[condense with<br/>chat history]
    C -->|reformat request| RF[reformat<br/>previous answer] --> E([answer])
    C -->|cached| E
    C -->|new question| RT

    subgraph LangGraph
        RT[retrieve<br/>dense + BM25, RRF top 50] --> RR[rerank<br/>cross-encoder top 8]
        RR -->|score ≥ threshold| GEN[generate<br/>with citations]
        RR -->|low score, first try| RW[rewrite query] --> RT
        RR -->|no chunks| NA[no answer]
    end

    GEN --> E
    NA --> E
```

Dense search finds passages by meaning ("payment deadline" matches "due within 30 days"). BM25 finds exact terms that embeddings handle poorly, such as invoice numbers and company names. Both run in a single Qdrant query and are merged with Reciprocal Rank Fusion before the cross-encoder picks the final eight.

### Workflows

```mermaid
flowchart LR
    D([document id]) --> O{owned by user?}
    O -->|no| NF([404])
    O -->|yes| S[read chunks from Qdrant<br/>in reading order]
    S --> W{workflow}
    W -->|invoice| INV[LLM in JSON mode] --> PV{Pydantic valid?}
    PV -->|yes| J([invoice JSON])
    PV -->|no, first try| FB[send validation error back] --> INV
    PV -->|no, second try| E([502])
    W -->|brief| BR[LLM summary] --> B([3-point brief])
    W -->|compare| CL[split into clauses<br/>and match them] --> CD[word diff in code] --> EX[LLM explains<br/>the changes] --> DF([list of changes])
```

Workflows skip retrieval: they read the document's chunks directly by index. Invoices use the first and last chunks (vendor at the top, totals at the bottom); briefs sample chunks evenly across the document; comparisons read the whole document.

### Engineering notes

- **Document title in search text.** Chunks are embedded and reranked with the file name prepended, so a clause like "99.5% availability" still matches a question about "the 2025 agreement". The stored text stays clean.
- **Self-correcting retrieval.** When the best reranked chunk scores below a threshold, the graph rewrites the query once and searches again before generating.
- **Prompt context grouped by document.** Retrieved passages are grouped per document under its file name and put back in reading order, so the model does not mix facts between two similar contracts.
- **Checked citations.** Contracts are full of clause numbers, and with numbered passages the model cited passage 6 for a fact in clause 6.2. Passages are now labelled with letters, and after the answer is written each citation is compared with the passages of the same document: if another one supports the claim clearly better, the citation moves there. This needs no extra LLM call.
- **Contract changes are found by code, not by the LLM.** Both versions are split into clauses, which are matched by meaning (embeddings) and shared words, so a clause that moved from 6.2 to 7.2 is still compared with the right one. The LLM only explains the differences. If it is out of quota, the changes are still listed, and an explanation with a number that is not in the clause is dropped.
- **Cache invalidation by version.** Cache keys include a per-user version number. Uploading or deleting a document increments it, which makes all old answers unreachable without scanning keys.
- **Redis fails open.** If Redis is unavailable, cache and rate limiting are skipped and requests still succeed; the readiness probe checks only Postgres and Qdrant.
- **Safe migrations with replicas.** Alembic runs on startup under a Postgres advisory lock, so two backend replicas starting together do not migrate at the same time.
- **Models baked into the image.** The embedding and reranker models are downloaded at build time and the container runs with `HF_HUB_OFFLINE=1`, so pods start without network access to Hugging Face.

---

## Tech stack

| Layer | Technology |
|---|---|
| Backend | FastAPI, async SQLAlchemy 2, asyncpg, Alembic, Pydantic v2 |
| AI pipeline | LangGraph, LangChain, Groq (`openai/gpt-oss-120b` for answers and workflows, `openai/gpt-oss-20b` for query rewriting) |
| Retrieval | Qdrant hybrid search (dense + BM25, RRF), `all-MiniLM-L6-v2` embeddings and `ms-marco-MiniLM-L-6-v2` cross-encoder as ONNX models (`fastembed`) |
| Data | PostgreSQL 16 (JSONB for cited sources in chat history), Redis 7 |
| Observability | Langfuse |
| Auth | JWT (`python-jose`), bcrypt |
| Frontend | React 19, Vite, React Router, Bootstrap, `react-markdown` |
| Infrastructure | Docker, Docker Compose, Kubernetes (k3d), Traefik Ingress, nginx, GitHub Actions |

---

## Getting started

**Requirements:** Docker with Docker Compose and a free [Groq API key](https://console.groq.com).

```bash
git clone https://github.com/spasovskibojan/DocuBrain.git
cd DocuBrain
```

Create a `.env` file in the project root:

```env
GROQ_API_KEY=your_key_here
# Signs the login tokens. Generate one: python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY=

# Optional: tracing in Langfuse Cloud
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
```

```bash
docker compose up --build -d
```

| Service | URL |
|---|---|
| App | http://localhost:5173 |
| API docs (Swagger) | http://localhost:8000/docs |
| Qdrant dashboard | http://localhost:6333/dashboard |

The first build takes a few minutes because it installs the dependencies and downloads both models into the image.

To run the whole stack on a local Kubernetes cluster instead, see [docs/deployment.md](docs/deployment.md), which also covers configuration and CI/CD.

---

## Testing

```bash
docker compose exec backend pytest tests/ -v
```

128 tests run against a real PostgreSQL database, with Qdrant and the LLM replaced by fakes, so the suite needs no API keys. They cover auth and rate limiting, upload validation, isolation between users, RAG routing and hybrid search, citation checks, contract comparison, quota handling, hostile PDFs, and the retry logic of the invoice extractor. GitHub Actions runs them with the frontend lint and build on every pull request and every push to `main` or `deploy-render`, then builds and pushes the Docker images on `main`.

---

## Evaluation

The `eval/` folder measures answer quality on a golden set of 33 questions over 7 synthetic business documents (4 invoices, 2 versions of the same service agreement, 1 annual report). The questions cover exact IDs, paraphrases, reasoning, comparisons across documents and 3 questions with no answer in the documents. All questions search across every document, which is harder than choosing one document in the UI.

### Retrieval

`retrieval_eval.py` runs inside the backend container and needs no LLM. A chunk counts as relevant if it comes from the expected document and contains the expected fact. Hit@k is the share of questions with a relevant chunk in the top k; MRR averages 1/rank of the first relevant chunk.

| Strategy | Hit@1 before | Hit@1 after title fix | Hit@3 after | MRR after |
|---|---|---|---|---|
| Dense | 0.50 | 0.80 | 0.93 | 0.88 |
| BM25 | 0.73 | 0.87 | 0.97 | 0.92 |
| Hybrid, before reranking | 0.67 | 0.97 | 1.00 | 0.98 |
| **Hybrid + reranker (used)** | 0.70 | **0.83** | **1.00** | **0.91** |

The first run showed that questions like "What uptime did Summit guarantee in the 2025 agreement?" failed because the chunk with the answer never mentions 2025. Adding the document title to the search text fixed that.

### End-to-end answers

`run_eval.py` uploads the documents as a new user and asks every question through the real API. Deterministic checks look for the expected fact in the answer, the expected document in the sources, citation markers and refusals. RAGAS scores faithfulness and answer accuracy with `qwen/qwen3.8-27b` as the judge, a different model family from the one that writes the answers.

| Metric | Result |
|---|---|
| Expected fact in the answer | 30 / 30 |
| Expected document retrieved | 30 / 30 |
| Answer has citations | 29 / 30 |
| Unanswerable questions refused | 3 / 3 |
| Answerable questions refused | 0 |
| Faithfulness (RAGAS) | 0.86 (29 answers judged) |
| Answer accuracy (RAGAS) | 0.93 |
| Latency p50 / p95 | 8.6 s / 12.1 s |

Measured on 2026-11-13 with 5 passages per answer; the app now sends 8.

What the eval caught:

- **Mixed-up contracts.** Asked about the 2025 notice period, the model answered with the 2026 value, although the right chunk was retrieved. The prompt did not say which file each passage came from, so two near-identical contracts looked the same. Passages are now grouped under their file name.
- **Clause numbers as citations.** On contracts, the model sometimes cited section numbers like `[7.1]` instead of passage numbers. A prompt rule fixed most cases; one cross-document question still sometimes lists its sources in words instead of `[n]`.
- **Citations to the wrong passage.** Counting citation markers hid that 7 of 29 cited answers pointed to a passage without the fact. The eval now checks the cited text itself. Applying the citation check to those same answers leaves 1 of 29. With the new prompt, a full run on the smaller fallback model (`gpt-oss-20b`) had 29 of 30 answers fully supported. The main model has only been re-tested on four of the questions that failed, all correct now; the table above is from before the change.
- **The judge had the same blind spot.** All 4 answers with faithfulness 0 are correct contract answers. The judge received the chunks without file names, so it could not confirm that a clause belongs to "the 2025 agreement". The judge now gets the same document names as the answer model. The Groq daily limit stopped the re-run after 15 answers; all scored 1.0, as they did before. The four zeros have not been re-judged yet, so the table shows the first run.

Answer accuracy is below 1.0 for 7 answers. Six are correct but leave out an extra detail of the reference, such as the 10.1% tax rate next to the tax amount; the seventh adds a difference ($250) that the reference does not state. One cross-document question could not be judged for faithfulness because its prompt exceeds the free-tier request size.

### Contract comparison

`diff_eval.py` makes random known edits in a sample contract (changed numbers and words, reworded, removed and added clauses), lays both versions out differently and compares them. It needs no LLM.

| Clause numbering | Edits | Found | False alarms |
|---|---|---|---|
| 1.1 | 480 | 480 | 0 |
| Article 1, 1.1 | 480 | 480 | 0 |
| No numbers | 480 | 480 | 0 |

This measures finding the changes, not the quality of the AI explanations. The matching thresholds were tuned on the same contract, so expect lower numbers on contracts with an unusual layout.

### Limitations of the evals


- 30 answerable questions over 31 chunks is a small set, so one question moves a score by about 3 points.
- The title fix was designed after seeing the failing questions and measured on the same questions, so the gain is likely smaller on new data.
- The reranker lowers Hit@1 from 0.97 to 0.83 on this small corpus. The right chunk is still always in the top 8 that the model receives (Hit@8 = 1.00). With only 31 chunks the reranker sees all of them, so it should be re-evaluated on a larger document set.
- The sample documents are not included in the repository. To run the eval on your own documents, update `eval/dataset.json` and pass `--docs`.

```bash
# Put your own PDFs in samples/ first, they are not included in the repository
# Retrieval, inside the backend container
docker compose cp eval backend:/tmp/eval
docker compose cp samples backend:/tmp/samples
docker compose exec backend python /tmp/eval/retrieval_eval.py /tmp/samples

# Contract comparison, inside the backend container
docker compose exec backend python /tmp/eval/diff_eval.py

# End-to-end, against the running API (separate environment, see eval/requirements.txt)
python -m venv eval/.venv && eval/.venv/Scripts/pip install -r eval/requirements.txt
GROQ_API_KEY=... eval/.venv/Scripts/python eval/run_eval.py --docs samples --label hybrid
```

---

## Project structure

```
├── backend/
│   ├── app/
│   │   ├── api/          # auth, documents, query, workflows routers
│   │   ├── core/         # config, database, security, Redis client, tracing
│   │   ├── models/       # SQLAlchemy models
│   │   ├── schemas/      # Pydantic schemas
│   │   └── services/     # RAG pipeline, contract diff, embeddings, reranker, Qdrant, PDF parsing
│   ├── alembic/          # database migrations
│   └── tests/
├── frontend/src/
│   ├── pages/
│   ├── components/
│   └── services/         # Axios client with JWT interceptor
├── eval/                 # golden set, retrieval, end-to-end and contract diff evaluation
├── inference/            # model service of the public demo
├── deploy/               # public demo setup
├── k8s/                  # Kubernetes manifests and start/stop scripts
└── docs/
```

---

## Limitations

- Only text-based PDFs are supported; scanned documents are rejected because there is no OCR step, and values typed into fillable form fields are not read.
- To stay within the Groq free-tier limit of 8,000 tokens per minute, invoice extraction and briefs read a sample of chunks from long documents instead of the full text. Typical invoices are short enough to be read in full; summaries of longer documents can miss content, and the page says so when only a part was read. Contract diff lists every change it finds, but in a comparison with many changes some are shown without an AI explanation.
- The citation check compares words and numbers, not meaning, and it never moves a citation to another document.
- CORS is open to all origins by default; the public demo restricts it to the frontend domain with `CORS_ORIGINS`.
