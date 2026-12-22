"""
scout.py — The Scout: web research capability for Kingdom 2 (compat facade)

As of the Ranger upgrade, `Scout` is a thin backward-compatible wrapper around
`ranger.Ranger`. Anything that does `from scout import Scout` (circle_dragon.py)
or `from scout import pre_research, elder_research` keeps working unchanged —
under the hood, every search now fans out across WebScout / NewsScout /
AcademicScout / CodeScout / HermitScout instead of just Tavily/DDG.

If the Ranger stack (ranger.py + scout_web/news/academic/code/hermit.py) isn't
present for some reason, Scout falls back to the original single-engine
Tavily-then-DDG implementation so nothing crashes on a partial deployment.

Two modes (unchanged):
  search() — light, fast, 1 query.  Used during Circle real-time.
  study()  — deep, multi-query.     Used for Elder's independent study.

Connection points (set in circle.py, unchanged):
  1. PRE-FETCH before Formation A: Circle.run_output_reunion(subject, pre_research=True)
  2. ON-DEMAND in Elder's turn: elder_research() when memory is sparse.
"""
from __future__ import annotations

import os
import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("Kingdom2.Scout")

# How many memory patterns trigger automatic Scout fallback in Elder's turn
MIN_MEMORY_THRESHOLD = int(os.environ.get("SCOUT_MEMORY_THRESHOLD", "2"))

SCOUT_HEADER = "[SCOUT RESEARCH — current information from the web]"
SCOUT_FOOTER = "[END SCOUT RESEARCH]"

# Hard wall-clock timeout for a single legacy engine call. Mirrors
# scout_web.SCOUT_CALL_TIMEOUT (same env var, same default) but defined
# locally on purpose: this legacy path only runs when the Ranger stack —
# scout_web.py included — failed to import, so it can't borrow the constant.
_LEGACY_CALL_TIMEOUT = float(os.environ.get("SCOUT_TIMEOUT", "15"))


@dataclass
class SearchResult:
    title:   str
    url:     str
    excerpt: str
    score:   float = 0.0


def _format_results(query: str, results: list[SearchResult]) -> str:
    """Format search results for injection into Elder's system message (legacy path only)."""
    if not results:
        return ""
    lines = [SCOUT_HEADER, f'Query: "{query}"', "─" * 50]
    for i, r in enumerate(results, 1):
        domain = r.url.split("/")[2] if "//" in r.url else r.url
        lines.append(f"\nSource {i}: {r.title} ({domain})")
        lines.append(r.excerpt.strip())
    lines.append(f"\n{SCOUT_FOOTER}")
    return "\n".join(lines)


def _expand_topic(topic: str) -> list[str]:
    topic = topic.strip()
    return [topic, f"{topic} best practices 2025 2026", f"{topic} common mistakes risks"]


# ── TRY THE RANGER STACK FIRST ──────────────────────────────────────────────────

try:
    from ranger import Ranger
    from scout_web import WebScout
    from scout_news import NewsScout
    from scout_academic import AcademicScout
    from scout_code import CodeScout
    from scout_hermit import HermitScout
    _RANGER_AVAILABLE = True
except ImportError as e:
    _RANGER_AVAILABLE = False
    logger.warning(
        f"scout.py: Ranger stack not fully importable ({e}) — "
        f"falling back to legacy single-engine Scout (Tavily/DDG only)"
    )


# ── LEGACY ENGINES (fallback path only, used if Ranger stack missing) ──────────

async def _search_tavily(query: str, api_key: str, max_results: int = 3) -> list[SearchResult]:
    try:
        from tavily import AsyncTavilyClient
        client  = AsyncTavilyClient(api_key=api_key)
        resp    = await asyncio.wait_for(
            client.search(query, max_results=max_results),
            timeout=_LEGACY_CALL_TIMEOUT,
        )
        return [
            SearchResult(
                title=r.get("title", "Untitled"), url=r.get("url", ""),
                excerpt=r.get("content", r.get("snippet", ""))[:400], score=float(r.get("score", 0.0)),
            )
            for r in resp.get("results", [])
        ]
    except ImportError:
        raise RuntimeError("pip install tavily-python")
    except asyncio.TimeoutError:
        logger.warning(f"Tavily search timed out after {_LEGACY_CALL_TIMEOUT:.0f}s")
        return []
    except Exception as e:
        logger.warning(f"Tavily search failed: {e}")
        return []


async def _search_ddg(query: str, max_results: int = 3) -> list[SearchResult]:
    try:
        # NOTE: duckduckgo-search >= 7.0 removed AsyncDDGS, so on modern
        # installs this legacy DDG engine raises the RuntimeError below and
        # the legacy Scout degrades to Tavily-only. Deliberate: the full
        # AsyncDDGS/sync-DDGS repair lives in scout_web.py (the real path);
        # duplicating it in this fallback-of-a-fallback (only reachable when
        # the Ranger stack itself failed to import) isn't worth the second
        # copy to keep in sync. The timeout below is still applied because a
        # hang is a hang on any path.
        from duckduckgo_search import AsyncDDGS

        async def _run_ddg():
            async with AsyncDDGS() as ddgs:
                return await ddgs.atext(query, max_results=max_results)
        raw = await asyncio.wait_for(_run_ddg(), timeout=_LEGACY_CALL_TIMEOUT)
        return [
            SearchResult(title=r.get("title", "Untitled"), url=r.get("href", ""), excerpt=r.get("body", "")[:400])
            for r in (raw or [])
        ]
    except ImportError:
        raise RuntimeError("pip install duckduckgo-search")
    except asyncio.TimeoutError:
        logger.warning(f"DuckDuckGo search timed out after {_LEGACY_CALL_TIMEOUT:.0f}s")
        return []
    except Exception as e:
        logger.warning(f"DuckDuckGo search failed: {e}")
        return []


# ── SCOUT ──────────────────────────────────────────────────────────────────────

class Scout:
    """
    The Elder's research arm. Lightweight, async, engine-agnostic facade.

    Usage (unchanged):
        scout = Scout.from_env()
        text  = await scout.search(query)
        text  = await scout.study(topic)
    """

    ENGINE_TAVILY = "tavily"
    ENGINE_DDG    = "ddg"

    def __init__(
        self,
        engine:      str           = "tavily",
        api_key:     Optional[str] = None,
        max_light:   int           = 3,
        max_deep:    int           = 5,
    ):
        self.engine    = engine
        self.api_key   = api_key or os.environ.get("SCOUT_API_KEY", "")
        self.max_light = max_light
        self.max_deep  = max_deep

        if self.engine == self.ENGINE_TAVILY and not self.api_key:
            logger.warning("Scout: engine=tavily but SCOUT_API_KEY is not set. Falling back to DDG.")
            self.engine = self.ENGINE_DDG

        self._ranger: Optional["Ranger"] = None
        if _RANGER_AVAILABLE:
            web = WebScout(engine=self.engine, api_key=self.api_key)
            self._ranger = Ranger(
                web=web,
                news=NewsScout.from_env(),
                academic=AcademicScout.from_env(),
                code=CodeScout.from_env(),
                hermit=HermitScout.from_env(),
                max_results=max(self.max_light, self.max_deep),
                parallel=os.environ.get("SCOUT_PARALLEL", "1").strip().lower() not in ("0", "false", "no", ""),
            )
            logger.info(f"Scout ready (engine={self.engine}, delegating to Ranger)")
        else:
            logger.info(f"Scout ready (engine={self.engine}, legacy mode)")

    @classmethod
    def from_env(cls) -> "Scout":
        return cls(
            engine    = os.environ.get("SCOUT_ENGINE",    "tavily"),
            api_key   = os.environ.get("SCOUT_API_KEY",   ""),
            max_light = int(os.environ.get("SCOUT_MAX_LIGHT", "3")),
            max_deep  = int(os.environ.get("SCOUT_MAX_DEEP",  "5")),
        )

    async def search(self, query: str, context: str = "scout_search") -> str:
        """
        Light mode — 1 query, fast, for Circle real-time Elder turns.
        `context` is accepted for interface parity with ranger.Ranger.search()
        (so code written against either class is interchangeable) — the legacy
        fallback path below ignores it, since the old engines don't classify.
        """
        if self._ranger is not None:
            return await self._ranger.search(query, context=context)
        try:
            results = await self._run(query, self.max_light)
            if not results:
                return ""
            formatted = _format_results(query, results)
            logger.info(f"Scout search: {len(results)} results for '{query[:50]}'")
            return formatted
        except Exception as e:
            logger.warning(f"Scout.search failed (non-fatal): {e}")
            return ""

    async def study(self, topic: str, queries: Optional[list[str]] = None) -> str:
        """Deep mode — multiple queries, for Elder independent study sessions."""
        if self._ranger is not None:
            return await self._ranger.study(topic, queries)

        if queries is None:
            queries = _expand_topic(topic)

        all_results: list[SearchResult] = []
        seen_urls: set[str] = set()
        for q in queries:
            try:
                results = await self._run(q, self.max_deep)
                for r in results:
                    if r.url not in seen_urls:
                        all_results.append(r)
                        seen_urls.add(r.url)
                await asyncio.sleep(0.3)
            except Exception as e:
                logger.warning(f"Scout.study query '{q}' failed: {e}")
                continue

        if not all_results:
            return ""
        all_results.sort(key=lambda r: r.score, reverse=True)
        return _format_results(f"STUDY: {topic}", all_results[: self.max_deep * 2])

    async def _run(self, query: str, max_results: int) -> list[SearchResult]:
        """Legacy dispatch (Tavily→DDG). Only used if the Ranger stack is unavailable."""
        if self.engine == self.ENGINE_TAVILY and self.api_key:
            results = await _search_tavily(query, self.api_key, max_results)
            if results:
                return results
            logger.info("Tavily returned no results, trying DDG fallback")
        return await _search_ddg(query, max_results)


# ── INTEGRATION HELPERS (called from circle.py, unchanged signatures) ──────────

async def pre_research(scout: "Scout", subject: str) -> str:
    if scout is None:
        return ""
    return await scout.search(subject[:200])


async def elder_research(scout: Optional["Scout"], patterns: list, subject: str) -> str:
    if scout is None:
        return ""
    if len(patterns) >= MIN_MEMORY_THRESHOLD:
        return ""
    logger.info(f"Memory sparse ({len(patterns)} patterns < {MIN_MEMORY_THRESHOLD}), triggering Scout")
    return await scout.search(subject[:200])
