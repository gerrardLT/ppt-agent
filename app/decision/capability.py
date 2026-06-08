"""
能力包构建
不给模型"全部能力"，只给"本轮能力包"（方法论 §6）
"""
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum

from app.models.state import Phase


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class CapabilityEnvelope:
    """能力包 - 当前轮次允许的能力边界"""
    phase: str
    allowed_tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    risk_level: RiskLevel = RiskLevel.LOW
    max_tool_calls: int = 10
    requires_confirmation: list[str] = field(default_factory=list)
    model_override: Optional[str] = None    # 主执行模型（None=用配置默认）
    fallback_model: Optional[str] = None    # 主模型失败时的回退模型
    summary_model: Optional[str] = None     # 轻量摘要/压缩专用模型


class CapabilityBuilder:
    """能力包构建器"""

    # 各阶段的预定义能力包
    PHASE_CAPABILITIES = {
        Phase.INTENT: {
            "allowed_tools": ["search", "llm_query"],
            "disallowed_tools": ["llm_generate_svg", "image_gen"],
            "risk_level": RiskLevel.LOW,
            "max_tool_calls": 5,
        },
        Phase.RESEARCH: {
            "allowed_tools": ["search", "llm_query"],
            "disallowed_tools": ["llm_generate_svg", "image_gen"],
            "risk_level": RiskLevel.LOW,
            "max_tool_calls": 15,
        },
        Phase.ARCHITECT: {
            "allowed_tools": ["llm_query"],
            "disallowed_tools": ["search", "llm_generate_svg", "image_gen"],
            "risk_level": RiskLevel.LOW,
            "max_tool_calls": 5,
        },
        Phase.PLANNING: {
            "allowed_tools": ["llm_query", "llm_generate_svg"],
            "disallowed_tools": ["search", "image_gen"],
            "risk_level": RiskLevel.MEDIUM,
            "max_tool_calls": 20,
        },
        Phase.DESIGN: {
            "allowed_tools": ["llm_generate_svg", "llm_query", "image_gen"],
            "disallowed_tools": ["search"],
            "risk_level": RiskLevel.MEDIUM,
            "max_tool_calls": 30,
        },
        Phase.QA: {
            "allowed_tools": ["llm_query"],
            "disallowed_tools": ["search", "llm_generate_svg", "image_gen"],
            "risk_level": RiskLevel.LOW,
            "max_tool_calls": 10,
        },
    }

    def build(self, phase: Phase, overrides: dict = None) -> CapabilityEnvelope:
        """根据阶段构建能力包，自动从 settings 注入分角色模型"""
        from app.config import settings
        defaults = self.PHASE_CAPABILITIES.get(phase, {})

        # 根据阶段特性选择模型角色
        # 高推理阶段（INTENT/ARCHITECT/QA）→ planning_model（若配置）
        # 设计/规划阶段 → 主模型
        high_reasoning_phases = {Phase.INTENT, Phase.ARCHITECT, Phase.QA}
        model_override = (
            settings.planning_model
            if phase in high_reasoning_phases and settings.planning_model
            else None
        )

        envelope = CapabilityEnvelope(
            phase=phase.value,
            allowed_tools=defaults.get("allowed_tools", []),
            disallowed_tools=defaults.get("disallowed_tools", []),
            risk_level=defaults.get("risk_level", RiskLevel.LOW),
            max_tool_calls=defaults.get("max_tool_calls", 10),
            model_override=model_override,
            fallback_model=settings.fallback_llm_provider or None,  # 使用配置的 fallback
            summary_model=settings.summary_model,
        )

        # 应用显式覆盖
        if overrides:
            if "allowed_tools" in overrides:
                envelope.allowed_tools = overrides["allowed_tools"]
            if "disallowed_tools" in overrides:
                envelope.disallowed_tools = overrides["disallowed_tools"]
            if "risk_level" in overrides:
                envelope.risk_level = overrides["risk_level"]
            if "max_tool_calls" in overrides:
                envelope.max_tool_calls = overrides["max_tool_calls"]
            if "model_override" in overrides:
                envelope.model_override = overrides["model_override"]
            if "fallback_model" in overrides:
                envelope.fallback_model = overrides["fallback_model"]
            if "summary_model" in overrides:
                envelope.summary_model = overrides["summary_model"]

        return envelope

    def is_tool_allowed(self, envelope: CapabilityEnvelope, tool_name: str) -> bool:
        """检查工具是否在当前能力包内被允许"""
        if tool_name in envelope.disallowed_tools:
            return False
        if envelope.allowed_tools and tool_name not in envelope.allowed_tools:
            return False
        return True
