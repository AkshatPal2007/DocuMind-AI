import io
import json
import unittest
import zipfile
from unittest.mock import patch

import httpx
import jwt
from fastapi.testclient import TestClient

from backend.core.config import EMBEDDING_DIMENSIONS, settings
from backend.core.limits import MAX_UPLOAD_BYTES
from backend.main import app
from backend.schemas.response import SourceChunk
from backend.services.evidence import MAX_UNITS_PER_PASSAGE, covers_identifiers, identifiers, passage_parts

USER_ID = "00000000-0000-4000-8000-000000000001"
DOCUMENT_ID = "00000000-0000-4000-8000-000000000002"
SOURCE = {"content": "The ZX-200 has a four-year warranty.", "source": "manual.pdf", "page": 3, "score": 0.03}
FIRST_UNIT = '{"excerpts":[{"source_id":1,"start":1,"end":1}]}'


class RagApiTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(
            settings,
            SUPABASE_URL="https://database.example",
            SUPABASE_PUBLISHABLE_KEY="public-key",
            SUPABASE_KEY="sb_secret_test",
            GEMINI_API_KEY="provider-key",
            EMBEDDING_MODEL="gemini-embedding-001",
            GROQ_API_KEY="",
            NVIDIA_API_KEY="",
            SPEND_USER_MICRO_USD=100_000, SPEND_GLOBAL_MICRO_USD=500_000,
            MAX_INPUT_USD_PER_MTOK=2, MAX_OUTPUT_USD_PER_MTOK=10,
        ))
        self.api = self.enterContext(TestClient(app))
        self.outbound = httpx.AsyncClient(transport=httpx.MockTransport(self.handle_outbound))
        self.addCleanup(self.api.portal.call, self.outbound.aclose)
        for service in (app.state.auth, app.state.store, app.state.provider):
            service.client = self.outbound
        token = jwt.encode({}, "a-test-signing-secret-used-for-unit-tests", algorithm="HS256")
        self.headers = {"Authorization": f"Bearer {token}"}
        self.calls = []
        self.sources = [SOURCE]
        self.selection = FIRST_UNIT
        self.existing = None
        self.spend = True
        self.budget = True
        self.generation_failure = False
        self.embedding_failure = False
        self.has_documents = True
        self.has_embeddings = True

    def handle_outbound(self, request):
        operation = request.url.path.rsplit("/", 1)[-1]
        data = json.loads(request.content) if request.content else {}
        self.calls.append((operation, data))
        if operation == "user":
            self.assertEqual(request.headers["apikey"], "public-key")
            self.assertEqual(request.headers["Authorization"], self.headers["Authorization"])
            return httpx.Response(200, json={"id": USER_ID})
        if operation == "rag_reserve_spend":
            self.assertGreater(data["p_amount"], 0)
            return httpx.Response(200, json=self.spend)
        if operation == "rag_attach_embeddings":
            self.existing["embedding_model"] = data["p_model"]
            return httpx.Response(200, json=True)
        if operation == "rag_take_budget":
            self.assertEqual(data["p_user_id"], USER_ID)
            self.assertEqual(request.headers["apikey"], "sb_secret_test")
            return httpx.Response(200, json=self.budget)
        if operation == "rag_prepare_query":
            self.assertEqual(data["p_user_id"], USER_ID)
            self.assertEqual(request.headers["apikey"], "sb_secret_test")
            return httpx.Response(200, json={
                "allowed": self.budget, "has_documents": self.has_documents, "has_embeddings": self.has_embeddings,
            })
        if operation.endswith(":batchEmbedContents"):
            if self.embedding_failure:
                return httpx.Response(429, json={"error": "quota"})
            vectors = [{"values": [0.25] * EMBEDDING_DIMENSIONS} for _ in data["requests"]]
            return httpx.Response(200, json={"embeddings": vectors})
        if operation == "rag_search_windows":
            self.assertEqual(request.headers["Authorization"], self.headers["Authorization"])
            return httpx.Response(200, json=[{
                "seed_rank": i + 1, "center_pos": i * 4, "source": row["source"], "score": row["score"],
                "pieces": [{"page": row["page"], "position": i * 4, "offset": None, "content": row["content"]}],
            } for i, row in enumerate(self.sources)])
        if operation.endswith(":generateContent"):
            if self.generation_failure:
                return httpx.Response(503)
            return httpx.Response(200, json={"usageMetadata": {"promptTokenCount": 58, "candidatesTokenCount": 9}, "candidates": [
                {"finishReason": "STOP", "content": {"parts": [{"text": self.selection}]}}
            ]})
        if operation == "completions":
            self.assertEqual(request.url.host, "api.groq.com")
            return httpx.Response(200, json={
                "choices": [{"finish_reason": "stop", "message": {"content": self.selection}}],
            })
        if operation == "rag_documents":
            return httpx.Response(200, json=[self.existing] if self.existing else [])
        if operation == "rag_put_document":
            self.assertEqual(data["p_user_id"], USER_ID)
            self.existing = {
                "id": DOCUMENT_ID, "index_version": 2,
                "content_hash": data["p_hash"],
                "embedding_model": data["p_model"],
                "chunks": len(data["p_chunks"]),
            }
            return httpx.Response(200, json=DOCUMENT_ID)
        self.fail(f"Unexpected outbound operation {operation}")

    def chat(self, path="/api/agent-chat", **body):
        return self.api.post(path, headers=self.headers, json={"question": "What is the warranty?", "deep": True, **body})

    def test_default_chat_skips_paid_work_with_keys_and_vectors(self):
        result = self.api.post("/api/chat", headers=self.headers, json={"question": "ZX-200 warranty?"}).json()
        self.assertEqual(result["metadata"]["status"], "retrieval_only")
        self.assertEqual(result["metadata"]["reserved_micro_usd"], 0)
        self.assertEqual([op for op, _ in self.calls], ["user", "rag_prepare_query", "rag_search_windows"])

    def test_denied_spend_returns_sources_on_query_and_upload(self):
        self.spend = False
        result = self.chat().json()["metadata"]
        self.assertEqual((result["status"], result["fallback"]), ("retrieval_only", "spend_limit"))
        self.assertEqual(result["embedding_calls"] + result["generation_calls"], 0)
        upload = self.api.post("/api/upload?semantic=true", headers=self.headers,
                               files={"file": ("manual.txt", b"Existing evidence")}).json()
        self.assertEqual(upload["embedding_calls"], 0)
        self.assertEqual(self.existing["embedding_model"], None)
        self.assertFalse(any(op.endswith((":generateContent", ":batchEmbedContents")) for op, _ in self.calls))

    def test_generation_outage_preserves_unverified_passages(self):
        self.generation_failure = True
        meta = self.chat().json()["metadata"]
        self.assertEqual(meta["fallback"], "selector_unavailable")
        self.assertEqual(meta["status"], "retrieval_only")
        self.assertFalse(meta["grounded"])
        self.assertGreater(meta["reserved_micro_usd"], 0)
        self.assertEqual(meta["generation_calls"], 1)

    def test_later_semantic_enrichment_and_duplicate_reuse(self):
        file = {"file": ("guide.txt", b"The guide is complete.")}
        self.api.post("/api/upload", headers=self.headers, files=file).raise_for_status()
        upload = self.api.post("/api/upload?semantic=true", headers=self.headers, files=file)
        self.assertEqual(upload.json()["embedding_calls"], 1)
        self.assertEqual(self.api.post("/api/upload", headers=self.headers, files=file).json()["message"], "Already indexed")
        self.assertEqual(self.api.post("/api/upload?semantic=true", headers=self.headers, files=file).json()["message"], "Already indexed")
        self.assertEqual(sum(op == "rag_attach_embeddings" for op, _ in self.calls), 1)

    def test_hybrid_answer_uses_stored_text_and_caches_query_embedding(self):
        first = self.chat(file_name="manual.pdf").json()
        second = self.chat(path="/api/chat", file_name="manual.pdf").json()
        self.assertEqual(first["sources"], [{**SOURCE, "page_end": 3}])
        self.assertIn(f'{SOURCE["content"]} [Source 1]', first["answer"])
        self.assertEqual(first["metadata"]["status"], "verified_excerpts")
        self.assertEqual(first["metadata"]["generation_calls"], 1)
        self.assertEqual(first["metadata"]["input_tokens"], 58)
        self.assertEqual(first["metadata"]["output_tokens"], 9)
        self.assertEqual(first["metadata"]["embedding_calls"], 1)
        self.assertEqual(second["metadata"]["embedding_calls"], 0)
        self.assertEqual([data["p_file_name"] for op, data in self.calls if op == "rag_search_windows"],
                         ["manual.pdf", "manual.pdf"])

    def test_invalid_selection_never_reaches_answer(self):
        for raw in (
            "Here is a hallucinated answer.",
            '{"excerpts":[{"source_id":900,"start":1,"end":1}]}',
            '{"excerpts":[{"source_id":1,"start":true,"end":1}]}',
            '{"excerpts":[{"source_id":1,"start":1,"end":2}]}',
            '{"excerpts":[{"source_id":1,"start":2,"end":1}]}',
            '{"excerpts":[{"source_id":1,"start":1,"end":1,"text":"A fabricated fact"}]}',
        ):
            with self.subTest(raw=raw):
                self.selection = raw
                response = self.chat().json()
                self.assertEqual(response["sources"], [])
                self.assertFalse(response["metadata"]["grounded"])
                self.assertEqual(response["metadata"]["status"], "invalid_selection")
                self.assertNotIn(SOURCE["content"], response["answer"])
                self.assertNotIn(raw, response["answer"])

    def test_empty_evidence_skips_selector(self):
        self.sources = []
        result = self.chat().json()
        self.assertEqual(result["metadata"]["status"], "abstained")
        self.assertEqual(result["metadata"]["generation_calls"], 0)
        self.assertFalse(any(operation.endswith(":generateContent") for operation, _ in self.calls))

    def test_empty_scope_skips_search_and_both_model_calls(self):
        self.has_documents = False
        result = self.chat(file_name="missing.pdf").json()
        self.assertEqual(result["metadata"]["status"], "abstained")
        self.assertEqual(result["metadata"]["embedding_calls"], 0)
        self.assertEqual(result["metadata"]["generation_calls"], 0)
        self.assertEqual([operation for operation, _ in self.calls], ["user", "rag_prepare_query"])

    def test_lexical_scope_skips_embedding_even_with_a_provider_key(self):
        self.has_embeddings = False
        result = self.chat().json()
        self.assertEqual(result["metadata"]["retrieval"], "lexical")
        self.assertEqual(result["metadata"]["embedding_calls"], 0)
        self.assertEqual(result["metadata"]["generation_calls"], 1)

    def test_unseen_identifier_abstains_before_selector(self):
        result = self.chat(question="What is the zx‑201 warranty?").json()
        self.assertEqual(result["metadata"]["status"], "abstained")
        self.assertEqual(result["metadata"]["generation_calls"], 0)
        request = next(data for operation, data in self.calls if operation == "rag_search_windows")
        self.assertEqual(request["p_anchors"], ["zx-201"])

    def test_selector_must_keep_identifier_in_the_cited_range(self):
        self.sources = [{**SOURCE, "content": "The ZX-200 has a four-year warranty. The ZX-201 has no warranty."}]
        result = self.chat(question="Does the ZX-201 have a warranty?").json()
        self.assertEqual(result["metadata"]["status"], "abstained")
        self.assertEqual(result["sources"], [])

        self.selection = '{"excerpts":[{"source_id":1,"start":2,"end":2}]}'
        result = self.chat(question="Does the ZX-201 have a warranty?").json()
        self.assertEqual(result["metadata"]["status"], "verified_excerpts")
        self.assertEqual(result["sources"][0]["content"], "The ZX-201 has no warranty.")

    def test_comparison_requires_evidence_for_both_identifiers(self):
        self.sources = [SOURCE, {**SOURCE, "content": "The ZX-201 has a two-year warranty."}]
        question = "Compare the ZX-200 and ZX-201 warranties."
        self.assertEqual(self.chat(question=question).json()["metadata"]["status"], "abstained")
        self.selection = '{"excerpts":[{"source_id":1,"start":1,"end":1},{"source_id":2,"start":1,"end":1}]}'
        result = self.chat(question=question).json()
        self.assertEqual(result["metadata"]["status"], "verified_excerpts")
        self.assertEqual(len(result["sources"]), 2)

    def test_gemini_embedding_2_sends_document_and_query_prefixes(self):
        with patch.object(settings, "EMBEDDING_MODEL", "gemini-embedding-2"):
            result = self.chat().json()
            self.assertEqual(result["metadata"]["retrieval"], "hybrid")
            response = self.api.post(
                "/api/upload?semantic=true", headers=self.headers, files={"file": ("guide.txt", b"Manual text")},
            )
            self.assertEqual(response.status_code, 200, response.text)
        batches = [data for operation, data in self.calls if operation == "gemini-embedding-2:batchEmbedContents"]
        requests = [batch["requests"][0] for batch in batches]
        texts = [request["content"]["parts"][0]["text"] for request in requests]
        self.assertEqual(texts, [
            "task: question answering | query: What is the warranty?",
            "title: guide.txt | text: Manual text",
        ])
        self.assertTrue(all("taskType" not in request for request in requests))

    def test_retired_groq_model_alias_uses_strict_current_replacement(self):
        with patch.object(settings, "GROQ_API_KEY", "groq-key"):
            result = self.chat(model="groq/llama-3.1-8b-instant").json()
        self.assertEqual(result["metadata"]["model"], "groq/openai/gpt-oss-20b")
        request = next(data for operation, data in self.calls if operation == "completions")
        self.assertEqual(request["response_format"]["type"], "json_schema")
        self.assertTrue(request["response_format"]["json_schema"]["strict"])
        self.assertEqual(request["reasoning_effort"], "low")

    def test_selector_can_abstain_with_candidates(self):
        self.selection = '{"excerpts":[]}'
        result = self.chat().json()
        self.assertEqual(result["metadata"]["status"], "abstained")
        self.assertEqual(result["sources"], [])

    def test_embedding_error_falls_back_to_keyword_search(self):
        self.embedding_failure = True
        result = self.chat().json()
        self.assertEqual(result["metadata"]["retrieval"], "lexical_fallback")
        self.assertEqual(result["metadata"]["embedding_calls"], 1)
        request = next(data for operation, data in self.calls if operation == "rag_search_windows")
        self.assertIsNone(request["p_embedding"])

    def test_keyword_mode_runs_without_provider_calls(self):
        with patch.object(settings, "GEMINI_API_KEY", ""):
            result = self.chat().json()
        self.assertEqual(result["metadata"]["status"], "retrieval_only")
        self.assertEqual(result["metadata"]["embedding_calls"], 0)
        self.assertEqual(result["metadata"]["generation_calls"], 0)

    def test_quota_rejection_precedes_provider_calls(self):
        self.budget = False
        self.assertEqual(self.chat().status_code, 429)
        self.assertEqual([operation for operation, _ in self.calls], ["user", "rag_prepare_query"])

    def test_upload_parses_and_indexes_once(self):
        file = ("guide.txt", b"The ZX-200 has a four-year warranty.", "text/plain")
        first = self.api.post("/api/upload", headers=self.headers, files={"file": file})
        second = self.api.post("/api/upload", headers=self.headers, files={"file": file})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.json()["message"], "Already indexed")
        uploads = [data for op, data in self.calls if op == "rag_put_document"]
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0]["p_chunks"][0]["content"], SOURCE["content"])
        self.assertFalse(any(op.endswith(":batchEmbedContents") for op, _ in self.calls))

    def test_format_parsers_preserve_text_and_pdf_page_numbers(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as file:
            file.writestr("word/document.xml", (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Word passage</w:t></w:r></w:p></w:body></w:document>'
            ))
        fixtures = [
            ("sample.pdf", make_pdf(), "PDF passage", 1),
            ("sample.docx", archive.getvalue(), "Word passage", None),
            ("sample.csv", b"Name,Price\nWidget,25", "Name: Widget | Price: 25", None),
        ]
        for name, content, expected, page in fixtures:
            with self.subTest(name=name):
                self.existing = None
                response = self.api.post("/api/upload", headers=self.headers, files={"file": (name, content)})
                self.assertEqual(response.status_code, 200, response.text)
                upload = next(data for op, data in reversed(self.calls) if op == "rag_put_document")
                self.assertEqual(upload["p_chunks"][0]["content"], expected)
                self.assertEqual(upload["p_chunks"][0]["page"], page)

    def test_oversized_upload_rejected_before_auth_or_parsing(self):
        response = self.api.post(
            "/api/upload", headers=self.headers,
            files={"file": ("big.txt", b"z" * (MAX_UPLOAD_BYTES + 70_000))},
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.calls, [])

    def test_protected_api_rejects_missing_authentication(self):
        self.assertEqual(self.api.get("/healthz").status_code, 200)
        self.assertEqual(self.api.get("/api/files").status_code, 401)
        self.assertEqual(self.calls, [])


class EvidenceUnitsTest(unittest.TestCase):
    def test_ranges_keep_abbreviations_negation_and_paragraph_breaks(self):
        content = "Ask Dr. Reyes. Coverage does not apply.\n\nAn exception requires written consent."
        passage = passage_parts(SourceChunk.model_validate({**SOURCE, "content": content}))
        self.assertEqual(passage.excerpt(1, 1), "Ask Dr. Reyes.")
        self.assertEqual(passage.excerpt(2, 3), "Coverage does not apply.\n\nAn exception requires written consent.")

    def test_csv_like_lines_are_evidence_units(self):
        content = "Name: Widget | Price: 12.50\nName: Widget XL | Price: 15.50"
        passage = passage_parts(SourceChunk.model_validate({**SOURCE, "content": content}))
        self.assertEqual(passage.excerpt(2, 2), "Name: Widget XL | Price: 15.50")

    def test_fragmented_content_has_bounded_units_and_preserves_tail(self):
        content = " ".join(f"Item {index}!" for index in range(80))
        passage = passage_parts(SourceChunk.model_validate({**SOURCE, "content": content}))
        self.assertEqual(len(passage.parts), MAX_UNITS_PER_PASSAGE)
        self.assertEqual(passage.excerpt(1, MAX_UNITS_PER_PASSAGE), content)

    def test_question_anchors_exclude_common_years_and_keep_exact_boundaries(self):
        self.assertEqual(identifiers("mid-2025, zx‑201, ZX-2010, AB-2025", in_question=True),
                         {"zx-201", "zx-2010", "ab-2025"})

    def test_filename_only_supplies_an_unambiguous_identifier(self):
        source = SourceChunk.model_validate({
            **SOURCE, "source": "LQ-410.docx", "content": "No exchange is permitted after 72 hours.",
        })
        self.assertTrue(covers_identifiers([source], ["lq-410"]))
        comparison = source.model_copy(update={"source": "LQ-410 and LQ-420.docx"})
        self.assertFalse(covers_identifiers([comparison], ["lq-410"]))
        other_model = source.model_copy(update={"content": "The LQ-420 can be exchanged within 72 hours."})
        self.assertFalse(covers_identifiers([other_model], ["lq-410"]))


def make_pdf():
    stream = b"BT /F1 12 Tf 72 720 Td (PDF passage) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n" % index + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    pdf.extend(b"".join(b"%010d 00000 n \n" % offset for offset in offsets))
    pdf.extend(b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
    return bytes(pdf)
