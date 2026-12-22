"""
scout_hermit.py — HermitScout: the King's manual research queue.

Reads data2/hermit_queue/hermit_*.md files in the format written by
hermit.py's queue_file() (see hermit.py: HERMIT_QUEUE_DIR, queue_file). This
Scout only *peeks* at the queue for relevant notes — it never moves/consumes
files. It is the queue's only reader: hermit.load_queued_files, which promised
the Muse would consume it, never had a caller and was removed on 12/10
(DA_FARE 88). With `--queue` refused, nothing writes here today.
"""
from __future__ import annotations

import os
import re
import logging
# The single table of K2's paths. A module with no dependencies: importing it
# cannot break anything, and it is what lets preflight.py and the
# benches read the SAME fallbacks that this file uses.
from typing import Optional
from circle_paths import circle_path
from pathlib import Path

try:
    import aiofiles
except ImportError:
    aiofiles = None  # type: ignore

from scout_web import SearchResult

logger = logging.getLogger("Kingdom2.ScoutHermit")

HERMIT_QUEUE_DIR = circle_path("HERMIT_QUEUE")

# Matches hermit.py's queue_file() wrapper exactly:
#   <!-- hermit_meta
#   source_name: ...
#   domain_hint: ...
#   reunion_id: ...
#   queued_at: ...
#   original_file: ...
#   -->
_META_BLOCK_RE = re.compile(r"<!--\s*hermit_meta.*?-->\s*", re.DOTALL)

# Basic IT/EN stop-words so relevance scoring isn't dominated by articles/prepositions
STOP_WORDS = {
    "il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "di", "a", "da", "in",
    "con", "su", "per", "tra", "fra", "e", "o", "ma", "se", "che", "non", "del",
    "al", "nel", "the", "an", "and", "or", "but", "on", "for", "to", "with", "is", "of",
}


def _parse_meta(raw: str) -> dict:
    meta = {}
    for key in ("source_name", "domain_hint", "reunion_id"):
        m = re.search(rf"{key}:\s*(.+)", raw)
        if m:
            meta[key] = m.group(1).strip()
    return meta


def _relevance(query_tokens: set[str], note_text: str) -> float:
    note_tokens = set(re.findall(r"[a-z0-9]+", note_text.lower()))
    q_clean = query_tokens - STOP_WORDS
    n_clean = note_tokens - STOP_WORDS

    if not q_clean or not n_clean:
        return 0.0
    overlap = q_clean & n_clean
    return len(overlap) / max(len(q_clean), 1)


class HermitScout:
    name = "hermit"
    CONFIDENCE = 0.70
    MIN_RELEVANCE = 0.15

    def __init__(self, queue_dir: Optional[str] = None):
        # 03/08 — same defect as the Tower, found while checking whether it was only
        # its own: it was NOT. The default was the module constant
        # HERMIT_QUEUE_DIR, frozen at import, while `from_env()` reads
        # at call time. Reproduced: HermitScout() and HermitScout.from_env()
        # gave two different queues after an environment change. A bench that
        # builds one and expects the other queue does not notice: it reads
        # an empty folder and concludes "no pattern".
        self.queue_dir = Path(queue_dir or circle_path("HERMIT_QUEUE"))

    @classmethod
    def from_env(cls) -> "HermitScout":
        return cls(queue_dir=circle_path("HERMIT_QUEUE"))

    @property
    def available(self) -> bool:
        try:
            return self.queue_dir.exists() and any(self.queue_dir.glob("hermit_*.md"))
        except Exception:
            return False

    @property
    def confidence(self) -> float:
        return self.CONFIDENCE

    async def raw(self, query: str, max_results: int = 3) -> list[SearchResult]:
        if not self.available:
            return []

        query_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
        scored: list[tuple[float, SearchResult]] = []

        for md_file in sorted(self.queue_dir.glob("hermit_*.md")):
            try:
                if aiofiles is not None:
                    async with aiofiles.open(md_file, mode="r", encoding="utf-8") as f:
                        raw_text = await f.read()
                else:
                    raw_text = md_file.read_text(encoding="utf-8")
            except Exception as e:
                logger.warning(f"[HermitScout] Could not read {md_file}: {e}")
                continue

            meta    = _parse_meta(raw_text)
            content = _META_BLOCK_RE.sub("", raw_text).strip()
            source_name = meta.get("source_name", "hermit")
            domain_hint = meta.get("domain_hint", "cross_domain")

            note_text = f"{source_name} {domain_hint} {content}"
            rel = _relevance(query_tokens, note_text)
            if rel < self.MIN_RELEVANCE:
                continue

            scored.append((rel, SearchResult(
                title   = f"King's note: {source_name}",
                url     = f"hermit://{md_file.name}",
                excerpt = content[:400],
                score   = rel,
            )))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [r for _, r in scored[:max_results]]
