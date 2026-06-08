"""
Research Agent - 3层迭代式深度研究
Layer 1: 方向规划（LLM生成探索方向）
Layer 2: 并行搜索 + 深度读取 + LLM过滤
Layer 3: 覆盖度反思 + 补充搜索（最多2轮迭代）
"""
import asyncio
import json
import logging
from typing import Any, Optional

from app.agents.base_agent import BaseAgent
from app.config import settings
from app.tools.llm import LLMResponse
from app.tools.search import SearchClient, SearchResponse
from app.models.state import Phase
from app.models.schemas import (
    ResearchData,
    SearchResult,
    ResearchDirection,
    CoverageAssessment,
    DeepSource,
)
from prompts.research import (
    RESEARCH_SYSTEM_PROMPT,
    RESEARCH_USER_TEMPLATE,
    DIRECTION_PLANNING_PROMPT,
    SOURCE_FILTER_PROMPT,
    COVERAGE_REFLECTION_PROMPT,
    DEEP_ORGANIZE_PROMPT,
)

logger = logging.getLogger(__name__)


class ResearchAgent(BaseAgent):
    def __init__(self, **kwargs):
        self.search_client = SearchClient()
        super().__init__(phase=Phase.RESEARCH, **kwargs)

    def build_system_prompt(self, context: dict) -> str:
        return RESEARCH_SYSTEM_PROMPT

    def build_user_prompt(self, context: dict) -> str:
        topic = context.get("topic", "")
        intent = context.get("intent_result", {})
        return RESEARCH_USER_TEMPLATE.format(
            topic=topic,
            background=intent.get("background_summary", ""),
            narrative_type=intent.get("narrative_type", "knowledge_sharing"),
        )

    async def run(self, context: dict) -> list[ResearchData]:
        """3层迭代式深度研究流程

        Layer 1: 方向规划 - LLM分析topic生成3-5个探索方向
        Layer 2: 并行搜索 + 深度读取 + LLM过滤
        Layer 3: 覆盖度反思 + 补充搜索（最多N轮迭代）
        最终: 深度组织 - 利用完整内容提取精确数据点

        文档模式：如果用户选择 "仅基于文档"，跳过网络搜索，直接从文档提取研究数据
        """
        # 注入运行时上下文前缀
        self._ctx_prefix = context.get("_context_prefix", "")

        # 检查文档模式
        doc_mode = self._get_doc_mode(context)
        uploaded_docs = context.get("uploaded_docs", [])

        if doc_mode == "doc_only" and uploaded_docs:
            logger.info("文档模式: doc_only — 跳过网络搜索，直接从文档提取研究数据")
            return await self._research_from_documents(context, uploaded_docs)

        await self.progress.emit_progress(
            "Research Agent 开始3层迭代式深度研究",
            phase=self.phase.value,
            progress=0.0,
        )

        topic = context.get("topic", "")
        intent = context.get("intent_result", {})
        background = intent.get("background_summary", "")
        narrative_type = intent.get("narrative_type", "knowledge_sharing")

        # 如果有文档且为 doc_primary 模式，将文档内容追加到 background
        if doc_mode == "doc_primary" and uploaded_docs:
            doc_summary = await self._summarize_docs(uploaded_docs)
            background = f"{background}\n\n[上传文档内容摘要]\n{doc_summary}"
            logger.info(f"文档模式: doc_primary — 文档摘要已注入 background ({len(doc_summary)} 字符)")

        # ── Layer 1: 方向规划 (0% -> 10%) ─────────────────────────
        directions = await self._plan_directions(
            topic, background, narrative_type
        )
        logger.info(f"Layer 1 完成: 规划了 {len(directions)} 个探索方向")
        await self.progress.emit_progress(
            f"Layer 1 完成: 规划了 {len(directions)} 个探索方向",
            phase=self.phase.value,
            progress=0.1,
        )

        # ── Layer 2: 并行搜索 + 深度读取 + LLM过滤 (10% -> 50%) ──
        # 2a. 按方向并行搜索
        direction_results = await self.search_client.search_directions(directions)
        total_raw = sum(len(r.results) for r in direction_results.values())
        logger.info(f"Layer 2a: 搜索完成，获得 {total_raw} 条原始结果")

        await self.progress.emit_progress(
            f"Layer 2a: 搜索完成，获得 {sum(len(r.results) for r in direction_results.values())} 条原始结果",
            phase=self.phase.value,
            progress=0.25,
        )

        # 2b. LLM过滤: 对每个方向的结果做相关性过滤
        filtered_results: list[SearchResult] = []
        for direction in directions:
            direction_resp = direction_results.get(direction.direction_id)
            if direction_resp and direction_resp.results:
                relevant = await self._filter_results(direction, direction_resp.results)
                filtered_results.extend(relevant)

        # 去重（按URL）
        seen_urls = set()
        unique_filtered = []
        for r in filtered_results:
            if r.url not in seen_urls:
                seen_urls.add(r.url)
                unique_filtered.append(r)
        filtered_results = unique_filtered

        # 2c. 深度读取: 对top-N高reliability_score来源调用deep_read
        deep_read_count = settings.research_deep_read_count
        top_sources = sorted(
            filtered_results,
            key=lambda r: r.reliability_score,
            reverse=True,
        )[:deep_read_count]

        deep_sources = await self._batch_deep_read(top_sources)
        deep_read_urls = {s.url for s in top_sources}  # 跟踪已深度读取的URL

        logger.info(
            f"Layer 2 完成: 过滤后 {len(filtered_results)} 条结果, "
            f"深度读取 {len(deep_sources)}/{len(top_sources)} 个来源"
        )
        await self.progress.emit_progress(
            f"Layer 2 完成: 过滤后 {len(filtered_results)} 条结果, "
            f"深度读取 {len(deep_sources)}/{len(top_sources)} 个来源",
            phase=self.phase.value,
            progress=0.5,
        )

        # ── Layer 3: 覆盖度反思 + 补充搜索 (50% -> 80%) ──────────
        collected_results = list(filtered_results)  # 工作副本
        max_rounds = settings.research_max_reflection_rounds

        for round_idx in range(max_rounds):
            # 3a. 覆盖度评估
            assessment = await self._assess_coverage(topic, collected_results, context)

            if not assessment.needs_more_research:
                logger.info(
                    f"Layer 3 第{round_idx+1}轮反思: 覆盖度充足，无需补充搜索"
                )
                break

            logger.info(
                f"Layer 3 第{round_idx+1}轮反思: 发现 {len(assessment.gaps)} 个缺口, "
                f"补充搜索 {len(assessment.refined_keywords)} 个关键词"
            )

            # 3b. 补充搜索（只搜索缺口关键词）
            if assessment.refined_keywords:
                gap_responses = await self.search_client.search_multiple(
                    assessment.refined_keywords, max_results_per_query=5
                )
                gap_results: list[SearchResult] = []
                for resp in gap_responses:
                    if resp and resp.success:
                        gap_results.extend(resp.results)

                # 去重合并
                for r in gap_results:
                    if r.url not in seen_urls:
                        seen_urls.add(r.url)
                        collected_results.append(r)

                # 3c. 补充深度读取（只对尚未深度读取过的新增高价值来源）
                new_top = sorted(
                    [r for r in gap_results if r.url not in deep_read_urls],
                    key=lambda r: r.reliability_score,
                    reverse=True,
                )[:3]  # 每轮补充读取最多3个
                new_deep = await self._batch_deep_read(new_top)
                deep_sources.extend(new_deep)
                deep_read_urls.update(s.url for s in new_top)

            progress = 0.5 + (round_idx + 1) / max_rounds * 0.3
            await self.progress.emit_progress(
                f"Layer 3 第{round_idx+1}/{max_rounds}轮反思完成: "
                f"累计 {len(collected_results)} 条结果, {len(deep_sources)} 个深度来源",
                phase=self.phase.value,
                progress=progress,
            )
        else:
            logger.info(f"Layer 3 达到最大反思轮数 ({max_rounds})")

        # ── 最终组织 (80% -> 100%) ──────────────────────────────
        research_data = await self._deep_organize(
            topic, collected_results, deep_sources, context
        )

        await self.progress.emit_progress(
            f"Research Agent 完成: 生成 {len(research_data)} 页研究数据",
            phase=self.phase.value,
            progress=1.0,
        )

        return research_data

    # ────────────────── 文档模式辅助方法 ──────────────────

    def _get_doc_mode(self, context: dict) -> str:
        """获取文档使用模式: doc_only / doc_primary / doc_reference / ''"""
        inquiry_answers = context.get("inquiry_answers", {})
        if inquiry_answers:
            return inquiry_answers.get("doc_mode", "")
        # 无追问答案但有文档，默认 doc_primary
        if context.get("uploaded_docs"):
            return "doc_primary"
        return ""

    async def _summarize_docs(self, uploaded_docs: list[dict]) -> str:
        """对每个文档进行 LLM 智能压缩，合并后最多 50000 字符"""
        TOTAL_LIMIT = 50000
        PER_DOC_SHORT = 2000   # 短文档直接使用，不压缩

        compressed_parts = []
        total_chars = 0

        for doc in uploaded_docs:
            text = doc.get("text", "")
            fname = doc.get("file_name", "")
            if not text:
                continue

            # 短文档直接使用
            if len(text) <= PER_DOC_SHORT:
                chunk = f"--- {fname} ---\n{text}"
                if total_chars + len(chunk) <= TOTAL_LIMIT:
                    compressed_parts.append(chunk)
                    total_chars += len(chunk)
                continue

            # 长文档：调 LLM 压缩
            await self.progress.emit_progress(
                f"正在压缩文档: {fname} ({len(text)} 字)",
                phase=self.phase.value,
                progress=0.15,
            )
            compressed = await self._llm_compress_doc(text, fname)
            chunk = f"--- {fname} ---\n{compressed}"
            if total_chars + len(chunk) <= TOTAL_LIMIT:
                compressed_parts.append(chunk)
                total_chars += len(chunk)
            else:
                # 剩余空间不够，截断放入
                remaining = TOTAL_LIMIT - total_chars
                if remaining > 200:
                    compressed_parts.append(f"--- {fname} ---\n{compressed[:remaining]}... [已截断]")
                    total_chars += remaining
                break

        logger.info(f"文档压缩完成: {len(compressed_parts)} 个文档, {total_chars} 字符")
        return "\n\n".join(compressed_parts)

    async def _llm_compress_doc(self, text: str, file_name: str) -> str:
        """用 LLM 将长文档压缩为关键信息摘要（最多 8000 字符输出）"""
        # 输入最多 20000 字符给 LLM
        input_text = text[:20000]
        try:
            resp = await self.llm.generate_with_messages(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是一个文档压缩专家。将给定文档压缩为结构化摘要，保留所有关键信息：\n"
                            "- 核心主题和结论\n"
                            "- 具体数据、数字、百分比\n"
                            "- 重要的人名、公司名、产品名\n"
                            "- 关键因果关系和趋势\n"
                            "- 表格数据（如有）\n\n"
                            "要求：\n"
                            "1. 用中文输出\n"
                            "2. 保持结构化（使用标题和列表）\n"
                            "3. 删除重复内容和套话\n"
                            "4. 压缩比目标: 原文的 30-50%\n"
                            "5. 直接输出压缩结果，不要加前缀说明"
                        ),
                    },
                    {"role": "user", "content": f"文档名称：{file_name}\n\n文档内容：\n{input_text}"},
                ],
                max_tokens=4000,
                temperature=0.2,
            )
            if resp.success and resp.content.strip():
                result = resp.content.strip()
                logger.info(f"文档压缩成功 ({file_name}): {len(text)} → {len(result)} 字符")
                return result
        except Exception as e:
            logger.warning(f"LLM 文档压缩失败 ({file_name}): {e}")

        # 回退：截断前 5000 字
        return text[:5000]

    async def _research_from_documents(
        self, context: dict, uploaded_docs: list[dict]
    ) -> list[ResearchData]:
        """仅基于文档内容提取研究数据（跳过网络搜索）"""
        await self.progress.emit_progress(
            f"从上传文档提取研究数据（{len(uploaded_docs)} 个文档）",
            phase=self.phase.value,
            progress=0.2,
        )

        # 压缩拼接所有文档内容
        doc_text = await self._summarize_docs(uploaded_docs)
        topic = context.get("topic", "")

        await self.progress.emit_progress(
            f"正在从文档中提取关键数据点...",
            phase=self.phase.value,
            progress=0.5,
        )

        # 使用 LLM 从压缩文档中提取结构化研究数据
        # 将压缩后的全文作为单个 DeepSource 传入，避免逐文档 800 字截断
        research_data = await self._deep_organize(
            topic=topic,
            results=[],  # 无网络搜索结果
            deep_sources=[
                DeepSource(
                    url="file://uploaded_docs",
                    title="上传文档合集（已压缩）",
                    full_content=doc_text,
                    relevance_score=0.95,
                )
            ],
            context=context,
        )

        await self.progress.emit_progress(
            f"文档模式研究完成: 生成 {len(research_data)} 页研究数据",
            phase=self.phase.value,
            progress=1.0,
        )

        return research_data

    # ────────────────── Layer 1: 方向规划 ──────────────────

    async def _plan_directions(
        self, topic: str, background: str, narrative_type: str
    ) -> list[ResearchDirection]:
        """Layer 1: LLM生成探索方向，异常时降级为简单关键词列表"""
        try:
            directions_response = await self.llm.generate_structured(
                prompt=DIRECTION_PLANNING_PROMPT.format(
                    topic=topic,
                    background=background,
                    narrative_type=narrative_type,
                ),
                system_prompt=(
                    f"{self._ctx_prefix}\n\n你是研究规划专家，为PPT内容规划精准的搜索方向。"
                    if self._ctx_prefix
                    else "你是研究规划专家，为PPT内容规划精准的搜索方向。"
                ),
            )

            raw_directions = directions_response.get("directions", [])
            if not raw_directions:
                raise ValueError("LLM未返回有效的探索方向")

            directions = []
            for d in raw_directions:
                if d.get("title") and d.get("keywords"):
                    directions.append(ResearchDirection(
                        direction_id=d.get("direction_id", f"dir_{len(directions)+1}"),
                        title=d["title"],
                        keywords=d["keywords"][:5],  # 最多5个关键词
                        expected_data_types=d.get("expected_data_types", ["综合数据"]),
                    ))

            if not directions:
                raise ValueError("所有方向均缺少必要字段")

            return directions

        except Exception as e:
            # 降级: 使用简单关键词生成（兼容旧流程）
            logger.warning(f"方向规划失败，降级为简单关键词: {e}")
            return await self._fallback_directions(topic, background)

    async def _fallback_directions(
        self, topic: str, background: str
    ) -> list[ResearchDirection]:
        """降级方案: 使用旧的关键词生成逻辑构建单方向"""
        try:
            keywords_response = await self.llm.generate_structured(
                prompt=f"为PPT主题「{topic}」生成5-8个搜索关键词。\n背景：{background}\n"
                       f"输出格式：\"keywords\": [\"keyword1\", \"keyword2\", ...]",
                system_prompt="你是搜索关键词专家，生成精准的搜索查询词。",
            )
            keywords = keywords_response.get("keywords", [topic])
        except Exception:
            keywords = [topic]

        return [ResearchDirection(
            direction_id="dir_1",
            title=topic,
            keywords=keywords[:8],
            expected_data_types=["综合数据"],
        )]

    # ────────────────── Layer 2: 搜索结果过滤 ──────────────────

    async def _filter_results(
        self,
        direction: ResearchDirection,
        results: list[SearchResult],
    ) -> list[SearchResult]:
        """Layer 2b: LLM过滤搜索结果，只保留与方向高度相关的结果

        使用 summary_model 降低成本（过滤是轻量任务）。
        失败时降级为返回全部结果（不过滤）。
        """
        if not results:
            return []

        if len(results) <= 3:
            # 结果太少，无需过滤
            return results

        try:
            results_text = "\n".join([
                f"[{i}] {r.title}: {r.snippet[:150]}"
                for i, r in enumerate(results)
            ])

            model = self.capability.summary_model  # 优先用摘要模型
            filter_response = await self.llm.generate_structured(
                prompt=SOURCE_FILTER_PROMPT.format(
                    direction_title=direction.title,
                    direction_description=f"探索方向: {direction.title}, "
                                          f"预期数据: {', '.join(direction.expected_data_types)}",
                    expected_data_types=", ".join(direction.expected_data_types),
                    results_text=results_text,
                ),
                system_prompt="你是信息相关性评估专家，精准判断搜索结果与研究方向的匹配度。",
                model=model,
            )

            relevant_indices = filter_response.get("relevant_indices", [])
            if not relevant_indices:
                # LLM认为全部不相关，返回全部（保守策略）
                return results

            filtered = []
            for idx in relevant_indices:
                if isinstance(idx, int) and 0 <= idx < len(results):
                    filtered.append(results[idx])

            return filtered if filtered else results  # 过滤后为空则返回全部

        except Exception as e:
            logger.warning(f"搜索结果过滤失败 (方向: {direction.title}): {e}")
            return results  # 降级: 不过滤

    # ────────────────── 深度读取 ──────────────────

    async def _batch_deep_read(
        self, sources: list[SearchResult]
    ) -> list[DeepSource]:
        """批量深度读取来源内容，失败时优雅降级"""
        if not sources:
            return []

        # 并行读取
        tasks = [self.search_client.deep_read(s.url) for s in sources]
        contents = await asyncio.gather(*tasks, return_exceptions=True)

        deep_sources = []
        for source, content in zip(sources, contents):
            if isinstance(content, str) and content:
                # 截断至2000字符防止上下文膨胀
                truncated = content[:2000]
                deep_sources.append(DeepSource(
                    url=source.url,
                    title=source.title,
                    full_content=truncated,
                    relevance_score=source.reliability_score,
                ))
            elif isinstance(content, Exception):
                logger.warning(f"深度读取失败 ({source.url}): {content}")
            # content 为 None 或空字符串时静默跳过

        return deep_sources

    # ────────────────── Layer 3: 覆盖度反思 ──────────────────

    async def _assess_coverage(
        self,
        topic: str,
        collected_results: list[SearchResult],
        context: dict,
    ) -> CoverageAssessment:
        """Layer 3a: LLM评估当前搜索覆盖度

        返回 CoverageAssessment，包含是否需要补充搜索及补充关键词。
        失败时降级为 needs_more_research=False（不再迭代）。
        """
        try:
            # 构建已收集数据的摘要
            collected_summary = self._build_collection_summary(collected_results)

            assessment_response = await self.llm.generate_structured(
                prompt=COVERAGE_REFLECTION_PROMPT.format(
                    topic=topic,
                    collected_summary=collected_summary,
                ),
                system_prompt=(
                    f"{self._ctx_prefix}\n\n你是研究质量评估专家，客观评估搜索覆盖度并识别信息缺口。"
                    if self._ctx_prefix
                    else "你是研究质量评估专家，客观评估搜索覆盖度并识别信息缺口。"
                ),
                model=self.capability.summary_model,
            )

            return CoverageAssessment(
                covered_aspects=assessment_response.get("covered_aspects", []),
                gaps=assessment_response.get("gaps", []),
                contradictions=assessment_response.get("contradictions", []),
                needs_more_research=assessment_response.get("needs_more_research", False),
                refined_keywords=assessment_response.get("refined_keywords", [])[:5],
            )

        except Exception as e:
            logger.warning(f"覆盖度评估失败: {e}")
            return CoverageAssessment(
                covered_aspects=[],
                gaps=[],
                contradictions=[],
                needs_more_research=False,  # 失败时不继续迭代
            )

    def _build_collection_summary(self, results: list[SearchResult]) -> str:
        """将搜索结果列表构建为可读的摘要文本"""
        if not results:
            return "（无搜索结果）"

        lines = []
        for i, r in enumerate(results[:30], 1):  # 最多展示30条
            score_tag = ""
            if r.reliability_score >= 0.8:
                score_tag = " [高可信]"
            elif r.reliability_score >= 0.6:
                score_tag = " [中可信]"

            lines.append(f"{i}. {r.title}{score_tag}: {r.snippet[:120]}")

        summary = "\n".join(lines)
        if len(results) > 30:
            summary += f"\n... 共 {len(results)} 条结果"
        return summary

    # ────────────────── 最终组织 ──────────────────

    async def _deep_organize(
        self,
        topic: str,
        results: list[SearchResult],
        deep_sources: list[DeepSource],
        context: dict,
    ) -> list[ResearchData]:
        """最终组织: 利用搜索结果 + 深度读取内容生成结构化ResearchData

        优先使用摘要模型降低成本。
        """
        # 构建搜索结果文本
        results_text = "\n".join([
            f"- [{r.title}]({r.url}): {r.snippet[:200]}"
            for r in results[:30]
        ])

        # 构建深度读取内容文本
        deep_contents_text = ""
        if deep_sources:
            deep_lines = []
            for ds in deep_sources:
                # 文档源（file://）使用更高截断，已压缩过的内容可直接多取
                char_limit = 10000 if ds.url.startswith("file://") else 800
                deep_lines.append(
                    f"### {ds.title} (来源: {ds.url})\n{ds.full_content[:char_limit]}"
                )
            deep_contents_text = "\n\n".join(deep_lines)
        else:
            deep_contents_text = "（无深度读取内容）"

        model = self.capability.summary_model

        try:
            response = await self.llm.generate_structured(
                prompt=DEEP_ORGANIZE_PROMPT.format(
                    topic=topic,
                    search_results_text=results_text or "（无搜索结果）",
                    deep_contents_text=deep_contents_text,
                ),
                system_prompt=(
                    f"{self._ctx_prefix}\n\n你是研究数据整理专家，将搜索结果和深度读取内容组织成PPT可用的结构化数据。"
                    if self._ctx_prefix
                    else "你是研究数据整理专家，将搜索结果和深度读取内容组织成PPT可用的结构化数据。"
                ),
                model=model,
            )

            pages = response.get("pages", [])
            research_list = []
            for page in pages:
                sources = [
                    SearchResult(title="", snippet="", url=url)
                    for url in page.get("source_urls", [])
                ]
                research_list.append(ResearchData(
                    page_title=page.get("page_title", ""),
                    data_points=page.get("data_points", []),
                    sources=sources,
                ))

            return research_list

        except Exception as e:
            logger.error(f"深度组织失败: {e}")
            # 降级: 使用简单组织
            return await self._fallback_organize(topic, results, context)

    async def _fallback_organize(
        self, topic: str, results: list[SearchResult], context: dict
    ) -> list[ResearchData]:
        """降级方案: 简单组织搜索结果（兼容旧流程）"""
        if not results:
            return []

        results_text = "\n".join([
            f"- [{r.title}]({r.url}): {r.snippet[:200]}"
            for r in results[:20]
        ])

        try:
            response = await self.llm.generate_structured(
                prompt=f"根据以下搜索结果，为PPT主题「{topic}」整理研究数据。\n\n"
                       f"搜索结果：\n{results_text}\n\n"
                       f"请按照PPT页面组织数据。\n"
                       f"输出格式：{{\"pages\": [{{\"page_title\": \"标题\", "
                       f"\"data_points\": [\"数据点\"], \"source_urls\": [\"url\"]}}]}}",
                system_prompt="你是研究数据整理专家。",
                model=self.capability.summary_model,
            )

            pages = response.get("pages", [])
            return [
                ResearchData(
                    page_title=page.get("page_title", ""),
                    data_points=page.get("data_points", []),
                    sources=[
                        SearchResult(title="", snippet="", url=url)
                        for url in page.get("source_urls", [])
                    ],
                )
                for page in pages
            ]
        except Exception as e:
            logger.error(f"降级组织也失败: {e}")
            return []

    async def parse_output(self, response: LLMResponse, context: dict) -> Any:
        """不使用默认的parse_output（已在run中自定义完整流程）"""
        return None
