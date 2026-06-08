"""
上下文补全
先补事实，再让模型决策（方法论 §4）
"""
import time
from typing import Any, Optional
from dataclasses import dataclass, field

from app.models.state import Phase, PhaseStatus
from app.models.design_tokens import DesignToken, PREMIUM_DARK, ThemeType, get_theme


@dataclass
class AgentContext:
    """Agent完整上下文（方法论 §4.1 四类上下文）"""

    # 运行时上下文
    runtime: dict = field(default_factory=lambda: {
        "date": time.strftime("%Y-%m-%d"),
        "interactive": True,
    })

    # 项目上下文
    project: dict = field(default_factory=lambda: {
        "design_rules": [
            "SVG viewBox 必须是 0 0 1280 720",
            "使用 Bento Grid 卡片布局",
            "每页留白面积 >= 25%",
            "卡片间距 >= 20px",
            "accent颜色最多同时出现2种",
            "每套PPT只能使用一个主题Token",
        ],
        "content_rules": [
            "每页至少包含2个具体数据点",
            "避免正确的废话",
            "所有数据必须标注来源",
            "遵循金字塔原理",
        ],
    })

    # 用户上下文
    user: dict = field(default_factory=lambda: {
        "language": "zh-CN",
        "style": "professional",
    })

    # 执行上下文
    execution: dict = field(default_factory=lambda: {
        "current_phase": "intent",
        "phase_status": "pending",
        "allowed_tools": [],
        "completed_phases": [],
    })

    # 附加数据
    topic: str = ""
    theme: Optional[str] = None
    history_summary: list[str] = field(default_factory=list)


class ContextBuilder:
    """上下文构建器"""

    def build(
        self,
        topic: str = "",
        current_phase: Phase = Phase.INTENT,
        phase_status: PhaseStatus = PhaseStatus.PENDING,
        allowed_tools: list[str] = None,
        theme_type: ThemeType = ThemeType.PREMIUM_DARK,
        user_preferences: dict = None,
        completed_phases: list[str] = None,
        history_summary: list[str] = None,
    ) -> AgentContext:
        """构建完整的Agent上下文"""

        context = AgentContext()

        # 更新运行时
        context.runtime["date"] = time.strftime("%Y-%m-%d")
        context.runtime["current_phase"] = current_phase.value

        # 更新执行上下文
        context.execution["current_phase"] = current_phase.value
        context.execution["phase_status"] = phase_status.value
        context.execution["allowed_tools"] = allowed_tools or []
        context.execution["completed_phases"] = completed_phases or []

        # 注入主题
        context.topic = topic

        # 注入设计Token信息
        theme = get_theme(theme_type)
        context.theme = theme_type.value
        context.project["active_theme"] = theme.model_dump()

        # 注入用户偏好
        if user_preferences:
            context.user.update(user_preferences)

        # 历史摘要
        context.history_summary = history_summary or []

        return context

    def to_system_prompt_context(self, context: AgentContext) -> str:
        """将上下文转换为系统提示词注入格式"""
        parts = [
            f"当前日期: {context.runtime.get('date', 'unknown')}",
            f"当前阶段: {context.execution.get('current_phase', 'unknown')}",
            f"主题: {context.topic}" if context.topic else "",
            f"设计主题: {context.theme}" if context.theme else "",
            "",
            "设计规则:",
            *[f"  - {r}" for r in context.project.get("design_rules", [])],
            "",
            "内容规则:",
            *[f"  - {r}" for r in context.project.get("content_rules", [])],
        ]

        if context.history_summary:
            parts.append("")
            parts.append("历史摘要:")
            parts.extend([f"  - {s}" for s in context.history_summary])

        return "\n".join(p for p in parts if p is not None)
