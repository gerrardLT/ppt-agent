"""
Architect Agent - 大纲架构
基于金字塔原理，生成PPT大纲结构
"""
import json
import logging
from typing import Any

from app.agents.base_agent import BaseAgent
from app.tools.llm import LLMResponse
from app.models.state import Phase
from app.models.schemas import PPTOutline, PPTPart, PPTPage, PageRelation, DesignWeight
from prompts.architect import ARCHITECT_SYSTEM_PROMPT, ARCHITECT_USER_TEMPLATE

logger = logging.getLogger(__name__)


class ArchitectAgent(BaseAgent):
    def __init__(self, **kwargs):
        super().__init__(phase=Phase.ARCHITECT, **kwargs)

    def build_system_prompt(self, context: dict) -> str:
        return ARCHITECT_SYSTEM_PROMPT

    def build_user_prompt(self, context: dict) -> str:
        topic = context.get("topic", "")
        intent = context.get("intent_result", {})
        research = context.get("research_data", [])
        
        research_summary = ""
        if research:
            parts = []
            for r in research[:15]:
                if isinstance(r, dict):
                    title = r.get('page_title', '')
                    points = r.get('data_points', [])
                else:
                    title = r.page_title
                    points = r.data_points or []
                lines = [f"- {title}"]
                for dp in (points or [])[:6]:
                    lines.append(f"  · {dp}")
                parts.append("\n".join(lines))
            research_summary = "\n".join(parts)

        return ARCHITECT_USER_TEMPLATE.format(
            topic=topic,
            narrative_type=intent.get("narrative_type", "knowledge_sharing"),
            background=intent.get("background_summary", ""),
            page_count_min=intent.get("page_count_range", [10, 15])[0],
            page_count_max=intent.get("page_count_range", [10, 15])[1],
            research_summary=research_summary,
        )

    async def parse_output(self, response: LLMResponse, context: dict) -> PPTOutline:
        """解析大纲输出"""
        content = response.content.strip()
        if content.startswith("```json"):
            content = content[7:]
        if content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()

        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            data = await self.llm.generate_structured(
                prompt=f"将以下内容转换为PPT大纲JSON:\n{response.content[:3000]}",
                system_prompt="输出标准的PPT大纲JSON结构",
            )

        # 构建大纲对象
        cover = PPTPage(
            title=data.get("cover", {}).get("title", context.get("topic", "")),
            content=data.get("cover", {}).get("content", []),
            narrative_role=PageRelation.CLIMAX,
            design_weight=DesignWeight.HIGH,
        )

        toc = PPTPage(
            title="目录",
            content=data.get("table_of_contents", {}).get("content", []),
            narrative_role=PageRelation.TRANSITION,
            design_weight=DesignWeight.MEDIUM,
        )

        parts = []
        for part_data in data.get("parts", []):
            pages = []
            for page_data in part_data.get("pages", []):
                pages.append(PPTPage(
                    title=page_data.get("title", ""),
                    action_title=page_data.get("action_title"),
                    content=page_data.get("content", []),
                    narrative_role=PageRelation(page_data.get("narrative_role", "progressive")),
                    emotion_level=page_data.get("emotion_level", 3),
                    design_weight=DesignWeight(page_data.get("design_weight", "medium")),
                ))
            parts.append(PPTPart(
                part_title=part_data.get("part_title", ""),
                pages=pages,
            ))

        end_page = PPTPage(
            title=data.get("end_page", {}).get("title", "谢谢"),
            content=data.get("end_page", {}).get("content", []),
            narrative_role=PageRelation.BREATH,
            design_weight=DesignWeight.LOW,
        )

        return PPTOutline(
            cover=cover,
            table_of_contents=toc,
            parts=parts,
            end_page=end_page,
        )

    async def validate_output(self, output: Any, context: dict) -> Any:
        """验证大纲输出：确保 parts 非空，否则重试或回退"""
        if not isinstance(output, PPTOutline):
            return output

        if output.parts and any(p.pages for p in output.parts):
            total_pages = sum(len(p.pages) for p in output.parts)
            logger.info(f"Architect 输出验证通过: {len(output.parts)} 章节, {total_pages} 内容页")
            return output

        # parts 为空或所有章节无页面 → 重试一次
        logger.warning("Architect 输出验证失败: parts 为空，正在重试...")

        retry_prompt = (
            "你之前生成的大纲缺少 parts（章节内容页），这是严重错误。\n"
            "请重新生成完整大纲，必须包含至少 3 个 parts，每个 part 至少 2 个 pages。\n\n"
        ) + self.build_user_prompt(context)

        try:
            response = await self.llm.generate(
                prompt=retry_prompt,
                system_prompt=ARCHITECT_SYSTEM_PROMPT + "\n\n关键要求：parts 数组不能为空，必须包含所有章节和页面。",
                temperature=0.6,
                max_tokens=self._get_max_tokens(),
            )
            if response.success:
                retry_result = await self.parse_output(response, context)
                if isinstance(retry_result, PPTOutline) and retry_result.parts and any(p.pages for p in retry_result.parts):
                    total = sum(len(p.pages) for p in retry_result.parts)
                    logger.info(f"Architect 重试成功: {len(retry_result.parts)} 章节, {total} 内容页")
                    return retry_result
                logger.warning("Architect 重试仍返回空 parts")
        except Exception as e:
            logger.warning(f"Architect 重试失败: {e}")

        # 最终回退：从背景和研究资料生成最小大纲
        logger.warning("Architect 使用回退方案生成最小大纲")
        return self._build_fallback_outline(output, context)

    def _build_fallback_outline(self, original: PPTOutline, context: dict) -> PPTOutline:
        """从主题和研究资料生成最小回退大纲"""
        research = context.get("research_data", [])

        # 从研究资料构建章节
        parts = []
        research_titles = []
        for r in (research or [])[:10]:
            if isinstance(r, dict):
                title = r.get("page_title", "")
            else:
                title = getattr(r, "page_title", "")
            if title:
                research_titles.append(title)

        if len(research_titles) >= 3:
            # 按研究资料分组为 3 个章节
            chunk_size = max(1, len(research_titles) // 3)
            for i in range(0, len(research_titles), chunk_size):
                chunk = research_titles[i:i + chunk_size]
                if not chunk:
                    continue
                chapter_title = chunk[0][:30]
                pages = []
                for t in chunk:
                    pages.append(PPTPage(
                        title=t,
                        content=["[补充] 请根据研究资料填充具体内容"],
                        narrative_role=PageRelation.PROGRESSIVE,
                        emotion_level=3,
                        design_weight=DesignWeight.MEDIUM,
                    ))
                parts.append(PPTPart(part_title=chapter_title, pages=pages))
        else:
            # 无足够研究资料，生成通用 3 章节
            chapters = [
                ("背景与现状分析", ["现状概述", "核心挑战", "数据分析"]),
                ("策略与实施路径", ["核心策略", "实施方案", "资源配置"]),
                ("成效与未来展望", ["阶段成果", "案例展示", "未来规划"]),
            ]
            for ch_title, page_titles in chapters:
                pages = [
                    PPTPage(
                        title=pt,
                        content=[f"[补充] {pt}的详细内容"],
                        narrative_role=PageRelation.PROGRESSIVE,
                        emotion_level=3,
                        design_weight=DesignWeight.MEDIUM,
                    )
                    for pt in page_titles
                ]
                parts.append(PPTPart(part_title=ch_title, pages=pages))

        logger.info(f"Architect 回退大纲: {len(parts)} 章节, {sum(len(p.pages) for p in parts)} 内容页")
        return PPTOutline(
            cover=original.cover,
            table_of_contents=original.table_of_contents,
            parts=parts,
            end_page=original.end_page,
        )

    def _get_max_tokens(self) -> int:
        """大纲生成需要较大的 token 空间"""
        return 8192

    def _get_temperature(self) -> float:
        return 0.6  # 大纲需要一定创造性但保持结构性
