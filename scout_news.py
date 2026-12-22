"""
scout_news.py — NewsScout: recent events, model releases, market news.

Two backends, graceful degradation:
  1. NewsAPI.org (or compatible) if SCOUT_NEWS_KEY is set — dedicated news search.
  2. Tavily's topic="news" mode (reuses SCOUT_API_KEY) — recency-weighted results,
     no extra key required if WebScout's Tavily key is already configured.
  3. Neither configured -> unavailable, Ranger skips it. No crash.
"""
from __future__ import annotations

import os
import asyncio
import logging
from typing import Optional

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore

try:
    from tavily import AsyncTavilyClient
except ImportError:
    AsyncTavilyClient = None  # type: ignore

from scout_web import SearchResult, SCOUT_CALL_TIMEOUT

logger = logging.getLogger("Kingdom2.ScoutNews")

NEWSAPI_EVERYTHING = "https://newsapi.org/v2/everything"


async def _search_newsapi(query: str, api_key: str, max_results: int) -> list[SearchResult]:
    if httpx is None:
        return []
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                NEWSAPI_EVERYTHING,
                params={
                    "q": query,
                    "sortBy": "publishedAt",
                    "pageSize": max_results,
                    "language": "en",
                },
                headers={"X-Api-Key": api_key},
            )
            resp.raise_for_status()
            data = resp.json()

        results = []
        for a in data.get("articles", [])[:max_results]:
            source = (a.get("source") or {}).get("name", "news")
            title  = a.get("title", "Untitled")
            desc   = a.get("description") or a.get("content") or ""
            results.append(SearchResult(
                title   = f"{title} ({source})",
                url     = a.get("url", ""),
                excerpt = desc[:400],
                score   = 0.0,
            ))
        return results
    except httpx.HTTPStatusError as e:
        logger.warning(f"NewsAPI error: HTTP {e.response.status_code}")
        return []
    except Exception as e:
        logger.warning(f"NewsAPI search failed: {e}")
        return []


async def _search_tavily_news(query: str, api_key: str, max_results: int) -> list[SearchResult]:
    if AsyncTavilyClient is None:
        return []
    try:
        client = AsyncTavilyClient(api_key=api_key)
        # Same hard wall-clock timeout as scout_web's engines (see the
        # SCOUT_CALL_TIMEOUT note there): this Tavily fallback was the ONE
        # call in this file with no timeout at all — _search_newsapi above
        # already had httpx timeout=10.0. A hung fallback would have kept
        # the caller pending forever with no recovery.
        resp   = await asyncio.wait_for(
            client.search(query, max_results=max_results, topic="news", days=14),
            timeout=SCOUT_CALL_TIMEOUT,
        )
        results = []
        for r in resp.get("results", []):
            results.append(SearchResult(
                title   = r.get("title", "Untitled"),
                url     = r.get("url", ""),
                excerpt = r.get("content", r.get("snippet", ""))[:400],
                score   = float(r.get("score", 0.0)),
            ))
        return results
    except asyncio.TimeoutError:
        logger.warning(f"Tavily news search timed out after {SCOUT_CALL_TIMEOUT:.0f}s")
        return []
    except Exception as e:
        logger.warning(f"Tavily news search failed: {e}")
        return []


class NewsScout:
    name = "news"
    CONFIDENCE = 0.55

    def __init__(self, news_key: Optional[str] = None, tavily_key: Optional[str] = None):
        self.news_key   = news_key or os.environ.get("SCOUT_NEWS_KEY", "")
        self.tavily_key = tavily_key or os.environ.get("SCOUT_API_KEY", "")

    @classmethod
    def from_env(cls) -> "NewsScout":
        return cls()

    @property
    def available(self) -> bool:
        return bool(self.news_key) or bool(self.tavily_key)

    @property
    def confidence(self) -> float:
        return self.CONFIDENCE

    async def raw(self, query: str, max_results: int = 3) -> list[SearchResult]:
        if self.news_key:
            results = await _search_newsapi(query, self.news_key, max_results)
            if results:
                return results
            logger.info("NewsAPI returned nothing, trying Tavily news fallback")
        if self.tavily_key:
            return await _search_tavily_news(query, self.tavily_key, max_results)
        return []
