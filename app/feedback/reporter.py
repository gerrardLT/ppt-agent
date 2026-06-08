"""
最终报告生成器
汇总所有阶段输出，生成结构化反馈
"""
from typing import Any, Optional
from dataclasses import dataclass, field


@dataclass
class FinalReport:
    """最终报告"""
    project_id: str
    topic: str
    success: bool

    # 各阶段摘要
    intent_summary: str = ""
    research_summary: str = ""
    outline_summary: str = ""

    # 输出产物
    total_pages: int = 0
    design_svgs: list[str] = field(default_factory=list)

    # 质量评估
    qa_score: float = 0.0
    qa_passed: bool = False

    # 统计
    total_duration_ms: float = 0
    total_llm_calls: int = 0
    total_tokens: int = 0

    # 风险与建议
    warnings: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)


class Reporter:
    """报告生成器"""

    def generate_report(
        self,
        project_id: str,
        topic: str,
        phases_output: dict[str, Any],
    ) -> FinalReport:
        """生成最终报告"""

        report = FinalReport(
            project_id=project_id,
            topic=topic,
            success=True,
        )

        # Intent 摘要
        intent = phases_output.get("intent", {})
        if intent:
            report.intent_summary = intent.get("background_summary", "")

        # Research 摘要
        research = phases_output.get("research", [])
        if research:
            report.research_summary = f"共收集 {len(research)} 页的研究数据"

        # Outline 摘要
        outline = phases_output.get("outline", {})
        if outline:
            parts_count = len(outline.get("parts", []))
            pages_count = sum(len(p.get("pages", [])) for p in outline.get("parts", []))
            report.outline_summary = f"{parts_count} 个章节，{pages_count} 页内容"
            report.total_pages = pages_count + 3  # +cover +toc +end

        # 设计稿
        design_svgs = phases_output.get("design", [])
        if design_svgs:
            report.design_svgs = design_svgs

        # QA
        qa = phases_output.get("qa", {})
        if qa:
            report.qa_score = qa.get("total_score", 0)
            report.qa_passed = qa.get("passed", False)
            if not report.qa_passed:
                report.warnings.append(f"质量评分 {report.qa_score}/100，未达到85分及格线")

        # 建议
        if report.qa_passed:
            report.next_steps = ["导出为PPTX文件", "进行人工微调"]
        else:
            issues = qa.get("issues", [])
            report.next_steps = [
                f"修复问题：{issue.get('suggestion', '')}"
                for issue in issues[:3]
            ]

        return report

    def format_report_text(self, report: FinalReport) -> str:
        """格式化为文本报告"""
        lines = [
            f"# PPT 生成报告",
            f"",
            f"**主题**: {report.topic}",
            f"**状态**: {'成功' if report.success else '失败'}",
            f"**总页数**: {report.total_pages}",
            f"",
            f"## 内容摘要",
            f"- 需求理解: {report.intent_summary[:100]}",
            f"- 资料检索: {report.research_summary}",
            f"- 大纲结构: {report.outline_summary}",
            f"",
            f"## 质量评估",
            f"- 评分: {report.qa_score}/100",
            f"- 状态: {'通过' if report.qa_passed else '未通过'}",
            f"",
            f"## 输出",
            f"- 设计稿: {len(report.design_svgs)} 页",
        ]

        if report.warnings:
            lines.append("")
            lines.append("## 警告")
            for w in report.warnings:
                lines.append(f"- {w}")

        if report.next_steps:
            lines.append("")
            lines.append("## 下一步")
            for s in report.next_steps:
                lines.append(f"- {s}")

        return "\n".join(lines)
