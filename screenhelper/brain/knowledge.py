"""Kho tri thức công ty (BM25 hỗ trợ tiếng Việt có dấu + không dấu) và bộ nạp Playbook trên macOS."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..config import app_dir, central_cache_dir, resource_dir, user_data_dir
from .intent import ItTopic, fold_vi

WORD_RE = re.compile(r"[0-9a-zA-ZÀ-ỹ_]+")
STOPWORDS = {
    "va", "la", "cua", "cho", "trong", "khi", "neu", "thi", "duoc", "khong", "co", "nay", "do",
    "mot", "cac", "nhung", "voi", "tren", "de", "tu", "den", "o", "tai", "the", "nao", "sao",
}

PLAYBOOK_FILES: dict[ItTopic | str, str] = {
    ItTopic.PRINTER: "printer.md",
    ItTopic.OFFICE: "office_activation.md",
    ItTopic.VPN: "vpn.md",
    ItTopic.NETWORK: "network.md",
    "common_errors": "common_errors.md",
}


def tokenize_vi(text: str) -> list[str]:
    if not text:
        return []
    out: list[str] = []
    for raw in WORD_RE.findall(text.lower()):
        if len(raw) < 2:
            continue
        folded = fold_vi(raw)
        if folded in STOPWORDS:
            continue
        out.append(folded)
        if raw != folded:
            out.append(raw)
    return out


@dataclass
class KnowledgeChunk:
    source: str
    heading: str
    content: str
    tokens: list[str]


def _split_markdown(text: str, source: str, max_chars: int = 800) -> list[KnowledgeChunk]:
    lines = text.splitlines()
    sections: list[tuple[str, list[str]]] = []
    cur_heading = source
    cur_lines: list[str] = []
    for line in lines:
        if line.lstrip().startswith("#"):
            if cur_lines:
                sections.append((cur_heading, cur_lines))
                cur_lines = []
            cur_heading = line.lstrip("#").strip() or source
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_heading, cur_lines))

    chunks: list[KnowledgeChunk] = []
    for heading, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if not body:
            continue
        buf = ""
        for para in re.split(r"\n\s*\n", body):
            para = para.strip()
            if not para:
                continue
            if buf and len(buf) + len(para) + 2 > max_chars:
                full = f"[{heading}]\n{buf}"
                chunks.append(KnowledgeChunk(source=source, heading=heading, content=buf, tokens=tokenize_vi(full)))
                buf = para
            else:
                buf = f"{buf}\n\n{para}".strip() if buf else para
        if buf:
            full = f"[{heading}]\n{buf}"
            chunks.append(KnowledgeChunk(source=source, heading=heading, content=buf, tokens=tokenize_vi(full)))
    return chunks


class KnowledgeBase:
    """Chỉ mục BM25 nhẹ trên RAM, tự nạp lại khi danh sách file thay đổi."""

    def __init__(self, dirs: list[Path] | None = None) -> None:
        self._dirs = dirs
        self._chunks: list[KnowledgeChunk] = []
        self._df: Counter[str] = Counter()
        self._avgdl: float = 1.0
        self._signature: tuple = ()

    def _active_dirs(self) -> list[Path]:
        if self._dirs is not None:
            return self._dirs
        return [
            user_data_dir() / "knowledge",
            app_dir() / "knowledge",
            central_cache_dir() / "knowledge",
            resource_dir() / "knowledge",
        ]

    def _compute_sig(self, files: list[Path]) -> tuple:
        sig = []
        for f in files:
            try:
                st = f.stat()
                sig.append((str(f), st.st_mtime_ns, st.st_size))
            except Exception:
                continue
        return tuple(sig)

    def refresh_if_needed(self) -> None:
        files: list[Path] = []
        seen_names: set[str] = set()
        for d in self._active_dirs():
            if not d.is_dir():
                continue
            for f in sorted(d.rglob("*")):
                if f.is_file() and f.suffix.lower() in {".md", ".txt"} and f.name.lower() != "readme.md":
                    rel = f.relative_to(d).as_posix()
                    if rel not in seen_names:
                        seen_names.add(rel)
                        files.append(f)
        sig = self._compute_sig(files)
        if sig == self._signature:
            return
        self._signature = sig
        chunks: list[KnowledgeChunk] = []
        for f in files:
            try:
                txt = f.read_text(encoding="utf-8", errors="replace")
                chunks.extend(_split_markdown(txt, f.name))
            except Exception:
                continue
        self._chunks = [c for c in chunks if c.tokens]
        self._df = Counter()
        for c in self._chunks:
            for tok in set(c.tokens):
                self._df[tok] += 1
        self._avgdl = (sum(len(c.tokens) for c in self._chunks) / len(self._chunks)) if self._chunks else 1.0

    def search(self, query: str, top_k: int = 4, k1: float = 1.5, b: float = 0.75) -> list[KnowledgeChunk]:
        self.refresh_if_needed()
        if not self._chunks:
            return []
        q_tokens = tokenize_vi(query)
        if not q_tokens:
            return []
        n_docs = len(self._chunks)
        scored: list[tuple[float, int]] = []
        for idx, ch in enumerate(self._chunks):
            tf = Counter(ch.tokens)
            dl = len(ch.tokens)
            score = 0.0
            for qt in q_tokens:
                f = tf.get(qt, 0)
                if not f:
                    continue
                df = self._df.get(qt, 0)
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                denom = f + k1 * (1.0 - b + b * dl / self._avgdl)
                score += idf * (f * (k1 + 1.0)) / denom
            if score > 0.15:
                scored.append((score, idx))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [self._chunks[i] for _, i in scored[:top_k]]


def load_playbook(key: ItTopic | str, central_dir: Path | None = None, res_dir: Path | None = None) -> str:
    fname = PLAYBOOK_FILES.get(key)
    if not fname:
        return ""
    candidates = [
        user_data_dir() / "playbooks" / fname,
        app_dir() / "playbooks" / fname,
        (central_dir or central_cache_dir()) / "playbooks" / fname,
        (res_dir or resource_dir()) / "playbooks" / fname,
    ]
    for p in candidates:
        try:
            if p.is_file():
                return p.read_text(encoding="utf-8", errors="replace").strip()
        except Exception:
            continue
    return ""
