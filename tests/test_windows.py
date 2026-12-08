import json
import unittest

from backend.services.evidence import evidence_windows, passage_parts, selected_excerpts
from backend.utils.pdf_parser import parse
from scripts.benchmark_fixture import make_pdf


def row(chunks, *, center=0, rank=1):
    return {"source": "manual.pdf", "score": 1 / rank, "center_pos": center, "seed_rank": rank,
            "pieces": [{"position": c["position"], "page": c["page"], "offset": c.get("page_offset"),
                        "content": c["content"]} for c in chunks]}


class WindowTests(unittest.TestCase):
    def test_pdf_join_and_exact_page_of_narrower_quote(self):
        data = make_pdf(["Coverage lasts two years except when", "the unit operates commercially. The rider costs extra."])
        chunks = parse(data, ".pdf")["chunks"]
        source, = evidence_windows([row(chunks)])
        self.assertIn("except when the unit", source.content)
        self.assertEqual((source.page, source.page_end), (1, 2))
        for unit, pages in [(1, (1, 2)), (2, (2, 2))]:
            selection = json.dumps({"excerpts": [{"source_id": 1, "start": unit, "end": unit}]})
            excerpt, = selected_excerpts(selection, [passage_parts(source)])
            self.assertEqual((excerpt.page, excerpt.page_end), pages)

    def test_overlap_variants_reconstruct_original(self):
        text = ("An exception requires a receipt. " * 105).strip()
        for overlap in (0, 60, 120):
            with self.subTest(overlap=overlap):
                chunks = parse(text.encode(), ".txt", overlap)["chunks"]
                self.assertGreater(len(chunks), 2)
                self.assertTrue(all(len(c["content"]) <= 1100 for c in chunks))
                source, = evidence_windows([row(chunks[:3]), row(chunks[2:], center=3, rank=2)])
                self.assertEqual(source.content, text)

    def test_ambiguous_page_edges_and_missing_offsets_stay_separate(self):
        for pages in (["Fee schedule", "annual fees are due"], ["Cost | except when", "cost | five dollars"],
                      ["The term ends when", "", "conditions apply"]):
            chunks = parse(make_pdf(pages), ".pdf")["chunks"]
            self.assertEqual(len(evidence_windows([row(chunks)])), 2)
        legacy = [{"position": i, "page": 1, "content": text} for i, text in enumerate(["alpha beta", "beta gamma"])]
        self.assertEqual(len(evidence_windows([row(legacy)])), 2)

    def test_budget_keeps_distant_center_before_neighbors(self):
        chunks = [{"position": p, "page": p + 1, "content": "x" * 46 + str(p)} for p in (0, 1, 8)]
        sources = evidence_windows([row(chunks[:2]), row(chunks[2:], center=8, rank=2)], limit=100)
        self.assertEqual([s.page for s in sources], [1, 9])

    def test_short_heading_stays_with_next_paragraph(self):
        text = "Archived entry. " * 59 + "\nCLAIM EXCEPTIONS:\n" + "A receipt is required " * 15
        chunks = parse(text.encode(), ".txt", 0)["chunks"]
        self.assertTrue(chunks[1]["content"].startswith("CLAIM EXCEPTIONS:\nA receipt"))
