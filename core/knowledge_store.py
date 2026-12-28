"""
Persistent File Reader & Knowledge Store for F.R.I.D.A.Y.

Why this module exists:
  Large language models do not retrain their neural weights from a single
  uploaded PDF/document at runtime. Instead, real "read & learn from files"
  works through:
    1. Reliable local text extraction (PDF, DOCX, PPTX, XLSX, CSV, TXT, MD,
       code, JSON, HTML, notebooks, subtitles, emails).
    2. Privacy-gated chunking & persistence inside `memory/knowledge/`
       (or user_data_dir()/knowledge when frozen) so learned docs survive
       across turns and future sessions.
    3. Optional semantic indexing into `intelligence.memory_system.MemorySystem`
       plus fast local BM25 retrieval (`core.local_nlp.bm25_scores`).
    4. Compact prompt injection builders so Gemini sees uploaded file content
       immediately on the very next turn — and on future questions!
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import threading
import zipfile
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from core.local_nlp import bm25_scores, phrase_similarity, tokenize
from core.security import atomic_write_json, user_data_dir

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".ico"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".wma", ".opus"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".flv", ".webm", ".m4v", ".3gp"}
CODE_TEXT_EXTS = {
    ".txt", ".md", ".rst", ".log", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx",
    ".jsx", ".css", ".scss", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go",
    ".rs", ".rb", ".php", ".swift", ".kt", ".sh", ".bash", ".ps1", ".bat", ".lua",
    ".r", ".sql", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".srt", ".vtt",
    ".eml", ".ics", ".xml", ".svg",
}


class _HTMLTextStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ARG002
        if tag.lower() in ("script", "style", "noscript"):
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style", "noscript"):
            self._skip = False
        elif tag.lower() in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and data:
            self.parts.append(data)


def default_knowledge_dir() -> Path:
    if getattr(sys, "frozen", False):
        return user_data_dir() / "knowledge"
    return Path(__file__).resolve().parent.parent / "memory" / "knowledge"


def _normalize_whitespace(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]{3,}", "  ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _detect_secret_safe(text: str) -> str:
    try:
        from intelligence.privacy import PrivacyManager
        return PrivacyManager().detect_secret(text)
    except Exception:
        return ""


def extract_file_text(path: Path | str, max_chars: int = 80_000) -> dict[str, Any]:
    """Extract clean readable text from a local file without blocking on network."""
    p = Path(path)
    if not p.is_file():
        return {"ok": False, "kind": "missing", "text": "", "error": f"File not found: {p.name}"}

    ext = p.suffix.lower()
    size = p.stat().st_size

    if ext in IMAGE_EXTS:
        return {
            "ok": True,
            "kind": "image",
            "text": "",
            "pages": 1,
            "note": f"Image file ({size:,} bytes) ready for visual inspection.",
        }
    if ext in AUDIO_EXTS:
        return {
            "ok": True,
            "kind": "audio",
            "text": "",
            "pages": 0,
            "note": f"Audio file ({size:,} bytes). Ask me to transcribe it if needed.",
        }
    if ext in VIDEO_EXTS:
        return {
            "ok": True,
            "kind": "video",
            "text": "",
            "pages": 0,
            "note": f"Video file ({size:,} bytes). Ask me to inspect or extract frames/audio.",
        }

    text = ""
    pages = 0
    kind = "document"
    note = ""

    try:
        if ext == ".pdf":
            kind = "pdf"
            chunks: list[str] = []
            try:
                import pdfplumber
                with pdfplumber.open(p) as pdf:
                    pages = len(pdf.pages)
                    for idx, page in enumerate(pdf.pages, start=1):
                        pt = (page.extract_text() or "").strip()
                        if pt:
                            chunks.append(f"[Page {idx}]\n{pt}")
                        if sum(len(c) for c in chunks) >= max_chars:
                            break
                text = "\n\n".join(chunks)
            except Exception:
                text = ""
            if not text.strip():
                try:
                    import PyPDF2
                    with open(p, "rb") as f:
                        reader = PyPDF2.PdfReader(f)
                        pages = max(pages, len(reader.pages))
                        chunks = []
                        for idx, page in enumerate(reader.pages, start=1):
                            pt = (page.extract_text() or "").strip()
                            if pt:
                                chunks.append(f"[Page {idx}]\n{pt}")
                            if sum(len(c) for c in chunks) >= max_chars:
                                break
                        text = "\n\n".join(chunks)
                except Exception as exc:
                    if not pages:
                        return {"ok": False, "kind": "pdf", "text": "", "error": f"PDF read error: {exc}"}
            if not text.strip():
                return {
                    "ok": False,
                    "kind": "pdf",
                    "text": "",
                    "pages": pages,
                    "error": "No extractable text found in PDF (it may be scanned/image-only).",
                }

        elif ext == ".docx":
            kind = "docx"
            from docx import Document
            doc = Document(p)
            parts = [para.text.strip() for para in doc.paragraphs if para.text and para.text.strip()]
            for tbl in getattr(doc, "tables", []):
                for row in tbl.rows[:60]:
                    vals = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(vals):
                        parts.append(" | ".join(vals))
            text = "\n".join(parts)

        elif ext == ".pptx":
            kind = "pptx"
            from pptx import Presentation
            prs = Presentation(p)
            pages = len(prs.slides)
            parts = []
            for idx, slide in enumerate(prs.slides, start=1):
                s_lines = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        t = shape.text_frame.text.strip()
                        if t:
                            s_lines.append(t)
                if s_lines:
                    parts.append(f"[Slide {idx}]\n" + "\n".join(s_lines))
            text = "\n\n".join(parts)

        elif ext == ".xlsx":
            kind = "excel"
            import openpyxl
            wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
            parts = []
            try:
                for sheet_name in wb.sheetnames[:10]:
                    ws = wb[sheet_name]
                    rows = []
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                        if r_idx >= 120:
                            break
                        vals = ["" if v is None else str(v).strip() for v in row]
                        if any(vals):
                            rows.append(" | ".join(vals))
                    if rows:
                        parts.append(f"[Sheet: {sheet_name}]\n" + "\n".join(rows))
            finally:
                wb.close()
            text = "\n\n".join(parts)

        elif ext in (".csv", ".tsv"):
            kind = "csv"
            delim = "\t" if ext == ".tsv" else ","
            rows = []
            with open(p, "r", encoding="utf-8", errors="replace", newline="") as f:
                reader = csv.reader(f, delimiter=delim)
                for r_idx, row in enumerate(reader):
                    if r_idx >= 250:
                        break
                    rows.append(" | ".join(cell.strip() for cell in row))
            text = "\n".join(rows)

        elif ext in (".json", ".jsonl", ".ndjson"):
            kind = "json"
            raw = p.read_text(encoding="utf-8", errors="replace")[:max_chars]
            if ext == ".json":
                try:
                    data = json.loads(raw)
                    text = json.dumps(data, indent=2, ensure_ascii=False)
                except Exception:
                    text = raw
            else:
                text = raw

        elif ext == ".ipynb":
            kind = "notebook"
            data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            cells = []
            for idx, cell in enumerate(data.get("cells", [])[:120], start=1):
                src = "".join(cell.get("source", [])) if isinstance(cell.get("source"), list) else str(cell.get("source", ""))
                if src.strip():
                    cells.append(f"[Cell {idx} — {cell.get('cell_type', 'code')}]\n{src.strip()}")
            text = "\n\n".join(cells)

        elif ext in (".html", ".htm"):
            kind = "html"
            raw = p.read_text(encoding="utf-8", errors="replace")[: max_chars * 2]
            parser = _HTMLTextStripper()
            parser.feed(raw)
            text = "".join(parser.parts)

        elif ext == ".zip":
            kind = "archive"
            with zipfile.ZipFile(p) as zf:
                names = zf.namelist()[:200]
            text = f"ZIP Archive ({len(names)} entries):\n" + "\n".join(names)

        elif ext in CODE_TEXT_EXTS or ext == "":
            kind = "code" if ext in {".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".css", ".java", ".c", ".cpp", ".go", ".rs", ".sql", ".sh", ".ps1"} else "text"
            text = p.read_text(encoding="utf-8", errors="replace")

        else:
            # Best-effort plain-text sniff for unknown readable files
            sample = p.read_bytes()[:4096]
            if b"\x00" in sample:
                return {
                    "ok": True,
                    "kind": "binary",
                    "text": "",
                    "pages": 0,
                    "note": f"Binary file '{p.name}' ({size:,} bytes) attached; unsupported for direct text extraction.",
                }
            text = p.read_text(encoding="utf-8", errors="replace")
            note = "Read as plain text."

    except Exception as exc:
        return {"ok": False, "kind": kind, "text": "", "error": f"Failed to read {p.name}: {exc}"}

    clean = _normalize_whitespace(text)[:max_chars]
    if not clean:
        return {"ok": False, "kind": kind, "text": "", "pages": pages, "error": f"No readable text found in '{p.name}'."}

    return {
        "ok": True,
        "kind": kind,
        "text": clean,
        "pages": pages,
        "chars": len(clean),
        "note": note,
    }


def chunk_text(text: str, chunk_size: int = 900, overlap: int = 140, max_chunks: int = 48) -> list[str]:
    """Split document text into clean overlapping chunks preferring paragraph boundaries."""
    clean = _normalize_whitespace(text)
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(para) > chunk_size * 1.4:
            # Hard-split oversized single block with sentence/word fallback
            if buf:
                chunks.append(buf.strip())
                buf = ""
            start = 0
            while start < len(para) and len(chunks) < max_chunks:
                end = min(len(para), start + chunk_size)
                if end < len(para):
                    sp = para.rfind(" ", start + int(chunk_size * 0.6), end)
                    if sp > start:
                        end = sp
                piece = para[start:end].strip()
                if piece:
                    chunks.append(piece)
                if end >= len(para):
                    break
                start = max(end - overlap, start + 1)
            continue

        candidate = f"{buf}\n\n{para}".strip() if buf else para
        if len(candidate) <= chunk_size:
            buf = candidate
        else:
            if buf:
                chunks.append(buf.strip())
                tail = buf[-overlap:].strip() if overlap > 0 else ""
                buf = f"{tail}\n\n{para}".strip() if tail and len(tail) + len(para) + 2 <= chunk_size * 1.15 else para
            else:
                buf = para
        if len(chunks) >= max_chunks:
            break

    if buf and len(chunks) < max_chunks:
        chunks.append(buf.strip())
    return chunks[:max_chunks]


def _make_preview(text: str, max_len: int = 360) -> str:
    flat = re.sub(r"\s+", " ", (text or "")).strip()
    if len(flat) <= max_len:
        return flat
    cut = flat.rfind(" ", int(max_len * 0.7), max_len)
    return flat[: cut if cut > 0 else max_len].rstrip() + "…"


class KnowledgeStore:
    """Local persistent document knowledge base backed by JSON chunks + optional SQLite vectors."""

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self._base = Path(base_dir) if base_dir is not None else default_knowledge_dir()
        self._lock = threading.RLock()
        self._index_path = self._base / "index.json"
        self._base.mkdir(parents=True, exist_ok=True)

    def _load_index(self) -> list[dict[str, Any]]:
        if not self._index_path.is_file():
            return []
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except Exception:
            return []

    def _save_index(self, rows: list[dict[str, Any]]) -> None:
        self._base.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self._index_path, rows, indent=2)

    def _doc_path(self, doc_id: str) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9_-]", "", doc_id)[:40]
        return self._base / f"{safe}.json"

    def ingest_file(
        self,
        path: Path | str,
        *,
        original_name: str = "",
        intel: Any = None,
        max_chars: int = 80_000,
    ) -> dict[str, Any]:
        """Extract text from `path`, privacy-check, persist chunks, and index semantically."""
        p = Path(path)
        display_name = (original_name or p.name).strip() or p.name
        if not p.is_file():
            return {"ok": False, "status": "error", "name": display_name, "error": "File not found."}

        info = extract_file_text(p, max_chars=max_chars)
        size = p.stat().st_size
        if not info.get("ok"):
            return {
                "ok": False,
                "status": "error",
                "name": display_name,
                "path": str(p),
                "kind": info.get("kind", "unknown"),
                "error": info.get("error", "Could not read file."),
            }

        kind = info.get("kind", "document")
        text = info.get("text", "")
        if not text:
            # Image/audio/video/binary: valid attachment, no text knowledge chunks
            return {
                "ok": True,
                "status": "attached",
                "name": display_name,
                "path": str(p),
                "kind": kind,
                "size": size,
                "chunks": 0,
                "chars": 0,
                "summary": info.get("note", f"{display_name} attached."),
            }

        secret = _detect_secret_safe(text)
        if secret:
            return {
                "ok": True,
                "status": "attached",
                "name": display_name,
                "path": str(p),
                "kind": kind,
                "size": size,
                "chunks": 0,
                "chars": len(text),
                "sensitive": True,
                "summary": f"Sensitive content detected ({secret}) — kept in current session only, NOT saved to long-term knowledge.",
            }

        sha = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()
        doc_id = f"doc_{sha[:12]}"
        chunks = chunk_text(text)
        preview = _make_preview(text, 380)
        learned_at = datetime.now().isoformat(timespec="seconds")

        doc_record = {
            "doc_id": doc_id,
            "name": display_name,
            "ext": p.suffix.lower(),
            "kind": kind,
            "source_path": str(p),
            "size": size,
            "pages": int(info.get("pages") or 0),
            "chars": len(text),
            "chunk_count": len(chunks),
            "sha256": sha,
            "learned_at": learned_at,
            "summary": preview,
            "chunks": chunks,
        }

        with self._lock:
            atomic_write_json(self._doc_path(doc_id), doc_record, indent=2)
            idx = [r for r in self._load_index() if r.get("doc_id") != doc_id]
            idx.insert(0, {k: v for k, v in doc_record.items() if k != "chunks"})
            self._save_index(idx[:120])

        # Also index concise document digest + top chunks into SQLite semantic memory
        semantic_saved = 0
        if intel is not None and getattr(intel, "memory", None) is not None:
            try:
                intel.memory.save_memory(
                    content=f"Learned document '{display_name}' ({kind}, {len(chunks)} sections): {preview}",
                    category="notes",
                    memory_key=f"doc_summary_{doc_id}",
                    importance=0.72,
                    confidence=0.90,
                    source=f"uploaded_file:{display_name}",
                    confirmed=True,
                )
                semantic_saved += 1
                for i, ch in enumerate(chunks[:6]):
                    res = intel.memory.save_memory(
                        content=f"[{display_name} §{i + 1}] {ch[:360]}",
                        category="notes",
                        memory_key=f"doc_{doc_id}_c{i}",
                        importance=0.58,
                        confidence=0.86,
                        source=f"uploaded_file:{display_name}",
                        confirmed=False,
                    )
                    if res.get("saved"):
                        semantic_saved += 1
            except Exception:
                pass

        return {
            "ok": True,
            "status": "learned",
            "doc_id": doc_id,
            "name": display_name,
            "path": str(p),
            "kind": kind,
            "size": size,
            "pages": int(info.get("pages") or 0),
            "chars": len(text),
            "chunks": len(chunks),
            "semantic_indexed": semantic_saved,
            "summary": preview,
            "excerpt": text[:2400],
        }

    def list_docs(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._load_index()

    def get_doc(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            dp = self._doc_path(doc_id)
            if not dp.is_file():
                return None
            try:
                data = json.loads(dp.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else None
            except Exception:
                return None

    def find_by_path_or_name(self, path_or_name: str) -> dict[str, Any] | None:
        target = str(path_or_name or "").strip()
        if not target:
            return None
        name_low = Path(target).name.casefold()
        with self._lock:
            for meta in self._load_index():
                if meta.get("source_path") == target or str(meta.get("name", "")).casefold() == name_low:
                    return self.get_doc(str(meta.get("doc_id", "")))
        return None

    def forget(self, doc_id_or_name: str) -> bool:
        key = str(doc_id_or_name or "").strip()
        if not key:
            return False
        removed = False
        with self._lock:
            idx = self._load_index()
            keep: list[dict[str, Any]] = []
            for row in idx:
                if row.get("doc_id") == key or str(row.get("name", "")).casefold() == key.casefold():
                    removed = True
                    dp = self._doc_path(str(row.get("doc_id", "")))
                    try:
                        if dp.is_file():
                            dp.unlink()
                    except Exception:
                        pass
                else:
                    keep.append(row)
            if removed:
                self._save_index(keep)
        return removed

    def search(self, query: str, limit: int = 4, min_score: float = 0.25) -> list[dict[str, Any]]:
        """BM25 + filename search over all learned document chunks."""
        q = str(query or "").strip()
        q_tokens = tokenize(q)
        if not q_tokens:
            return []

        docs_meta = self.list_docs()
        if not docs_meta:
            return []

        chunk_entries: list[tuple[dict[str, Any], int, str, list[str]]] = []
        with self._lock:
            for meta in docs_meta[:40]:
                doc = self.get_doc(str(meta.get("doc_id", "")))
                if not doc:
                    continue
                dname = str(doc.get("name", ""))
                for i, ch in enumerate(doc.get("chunks", []) or []):
                    searchable = f"{dname} {ch}"
                    chunk_entries.append((doc, i, ch, tokenize(searchable)))

        if not chunk_entries:
            return []

        scores = bm25_scores(q_tokens, [c[3] for c in chunk_entries])
        ranked: list[tuple[float, dict[str, Any]]] = []
        for (doc, idx, ch, _toks), score in zip(chunk_entries, scores):
            boost = 1.6 * phrase_similarity(q, str(doc.get("name", "")))
            total = float(score) + boost
            if total >= min_score:
                ranked.append((total, {
                    "doc_id": doc.get("doc_id"),
                    "name": doc.get("name"),
                    "kind": doc.get("kind"),
                    "chunk_index": idx + 1,
                    "chunk_count": doc.get("chunk_count", 1),
                    "score": round(total, 3),
                    "excerpt": ch[:700],
                }))

        ranked.sort(key=lambda r: -r[0])
        out: list[dict[str, Any]] = []
        per_doc: dict[str, int] = {}
        for _s, item in ranked:
            did = str(item["doc_id"])
            if per_doc.get(did, 0) >= 2:
                continue
            per_doc[did] = per_doc.get(did, 0) + 1
            out.append(item)
            if len(out) >= max(1, limit):
                break
        return out

    def format_for_recall(self, query: str, limit: int = 4) -> str:
        hits = self.search(query, limit=limit)
        if not hits:
            if not query:
                docs = self.list_docs()
                if not docs:
                    return ""
                lines = [f"- {d['name']} ({d['kind']}, {d['chunk_count']} chunks, learned {d['learned_at']})" for d in docs[:12]]
                return "Learned uploaded documents:\n" + "\n".join(lines)
            return ""
        lines = [
            f"- [{h['name']} §{h['chunk_index']}/{h['chunk_count']}] {h['excerpt'][:420]}"
            for h in hits
        ]
        return "Learned document knowledge matches:\n" + "\n".join(lines)

    def build_context_for_paths(
        self,
        paths: list[str],
        *,
        query: str = "",
        max_total_chars: int = 6000,
    ) -> str:
        """Build a compact prompt block with REAL extracted content for attached files."""
        blocks: list[str] = []
        used = 0
        for raw in paths:
            p = Path(str(raw))
            if not p.is_file():
                continue
            if p.suffix.lower() in IMAGE_EXTS:
                blocks.append(f"• {p.name} (image attached visually)")
                continue

            doc = self.find_by_path_or_name(str(p))
            if doc is not None:
                chunks = list(doc.get("chunks") or [])
                if query and len(chunks) > 2:
                    # Pick query-relevant chunks first when a user asks a specific question
                    q_toks = tokenize(query)
                    if q_toks:
                        sc = bm25_scores(q_toks, [tokenize(c) for c in chunks])
                        order = sorted(range(len(chunks)), key=lambda i: -sc[i])[:3]
                        selected = [chunks[i] for i in sorted(order)]
                    else:
                        selected = chunks[:2]
                else:
                    selected = chunks[:3]
                body = "\n---\n".join(selected)
                header = f"• {doc['name']} ({doc['kind']}, {doc.get('chars', len(body))} chars, {len(chunks)} chunks — saved in knowledge memory):"
            else:
                extracted = extract_file_text(p, max_chars=4000)
                if not extracted.get("ok"):
                    blocks.append(f"• {p.name}: [{extracted.get('error', 'unreadable')}]")
                    continue
                body = extracted.get("text") or extracted.get("note") or ""
                header = f"• {p.name} ({extracted.get('kind', 'file')}):"

            budget = max(400, max_total_chars - used - len(header) - 8)
            if used >= max_total_chars:
                break
            excerpt = body[:budget].strip()
            block = f"{header}\n{excerpt}"
            blocks.append(block)
            used += len(block) + 2

        if not blocks:
            return ""
        return "[ATTACHED_FILE_CONTENT — read directly and answer accurately]\n" + "\n\n".join(blocks)


_store_singleton: KnowledgeStore | None = None
_store_lock = threading.Lock()


def get_knowledge_store() -> KnowledgeStore:
    global _store_singleton
    with _store_lock:
        if _store_singleton is None:
            _store_singleton = KnowledgeStore()
        return _store_singleton
