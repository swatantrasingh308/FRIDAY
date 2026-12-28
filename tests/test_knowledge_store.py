import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.knowledge_store import KnowledgeStore, chunk_text, extract_file_text


class TestKnowledgeStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.kb_dir = self.base / "kb"
        self.store = KnowledgeStore(self.kb_dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_extract_and_ingest_text_persists_across_sessions(self):
        doc_path = self.base / "Conversational_Hand_Gesture_Datasets.md"
        doc_path.write_text(
            "# Conversational Hand Gesture Datasets\n\n"
            "BEAT dataset contains 76 hours of synchronized speech, text, and 3D full-body motion.\n\n"
            "Trinity Speech-Gesture dataset focuses on upper-body gesticulation at 60 fps with audio.\n\n"
            "TED Gesture dataset provides large-scale co-speech gesture clips for neural synthesis.",
            encoding="utf-8",
        )
        res = self.store.ingest_file(doc_path, original_name=doc_path.name)
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "learned")
        self.assertGreaterEqual(res["chunks"], 1)

        # Fresh KnowledgeStore simulates a restart / next session
        reloaded = KnowledgeStore(self.kb_dir)
        docs = reloaded.list_docs()
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["name"], doc_path.name)

        hits = reloaded.search("BEAT dataset 76 hours", limit=3)
        self.assertTrue(hits)
        self.assertIn("76 hours", hits[0]["excerpt"])

        recall = reloaded.format_for_recall("Trinity upper-body")
        self.assertIn("Trinity", recall)

        ctx = reloaded.build_context_for_paths([str(doc_path)], query="TED Gesture")
        self.assertIn("[ATTACHED_FILE_CONTENT", ctx)
        self.assertIn("TED Gesture", ctx)

        self.assertTrue(reloaded.forget(res["doc_id"]))
        self.assertEqual(reloaded.list_docs(), [])

    def test_extract_csv_json_html_docx(self):
        csv_p = self.base / "metrics.csv"
        csv_p.write_text("name,fps,vram\nIrisXe,52,210\n", encoding="utf-8")
        c = extract_file_text(csv_p)
        self.assertTrue(c["ok"])
        self.assertIn("IrisXe | 52 | 210", c["text"])

        json_p = self.base / "config.json"
        json_p.write_text(json.dumps({"model": "friday-v2", "lang": "en-IN"}), encoding="utf-8")
        j = extract_file_text(json_p)
        self.assertTrue(j["ok"])
        self.assertIn("friday-v2", j["text"])

        html_p = self.base / "notes.html"
        html_p.write_text("<html><head><style>body{color:red}</style></head><body><h1>Hello Swat</h1><p>Gesture notes</p></body></html>", encoding="utf-8")
        h = extract_file_text(html_p)
        self.assertTrue(h["ok"])
        self.assertIn("Hello Swat", h["text"])
        self.assertNotIn("color:red", h["text"])

        from docx import Document
        docx_p = self.base / "brief.docx"
        d = Document()
        d.add_paragraph("Project FRIDAY architecture summary.")
        d.save(docx_p)
        dx = extract_file_text(docx_p)
        self.assertTrue(dx["ok"])
        self.assertIn("Project FRIDAY", dx["text"])

    def test_secret_files_never_persisted_to_knowledge(self):
        secret_p = self.base / "keys.txt"
        secret_p.write_text("GEMINI_API_KEY=AIzaSyDummySecretValueForUnitTest1234567890", encoding="utf-8")
        res = self.store.ingest_file(secret_p, original_name="keys.txt")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "attached")
        self.assertTrue(res.get("sensitive"))
        self.assertEqual(self.store.list_docs(), [])

    def test_chunk_text_overlap_and_image_attachment(self):
        long_text = "\n\n".join(f"Paragraph {i}: " + ("word " * 80) for i in range(6))
        chunks = chunk_text(long_text, chunk_size=500, overlap=80)
        self.assertGreater(len(chunks), 2)

        img_p = self.base / "frame.png"
        img_p.write_bytes(b"\x89PNG\r\n\x1a\n")
        res = self.store.ingest_file(img_p, original_name="frame.png")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "attached")
        self.assertEqual(res["kind"], "image")

    def test_real_pdf_extract_with_pypdf2_or_pdfplumber(self):
        # Construct a minimal valid PDF containing readable ASCII text
        stream = b"BT /F1 12 Tf 72 720 Td (Hello Hand Gesture PDF Dataset) Tj ET"
        pdf_bytes = (
            b"%PDF-1.4\n"
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
            b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
            + f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
            b"xref\n0 6\n"
            b"0000000000 65535 f \n"
            b"0000000009 00000 n \n"
            b"0000000058 00000 n \n"
            b"0000000115 00000 n \n"
            b"0000000241 00000 n \n"
            b"0000000309 00000 n \n"
            b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n"
            + str(len(
                b"%PDF-1.4\n"
                b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
                b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
                b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
                b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
                + f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
                + stream
                + b"\nendstream endobj\n"
            )).encode("ascii")
            + b"\n%%EOF\n"
        )
        pdf_p = self.base / "gesture_sample.pdf"
        pdf_p.write_bytes(pdf_bytes)
        res = self.store.ingest_file(pdf_p, original_name=pdf_p.name)
        self.assertTrue(res["ok"], msg=str(res))
        self.assertEqual(res["status"], "learned")
        self.assertIn("Hand Gesture", res["summary"])

    def test_semantic_memory_indexing_when_intel_provided(self):
        saved_calls = []

        class _FakeMem:
            def save_memory(self, **kwargs):
                saved_calls.append(kwargs)
                return {"saved": True}

        class _FakeIntel:
            memory = _FakeMem()

        p = self.base / "dataset.txt"
        p.write_text("BEAT dataset has 76 hours of full body conversational gestures.", encoding="utf-8")
        res = self.store.ingest_file(p, original_name="dataset.txt", intel=_FakeIntel())
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["semantic_indexed"], 2)
        self.assertTrue(any("dataset.txt" in c["content"] for c in saved_calls))


if __name__ == "__main__":
    unittest.main()
