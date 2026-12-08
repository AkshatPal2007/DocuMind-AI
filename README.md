# DocuMind AI

DocuMind is a multi-tenant document Q&A application that returns cited excerpts from a user's documents. It combines PostgreSQL full-text search with pgvector similarity search to handle exact terms and paraphrases. The model selects ranges of source sentences or table rows, and the API renders the indexed text with document names and PDF page numbers.

[Architecture and audit](ARCHITECTURE.md) · [Original project walkthrough](https://youtu.be/hUuXzAPu3aU)

## How it works

1. Uploads create a keyword index immediately. PDF, TXT, DOCX and CSV parsing runs in a bounded subprocess. Chunks retain up to 120 characters of overlap and their offsets within the normalized page. Choose **Add semantic search** during upload or re-upload the same file with that option to add vectors.
2. PostgreSQL ranks independent hits across the full authorized scope, including distant passages and comparison identifiers. In the same query it expands the three highest-ranked hits with adjacent chunks and a bounded explicit page reference. Existing indexes gain this expansion immediately.
3. The API gives ranked hits first use of a 12,000-character context budget. It removes overlaps using exact offsets and joins clear prose continuations across consecutive PDF pages. Ambiguous boundaries and distant evidence appear as separate citations. Re-upload an old document once to add exact offsets.
4. Standard chat returns **Retrieved passages** with zero model calls, even when provider keys are configured. **Deeper search** can make one query embedding call for a matching vector index and one evidence-selection call. A cached embedding saves the first call. The API verifies the selector's ranges and reports the pages containing each excerpt. An unavailable model or exhausted spend budget leaves keyword passages accessible.

The grounding check establishes excerpt provenance. Relevance and completeness depend on retrieval and selection, and the quoted documents may contain inaccurate information.

## Run locally

1. Create a Supabase project. In the SQL Editor, apply [001_hybrid_rag.sql](migrations/001_hybrid_rag.sql), [002_evidence_retrieval.sql](migrations/002_evidence_retrieval.sql), and [003_evidence_windows.sql](migrations/003_evidence_windows.sql) in order. Apply only pending migrations.
2. Copy [.env.example](.env.example) to `.env`. Set the Supabase URL, publishable key (or legacy anon key), and secret key (or legacy service-role key). Provider keys and a positive model budget are optional.
3. Copy [frontend/.env.example](frontend/.env.example) to `frontend/.env` and set the public Supabase URL and key.

Use Python 3.13 and Node.js 22.22 or compatible versions supported by the lockfile.

```bash
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

In another terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open `http://localhost:3000`. Use `http://localhost:8000/docs` to explore the API and `/healthz` to check liveness. Alternatively, run `docker compose up --build` from the project root using the same root environment file, then open `http://localhost`.

## Deploy on Render

1. In your Supabase project's SQL Editor, apply [001_hybrid_rag.sql](migrations/001_hybrid_rag.sql), [002_evidence_retrieval.sql](migrations/002_evidence_retrieval.sql), and [003_evidence_windows.sql](migrations/003_evidence_windows.sql) in order. For an existing DocuMind database, apply only migrations you have yet to run. Copy the project URL, publishable key, and secret key from Supabase. Standard search needs only Supabase. [Supabase API keys](https://supabase.com/docs/guides/api/api-keys) · [Gemini API keys](https://ai.google.dev/gemini-api/docs/api-key)
2. In Render, choose **New → Blueprint**, connect `AkshatPal2007/DocuMind-AI`, and select the branch containing migration 003 (this release is on `codex/evidence-windows`, or use `main` after merging). Use the root [render.yaml](render.yaml). It creates `documind-api` as a Free web service and `documind-web` as a static site. Enter the values below during Blueprint setup. [Render Blueprints](https://render.com/docs/infrastructure-as-code)

| Service | Environment variable | Value |
| --- | --- | --- |
| `documind-api` | `SUPABASE_URL` | Supabase project URL, such as `https://<project-ref>.supabase.co` |
| `documind-api` | `SUPABASE_PUBLISHABLE_KEY` | Supabase publishable key or legacy anon key |
| `documind-api` | `SUPABASE_KEY` | Supabase secret key or legacy service-role key |
| `documind-api` | `GEMINI_API_KEY` | Optional server-side key for semantic indexing and Gemini selection |
| `documind-api` | `CORS_ORIGINS` | Frontend origin, for example `https://documind-web.onrender.com` |
| `documind-web` | `VITE_SUPABASE_URL` | Same Supabase project URL |
| `documind-web` | `VITE_SUPABASE_ANON_KEY` | Same Supabase publishable key |
| `documind-web` | `VITE_API_BASE` | Public API URL ending in `/api`, for example `https://documind-api.onrender.com/api` |

3. After Render assigns the public URLs, check `CORS_ORIGINS` and `VITE_API_BASE` against them. Update and deploy the affected service if its URL changed. The frontend reads `VITE_*` variables at build time, so a frontend environment change requires a new build. Keep the Supabase secret key and Gemini key on `documind-api`.
4. In Supabase, open **Authentication → URL Configuration** and set **Site URL** to the frontend's public URL. For a private smoke test, use a confirmed test account. For public sign-ups with email confirmation, configure custom SMTP. [Supabase redirects](https://supabase.com/docs/guides/auth/redirect-urls) · [Supabase SMTP](https://supabase.com/docs/guides/auth/auth-smtp)
5. Open the API's `/healthz` endpoint and check for `{"status":"ok"}`. Sign in on the frontend and upload a TXT file containing `The ZX-201 warranty lasts two years.` Ask about the ZX-201 warranty and check for the cited sentence. Ask about ZX-999 and check that DocuMind abstains. Redeploy the API and confirm the indexed document is still available.

Render Free provides 512 MB RAM and 0.1 CPU and wakes after idle spin-down. The $7/month 0.5 CPU plan keeps the API warm with the same memory limit. Supabase Free and model providers have their own quotas. Use public or synthetic demo documents when using free inference services. [Render compute plans](https://render.com/docs/compute-plans) · [Render free limits](https://render.com/docs/free) · [Render pricing](https://render.com/pricing) · [Supabase pricing](https://supabase.com/pricing) · [Gemini terms](https://ai.google.dev/gemini-api/terms)

### Demo limits

- 5 MiB per upload, 80 PDF pages, and up to 100 passages per document. PDFs need an extractable text layer.
- 20 indexed documents per user and 200 across the demo. Uploads store text and citation metadata. Keep your original files separately.
- Daily limits default to 30 queries and five indexing attempts per user, and 150 queries and 20 indexing attempts globally. Tune the four quota variables to match the provider limits for your account.
- Backend credentials stay server-side. Reads use the signed-in user's access token and Supabase row-level security. Service credentials are used for quota reservations and scoped writes.

### Model spend limits

The public defaults are zero. To enable model calls, set both daily UTC budgets on the API. For example, `SPEND_USER_MICRO_USD=100000` permits up to $0.10 in reservations per user and `SPEND_GLOBAL_MICRO_USD=500000` permits $0.50 across the service. Set `MAX_INPUT_USD_PER_MTOK` and `MAX_OUTPUT_USD_PER_MTOK` to positive whole-dollar ceilings at or above the highest per-million-token prices of every enabled model, including reasoning. Update the ceilings when provider pricing changes. Set a provider-side billing limit where available.

Before every outgoing model request, including each upload batch, Postgres atomically reserves against both limits. Reservations use serialized input bytes plus framing and the request's output cap. Failed attempts retain their reservation until the UTC day rolls over. The ledger bounds estimated spend through this app at your configured rates. Compare it with provider billing for actual charges. Response metadata exposes call counts, reserved microdollars and any reported token counts.

### Upgrading an existing instance

Back up the original source files and Chroma data before switching deployments. The migration creates new tables and leaves the old `files` table in place. Re-upload documents from known-owner originals to populate the new index. Use the semantic checkbox on re-upload to add vectors.

Existing pgvector indexes work with migration 002. To compare newer models, select Gemini 3.5 Flash-Lite in the UI or set `DEFAULT_MODEL_ID=gemini/gemini-3.5-flash-lite`. To evaluate Gemini Embedding 2, set `EMBEDDING_MODEL=gemini-embedding-2` and re-upload the test documents with semantic indexing enabled. The API uses lexical search for documents with vectors from a different model. [Gemini embeddings](https://ai.google.dev/gemini-api/docs/embeddings) · [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)

## Verification

```bash
python -m unittest discover -s tests -v
cd frontend
npm run build
```

Run the [benchmark guide](BENCHMARK.md) for an offline overlap comparison and a staged Render run. The [architecture review](ARCHITECTURE.md) describes the implementation and deployment targets.

Built by [Akshat Pal](https://github.com/AkshatPal2007).
