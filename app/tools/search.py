"""
多引擎智能搜索系统
四引擎协同：Tavily(广泛搜索) + Exa(语义搜索) + Firecrawl(深度爬取) + Jina(免费fallback)
"""
import time
import asyncio
import logging
from typing import Optional
from dataclasses import dataclass, field

import httpx

from app.config import settings
from app.models.schemas import SearchResult

logger = logging.getLogger(__name__)


@dataclass
class SearchResponse:
    """搜索响应"""
    results: list[SearchResult]
    success: bool = True
    error: Optional[str] = None
    source: str = ""
    elapsed_ms: float = 0


class SearchClient:
    """多引擎智能搜索客户端"""

    def __init__(self):
        self._http_client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=30.0)
        return self._http_client

    async def close(self):
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    # ========== 核心搜索方法 ==========

    async def search(self, query: str, source: Optional[str] = None, max_results: int = 10) -> SearchResponse:
        """单引擎搜索（兼容旧接口）"""
        source = source or settings.search_provider
        try:
            if source == "tavily":
                return await self._search_tavily(query, max_results)
            elif source == "exa":
                return await self._search_exa(query, max_results)
            elif source == "firecrawl":
                return await self._search_firecrawl(query, max_results)
            elif source == "jina":
                return await self._search_jina(query, max_results)
            else:
                return await self._search_jina(query, max_results)  # 默认fallback到Jina
        except Exception as e:
            logger.error(f"搜索失败 ({source}): {e}")
            # 任何引擎失败都 fallback 到 Jina
            if source != "jina":
                logger.info(f"Fallback 到 Jina Reader 搜索")
                try:
                    return await self._search_jina(query, max_results)
                except Exception as e2:
                    logger.error(f"Jina fallback 也失败: {e2}")
            return SearchResponse(results=[], success=False, error=str(e), source=source)

    async def search_with_strategy(self, query: str, max_results: int = 10) -> SearchResponse:
        """
        多引擎策略搜索 - 充分利用各引擎优势
        第一轮: Tavily 广泛搜索获取概览
        第二轮: Exa 语义搜索补充相关内容
        fallback: Jina Reader
        结果去重合并，按 reliability_score 排序
        """
        all_results: list[SearchResult] = []
        sources_used: list[str] = []

        # 第一轮: Tavily + Exa 并行搜索
        tavily_task = self._safe_search(self._search_tavily, query, max_results)
        exa_task = self._safe_search(self._search_exa, query, max_results)

        responses = await asyncio.gather(tavily_task, exa_task)

        for resp in responses:
            if resp and resp.success:
                all_results.extend(resp.results)
                sources_used.append(resp.source)

        # 如果两个都失败了，用 Jina fallback
        if not all_results:
            jina_resp = await self._safe_search(self._search_jina, query, max_results)
            if jina_resp and jina_resp.success:
                all_results.extend(jina_resp.results)
                sources_used.append("jina")

        # 去重（按URL）并排序
        seen_urls = set()
        unique_results = []
        for r in sorted(all_results, key=lambda x: x.reliability_score, reverse=True):
            if r.url not in seen_urls:
                seen_urls.add(r.url)
                unique_results.append(r)

        return SearchResponse(
            results=unique_results[:max_results],
            success=len(unique_results) > 0,
            source="+".join(sources_used),
            elapsed_ms=0,
        )

    async def search_multiple(self, queries: list[str], source: Optional[str] = None, max_results_per_query: int = 5) -> list[SearchResponse]:
        """批量搜索"""
        if settings.search_strategy == "multi_engine" and source is None:
            tasks = [self.search_with_strategy(q, max_results_per_query) for q in queries]
        else:
            tasks = [self.search(q, source=source, max_results=max_results_per_query) for q in queries]
        return await asyncio.gather(*tasks)

    async def search_directions(
        self,
        directions: list,  # list[ResearchDirection]
        max_results_per_query: int = 5,
        max_concurrent: int = 3,
    ) -> dict[str, SearchResponse]:
        """
        按方向并行搜索，返回 {direction_id: SearchResponse}
        
        将所有方向的 keywords 展平 → 限流并行搜索 → 按 direction_id 归组结果。
        复用 search_with_strategy 的多引擎策略搜索。
        
        Args:
            max_concurrent: 最大并发搜索数（防止触发搜索引擎限流429）
        """
        if not directions:
            return {}

        # 构建展平的任务列表，同时记录每个任务对应的 direction_id
        task_map: list[tuple[str, str]] = []  # (direction_id, keyword)
        for direction in directions:
            for keyword in direction.keywords[:3]:  # 每方向最多3个关键词，控制搜索量
                task_map.append((direction.direction_id, keyword))

        if not task_map:
            return {}

        # 使用信号量限制并发，防止触发搜索引擎429限流
        semaphore = asyncio.Semaphore(max_concurrent)

        async def _throttled_search(keyword: str) -> SearchResponse:
            async with semaphore:
                if settings.search_strategy == "multi_engine":
                    return await self.search_with_strategy(keyword, max_results_per_query)
                else:
                    return await self.search(keyword, max_results=max_results_per_query)

        # 限流并行执行所有搜索任务
        search_tasks = [_throttled_search(keyword) for _, keyword in task_map]
        responses = await asyncio.gather(*search_tasks, return_exceptions=True)

        # 按 direction_id 归组结果（过滤异常）
        direction_results: dict[str, list[SearchResult]] = {}
        direction_sources: dict[str, list[str]] = {}

        for (direction_id, _), resp in zip(task_map, responses):
            if isinstance(resp, Exception):
                logger.warning(f"搜索任务失败 (方向: {direction_id}): {resp}")
                continue
            if resp and resp.success:
                if direction_id not in direction_results:
                    direction_results[direction_id] = []
                    direction_sources[direction_id] = []
                direction_results[direction_id].extend(resp.results)
                if resp.source:
                    direction_sources[direction_id].append(resp.source)

        # 对每个方向的结果去重并排序
        result: dict[str, SearchResponse] = {}
        for direction_id in direction_results:
            seen_urls = set()
            unique_results = []
            for r in sorted(
                direction_results[direction_id],
                key=lambda x: x.reliability_score,
                reverse=True,
            ):
                if r.url not in seen_urls:
                    seen_urls.add(r.url)
                    unique_results.append(r)

            result[direction_id] = SearchResponse(
                results=unique_results[:max_results_per_query * 3],  # 每方向保留较多结果供过滤
                success=len(unique_results) > 0,
                source="+".join(set(direction_sources.get(direction_id, []))),
            )

        return result

    async def deep_read(self, url: str) -> Optional[str]:
        """
        使用 Firecrawl 深度读取单个URL内容（返回Markdown）
        用于验证阶段深入读取关键来源
        """
        try:
            client = await self._get_client()
            resp = await client.post(
                "https://api.firecrawl.dev/v1/scrape",
                headers={"Authorization": f"Bearer {settings.firecrawl_api_key}"},
                json={"url": url, "formats": ["markdown"]},
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("data", {}).get("markdown", "")
        except Exception as e:
            logger.error(f"Firecrawl 深度读取失败: {e}")
            # fallback 到 Jina Reader 读取
            try:
                client = await self._get_client()
                resp = await client.get(
                    f"https://r.jina.ai/{url}",
                    headers={"Accept": "text/markdown"},
                )
                if resp.status_code == 200:
                    return resp.text
            except Exception:
                pass
            return None

    # ========== 各引擎实现 ==========

    async def _safe_search(self, search_fn, query: str, max_results: int) -> Optional[SearchResponse]:
        """安全包装，捕获异常"""
        try:
            return await search_fn(query, max_results)
        except Exception as e:
            logger.warning(f"搜索引擎调用失败: {e}")
            return None

    async def _search_tavily(self, query: str, max_results: int) -> SearchResponse:
        """Tavily搜索 - AI结构化摘要，主力广泛搜索"""
        client = await self._get_client()
        start = time.time()

        resp = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": settings.tavily_api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "advanced",
                "include_answer": True,
            },
        )
        elapsed = (time.time() - start) * 1000
        resp.raise_for_status()
        data = resp.json()

        results = []
        for item in data.get("results", []):
            results.append(SearchResult(
                title=item.get("title", ""),
                snippet=item.get("content", "")[:500],
                url=item.get("url", ""),
                reliability_score=min(item.get("score", 0.7), 1.0),
            ))

        return SearchResponse(results=results, success=True, source="tavily", elapsed_ms=elapsed)

    async def _search_exa(self, query: str, max_results: int) -> SearchResponse:
        """Exa搜索 - AI语义搜索，找语义相似内容"""
        client = await self._get_client()
        start = time.time()

        resp = await client.post(
            "https://api.exa.ai/search",
            headers={
                "x-api-key": settings.exa_api_key,
                "Content-Type": "application/json",
            },
            json={
                "query": query,
                "num_results": max_results,
                "type": "auto",
                "contents": {
                    "text": {"max_characters": 500}
                },
            },
        )
        elapsed = (time.time() - start) * 1000
        resp.raise_for_status()
        data = resp.json()

        results = []
        for item in data.get("results", []):
            results.append(SearchResult(
                title=item.get("title", ""),
                snippet=item.get("text", "")[:500],
                url=item.get("url", ""),
                reliability_score=0.75,
            ))

        return SearchResponse(results=results, success=True, source="exa", elapsed_ms=elapsed)

    async def _search_firecrawl(self, query: str, max_results: int) -> SearchResponse:
        """Firecrawl搜索 - 搜索+内容提取一体"""
        client = await self._get_client()
        start = time.time()

        resp = await client.post(
            "https://api.firecrawl.dev/v1/search",
            headers={"Authorization": f"Bearer {settings.firecrawl_api_key}"},
            json={
                "query": query,
                "limit": max_results,
            },
        )
        elapsed = (time.time() - start) * 1000
        resp.raise_for_status()
        data = resp.json()

        results = []
        for item in data.get("data", []):
            results.append(SearchResult(
                title=item.get("title", "") or item.get("metadata", {}).get("title", ""),
                snippet=item.get("markdown", "")[:500] if item.get("markdown") else item.get("description", "")[:500],
                url=item.get("url", ""),
                reliability_score=0.8,
            ))

        return SearchResponse(results=results, success=True, source="firecrawl", elapsed_ms=elapsed)

    async def _search_jina(self, query: str, max_results: int) -> SearchResponse:
        """Jina Reader搜索 - 免费，无需API Key"""
        client = await self._get_client()
        start = time.time()

        resp = await client.get(
            f"https://s.jina.ai/{query}",
            headers={
                "Accept": "application/json",
                "X-Retain-Images": "none",
            },
        )
        elapsed = (time.time() - start) * 1000

        results = []
        if resp.status_code == 200:
            data = resp.json()
            for item in data.get("data", [])[:max_results]:
                results.append(SearchResult(
                    title=item.get("title", ""),
                    snippet=item.get("description", "")[:500] or item.get("content", "")[:500],
                    url=item.get("url", ""),
                    reliability_score=0.6,
                ))

        return SearchResponse(
            results=results,
            success=len(results) > 0,
            source="jina",
            elapsed_ms=elapsed,
        )
