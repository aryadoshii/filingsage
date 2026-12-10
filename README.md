# FilingSage

**A research site for US companies built entirely from their SEC filings: financials, events, and cited answers traced back to the exact filing text.**

Point it at a list of tickers. It discovers every new 10-K, 10-Q, and 8-K from SEC EDGAR, parses them into sections, embeds them into a hybrid vector store, and answers natural-language questions with claims mapped to their source. When the filings don't support an answer, it says so instead of guessing.

**Status:** Weeks 1–2 complete and verified end-to-end in production. The full pipeline — discovery → fetch → parse → chunk → embed → hybrid retrieval → rerank → cited generation — runs against real EDGAR data. The whole system now runs locally on a single `docker compose up` (the hosted deployment is paused; see [decision #30](docs/decisions.md)). Weeks 3+ (agent orchestration, email briefs, auth, frontend) are roadmap.

---

## What actually works right now

| Capability | Status |
| --- | --- |
| SEC EDGAR ingestion (10-K / 10-Q / 8-K), idempotent, one SEC rate limit shared by every process | ✅ Shipped |
| Automated scheduled ingestion — Celery beat, every 2h | ✅ Shipped |
| Full stack on one `docker compose up` — API, worker, scheduler, Postgres, Redis, Qdrant | ✅ Shipped |
| Bronze → silver → gold medallion pipeline | ✅ Shipped |
| Section-aware parsing across all three form types, with page headers, footers and numbers stripped | ✅ Shipped |
| Earnings press releases (8-K Exhibit 99.1) downloaded, searchable and cited with a link to the exhibit | ✅ Shipped |
| Hybrid vector search — BGE-small dense + BM25 sparse, RRF-fused | ✅ Shipped |
| Cross-encoder reranking, top-40 → top-8 | ✅ Shipped |
| Cited Q&A — each claim mapped to the chunks supporting it | ✅ Shipped |
| "Never bluff" gate — insufficient evidence returns with **zero** LLM calls | ✅ Shipped |
| Public `POST /qa` endpoint with Redis-backed rate limiting | ✅ Shipped |
| Failure handling — bounded retries with backoff, `*.failed` events, a reconciler for stuck filings, `recover-stale` | ✅ Shipped |
| Readiness probe (`/readyz`) and pipeline health on the dashboard (last EDGAR check, needs-attention list) | ✅ Shipped |
| NLI claim verification | 🗺️ Roadmap |
| Confidence gate + retrieval retry | 🗺️ Roadmap |
| LangGraph agent orchestration | 🗺️ Roadmap |
| Email briefs on new filings | 🗺️ Roadmap |
| JWT auth + per-user quotas | 🗺️ Roadmap |
| Company research pages — key stats, quarterly/annual financials from XBRL, margins, 8-K events timeline, CSV export | ✅ Shipped |
| Financial data-quality notes, `audit-financials` source audit, golden tests on real Apple/JPMorgan/Alphabet filings | ✅ Shipped |
| Web dashboard — companies overview, ask with highlighted sources, track companies, live pipeline view | ✅ Shipped (Streamlit) |
| Questions scoped automatically to the company they name | ✅ Shipped |
| Questions about the latest results search the last 6 months of filings first | ✅ Shipped |
| One-command start (`make up`) | ✅ Shipped |
| AI brief per filing + PDF report | 🗺️ Roadmap (next) |
| Watchlists, login, email alerts | 🗺️ Roadmap |
| Compare companies; what changed vs. the last filing | 🗺️ Roadmap |
| Production web frontend (Next.js) | 🗺️ Roadmap |

**Scale so far:** ~1,000 filings discovered across a 10-ticker watchlist · 519 tests.

---

## A real answer, end to end

```bash
curl -X POST https://filingsage-api.fly.dev/qa \
  -H "Content-Type: application/json" \
  -d '{"question": "What are Apple'\''s main competitive risks?", "ticker": "AAPL"}'
```

```json
{
  "answer": "Apple's competitive risks stem from several sources. First, the company faces aggressive price competition and very low-cost business models from rivals, which puts downward pressure on its gross margins. Second, the markets for its products and services are characterized by rapid technological change, short product life cycles, and frequent new-product introductions...",
  "claims": [
    {
      "text": "Aggressive price competition and low-cost structures of rivals create downward pressure on Apple's gross margins.",
      "chunk_ids": [2582, 2706, 1550, 1417]
    },
    {
      "text": "Competitors often imitate Apple's products and may infringe on its patents, trademarks and copyrights.",
      "chunk_ids": [2582, 2706, 1550, 1417]
    }
  ],
  "confidence": "high",
  "insufficient_evidence": false,
  "answer_status": "answered"
}
```

Every `chunk_id` resolves back to a specific filing, form type, filing date, and section. Ask it something the corpus can't support and it returns `insufficient_evidence: true` — without calling an LLM at all. `answer_status` is `answered`, `insufficient_evidence`, or `model_unavailable` (no language model replied within `LLM_TIMEOUT_SECONDS`, default 30; the filings were not judged either way).

> **Note on the live demo:** the deployment is real and was verified end-to-end in production. The hosted API is currently paused to avoid running costs on a personal project; the same code runs fully on localhost (below), with Postgres, Redis and Qdrant as local containers instead of managed services.

---

## Architecture

```mermaid
flowchart TB
    subgraph ingest["Ingestion — Celery worker"]
        BEAT["Celery beat<br/>every 2h"] --> DISC["ingest_watchlist<br/>EDGAR discovery"]
        API1["POST /internal/ingest<br/>manual trigger"] --> DISC
        DISC --> FETCH["fetch_filing<br/>rate-limited, idempotent"]
        FETCH --> PARSE["parse_filing<br/>section detection + DQ"]
        PARSE --> EMBED["chunk_and_embed<br/>batched, memory-capped"]
    end

    subgraph storage["Storage"]
        BRONZE[("Bronze<br/>raw HTML")]
        SILVER[("Silver<br/>sectioned Parquet")]
        PG[("Postgres<br/>state + event log")]
        QD[("Qdrant<br/>dense + sparse vectors")]
    end

    subgraph serve["Serving — FastAPI"]
        QA["POST /qa"] --> RET["Hybrid retrieval<br/>RRF fusion, top-40"]
        RET --> GATE{"Score floor<br/>met?"}
        GATE -->|no| INSUF["insufficient evidence<br/>0 LLM calls"]
        GATE -->|yes| RERANK["Cross-encoder rerank<br/>top-40 → top-8"]
        RERANK --> GEN["Groq → Gemini fallback<br/>structured claims"]
        GEN --> CITE["Citation resolution<br/>chunk_id → filing/section"]
    end

    FETCH --> BRONZE
    PARSE --> SILVER
    EMBED --> QD
    DISC & FETCH & PARSE & EMBED --> PG
    RET --> QD
    CITE --> PG
```

**Design commitments worth naming:**

- **Bronze is a cache, not a system of record.** EDGAR is the source of truth; every derived artifact is rebuildable. This turned a destroyed production volume from a disaster into a one-command recovery.
- **Every state change emits an event in the same transaction** — a transactional outbox, so the audit log can never disagree with the database.
- **Every pipeline step is idempotent**, keyed by accession number, so at-least-once delivery is safe by construction.
- **Failures fail closed.** A Qdrant outage mid-embed leaves a filing un-advanced and retryable, never half-embedded and marked done.

---

## The retrieval pipeline

| Stage | What it does | Why |
| --- | --- | --- |
| **Chunking** | 384-token windows, 64-token overlap, snapped to word boundaries | Sized *under* BGE-small's 512 ceiling on purpose — leaves room for special tokens, and tighter spans embed more precisely. Boundaries use the same tokenizer the embedder uses. |
| **Dense embedding** | BGE-small-en-v1.5 (ONNX via FastEmbed) | Semantic similarity — "revenue declined" matches "sales fell" with no shared words. |
| **Sparse embedding** | BM25-family, IDF modifier enabled | Filings are full of terms that must match *exactly*: ticker symbols, dollar figures, defined terms like "Material Adverse Effect." Pure semantic search drifts on these. |
| **Fusion** | Qdrant-native Reciprocal Rank Fusion, top-40 | Dense and sparse scores aren't on a comparable scale. RRF fuses by *rank position*, sidestepping normalization entirely. |
| **Filtering** | Payload filters on ticker / form type / filing date | Applied per-prefetch — a top-level filter is silently ignored on a fusion query. |
| **Reranking** | MS MARCO MiniLM cross-encoder, top-40 → top-8 | Scores the (query, chunk) pair directly rather than inferring relevance from two independent retrieval signals. |
| **Generation** | Groq primary, Gemini fallback, Pydantic-validated output | Structured `answer + claims[]`, each claim carrying the chunk IDs it rests on. |
| **Grounding** | Hallucinated citations dropped before display | If the model cites a chunk it was never shown, that citation is stripped. |

---

## Stack

| Layer | Choice |
| --- | --- |
| Dashboard | Streamlit (HTTP client of the API) |
| API | FastAPI · Uvicorn |
| Async pipeline | Celery (worker + beat) · Redis |
| Database | Postgres 16 · SQLAlchemy · Alembic |
| Vector store | Qdrant (hybrid: named dense + sparse vectors) |
| Analytics | DuckDB over silver Parquet |
| Models | FastEmbed / ONNX — BGE-small, BM25, MS MARCO MiniLM cross-encoder |
| LLM | Groq (primary) → Gemini (fallback) |
| Parsing | selectolax (Lexbor) · PyArrow |
| Run / deploy | Docker Compose (localhost) · Fly.io + Neon + Upstash + Qdrant Cloud (hosted, paused) |
| Tests | pytest · testcontainers |

---

## Running locally

Everything runs on your machine; the only network calls are to SEC EDGAR (public) and the free Groq/Gemini APIs. You need Docker Desktop.

```bash
git clone https://github.com/aryadoshii/filingsage
cd filingsage
make up
```

The first `make up` creates `.env` and stops so you can set `SEC_CONTACT_EMAIL` (the SEC requires a real contact) and a free `GROQ_API_KEY` and/or `GEMINI_API_KEY`. Run `make up` again: it starts Docker if needed, builds and starts every service, loads new filings and financials, and opens the dashboard at <http://localhost:8501>. The first build downloads the AI models and takes a while; later starts are quick.

`make down` stops everything (data is kept). `make logs`, `make ps` and `make test` do what they say.

**In the dashboard:** the Companies page shows every tracked company with its headline numbers, a revenue sparkline and a feed of the newest filings, and a search that jumps to any company; each company's research page has key stats, revenue/income/margin charts, a full financial statement (downloadable as CSV), an 8-K events timeline, its filings, and Q&A limited to that company. Ask shows what it is doing while it works, gives each answer as numbered source chips, and offers the answer as Markdown to copy or download. Track new companies on the Filings page; watch ingestion live on the Pipeline page.

Screenshots at 1440 px and 390 px wide are in [`docs/screenshots/`](docs/screenshots/): [companies](docs/screenshots/companies-1440.png), [a company page](docs/screenshots/company-overview-1440.png), [financials](docs/screenshots/company-financials-1440.png), [an answer with sources](docs/screenshots/ask-answer-1440.png), [filings](docs/screenshots/filings-1440.png) and [pipeline](docs/screenshots/pipeline-1440.png).

**Or from the terminal** — the CLI runs inside the API container, so nothing needs installing on the host:

```bash
docker compose exec api python -m filingsage.cli ingest AAPL --limit 5
docker compose logs -f worker      # watch it discover → fetch → parse → embed
docker compose exec api python -m filingsage.cli search "risks related to competition" --ticker AAPL --limit 5
docker compose exec api python -m filingsage.cli ask "What are Apple's main competitive risks?" --ticker AAPL

curl -s localhost:8000/qa -H "Content-Type: application/json" \
  -d '{"question": "What are Apple'\''s main competitive risks?", "ticker": "AAPL"}'
```

Beat re-runs ingestion for the default 10-ticker universe every two hours on its own. Qdrant's dashboard is at <http://localhost:6333/dashboard>.

**Health and recovery:**

```bash
curl -s localhost:8000/readyz      # Postgres / Redis / Qdrant: 200 when all answer, 503 naming what's down
docker compose exec api python -m filingsage.cli reconcile    # re-queue stuck filings now (beat does it every 30 min)
docker compose exec api python -m filingsage.cli audit-financials GOOGL   # every figure with its XBRL tag and source filing
docker compose exec worker python -m filingsage.cli rebuild --all --dry-run   # re-derive text and vectors after a parser change
docker compose exec worker python -m filingsage.cli audit-coverage   # share of each 10-K/10-Q that is searchable, and where
docker compose exec worker python -m filingsage.cli backfill-exhibits   # press releases for 8-Ks already held, then:
docker compose exec worker python -m filingsage.cli rebuild --all --with-exhibit
python scripts/check_example_questions.py          # does every example question on the dashboard still get answered?
docker compose exec worker python -m filingsage.cli recover-stale --dry-run   # after data loss: rebuild from EDGAR
docker compose exec worker python -m filingsage.cli recover-stale
```

Postgres, Redis, Qdrant and the API listen on `127.0.0.1` only; the dashboard (8501) is reachable from your LAN.

**Tests** (host-side, Python 3.12):

```bash
make test           # builds .venv from the same lock files as the images; integration tests need Docker running
make lint
make lock           # upgrade dependencies, then review the diff and re-run make test && make up
```

---

## Notable technical decisions

Every non-obvious choice here is documented with its reasoning, the alternative rejected, and the threshold at which it'd be revisited. A few of the more interesting ones:

- **DuckDB + Parquet over Spark/Iceberg** — data volume is single-digit GB. A distributed engine solves a problem this project doesn't have.
- **FastEmbed/ONNX over a PyTorch stack** — the original plan assumed a 24GB VM that never materialized. ONNX models fit a 1GB box where PyTorch wouldn't.
- **Hand-rolled rate limiter over `tenacity`** — ~25 lines, fully explainable, with SEC-specific behavior (403 as throttle signal, `Retry-After` honored, jitter).
- **Both spec-named models were swapped after verification, not assumption** — Groq's `llama-3.3-70b-versatile` had been deprecated; `bge-reranker-base` measured at ~2GB to load, over twice the available budget. Both replacements were checked against real docs and real memory numbers first.
- **Measured before fixing, and the intuitive fix was wrong** — an OOM looked like "two models resident at once." Measuring showed the sparse model costs 0.2MB; FastEmbed's BM25 isn't a neural model at all. The obvious fix would have saved nothing.
- **One SEC budget for every process, as a sliding window** — each worker process had its own 8 req/s limiter, so two together could exceed SEC's 10 req/s. The shared limiter lives in Redis; a per-second counter was rejected because it lets a full budget through on each side of a second boundary — 2 × 8 = 16 requests within a fraction of a second.
- **A rate limiter that didn't limit anything** — forging `X-Forwarded-For` against the live deployment showed Fly *prepends* rather than replaces, making the limit bypassable by anyone setting a header. `Fly-Client-IP` proved unspoofable under the same test.

📄 **[Full decision log →](docs/decisions.md)** — all 48 entries, including the production incidents and what they cost to learn.

---

## Honesty

Roadmap features are labeled roadmap — here and in interviews. Every measurement quoted in this repo was taken with the method named alongside it, and several of those measurements overturned the hypothesis that prompted them; those reversals are recorded rather than quietly dropped.

---

*Built by [Arya Doshi](https://github.com/aryadoshii). Full design document: [`docs/filingsage-spec.md`](docs/filingsage-spec.md).*
