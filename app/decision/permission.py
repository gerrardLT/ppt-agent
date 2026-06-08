"""
权限策略引擎
在工具执行前裁决 allow / ask / deny（方法论 §13）

优先级顺序（从严到宽）：
1. disallowed_tools → deny
2. requires_confirmation → ask
3. allowed_tools（白名单）→ 在列表内 allow，否则 deny
4. allowed_tools 为空（不限制）→ allow
"""
import logging
from typing import Literal
from dataclasses import dataclass

from app.decision.capability import CapabilityEnvelope

logger = logging.getLogger(__name__)

PermissionResult = Literal["allow", "ask", "deny"]


@dataclass
class PermissionDecision:
    """权限裁决结果"""
    result: PermissionResult
    tool_name: str
    reason: str


class PermissionEngine:
    """
    工具权限策略引擎

    不依赖模型自觉 —— 在工具调用前做确定性裁决。
    """

    def evaluate(
        self,
        tool_name: str,
        envelope: CapabilityEnvelope,
    ) -> PermissionDecision:
        """
        裁决单个工具调用是否允许执行

        Returns:
            PermissionDecision with result in {"allow", "ask", "deny"}
        """
        # 1. 黑名单：明确禁止
        if tool_name in envelope.disallowed_tools:
            logger.debug(f"[PermissionEngine] DENY {tool_name}: 在 disallowed_tools 中")
            return PermissionDecision(
                result="deny",
                tool_name=tool_name,
                reason=f"工具 '{tool_name}' 在当前阶段 ({envelope.phase}) 不被允许",
            )

        # 2. 需要确认列表
        if tool_name in envelope.requires_confirmation:
            logger.debug(f"[PermissionEngine] ASK {tool_name}: 需要用户确认")
            return PermissionDecision(
                result="ask",
                tool_name=tool_name,
                reason=f"工具 '{tool_name}' 需要用户确认后才能执行",
            )

        # 3. 白名单：有限制时检查是否在列表内
        if envelope.allowed_tools:
            if tool_name in envelope.allowed_tools:
                return PermissionDecision(
                    result="allow",
                    tool_name=tool_name,
                    reason="在 allowed_tools 白名单中",
                )
            else:
                logger.debug(f"[PermissionEngine] DENY {tool_name}: 不在 allowed_tools 白名单中")
                return PermissionDecision(
                    result="deny",
                    tool_name=tool_name,
                    reason=f"工具 '{tool_name}' 不在当前阶段 ({envelope.phase}) 的允许列表中",
                )

        # 4. 无白名单限制（allowed_tools 为空）→ 默认允许
        return PermissionDecision(
            result="allow",
            tool_name=tool_name,
            reason="allowed_tools 未限制，默认允许",
        )

    def evaluate_batch(
        self,
        tool_names: list[str],
        envelope: CapabilityEnvelope,
    ) -> dict[str, PermissionDecision]:
        """批量裁决一组工具调用"""
        return {name: self.evaluate(name, envelope) for name in tool_names}

    def filter_allowed(
        self,
        available_tools: dict,
        envelope: CapabilityEnvelope,
    ) -> dict:
        """
        从可用工具字典中过滤出本轮允许的工具定义。
        用于在调用 LLM 时只暴露当前能力包内的工具，
        防止模型"越权"选择工具。

        Args:
            available_tools: {tool_name: tool_definition} 全量工具字典
            envelope: 当前阶段能力包

        Returns:
            只包含 allow 工具的子字典
        """
        result = {}
        for name, definition in available_tools.items():
            decision = self.evaluate(name, envelope)
            if decision.result == "allow":
                result[name] = definition
            else:
                logger.debug(
                    f"[PermissionEngine] 过滤工具 '{name}': {decision.reason}"
                )
        return result
