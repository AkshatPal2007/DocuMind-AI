"""Score an annotated corpus offline, or run the same cases against a staging API."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.services.evidence import covers_identifiers, evidence_windows, identifiers
from backend.utils.pdf_parser import parse
from scripts.benchmark_fixture import fixture


def normalized(text):
    return " ".join(text.split()).casefold()


def scored(case, sources, status, ms, calls, reserved, tokens=None):
    hits = []
    for span in case["gold"]:
        def contains(source):
            if source["source"] != span.get("file", case["file"]):
                return False
            page = span.get("page")
            if page is not None:
                first = source.get("page")
                last = source.get("page_end") or first
                if first is None or not first <= page <= last:
                    return False
                # Offline ranges permit stricter page-local scoring.
                if "_spans" in source:
                    text = "".join(source["content"][a:b] for a, b, p in source["_spans"] if p == page)
                    return normalized(span["text"]) in normalized(text)
            return normalized(span["text"]) in normalized(source["content"])
        hits.append(any(contains(source) for source in sources))
    return {"case": case["id"], "evidence_found": sum(hits), "evidence_required": len(hits),
            "complete": all(hits) if hits else None, "status": status,
            "correct_abstention": status == "abstained" and not sources if not hits else None,
            "ms": round(ms, 2), "provider_calls": calls, "reserved_micro_usd": reserved,
            "reported_tokens": tokens}


def offline(args, cases, files, overlap):
    docs = {}
    for name, data in files.items():
        doc = parse(data, Path(name).suffix.lower(), overlap)
        docs[name] = dict(**doc, hash=hashlib.sha256(data).hexdigest(), size=len(data))
    queries = [dict(case, scope=case.get("scope", case["file"]), k=args.k or case.get("k", 6),
                    anchors=sorted(identifiers(case["question"], in_question=True))[:8]) for case in cases]
    proc = subprocess.run(["node", str(ROOT / "scripts/benchmark_db.cjs"), str(args.sql_deps.resolve())],
                          input=json.dumps({"documents": docs, "cases": queries}), text=True,
                          encoding="utf8", stdout=subprocess.PIPE, check=True)
    results = []
    for case, result in zip(cases, json.loads(proc.stdout), strict=True):
        sources = evidence_windows(result["rows"])
        if not covers_identifiers(sources, identifiers(case["question"], in_question=True)):
            sources = []
        rows = [dict(s.model_dump(), _spans=s.page_spans) for s in sources]
        results.append(scored(case, rows, "retrieval_only" if rows else "abstained", result["ms"], 0, 0))
    return {"overlap": overlap, "chunks": sum(len(doc["chunks"]) for doc in docs.values()),
            "indexed_chars": sum(len(c["content"]) for d in docs.values() for c in d["chunks"]), "cases": results}


def live(args, cases):
    results = []
    token = os.environ["DOCUMIND_BENCH_TOKEN"]
    with httpx.Client(base_url=args.api.rstrip("/") + "/", headers={"Authorization": f"Bearer {token}"},
                      timeout=120) as client:
        for case in cases:
            start = perf_counter()
            response = client.post("chat", json={"question": case["question"], "k": args.k or case.get("k", 6),
                "file_name": case.get("scope", case["file"]), "deep": args.deep})
            response.raise_for_status()
            elapsed = (perf_counter() - start) * 1000
            data = response.json()
            meta = data["metadata"]
            results.append(scored(case, data["sources"], meta["status"], elapsed,
                                  meta["embedding_calls"] + meta["generation_calls"], meta.get("reserved_micro_usd"),
                                  {k: meta.get(k) for k in ("input_tokens", "output_tokens", "thinking_tokens")}))
    return {"deep": args.deep, "cases": results}


def summarize(run):
    cases = run["cases"]
    times = sorted(c["ms"] for c in cases)
    answerable = [c for c in cases if c["evidence_required"]]
    negatives = [c for c in cases if not c["evidence_required"]]
    return {"complete_evidence_recall": sum(c["complete"] for c in answerable) / len(answerable) if answerable else None,
            "abstention_accuracy": sum(c["correct_abstention"] for c in negatives) / len(negatives) if negatives else None,
            "p50_ms": times[math.ceil(len(times) * .5) - 1], "p95_ms": times[math.ceil(len(times) * .95) - 1],
            "provider_calls": sum(c["provider_calls"] for c in cases),
            "reserved_micro_usd": (sum(c["reserved_micro_usd"] for c in cases)
                                   if all(c["reserved_micro_usd"] is not None for c in cases) else None)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, help="JSON manifest; local documents are relative to this file")
    parser.add_argument("--sql-deps", type=Path, default=Path("venv/sql-bench"))
    parser.add_argument("--overlap", nargs="+", type=int, default=[0, 60, 120])
    parser.add_argument("--api", help="Staging API base ending in /api; uses already uploaded documents")
    parser.add_argument("--deep", action="store_true", help="Opt in to provider usage on the staging API")
    parser.add_argument("--k", type=int, choices=range(1, 21), help="Override each case's ranked hit count")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.deep and not args.api:
        parser.error("--deep requires --api")
    if args.cases:
        cases = json.loads(args.cases.read_text(encoding="utf8"))
        if not cases:
            parser.error("The manifest needs at least one case.")
        files = {} if args.api else {name: (args.cases.parent / name).read_bytes()
            for name in {c["file"] for c in cases} | {g["file"] for c in cases for g in c["gold"] if "file" in g}}
    else:
        pdf, cases = fixture()
        files = {cases[0]["file"]: pdf}
    runs = [live(args, cases)] if args.api else [offline(args, cases, files, o) for o in args.overlap]
    for run in runs:
        run["summary"] = summarize(run)
    report = json.dumps(runs, indent=2)
    if args.output:
        args.output.write_text(report, encoding="utf8")
    print(report)


if __name__ == "__main__":
    main()
