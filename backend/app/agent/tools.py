import httpx
from typing import Any
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS

from ..db.postgres import get_pool
from ..db.redis import get_cache


import re

async def search_web(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    results = []

    ddgs = DDGS()
    try:
        for r in ddgs.text(query, max_results=max_results):
            results.append({
                "title": r.get("title", ""),
                "url": r.get("href", ""),
                "snippet": r.get("body", ""),
            })
    except Exception:
        pass

    clean_query = re.sub(r'\b(analysis|news|strategic|moves|company|202[0-9]|recent|information)\b', '', query).strip()
    if not clean_query:
        clean_query = query

    try:
        hdrs = {
            "User-Agent": "CompetitiveRadar/1.0 (research agent; contact@radar.dev)",
        }
        async with httpx.AsyncClient(timeout=10.0, headers=hdrs) as client:
            resp = await client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": clean_query,
                    "format": "json",
                    "srlimit": max_results,
                },
            )
            data = resp.json()
            seen_urls = {r["url"] for r in results}
            for r in data.get("query", {}).get("search", []):
                page_title = r.get("title", "")
                page_url = f"https://en.wikipedia.org/wiki/{page_title.replace(' ', '_')}"
                if page_url in seen_urls:
                    continue
                results.append({
                    "title": page_title,
                    "url": page_url,
                    "snippet": r.get("snippet", "").replace("<span class=\"searchmatch\">", "").replace("</span>", ""),
                })
    except Exception:
        pass

    if not results:
        results.append({"error": f"No results found for '{query}'"})

    try:
        r = get_cache()
        await r.lpush("search_queries", query)
    except Exception:
        pass
    return results


async def _wikipedia_fallback(domain_name: str) -> str | None:
    hdrs = {"User-Agent": "CompetitiveRadar/1.0 (research agent; contact@radar.dev)"}
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=hdrs) as client:
            resp = await client.get(
                "https://en.wikipedia.org/w/api.php",
                params={"action": "query", "list": "search", "srsearch": domain_name, "format": "json", "srlimit": 1},
            )
            data = resp.json()
            pages = data.get("query", {}).get("search", [])
            if not pages:
                return None
            title = pages[0]["title"]
            page_url = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
            page_resp = await client.get(page_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
            soup = BeautifulSoup(page_resp.text, "lxml")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()
            lines = [l.strip() for l in soup.get_text(separator="\n", strip=True).splitlines() if l.strip()]
            text = "\n".join(lines[:200])
            return f"[Page SPA — contenu reconstruit via Wikipedia]\n{text}" if text else None
    except Exception:
        return None


async def scrape_url(url: str) -> str:
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36"
            )
        }
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()

    lines = [line.strip() for line in soup.get_text(separator="\n", strip=True).splitlines() if line.strip()]
    raw_text = "\n".join(lines[:200])

    if len(raw_text) < 200:
        domain = url.split("/")[2] if "//" in url else url
        domain_name = domain.replace("www.", "").split(".")[0].capitalize()
        fallback = await _wikipedia_fallback(domain_name)
        if fallback:
            return fallback

    return raw_text


async def vector_search(query: str, k: int = 5) -> list[dict[str, Any]]:
    pool = get_pool()
    async with pool.acquire() as conn:
        has_embeddings = await conn.fetchval(
            "SELECT COUNT(*) FROM research_history WHERE embedding IS NOT NULL"
        )
        if has_embeddings == 0:
            rows = await conn.fetch(
                "SELECT url, company_name, summary FROM research_history ORDER BY created_at DESC LIMIT $1",
                k,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT url, company_name, summary,
                       embedding <-> (SELECT embedding FROM research_history
                                      WHERE embedding IS NOT NULL LIMIT 1) AS distance
                FROM research_history
                WHERE embedding IS NOT NULL
                ORDER BY distance
                LIMIT $1
                """,
                k,
            )
    return [dict(r) for r in rows]


async def query_db(sql: str) -> list[dict[str, Any]]:
    allowed_tables = ["research_history", "competitor_cache"]
    sql_lower = sql.lower()
    if not any(t in sql_lower for t in allowed_tables):
        return [{"error": "Only research_history and competitor_cache tables are allowed"}]

    pool = get_pool()
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql)
        return [dict(r) for r in rows]
    except Exception as e:
        return [{"error": str(e)[:200]}]


TOOL_REGISTRY = {
    "search_web": {
        "description": "Search the web for information about a company or topic",
        "handler": search_web,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    "scrape_url": {
        "description": "Extract clean text content from a webpage",
        "handler": scrape_url,
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL to scrape"},
            },
            "required": ["url"],
        },
    },
    "vector_search": {
        "description": "Search past research similar to a query",
        "handler": vector_search,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Semantic search query"},
                "k": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    "query_db": {
        "description": "Run a SQL query on the research database",
        "handler": query_db,
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "SQL query"},
            },
            "required": ["sql"],
        },
    },
}


async def execute_tool(name: str, params: dict) -> Any:
    tool = TOOL_REGISTRY.get(name)
    if not tool:
        raise ValueError(f"Unknown tool: {name}")
    return await tool["handler"](**params)
