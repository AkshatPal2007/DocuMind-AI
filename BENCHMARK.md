# Benchmark DocuMind

## Offline overlap comparison

From the repository root, activate a Python environment with the project's requirements and install the benchmark's two development-only Node packages. The runner creates a fresh in-memory Postgres index for each overlap setting and uses the production PDF parser, retrieval RPC, evidence assembly and identifier check. It needs no credentials.

```bash
python -m pip install -r requirements.txt
npm install --prefix venv/sql-bench @electric-sql/pglite@0.5.16 @electric-sql/pglite-pgvector@0.0.17
python scripts/benchmark.py --output venv/overlap-report.json
node scripts/eval_retrieval.cjs venv/sql-bench
```

The generated six-page PDF tests a cross-page qualification, a within-page rule and condition, independent distant hits, an explicit distant page reference, a similar product identifier and an unanswerable identifier. Each labeled span must appear on its specified source page. Standard runs compare 0, 60 and 120 characters of overlap and record chunk count, indexed characters, complete-evidence recall, abstention accuracy, and per-query SQL latency. The fixed-vector SQL regressions separately check hybrid ranking, tenant isolation, stale vector writes and spend reservations.

To generate editable inputs and use your own documents:

```bash
python scripts/benchmark_fixture.py venv/bench-corpus
python scripts/benchmark.py --cases venv/bench-corpus/cases.json --overlap 0 60 120 --output venv/my-overlap.json
```

Put your PDFs next to the manifest. Use one record per question and one gold span per required piece of evidence. Case IDs should be unique. An empty `gold` list means the system should abstain. Page numbers start at one. Leave the page null for TXT, DOCX or CSV. To test across files, set `scope` to null and specify `file` on each gold span. By default each query searches its named file. The optional `k` selects the number of independent ranked hits before expansion.

```json
[
  {
    "id": "coverage with exception",
    "file": "manual.pdf",
    "question": "When does the coverage apply?",
    "k": 2,
    "gold": [
      {"page": 2, "text": "effective on delivery"},
      {"page": 15, "text": "except for commercial use"}
    ]
  }
]
```

## Local smoke results

Across 0, 60 and 120 characters of overlap, the included corpus recovered all eight labeled spans on the five answerable questions and abstained on its one missing identifier. The default remains 120 characters. A Windows TestClient run with an 80-page text PDF and four concurrent standard queries sampled a peak of 100.1 MiB across the API test process and its parser children. Database and authentication responses were mocked. Repeat the memory check on the deployed service with your workload.

## Staging API and Render

1. Apply migrations 001–003, deploy the API and frontend, and upload the identical corpus to a dedicated test account. Use semantic indexing for the hybrid experiment. Record the Git revision, model IDs, region, corpus version, and retrieval settings with each report.
2. Set `DOCUMIND_BENCH_TOKEN` locally to that user's short-lived access token. The runner reads it from the environment. Use the deployed API URL ending in `/api`. The live runner queries existing files and consumes normal daily quota.
3. Run standard search, then repeat with `--deep` to measure query embeddings and excerpt selection. Enable model rates and budgets before the deep run. Use the same labeled questions and compare statuses with call counts to identify fallbacks. To compare an older deployment, use its API URL and record its revision separately.

```bash
python scripts/benchmark.py --api https://YOUR-API.onrender.com/api --cases venv/bench-corpus/cases.json --output venv/standard.json
python scripts/benchmark.py --api https://YOUR-API.onrender.com/api --cases venv/bench-corpus/cases.json --deep --output venv/deep.json
```

Live latency measures the complete HTTP request. Reports include page-range and document matches, complete-evidence recall, abstention accuracy, provider calls and reserved microdollars. Missing usage counters are null. Output and thinking token counters may overlap depending on the provider. Reconcile spend against provider billing. Hand-review each verified answer for relevance, missing conditions and contradictions. Treat a retrieved passage list as a search result when scoring answer quality.

For a release decision, use representative documents with repeated headers, multiple columns, broken tables, similar identifiers, distant definitions and negative cases. Record the first request after idle separately, then run the warm corpus repeatedly. During an upload and four simultaneous queries, record peak instance memory from Render Metrics. Targets are below 400 MiB, zero standard-mode provider calls, at least 50% fewer provider calls on your expected traffic mix, and no regression in unsupported answers. Latency from in-memory Postgres and the small synthetic fixture cannot establish those deployment results. [Render free service behavior](https://render.com/docs/free)
