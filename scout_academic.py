"""
scout_academic.py — AcademicScout: ArXiv research papers + optional PubMed.

Uses defusedxml to parse ArXiv's Atom feed safely (anti XML-injection /
billion-laughs), and NCBI E-utilities for PubMed when enabled.
"""
from __future__ import annotations

import os
import re
import logging

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore

try:
    import defusedxml.ElementTree as ET
except ImportError:
    ET = None  # type: ignore

from scout_web import SearchResult

logger = logging.getLogger("Kingdom2.ScoutAcademic")

ARXIV_API  = "http://export.arxiv.org/api/query"
PUBMED_ESEARCH  = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
PUBMED_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
ATOM_NS    = {"atom": "http://www.w3.org/2005/Atom"}


def _env_bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    return default if val is None else val.strip().lower() not in ("0", "false", "no", "")


async def _search_arxiv(query: str, max_results: int) -> list[SearchResult]:
    if httpx is None or ET is None:
        return []
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                ARXIV_API,
                params={"search_query": f"all:{query}", "start": 0, "max_results": max_results, "sortBy": "relevance"},
            )
            resp.raise_for_status()

        root = ET.fromstring(resp.text)
        results = []
        for entry in root.findall("atom:entry", ATOM_NS):
            title   = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ATOM_NS) or "Untitled").strip())
            summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ATOM_NS) or "").strip())
            results.append(SearchResult(
                title=title, url=(entry.findtext("atom:id", "", ATOM_NS) or "").strip(),
                excerpt=summary[:400], score=0.0,
            ))
        return results
    except Exception as e:
        logger.warning(f"ArXiv search failed: {e}")
        return []


async def _search_pubmed(query: str, max_results: int) -> list[SearchResult]:
    """NCBI E-utilities: esearch for IDs, esummary for titles."""
    if httpx is None:
        return []
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            search_resp = await client.get(
                PUBMED_ESEARCH,
                params={"db": "pubmed", "term": query, "retmode": "json", "retmax": max_results},
            )
            search_resp.raise_for_status()
            id_list = search_resp.json().get("esearchresult", {}).get("idlist", [])

            if not id_list:
                return []

            summary_resp = await client.get(
                PUBMED_ESUMMARY,
                params={"db": "pubmed", "id": ",".join(id_list), "retmode": "json"},
            )
            summary_resp.raise_for_status()
            docs = summary_resp.json().get("result", {})

        results = []
        for pmid in id_list:
            doc   = docs.get(pmid, {})
            title = doc.get("title", "Untitled")
            results.append(SearchResult(
                title=title,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                excerpt=f"PubMed ID: {pmid}. {title}"[:400],
                score=0.0,
            ))
        return results
    except Exception as e:
        logger.warning(f"PubMed search failed: {e}")
        return []


class AcademicScout:
    name = "academic"
    CONFIDENCE = 0.85

    def __init__(self, enabled: bool = True, pubmed_enabled: bool = False):
        self.enabled = enabled
        self.pubmed_enabled = pubmed_enabled

    @classmethod
    def from_env(cls) -> "AcademicScout":
        return cls(
            enabled=_env_bool("SCOUT_ACADEMIC_ENABLED", True),
            pubmed_enabled=_env_bool("SCOUT_PUBMED_ENABLED", False),
        )

    @property
    def available(self) -> bool:
        return self.enabled and httpx is not None and ET is not None

    @property
    def confidence(self) -> float:
        return self.CONFIDENCE

    async def raw(self, query: str, max_results: int = 3) -> list[SearchResult]:
        if not self.enabled:
            return []
        results = await _search_arxiv(query, max_results)
        if self.pubmed_enabled:
            results += await _search_pubmed(query, max_results)
        return results
