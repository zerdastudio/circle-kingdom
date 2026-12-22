"""
scout_code.py — CodeScout: GitHub / StackOverflow, technical & code queries.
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

logger = logging.getLogger("Kingdom2.ScoutCode")

GITHUB_SEARCH_API = "https://api.github.com/search/repositories"


async def _search_github(query: str, max_results: int, token: Optional[str]) -> list[SearchResult]:
    if httpx is None:
        return []
    try:
        headers = {"Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                GITHUB_SEARCH_API,
                params={"q": query, "sort": "stars", "order": "desc", "per_page": max_results},
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()

        results = []
        for item in data.get("items", [])[:max_results]:
            desc = item.get("description") or ""
            results.append(SearchResult(
                title   = item.get("full_name", "Untitled"),
                url     = item.get("html_url", ""),
                excerpt = desc[:400],
                score   = float(item.get("stargazers_count", 0)) / 1000.0,
            ))
        return results
    except httpx.HTTPStatusError as e:
        logger.warning(f"GitHub API error/rate limit: HTTP {e.response.status_code}")
        return []
    except Exception as e:
        logger.warning(f"GitHub search failed: {e}")
        return []


async def _search_tavily_code(query: str, api_key: str, max_results: int) -> list[SearchResult]:
    if AsyncTavilyClient is None:
        return []
    try:
        client = AsyncTavilyClient(api_key=api_key)
        # Same hard wall-clock timeout as scout_web's engines (see the
        # SCOUT_CALL_TIMEOUT note there): _search_github above already had
        # httpx timeout=10.0, this Tavily fallback had none.
        resp   = await asyncio.wait_for(
            client.search(
                query, max_results=max_results, include_domains=["stackoverflow.com", "github.com"],
            ),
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
        logger.warning(f"Tavily code search timed out after {SCOUT_CALL_TIMEOUT:.0f}s")
        return []
    except Exception as e:
        logger.warning(f"Tavily code search failed: {e}")
        return []


class CodeScout:
    name = "code"
    CONFIDENCE = 0.45

    def __init__(self, github_token: Optional[str] = None, tavily_key: Optional[str] = None):
        self.github_token = github_token or os.environ.get("SCOUT_GITHUB_TOKEN", "")
        self.tavily_key   = tavily_key or os.environ.get("SCOUT_API_KEY", "")

    @classmethod
    def from_env(cls) -> "CodeScout":
        return cls()

    @property
    def available(self) -> bool:
        # GitHub's public search API works unauthenticated (lower rate limit),
        # so CodeScout is always at least somewhat usable.
        return httpx is not None

    @property
    def confidence(self) -> float:
        return self.CONFIDENCE

    async def raw(self, query: str, max_results: int = 3) -> list[SearchResult]:
        results = await _search_github(query, max_results, self.github_token or None)
        if not results and self.tavily_key:
            results = await _search_tavily_code(query, self.tavily_key, max_results)
        return results
