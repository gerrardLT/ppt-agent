"""
QA Agent - 质量评估
三维评估：内容(40分) + 设计(35分) + 连贯(25分)
>=85分通过
"""
import json
from typing import Any

from app.agents.base_agent import BaseAgent
from app.tools.llm import LLMResponse
from app.models.state import Phase
from app.models.schemas import QAScore
from prompts.qa import QA_SYSTEM_PROMPT, QA_USER_TEMPLATE


class QAAgent(BaseAgent):
    PASS_THRESHOLD = 85

    def __init__(self, **kwargs):
        super().__init__(phase=Phase.QA, **kwargs)

    def build_system_prompt(self, context: dict) -> str:
        return QA_SYSTEM_PROMPT

    def build_user_prompt(self, context: dict) -> str:
        topic = context.get("topic", "")
        outline = context.get("outline", {})
        design_output = context.get("design_svgs", [])

        # 兼容新流程(PNG路径)和旧流程(SVG字符串)
        is_png = (
            isinstance(design_output, list)
            and design_output
            and isinstance(design_output[0], str)
            and (design_output[0].endswith('.png') or design_output[0].endswith('.jpg'))
        )

        if is_png:
            # 新流程: PNG路径列表，用outline内容代替SVG分析
            svg_summaries = []
            if isinstance(outline, dict):
                cover = outline.get("cover", {})
                svg_summaries.append(f"Page 1 (封面): {cover.get('title', '')}")
                for part in outline.get("parts", []):
                    for page in part.get("pages", []):
                        title = page.get("title", "") if isinstance(page, dict) else str(page)
                        svg_summaries.append(f"Page: {title}")
            total_pages = len(design_output)
            page_type_note = "（已渲染为PNG图片，请基于大纲结构评估设计质量）"
        else:
            svg_summaries = []
            for i, svg in enumerate(design_output[:5]):
                svg_summaries.append(f"Page {i+1}: {svg[:500]}...")
            total_pages = len(design_output)
            page_type_note = ""

        return QA_USER_TEMPLATE.format(
            topic=topic,
            total_pages=total_pages,
            outline_summary=json.dumps(outline, ensure_ascii=False, default=str)[:2000] if outline else "无",
            svg_samples="\n".join(svg_summaries) + page_type_note,
        )

    async def parse_output(self, response: LLMResponse, context: dict) -> QAScore:
        """解析QA评分结果"""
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
                prompt=f"将以下QA评估转JSON评分:\n{response.content[:2000]}",
                system_prompt=(
                    "输出JSON格式: "
                    "content_score(0-40), design_score(0-35), coherence_score(0-25), "
                    "suggestions[], issues[{page, issue, severity}], redo_pages[]"
                ),
            )
    
        content_score = min(float(data.get("content_score", 0)), 40)
        design_score = min(float(data.get("design_score", 0)), 35)
        coherence_score = min(float(data.get("coherence_score", 0)), 25)
        total = content_score + design_score + coherence_score
    
        # 提取 issues 和 redo_pages
        issues = data.get("issues", [])
        redo_pages = data.get("redo_pages", [])
    
        # 如果 LLM 未指定 redo_pages，根据问题自动推断
        if not redo_pages and issues:
            redo_pages = [
                issue.get("page", 0)
                for issue in issues
                if issue.get("severity") in ("major", "critical")
            ]
    
        # 如果总分不达标且无明确 redo_pages，标记最差的 3 页
        if total < self.PASS_THRESHOLD and not redo_pages:
            design_output = context.get("design_svgs", [])
            total_pages = len(design_output) if design_output else 0
            if total_pages > 3:
                # 跳过封面和结尾，标记中间页面
                redo_pages = list(range(2, min(total_pages, 5)))
    
        return QAScore(
            content_score=content_score,
            design_score=design_score,
            coherence_score=coherence_score,
            total_score=total,
            passed=total >= self.PASS_THRESHOLD,
            suggestions=data.get("suggestions", []),
            issues=issues,
            redo_pages=redo_pages,
        )

    def _get_temperature(self) -> float:
        return 0.3
