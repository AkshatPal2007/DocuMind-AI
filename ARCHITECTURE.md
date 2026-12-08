# DocuMind on Render

## Original architecture audit

| Original path | Effect |
| --- | --- |
| Importing the FastAPI app initializes BGE and Chroma. The dependency list includes PyTorch, CUDA wheels, and LangChain. | A cold boot loads the ML stack before the API can serve a request. |
| `hybrid_search.py` calls only Chroma similarity search. | Exact terms, identifiers, and figures have no dedicated lexical retrieval path. |
| The main chat path always generates, critiques, and rewrites. With the default attempt limit it can make five generation calls. | Repeated context consumes quota and adds serial latency. |
| Malformed critique JSON is accepted. The graph still summarizes after a rejected final attempt, and the summary receives no source text. | A negative or failed check cannot reliably prevent an unsupported final answer. |
| Uploads share a directory keyed by filename. Chroma, uploads, and file metadata are written independently. Listing deletes metadata if the disk file disappears. | Same-name uploads can collide across users, and an ephemeral restart can erase the searchable workspace. |
| Async handlers call synchronous parsing, database, and model code. The UI estimates stage timings with timers. | Slow work blocks unrelated requests and the displayed timings cannot establish latency. |

## Service design

```mermaid
flowchart LR
    Browser["React static site"] --> API["FastAPI on one Render web instance"]
    Browser --> Auth["Supabase Auth"]
    API -->|Upload| Parse["Bounded text extraction and chunking"]
    Parse -->|Optional budgeted batch embeddings| Embed["Hosted text embeddings"]
    Parse -->|Atomic document and chunk write| DB["Supabase Postgres"]
    API -->|Optional budgeted question embedding| Embed
    API -->|Scoped search RPC| DB
    DB --> FTS["Postgres full-text ranking"]
    DB --> Vector["pgvector similarity"]
    FTS --> Fusion["Reciprocal rank fusion"]
    Vector --> Fusion
    Fusion --> Context["Ranked hits, neighbors and explicit page references"]
    Context -->|Standard search| Browser
    Context --> Select["Optional model selects source ranges"]
    Select --> Gate["Server checks ranges and renders exact excerpts"]
    Gate --> Browser
```

- Keep React, FastAPI, and Supabase Auth. Serve React as a static site so that opening the portfolio and landing page does not depend on the API waking up. Give the API one worker, an independent health endpoint, and no local model or durable filesystem dependency.
- Persist document metadata, chunk text, page numbers, and vectors together in Supabase. Full-text and vector retrieval each rank candidates within the same authenticated user and optional document scope. Fuse the rankings in one SQL function. Begin with exact vector search over bounded tenant corpora and benchmark before adding an approximate index.
- Make the model a passage selector. It returns contiguous ranges of numbered evidence units from the current request. The server renders exact stored text and checks that recognized identifiers occur in the cited ranges or their filenames. Exact provenance is enforceable. Evidence relevance, completeness, and source truth require evaluation.
- Use batched document embeddings and a bounded in-memory cache for repeat question embeddings. One uncached hybrid answer uses at most one question-embedding call and one generation call. Empty retrieval skips generation. Provider trouble can leave lexical search available. Cap file size, parsed text, chunks, prompt size, parallel expensive work, and daily provider work.
- Verify asymmetric Supabase access tokens against cached public keys. Read documents and search with the user's token so Postgres applies row-level security. Reserve quota and write indexed documents through server-only operations.
- Keep the existing upload, file listing/deletion, query, and chat routes through cutover. Newly indexed documents are durable across Render restarts. The current UI has no original-file download, so the new index retains text and citation metadata without storing original binaries.

The parser stores offsets relative to each normalized page. The API de-duplicates overlapping ranges and cites the pages touched by the selected text. For older records with no offsets, adjacent passages remain separately attributable. A bounded SQL term search and independent seed ranking preserve distant evidence. Explicit references such as “page 6” resolve within the same owner and document, using physical PDF page numbers. Complex tables, printed page labels, OCR and implicit references without shared terms remain evaluation cases.

Keyword search is the default. Upload enrichment commits lexical text first and attaches vectors only to the matching document version. Spend reservations use the existing daily usage table and serialize user and global checks in one transaction. See the [budget settings](README.md#model-spend-limits) and [benchmark protocol](BENCHMARK.md).

## Cutover and acceptance

1. Add a Supabase migration for the new index and daily quotas. It leaves the legacy `files` table available during rollout. Back up legacy files and Chroma before retiring the old deployment. Re-upload known-owner source files to rebuild the index. The previous shared directory cannot prove ownership of an overwritten same-name file.
2. Exercise the API and UI together with PDF, TXT, CSV, and DOCX. Verify cross-account isolation, duplicate uploads, deletion, restart durability, and provider failure. Use structured API timings and call counts.
3. Evaluate exact-term questions, paraphrases, multi-document questions, no-answer cases, and document prompt injection. Compare lexical-only and fused retrieval on recall@k, then measure unsupported answer rate, abstention accuracy, and evidence relevance.
4. Deploy a staging API on Render Free and capture warm p50/p95, cold wake time, and peak RSS during concurrent chat and upload. The initial memory acceptance target is below 400 MiB peak on a 512 MB instance. Treat latency and quality improvements as measured results only after this run.

## Local verification

On Windows, importing the API took approximately 0.75 seconds and used 59 MiB RSS in one fresh process. The import loaded no PyTorch, Transformers, LangChain, Chroma, or PDFium modules. The pgvector migration passed checks for lexical and semantic ranking, document scope, row-level security, daily quotas, duplicate uploads, transactional rollback, and cascading deletion in a local PostgreSQL WASM instance. Live provider quality and Render resource usage require the staging checks above.

## Retrieval and grounding review

| Finding | Decision |
| --- | --- |
| Citation provenance and evidence support are distinct evaluation dimensions. [ALCE](https://aclanthology.org/2023.emnlp-main.398/) · [RAGChecker](https://arxiv.org/abs/2408.08067) · [Evidence-Force Calibration preprint](https://arxiv.org/abs/2605.28044) | Verify exact excerpt boundaries and require coverage for recognized product-style identifiers. Keep a separate check for whether the excerpts answer the question in the staging evaluation. |
| Long prompts can make relevant text harder for a model to use. Contextual retrieval can help passages that lose their document context during chunking. [Lost in the Middle](https://aclanthology.org/2024.tacl-1.9/) · [Anthropic contextual retrieval experiments](https://www.anthropic.com/research/contextual-retrieval) | Bound the number of evidence units per passage, remove identical same-page candidates, and pass the filename as embedding context with Embedding 2. Indexing still uses batched embedding calls without per-chunk generated context. |
| A managed reranker can score query–passage relevance and adds another remote call. Voyage offers hosted reranking with an initial token allowance. [Voyage reranker API](https://docs.voyageai.com/docs/reranker) · [Voyage pricing](https://docs.voyageai.com/docs/pricing) | Keep ranking in Postgres for the free deployment. Compare a managed reranker only if the staging evaluation finds a relevance gap that justifies the latency and quota cost. |
| Gemini Embedding 2 and Gemini 3.5 Flash-Lite offer free-tier access subject to provider quotas. Embedding 2 uses task instructions and a different vector space from Embedding 001. [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Gemini embedding guide](https://ai.google.dev/gemini-api/docs/embeddings) | Expose both as options and keep the existing defaults until a live comparison. Each search uses a single embedding model. Documents with older vectors remain searchable by keyword while re-indexing. |
| Groq retired the two previously listed Llama IDs on its free and developer tiers. Its GPT-OSS replacements support strict structured output. [Groq deprecations](https://console.groq.com/docs/deprecations) · [Groq structured outputs](https://console.groq.com/docs/structured-outputs) | Use GPT-OSS 20B and 120B on Groq with a closed evidence schema. Resolve older model IDs to their replacements for existing API clients. |

Migration 002 adds identifier-aware ranking, duplicate removal, and a query preflight that shares the existing quota round trip. On six synthetic retrieval cases with fixed vectors, the revised SQL returned **7 of 7** expected passages within the requested top-k, up from **4 of 7** with migration 001. The cases cover similar model numbers, identifiers in filenames, comparisons across documents, semantic-only matches, and document scoping. They exercise the ranker with synthetic data. Live embedding relevance, model abstention, prompt-injection resistance, and Render latency remain staging measurements.

Reproduce the SQL comparison with Node.js and a temporary PGlite installation. This uses an in-memory database and synthetic documents.

```bash
npm install --prefix /tmp/documind-eval @electric-sql/pglite@0.5.16 @electric-sql/pglite-pgvector@0.0.17
node scripts/eval_retrieval.cjs /tmp/documind-eval
```

Render Free has 0.1 CPU and 512 MB RAM. Its filesystem is ephemeral and it spins down after 15 idle minutes. The $7/month 0.5 CPU plan provides the same memory budget and removes the idle spin-down. Supabase Free may pause after inactivity. Provider quota and data terms apply separately from hosting. Use public or synthetic documents for the portfolio demo under free inference terms. [Render compute plans](https://render.com/docs/compute-plans) · [Render Free limits](https://render.com/docs/free) · [Render pricing](https://render.com/pricing) · [Supabase pricing](https://supabase.com/pricing) · [Gemini API terms](https://ai.google.dev/gemini-api/terms)
