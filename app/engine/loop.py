"""
微回合事件循环
实现：推理 → 工具 → 结果 → 再推理 的循环
"""
import asyncio
import time
from typing import Any, Callable, Optional
from dataclasses import dataclass, field
from enum import Enum


class ToolCallType(str, Enum):
    READ_ONLY = "read_only"      # 可并发
    WRITE = "write"              # 必须串行


@dataclass
class ToolCall:
    name: str
    params: dict[str, Any]
    call_type: ToolCallType = ToolCallType.READ_ONLY
    idempotent: bool = True


@dataclass
class ToolResult:
    tool_name: str
    success: bool
    data: Any = None
    error: Optional[str] = None
    retryable: bool = False
    elapsed_ms: float = 0


@dataclass
class TurnResult:
    """单轮执行结果"""
    turn_number: int
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    reasoning: str = ""
    is_final: bool = False
    final_output: Any = None


class AgentLoop:
    """微回合事件循环引擎"""

    def __init__(
        self,
        max_turns: int = 20,
        max_consecutive_errors: int = 3,
        on_progress: Optional[Callable] = None,
    ):
        self.max_turns = max_turns
        self.max_consecutive_errors = max_consecutive_errors
        self.on_progress = on_progress
        self.turn_history: list[TurnResult] = []
        self._consecutive_errors = 0
        self._loop_detector: list[tuple[str, str]] = []  # (tool_name, params_hash)

    async def run(
        self,
        reason_fn: Callable,  # async (context, history) -> (tool_calls | final_output)
        execute_fn: Callable,  # async (tool_call) -> ToolResult
        initial_context: dict[str, Any],
    ) -> Any:
        """
        运行微回合循环

        reason_fn: 推理函数，接收上下文和历史，返回工具调用列表或最终输出
        execute_fn: 工具执行函数
        initial_context: 初始上下文
        """
        context = dict(initial_context)

        for turn_num in range(1, self.max_turns + 1):
            turn = TurnResult(turn_number=turn_num)

            # 1. 推理：决定下一步
            reasoning_result = await reason_fn(context, self.turn_history)

            # 如果推理返回最终结果
            if isinstance(reasoning_result, dict) and reasoning_result.get("is_final"):
                turn.is_final = True
                turn.final_output = reasoning_result.get("output")
                turn.reasoning = reasoning_result.get("reasoning", "")
                self.turn_history.append(turn)
                return turn.final_output

            # 2. 获取工具调用列表
            tool_calls = reasoning_result if isinstance(reasoning_result, list) else []
            turn.tool_calls = tool_calls
            turn.reasoning = getattr(reasoning_result, 'reasoning', '')

            if not tool_calls:
                # 没有工具调用也没有最终输出，异常情况
                self._consecutive_errors += 1
                if self._consecutive_errors >= self.max_consecutive_errors:
                    raise RuntimeError(f"连续{self.max_consecutive_errors}轮无有效输出，终止循环")
                continue

            # 3. 循环检测
            if self._detect_loop(tool_calls):
                raise RuntimeError("检测到死循环：同一工具+同一参数连续调用3次")

            # 4. 分批执行工具（并发只读 / 串行写入）
            batches = self._partition_tool_calls(tool_calls)
            all_results = []

            for batch in batches:
                if batch["concurrent"]:
                    # 并发执行只读工具
                    tasks = [execute_fn(tc) for tc in batch["calls"]]
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    for i, r in enumerate(results):
                        if isinstance(r, Exception):
                            all_results.append(ToolResult(
                                tool_name=batch["calls"][i].name,
                                success=False,
                                error=str(r),
                                retryable=True
                            ))
                        else:
                            all_results.append(r)
                else:
                    # 串行执行写操作
                    for tc in batch["calls"]:
                        result = await execute_fn(tc)
                        all_results.append(result)

            turn.tool_results = all_results

            # 5. 错误计数
            errors = [r for r in all_results if not r.success]
            if errors:
                self._consecutive_errors += 1
            else:
                self._consecutive_errors = 0

            if self._consecutive_errors >= self.max_consecutive_errors:
                raise RuntimeError(f"连续{self.max_consecutive_errors}轮工具执行失败")

            # 6. 回填上下文
            context["last_tool_results"] = [
                {"tool": r.tool_name, "success": r.success, "data": r.data, "error": r.error}
                for r in all_results
            ]
            context["turn_number"] = turn_num

            self.turn_history.append(turn)

            # 7. 进度回调
            if self.on_progress:
                await self.on_progress(turn)

        raise RuntimeError(f"超过最大轮次 {self.max_turns}，任务未完成")

    def _detect_loop(self, tool_calls: list[ToolCall]) -> bool:
        """循环检测：同一工具+同一参数连续3次"""
        import hashlib
        import json

        for tc in tool_calls:
            params_hash = hashlib.md5(
                json.dumps(tc.params, sort_keys=True, default=str).encode()
            ).hexdigest()[:8]
            signature = (tc.name, params_hash)
            self._loop_detector.append(signature)

        # 检查最近的调用是否重复
        if len(self._loop_detector) >= 3:
            last_three = self._loop_detector[-3:]
            if last_three[0] == last_three[1] == last_three[2]:
                return True
        return False

    def _partition_tool_calls(self, calls: list[ToolCall]) -> list[dict]:
        """
        工具调用分批：
        - 连续的只读工具合并为并发批次
        - 写操作单独成批且串行
        """
        batches = []
        current_batch: dict[str, Any] = {"concurrent": True, "calls": []}

        for call in calls:
            if call.call_type == ToolCallType.READ_ONLY:
                if not current_batch["concurrent"]:
                    if current_batch["calls"]:
                        batches.append(current_batch)
                    current_batch = {"concurrent": True, "calls": []}
                current_batch["calls"].append(call)
            else:
                # 写操作：先把当前的只读批次保存
                if current_batch["calls"]:
                    batches.append(current_batch)
                # 写操作单独成批
                batches.append({"concurrent": False, "calls": [call]})
                current_batch = {"concurrent": True, "calls": []}

        if current_batch["calls"]:
            batches.append(current_batch)

        return batches

    def get_history_summary(self) -> list[dict]:
        """获取执行历史摘要"""
        return [
            {
                "turn": t.turn_number,
                "tools_called": [tc.name for tc in t.tool_calls],
                "success": all(r.success for r in t.tool_results),
                "is_final": t.is_final,
            }
            for t in self.turn_history
        ]
