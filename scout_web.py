"""
scout_web.py — WebScout: general web research (Tavily primary, DDG fallback)

This is the direct successor to the old scout.py engine logic, wrapped as a
Ranger-compatible Scout. No circular import on ranger.py — SearchResult lives
here and every other scout_*.py imports it from this module.
"""
from __future__ import annotations

import os
import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

try:
    from tavily import AsyncTavilyClient
except ImportError:
    AsyncTavilyClient = None  # type: ignore

# duckduckgo-search >= 7.0 REMOVED AsyncDDGS entirely (sync DDGS only), and
# requirements.txt doesn't pin the package — so on any fresh install the old
# `from duckduckgo_search import AsyncDDGS` quietly set AsyncDDGS = None and
# the DDG fallback became dead code (the "not installed" warning fired even
# though the package IS installed). Import both flavors: AsyncDDGS if the
# installed version still has it (<= 6.x), sync DDGS otherwise — driven from
# a worker thread via asyncio.to_thread in _search_ddg below. Same graceful
# posture as before: neither importable -> warn once per call, return [].
try:
    from duckduckgo_search import AsyncDDGS
except ImportError:
    AsyncDDGS = None  # type: ignore
try:
    from duckduckgo_search import DDGS
except ImportError:
    DDGS = None  # type: ignore

logger = logging.getLogger("Kingdom2.ScoutWeb")

# Hard wall-clock timeout (seconds) for a SINGLE engine call (Tavily or DDG).
# Same class of bug already fixed on the Smuggler's LLM calls with
# SMUG_TURN_TIMEOUT: neither SDK call here had an explicit timeout, so one
# hung HTTP connection kept the whole scout await pending forever — never a
# failure, so the Tavily→DDG fallback never got its turn and the calling
# Circle turn just sat there. asyncio.wait_for was chosen over each SDK's
# native option deliberately (both were checked first):
#   • Tavily's search(timeout=...) kwarg only exists in newer SDK releases
#     (unpinned in requirements.txt — older installs would TypeError), and
#     its default is 60s per HTTP request, not total wall clock.
#   • AsyncDDGS/DDGS take a per-op timeout in the constructor, but again
#     per-HTTP-op, not total.
# wait_for is version-agnostic and bounds TOTAL elapsed time, which is what
# actually frees the caller. The per-engine placement (inside _search_tavily
# / _search_ddg, not around raw()) is intentional: a hung Tavily must still
# leave the DDG fallback its own full window.
SCOUT_CALL_TIMEOUT = float(os.environ.get("SCOUT_TIMEOUT", "15"))


@dataclass
class SearchResult:
    title:   str
    url:     str
    excerpt: str
    score:   float = 0.0


async def _search_tavily(query: str, api_key: str, max_results: int = 3) -> list[SearchResult]:
    if AsyncTavilyClient is None:
        logger.warning("tavily-python not installed — pip install tavily-python")
        return []
    try:
        client  = AsyncTavilyClient(api_key=api_key)
        resp    = await asyncio.wait_for(
            client.search(query, max_results=max_results),
            timeout=SCOUT_CALL_TIMEOUT,
        )
        results = []
        for r in resp.get("results", []):
            results.append(SearchResult(
                title   = r.get("title",   "Untitled"),
                url     = r.get("url",     ""),
                excerpt = r.get("content", r.get("snippet", ""))[:400],
                score   = float(r.get("score", 0.0)),
            ))
        return results
    except asyncio.TimeoutError:
        # Timeout = real failure: return [] so raw() proceeds to the DDG
        # fallback instead of waiting on a dead connection forever.
        logger.warning(f"Tavily search timed out after {SCOUT_CALL_TIMEOUT:.0f}s")
        return []
    except Exception as e:
        logger.warning(f"Tavily search failed: {e}")
        return []


def _ddg_sync(query: str, max_results: int) -> list:
    """Sync DDG text search — the only client duckduckgo-search >= 7.0 ships.
    Runs in a worker thread via asyncio.to_thread (never on the event loop).
    DDGS's own per-op timeout is set from SCOUT_CALL_TIMEOUT too, so even in
    the worst case (wait_for gives up but to_thread can't cancel a running
    thread) the zombie thread self-terminates on its own HTTP timeout instead
    of living forever."""
    with DDGS(timeout=max(1, int(SCOUT_CALL_TIMEOUT))) as ddgs:
        return ddgs.text(query, max_results=max_results)


async def _search_ddg(query: str, max_results: int = 3) -> list[SearchResult]:
    try:
        if AsyncDDGS is not None:
            # duckduckgo-search <= 6.x — original async client, kept for
            # installs that still have it.
            async def _run_legacy():
                async with AsyncDDGS() as ddgs:
                    return await ddgs.atext(query, max_results=max_results)
            raw = await asyncio.wait_for(_run_legacy(), timeout=SCOUT_CALL_TIMEOUT)
        elif DDGS is not None:
            # duckduckgo-search >= 7.0 — sync-only client, driven from a
            # worker thread. Result dict shape (title/href/body) is unchanged
            # across versions, so the mapping below stays identical.
            raw = await asyncio.wait_for(
                asyncio.to_thread(_ddg_sync, query, max_results),
                timeout=SCOUT_CALL_TIMEOUT,
            )
        else:
            logger.warning("duckduckgo-search not installed — pip install duckduckgo-search")
            return []
        return [
            SearchResult(title=r.get("title", "Untitled"), url=r.get("href", ""), excerpt=r.get("body", "")[:400])
            for r in (raw or [])
        ]
    except asyncio.TimeoutError:
        logger.warning(f"DuckDuckGo search timed out after {SCOUT_CALL_TIMEOUT:.0f}s")
        return []
    except Exception as e:
        logger.warning(f"DuckDuckGo search failed: {e}")
        return []


class WebScout:
    ENGINE_TAVILY = "tavily"
    ENGINE_DDG    = "ddg"
    name = "web"

    CONFIDENCE_TAVILY = 0.40
    CONFIDENCE_DDG    = 0.30

    def __init__(self, engine: str = "tavily", api_key: Optional[str] = None):
        self.engine  = engine
        self.api_key = api_key or os.environ.get("SCOUT_API_KEY", "")
        if self.engine == self.ENGINE_TAVILY and not self.api_key:
            logger.info("WebScout: no SCOUT_API_KEY — falling back to DDG")
            self.engine = self.ENGINE_DDG
        # tracks which engine actually served the last request, for confidence tagging
        self._last_engine_used = self.engine

    @classmethod
    def from_env(cls) -> "WebScout":
        return cls(engine=os.environ.get("SCOUT_ENGINE", "tavily"), api_key=os.environ.get("SCOUT_API_KEY", ""))

    @property
    def available(self) -> bool:
        return True  # DDG needs no key, always usable as last resort

    @property
    def confidence(self) -> float:
        return self.CONFIDENCE_TAVILY if self._last_engine_used == self.ENGINE_TAVILY else self.CONFIDENCE_DDG

    async def raw(self, query: str, max_results: int = 3) -> list[SearchResult]:
        if self.engine == self.ENGINE_TAVILY and self.api_key:
            results = await _search_tavily(query, self.api_key, max_results)
            if results:
                self._last_engine_used = self.ENGINE_TAVILY
                return results
            logger.info("Tavily returned no results, trying DDG fallback")
        self._last_engine_used = self.ENGINE_DDG
        return await _search_ddg(query, max_results)
