"""
Agent基类
遵循方法论：微回合事件循环 + 能力包 + 上下文管理 + 权限裁决
"""
import time
import logging
from abc import ABC, abstractmethod
from typing import Any, Callable, Optional

from app.tools.llm import LLMClient, LLMResponse
from app.engine.loop import AgentLoop, ToolCall, ToolResult, ToolCallType
from app.engine.context_manager import ContextManager, ContextMessage
from app.decision.capability import CapabilityEnvelope, CapabilityBuilder
from app.decision.permission import PermissionEngine
from app.models.state import Phase
from app.feedback.progress import ProgressTracker
from app.logging_config import AgentTracer

logger = logging.getLogger(__name__)


# ── 反幻觉系统指令（注入每个 Agent 的 system_prompt 尾部） ──────────
ANTI_HALLUCINATION_INSTRUCTION = """
【反幻觉规则 — 必须严格遵守】
1. 如果工具/搜索返回空结果，你必须如实报告"未找到相关信息"，严禁编造数据。
2. 如果工具返回部分结果，你只能基于已返回的内容作答，不得补全未返回的部分。
3. 所有数据、数字、来源必须来自工具返回或已知事实，不得凭空生成。
4. 如果你不确定某信息是否准确，请明确标注"[需验证]"。
"""


class BaseAgent(ABC):
    """Agent基类 - 所有具体Agent的父类

    集成方法论四大基础设施：
      - AgentLoop: 微回合事件循环（§9）
      - ContextManager: 上下文窗口管理（§17）
      - PermissionEngine: 权限策略引擎（§13）
      - CapabilityBuilder: 能力包构建（§6）
    """

    def __init__(
        self,
        phase: Phase,
        llm_client: Optional[LLMClient] = None,
        progress_tracker: Optional[ProgressTracker] = None,
        capability_overrides: Optional[dict] = None,
    ):
        self.phase = phase
        self.llm = llm_client or LLMClient()
        self.progress = progress_tracker or ProgressTracker()

        # ── 能力包（§6）──
        builder = CapabilityBuilder()
        self.capability = builder.build(phase, overrides=capability_overrides)

        # ── 微回合循环引擎（§9）──
        self.loop = AgentLoop(
            max_turns=self.capability.max_tool_calls,
            on_progress=self._on_turn_progress,
        )

        # ── 上下文窗口管理器（§17）──
        self.context_manager = ContextManager(
            max_tokens=128000,
            compression_threshold=0.8,
        )

        # ── 权限策略引擎（§13）──
        self.permission_engine = PermissionEngine()

        # ── 工具注册表（子类通过 register_tool 注册）──
        self._tool_registry: dict[str, Callable] = {}

    # ────────────────── 抽象方法 ──────────────────

    @abstractmethod
    def build_system_prompt(self, context: dict) -> str:
        """构建系统提示词"""
        ...

    @abstractmethod
    def build_user_prompt(self, context: dict) -> str:
        """构建用户提示词"""
        ...

    @abstractmethod
    async def parse_output(self, response: LLMResponse, context: dict) -> Any:
        """解析LLM输出"""
        ...

    # ────────────────── 工具注册 ──────────────────

    def register_tool(self, name: str, fn: Callable) -> None:
        """注册工具函数（子类在 __init__ 中调用）

        Args:
            name: 工具名（如 "search"）
            fn: async (params: dict) -> ToolResult
        """
        self._tool_registry[name] = fn

    def get_tool_names(self) -> list[str]:
        """获取当前 Agent 已注册的工具名列表"""
        return list(self._tool_registry.keys())

    # ────────────────── 主执行入口 ──────────────────

    async def run(self, context: dict) -> Any:
        """
        执行Agent主流程（方法论 §9 微回合循环）:

        1. 构建 system_prompt（含上下文前缀 + 反幻觉指令）
        2. 初始化 ContextManager（系统规则 + 用户输入）
        3. 运行 AgentLoop：
           - reason_fn: 调用 LLM，解析输出
           - execute_fn: 权限裁决 → 执行工具 → 日志追踪
        4. 验证输出 → 返回

        子类可覆盖 run() 实现自定义多步工作流（如 DesignAgent、ResearchAgent），
        但仍可复用 self.context_manager / self.permission_engine / self._execute_tool_with_permission。
        """
        project_id = context.get("_project_id", "")
        await self.progress.emit_progress(
            f"{self.phase.value} Agent 开始执行",
            phase=self.phase.value,
            progress=0.0,
        )

        # ── FIX-4: 重置上下文管理器，防止跨调用状态泄漏 ──
        self.context_manager.reset()

        # 1. 构建 system_prompt = 上下文前缀 + Agent 提示 + 反幻觉指令
        base_system = self.build_system_prompt(context)
        ctx_prefix = context.get("_context_prefix", "")
        system_prompt = f"{ctx_prefix}\n\n{base_system}" if ctx_prefix else base_system
        system_prompt += f"\n\n{ANTI_HALLUCINATION_INSTRUCTION}"

        user_prompt = self.build_user_prompt(context)

        # 2. 初始化上下文管理器
        self.context_manager.add_system_rule(system_prompt)
        if user_prompt:
            self.context_manager.add_user_input(user_prompt)

        # 优先使用能力包指定的模型
        model = self.capability.model_override
        if model:
            logger.debug(f"{self.phase.value} Agent 使用指定模型: {model}")

        # 3. 定义推理函数（每轮调用一次）
        #    策略：无工具 → 单轮直接返回；有工具 → 让子类决定是否继续循环
        has_tools = bool(self._tool_registry)

        async def reason_fn(ctx: dict, history: list) -> Any:
            """推理函数 — 调用 LLM 并决定下一步"""
            # 上下文窗口检查（§17.3 主动压缩）
            if self.context_manager.usage_ratio >= 0.8:
                freed = self.context_manager.compact()
                if freed > 0:
                    logger.info(
                        f"{self.phase.value} 上下文压缩: 释放 {freed} tokens, "
                        f"使用率 {self.context_manager.usage_ratio:.1%}"
                    )

            # 构建消息列表（从 ContextManager 获取完整对话历史）
            messages = self.context_manager.get_context_for_model()

            # 如果只有 system + 第一条 user 消息（即首轮），使用简单 generate
            if len(messages) <= 2:
                response = await self.llm.generate(
                    prompt=user_prompt or messages[-1]["content"],
                    system_prompt=system_prompt,
                    model=model,
                    temperature=self._get_temperature(),
                    max_tokens=self._get_max_tokens(),
                )
            else:
                # 多轮：使用 generate_with_messages 回填工具结果
                response = await self.llm.generate_with_messages(
                    messages=messages,
                    model=model,
                    temperature=self._get_temperature(),
                    max_tokens=self._get_max_tokens(),
                )

            if not response.success:
                raise RuntimeError(
                    f"{self.phase.value} Agent LLM调用失败: {response.error}"
                )

            if response.used_fallback:
                logger.warning(
                    f"{self.phase.value} Agent 已切换到 fallback 模型 "
                    f"({response.model_used})"
                )

            # 将助手回复加入上下文管理器
            self.context_manager.add_assistant_response(response.content)

            # 解析输出
            result = await self.parse_output(response, context)

            # ── FIX-1: 根据是否有工具决定循环行为 ──
            if not has_tools:
                # 无工具的 Agent：单轮模式，直接返回最终结果
                return {"is_final": True, "output": result, "reasoning": response.content}

            # 有工具的 Agent：让子类决定是否继续调用工具
            should_continue, tool_calls = await self._decide_next_turn(
                response, result, context
            )
            if should_continue and tool_calls:
                return tool_calls  # AgentLoop 进入 execute_fn 执行工具
            return {"is_final": True, "output": result, "reasoning": response.content}

        # 4. 定义工具执行函数（带权限裁决 + 日志追踪）
        async def execute_fn(tool_call: ToolCall) -> ToolResult:
            return await self._execute_tool_with_permission(
                tool_call, context, project_id
            )

        # 5. 运行微回合循环
        try:
            validated = await self.loop.run(
                reason_fn=reason_fn,
                execute_fn=execute_fn,
                initial_context=context,
            )
        except RuntimeError:
            # AgentLoop 可能在无工具注册时直接走 reason_fn 一次就返回
            # 这种情况下不会抛异常，这里只是安全网
            raise

        # 6. 验证输出
        validated = await self.validate_output(validated, context)

        await self.progress.emit_progress(
            f"{self.phase.value} Agent 执行完成",
            phase=self.phase.value,
            progress=1.0,
        )

        return validated

    # ────────────────── 工具执行（带权限裁决） ──────────────────

    async def _execute_tool_with_permission(
        self, tool_call: ToolCall, context: dict, project_id: str = ""
    ) -> ToolResult:
        """执行工具调用，先经过权限策略引擎裁决（方法论 §13）"""
        start = time.time()

        # 权限裁决
        decision = self.permission_engine.evaluate(tool_call.name, self.capability)

        if decision.result == "deny":
            AgentTracer.log_tool_call(
                project_id=project_id,
                phase=self.phase.value,
                tool_name=tool_call.name,
                success=False,
                elapsed_ms=0,
                permission="deny",
                error=decision.reason,
            )
            return ToolResult(
                tool_name=tool_call.name,
                success=False,
                error=f"权限拒绝: {decision.reason}",
            )

        if decision.result == "ask":
            # 当前版本自动放行 ask（未来可接入用户确认）
            logger.info(f"工具 {tool_call.name} 需要确认，当前版本自动放行")

        # 执行工具
        fn = self._tool_registry.get(tool_call.name)
        if not fn:
            return ToolResult(
                tool_name=tool_call.name,
                success=False,
                error=f"未注册的工具: {tool_call.name}",
            )

        try:
            result = await fn(tool_call.params)
            elapsed = (time.time() - start) * 1000

            # 日志追踪
            AgentTracer.log_tool_call(
                project_id=project_id,
                phase=self.phase.value,
                tool_name=tool_call.name,
                success=result.success if isinstance(result, ToolResult) else True,
                elapsed_ms=elapsed,
                permission=decision.result,
            )

            # 工具结果加入上下文管理器
            result_text = str(result.data if isinstance(result, ToolResult) else result)
            self.context_manager.add_tool_result(
                content=result_text[:2000],  # 截断防止上下文膨胀
                tool_name=tool_call.name,
            )

            return result if isinstance(result, ToolResult) else ToolResult(
                tool_name=tool_call.name, success=True, data=result,
            )

        except Exception as e:
            elapsed = (time.time() - start) * 1000
            AgentTracer.log_tool_call(
                project_id=project_id,
                phase=self.phase.value,
                tool_name=tool_call.name,
                success=False,
                elapsed_ms=elapsed,
                permission=decision.result,
                error=str(e),
            )
            return ToolResult(
                tool_name=tool_call.name,
                success=False,
                error=str(e),
                retryable=True,
            )

    # ────────────────── 审查模型（§8.1） ──────────────────

    async def review_output(self, output: Any, context: dict) -> dict:
        """
        审查模型校验（方法论 §8.1 审查模型角色）

        用独立的轻量模型 challenge 主模型输出：
        - 检查输出是否完整
        - 检查是否有明显错误
        - 在复杂任务中提前纠偏

        Returns:
            {"passed": bool, "issues": [...], "suggestions": [...]}
        """
        summary_model = self.capability.summary_model
        if not summary_model or not output:
            return {"passed": True, "issues": [], "suggestions": []}

        try:
            output_preview = str(output)[:2000]
            review_prompt = (
                f"你是输出质量审查专家。请审查以下 {self.phase.value} 阶段的输出，"
                f"检查是否有明显错误、遗漏或不一致之处。\n\n"
                f"输出预览:\n{output_preview}\n\n"
                f"请输出 JSON 格式:\n"
                f'{{"passed": true/false, "issues": ["问题1"], "suggestions": ["建议1"]}}'
            )

            response = await self.llm.generate(
                prompt=review_prompt,
                system_prompt="你是一个严格的输出质量审查器。只关注事实错误和逻辑不一致。简洁作答。",
                model=summary_model,
                temperature=0.3,
                max_tokens=500,
            )

            if response.success:
                import json
                content = response.content.strip()
                if content.startswith("```"):
                    content = content.split("\n", 1)[-1].rsplit("```", 1)[0]
                try:
                    result = json.loads(content)
                    return {
                        "passed": result.get("passed", True),
                        "issues": result.get("issues", []),
                        "suggestions": result.get("suggestions", []),
                    }
                except json.JSONDecodeError:
                    logger.debug(f"审查模型输出非 JSON: {response.content[:200]}")

        except Exception as e:
            logger.debug(f"审查模型调用失败（非阻断）: {e}")

        return {"passed": True, "issues": [], "suggestions": []}

    # ────────────────── 子类可覆盖的钩子 ──────────────────

    async def _decide_next_turn(
        self, response: LLMResponse, parsed_output: Any, context: dict
    ) -> tuple[bool, list[ToolCall]]:
        """
        决定是否继续工具循环（仅当 Agent 注册了工具时生效）

        子类覆盖此方法以实现 LLM 驱动的工具调用：
        - 从 response.content 中解析工具调用指令
        - 返回 (True, [ToolCall(...)]) 以继续循环
        - 返回 (False, []) 以结束循环并返回 parsed_output

        默认实现：如果 parse_output 返回了有效结果则结束；否则也结束。
        需要工具调用的子类应重写此方法，从 LLM 文本响应中解析工具指令。

        Returns:
            (should_continue, tool_calls)
        """
        return False, []

    async def validate_output(self, output: Any, context: dict) -> Any:
        """验证输出（子类可覆盖以实现特定验证）"""
        return output

    def _get_temperature(self) -> float:
        """获取温度参数（子类可覆盖）"""
        return 0.7

    def _get_max_tokens(self) -> int:
        """获取最大token数（子类可覆盖）"""
        return 4096

    async def _on_turn_progress(self, turn) -> None:
        """轮次进度回调"""
        total = self.loop.max_turns
        current = turn.turn_number
        await self.progress.emit_progress(
            f"执行中... (轮次 {current}/{total})",
            phase=self.phase.value,
            progress=current / total,
        )

    def get_context_stats(self) -> dict:
        """获取上下文窗口统计（用于调试和可观测性）"""
        return self.context_manager.get_stats()
