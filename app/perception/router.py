"""
显式路由
命令路由优先于模型理解，确定性意图不交给模型猜
"""
from typing import Optional
from dataclasses import dataclass, field
from enum import Enum

from app.perception.normalizer import NormalizedInput, InputMode


class RouteHandler(str, Enum):
    GENERATE = "generate"           # 生成新PPT
    CONTINUE = "continue"           # 继续当前流程
    REVISE = "revise"               # 修改当前阶段
    ROLLBACK = "rollback"           # 回退到指定阶段
    STATUS = "status"               # 查看状态
    EXPORT = "export"               # 导出
    MODEL_UNDERSTAND = "model"      # 交给模型理解
    UNKNOWN = "unknown"


@dataclass
class RouteResult:
    """路由结果"""
    handler: RouteHandler
    should_query_model: bool = False
    granted_tools: list[str] = field(default_factory=list)
    args: Optional[str] = None
    risk_level: str = "low"


class Router:
    """显式路由器"""

    # 命令 → 处理器映射
    COMMAND_MAP = {
        "generate": RouteHandler.GENERATE,
        "gen": RouteHandler.GENERATE,
        "continue": RouteHandler.CONTINUE,
        "next": RouteHandler.CONTINUE,
        "revise": RouteHandler.REVISE,
        "edit": RouteHandler.REVISE,
        "rollback": RouteHandler.ROLLBACK,
        "back": RouteHandler.ROLLBACK,
        "status": RouteHandler.STATUS,
        "export": RouteHandler.EXPORT,
    }

    # 各处理器的默认工具集
    HANDLER_TOOLS = {
        RouteHandler.GENERATE: ["search", "llm_query"],
        RouteHandler.CONTINUE: ["search", "llm_query", "llm_generate_svg"],
        RouteHandler.REVISE: ["llm_query", "llm_generate_svg"],
        RouteHandler.ROLLBACK: [],
        RouteHandler.STATUS: [],
        RouteHandler.EXPORT: ["svg_export"],
        RouteHandler.MODEL_UNDERSTAND: ["search", "llm_query"],
    }

    def route(self, normalized_input: NormalizedInput) -> RouteResult:
        """根据归一化输入进行路由"""

        # 1. 命令模式：直接映射
        if normalized_input.mode == InputMode.COMMAND:
            handler = self.COMMAND_MAP.get(
                normalized_input.command or "",
                RouteHandler.UNKNOWN
            )

            if handler == RouteHandler.UNKNOWN:
                # 未知命令交给模型理解
                return RouteResult(
                    handler=RouteHandler.MODEL_UNDERSTAND,
                    should_query_model=True,
                    granted_tools=self.HANDLER_TOOLS[RouteHandler.MODEL_UNDERSTAND],
                    args=normalized_input.raw,
                )

            return RouteResult(
                handler=handler,
                should_query_model=handler in (RouteHandler.GENERATE, RouteHandler.REVISE),
                granted_tools=self.HANDLER_TOOLS.get(handler, []),
                args=normalized_input.args,
                risk_level=self._assess_risk(handler),
            )

        # 2. 继续模式
        if normalized_input.mode == InputMode.CONTINUE:
            return RouteResult(
                handler=RouteHandler.CONTINUE,
                should_query_model=True,
                granted_tools=self.HANDLER_TOOLS[RouteHandler.CONTINUE],
            )

        # 3. 普通文本：视为新主题生成
        if normalized_input.topic:
            return RouteResult(
                handler=RouteHandler.GENERATE,
                should_query_model=True,
                granted_tools=self.HANDLER_TOOLS[RouteHandler.GENERATE],
                args=normalized_input.topic,
            )

        # 4. 兜底：交给模型
        return RouteResult(
            handler=RouteHandler.MODEL_UNDERSTAND,
            should_query_model=True,
            granted_tools=self.HANDLER_TOOLS[RouteHandler.MODEL_UNDERSTAND],
            args=normalized_input.raw,
        )

    def _assess_risk(self, handler: RouteHandler) -> str:
        """评估路由风险等级"""
        risk_map = {
            RouteHandler.GENERATE: "medium",
            RouteHandler.CONTINUE: "medium",
            RouteHandler.REVISE: "medium",
            RouteHandler.ROLLBACK: "low",
            RouteHandler.STATUS: "low",
            RouteHandler.EXPORT: "low",
        }
        return risk_map.get(handler, "low")
