"""
Planning Agent - 叙事规划
叙事弧线建模，为每页确定情感弧线和设计权重
"""
import json
import logging
from typing import Any

from app.agents.base_agent import BaseAgent
from app.tools.llm import LLMResponse
from app.models.state import Phase
from app.models.schemas import PPTOutline, PPTPage, PageRelation, DesignWeight, ChartType
from prompts.planning import PLANNING_SYSTEM_PROMPT, PLANNING_USER_TEMPLATE

logger = logging.getLogger(__name__)


class PlanningAgent(BaseAgent):
    def __init__(self, **kwargs):
        super().__init__(phase=Phase.PLANNING, **kwargs)

    def build_system_prompt(self, context: dict) -> str:
        # 从 context 读取推荐主题，注入到 planning prompt
        theme_str = context.get("intent_result", {}).get("recommended_theme", "premium_dark")
        return PLANNING_SYSTEM_PROMPT.format(recommended_theme=theme_str)

    def build_user_prompt(self, context: dict) -> str:
        outline = context.get("outline")
        narrative_type = context.get("narrative_type", "knowledge_sharing")
        
        # 序列化大纲为文本
        outline_text = self._serialize_outline(outline)
        
        return PLANNING_USER_TEMPLATE.format(
            outline_text=outline_text,
            narrative_type=narrative_type,
            total_pages=self._count_pages(outline),
        )

    async def parse_output(self, response: LLMResponse, context: dict) -> dict:
        """解析规划结果 - 每页的情感弧线和设计策略"""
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
                prompt=f"将以下规划内容转为JSON:\n{response.content[:3000]}",
                system_prompt="输出叙事规划JSON",
            )

        # 验证并记录 global_style_descriptor
        global_style = data.get("global_style_descriptor", "")
        if global_style:
            logger.info(f"Planning 全局视觉风格描述符: {global_style[:80]}...")
        else:
            logger.warning("Planning 未输出 global_style_descriptor，将使用主题默认风格")

        # 布局多样性后验校验与自动修复
        self._enforce_layout_diversity(data)

        # chart_type 枚举校验：非法值回退为 none
        valid_chart_types = {ct.value for ct in ChartType}
        for page in data.get("pages", []):
            ct = page.get("chart_type")
            if ct and ct not in valid_chart_types:
                logger.warning(f"Page {page.get('page_index', '?')}: chart_type '{ct}' 不在枚举中，已回退为 none")
                page["chart_type"] = "none"

        return data

    def _enforce_layout_diversity(self, data: dict) -> None:
        """布局多样性后验校验：检测并修复连续重复布局，记录警告"""
        pages = data.get("pages", [])
        if not pages:
            return

        # 收集所有布局
        layouts = [p.get("layout_hint", "") for p in pages]
        unique_layouts = set(layouts)
        total = len(layouts)

        # 统计每个布局出现次数
        layout_count: dict[str, int] = {}
        for layout in layouts:
            layout_count[layout] = layout_count.get(layout, 0) + 1

        # 修复：连续 3 页相同布局 → 替换中间页面
        FIXED_LAYOUTS = [
            "asymmetric", "big_number", "quote", "process_flow",
            "data_focus", "image_text", "vertical_split", "carousel_showcase",
            "stat_dashboard", "summary_recap", "bold_typography",
        ]
        for i in range(2, len(layouts)):
            if layouts[i] == layouts[i-1] == layouts[i-2]:
                # 找一个未过度使用的布局替换
                for candidate in FIXED_LAYOUTS:
                    if (candidate != layouts[i] and
                            layout_count.get(candidate, 0) < 2 and
                            i not in (0, len(layouts) - 1)):  # 不改封面/结束页
                        old = layouts[i]
                        layout_count[old] -= 1
                        layouts[i] = candidate
                        layout_count[candidate] = layout_count.get(candidate, 0) + 1
                        pages[i]["layout_hint"] = candidate
                        logger.info(f"布局多样性修复: 第{i+1}页 {old} → {candidate}")
                        break

        # 更新布局列表
        for i, page in enumerate(pages):
            page["layout_hint"] = layouts[i]

        # 重新统计
        unique_after = set(layouts)
        logger.info(
            f"布局多样性: {len(unique_after)}/{len(set(l for l in layouts))} 种不同布局, "
            f"总数={total}, 分布={layout_count}"
        )
        if len(unique_after) < 8:
            logger.warning(f"布局多样性不足: 仅使用 {len(unique_after)} 种布局（最少要求 8 种）")

    def _serialize_outline(self, outline) -> str:
        """将大纲转换为文本描述（包含 action_title）"""
        if not outline:
            return "无大纲信息"
        
        if isinstance(outline, dict):
            lines = [f"封面: {outline.get('cover', {}).get('title', '')}"]
            for part in outline.get("parts", []):
                lines.append(f"\n## {part.get('part_title', '')}")
                for page in part.get("pages", []):
                    title = page.get('title', '')
                    action = page.get('action_title', '')
                    if action:
                        lines.append(f"  - [{title}] {action}")
                    else:
                        lines.append(f"  - {title}")
            lines.append(f"\n结尾: {outline.get('end_page', {}).get('title', '谢谢')}")
            return "\n".join(lines)
        else:
            # PPTOutline 对象
            lines = [f"封面: {outline.cover.title}"]
            for part in outline.parts:
                lines.append(f"\n## {part.part_title}")
                for page in part.pages:
                    if page.action_title:
                        lines.append(f"  - [{page.title}] {page.action_title}")
                    else:
                        lines.append(f"  - {page.title}")
            lines.append(f"\n结尾: {outline.end_page.title}")
            return "\n".join(lines)

    def _count_pages(self, outline) -> int:
        if not outline:
            return 0
        if isinstance(outline, dict):
            count = 3  # cover + toc + end
            for part in outline.get("parts", []):
                count += len(part.get("pages", []))
            return count
        else:
            count = 3
            for part in outline.parts:
                count += len(part.pages)
            return count

    def _get_temperature(self) -> float:
        return 0.6
