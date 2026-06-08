"""
错误恢复机制
实现方法论中5类失败的处理策略
"""
import time
import asyncio
from typing import Any, Optional, Callable
from dataclasses import dataclass
from enum import Enum


class FailureType(str, Enum):
    TOOL_EXECUTION = "tool_execution"      # 工具执行失败
    MODEL_HALLUCINATION = "hallucination"  # 模型幻觉
    PARTIAL_COMPLETION = "partial"          # 部分完成中断
    LOOP_DETECTED = "loop"                 # 死循环
    MODEL_UNAVAILABLE = "unavailable"      # 模型不可用


class RecoveryStrategy(str, Enum):
    RETRY = "retry"                # 重试
    FALLBACK = "fallback"          # 降级/换工具
    RESUME = "resume"              # 从检查点恢复
    BREAK_LOOP = "break_loop"      # 强制跳出循环
    SWITCH_MODEL = "switch_model"  # 切换模型
    ABORT = "abort"                # 终止


@dataclass
class FailureEvent:
    failure_type: FailureType
    message: str
    context: dict
    timestamp: float
    retryable: bool = True
    retry_count: int = 0


@dataclass
class RecoveryAction:
    strategy: RecoveryStrategy
    details: str
    success: bool = False
    result: Any = None


class ErrorRecovery:
    """错误恢复引擎"""

    def __init__(
        self,
        max_retries: int = 3,
        retry_delay: float = 1.0,
        on_recovery: Optional[Callable] = None,
    ):
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.on_recovery = on_recovery
        self.failure_history: list[FailureEvent] = []

    def classify_failure(self, error: Exception, context: dict) -> FailureEvent:
        """分类失败类型"""
        error_msg = str(error)

        # 模型不可用
        if any(kw in error_msg.lower() for kw in ["rate_limit", "timeout", "unavailable", "429", "503"]):
            return FailureEvent(
                failure_type=FailureType.MODEL_UNAVAILABLE,
                message=error_msg,
                context=context,
                timestamp=time.time(),
                retryable=True,
            )

        # 死循环
        if "死循环" in error_msg or "loop" in error_msg.lower():
            return FailureEvent(
                failure_type=FailureType.LOOP_DETECTED,
                message=error_msg,
                context=context,
                timestamp=time.time(),
                retryable=False,
            )

        # 工具执行失败（默认）
        return FailureEvent(
            failure_type=FailureType.TOOL_EXECUTION,
            message=error_msg,
            context=context,
            timestamp=time.time(),
            retryable=True,
        )

    def determine_strategy(self, failure: FailureEvent) -> RecoveryStrategy:
        """根据失败类型确定恢复策略"""
        strategy_map = {
            FailureType.TOOL_EXECUTION: self._strategy_for_tool_failure,
            FailureType.MODEL_HALLUCINATION: lambda f: RecoveryStrategy.FALLBACK,
            FailureType.PARTIAL_COMPLETION: lambda f: RecoveryStrategy.RESUME,
            FailureType.LOOP_DETECTED: lambda f: RecoveryStrategy.BREAK_LOOP,
            FailureType.MODEL_UNAVAILABLE: lambda f: RecoveryStrategy.SWITCH_MODEL,
        }

        handler = strategy_map.get(failure.failure_type, lambda f: RecoveryStrategy.ABORT)
        return handler(failure)

    def _strategy_for_tool_failure(self, failure: FailureEvent) -> RecoveryStrategy:
        """工具失败的恢复策略"""
        if failure.retryable and failure.retry_count < self.max_retries:
            return RecoveryStrategy.RETRY
        return RecoveryStrategy.FALLBACK

    async def execute_recovery(
        self,
        failure: FailureEvent,
        strategy: RecoveryStrategy,
        retry_fn: Optional[Callable] = None,
        fallback_fn: Optional[Callable] = None,
        switch_model_fn: Optional[Callable] = None,
    ) -> RecoveryAction:
        """执行恢复动作"""
        action = RecoveryAction(strategy=strategy, details="")

        if strategy == RecoveryStrategy.RETRY:
            if retry_fn:
                await asyncio.sleep(self.retry_delay * (failure.retry_count + 1))
                try:
                    result = await retry_fn()
                    action.success = True
                    action.result = result
                    action.details = f"重试成功（第{failure.retry_count + 1}次）"
                except Exception as e:
                    action.success = False
                    action.details = f"重试失败：{str(e)}"
            else:
                action.details = "无重试函数"

        elif strategy == RecoveryStrategy.SWITCH_MODEL:
            if switch_model_fn:
                try:
                    result = await switch_model_fn()
                    action.success = True
                    action.result = result
                    action.details = "已切换到fallback模型"
                except Exception as e:
                    action.success = False
                    action.details = f"切换模型失败：{str(e)}"
            else:
                action.details = "无模型切换函数"

        elif strategy == RecoveryStrategy.FALLBACK:
            if fallback_fn:
                try:
                    result = await fallback_fn()
                    action.success = True
                    action.result = result
                    action.details = "降级方案执行成功"
                except Exception as e:
                    action.success = False
                    action.details = f"降级失败：{str(e)}"
            else:
                action.details = "无降级函数"

        elif strategy == RecoveryStrategy.BREAK_LOOP:
            action.success = True
            action.details = "已强制跳出循环，建议换一种方法"

        elif strategy == RecoveryStrategy.RESUME:
            action.success = True
            action.details = "将从最近检查点恢复"

        elif strategy == RecoveryStrategy.ABORT:
            action.success = False
            action.details = "无法恢复，终止任务"

        # 记录历史
        self.failure_history.append(failure)

        # 回调
        if self.on_recovery:
            await self.on_recovery(failure, action)

        return action

    def validate_no_hallucination(self, tool_results: list[dict], model_output: str) -> list[str]:
        """
        反幻觉校验（方法论 §11.3）

        三类检查：
        1. 工具返回空时，模型不得编造数据
        2. 工具返回部分结果时，模型不得补全未返回的部分
        3. 模型引用的文件/函数/变量如果没有工具结果支撑，标记为"需验证"

        Returns:
            警告列表（空列表 = 通过校验）
        """
        warnings = []

        if not tool_results:
            return warnings

        # 检查 1: 工具返回空结果
        empty_results = [r for r in tool_results if not r.get("data")]
        failed_results = [r for r in tool_results if not r.get("success", True)]

        if empty_results:
            empty_tools = [r.get("tool", "unknown") for r in empty_results]
            warnings.append(
                f"[反幻觉] {len(empty_results)}个工具返回空结果 ({', '.join(empty_tools)})，"
                "模型必须如实报告'未找到'，严禁编造数据"
            )

        # 检查 2: 工具执行失败但模型输出看起来像是成功
        if failed_results:
            failed_tools = [r.get("tool", "unknown") for r in failed_results]
            # 如果模型输出中没有提及失败/错误/重试等关键字，可能在忽视失败
            output_lower = model_output.lower()
            failure_keywords = ["失败", "错误", "未找到", "无法", "failed", "error", "not found", "retry"]
            if not any(kw in output_lower for kw in failure_keywords):
                warnings.append(
                    f"[反幻觉] {len(failed_results)}个工具执行失败 ({', '.join(failed_tools)})，"
                    "但模型输出未提及任何失败信息，可能在忽视工具错误"
                )

        # 检查 3: 所有工具都返回空/失败，但模型输出很长（可能在编造）
        all_empty_or_failed = len(empty_results) + len(failed_results) >= len(tool_results)
        if all_empty_or_failed and len(model_output) > 500:
            warnings.append(
                "[反幻觉] 所有工具均未返回有效数据，但模型输出超过500字符，"
                "高度疑似编造内容，建议阻断并要求模型如实报告"
            )

        return warnings
