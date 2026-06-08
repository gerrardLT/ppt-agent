"""
上下文窗口管理
管理有限的上下文资源，防止溢出
"""
import time
from typing import Any, Optional
from dataclasses import dataclass, field


@dataclass
class ContextMessage:
    """上下文中的一条消息"""
    role: str                     # system / user / assistant / tool_result
    content: str
    timestamp: float = field(default_factory=time.time)
    priority: int = 5            # 1=最高（系统规则）, 10=最低（旧工具结果）
    token_estimate: int = 0      # 预估token数
    compressible: bool = True    # 是否可压缩


class ContextManager:
    """上下文窗口管理器"""

    def __init__(
        self,
        max_tokens: int = 128000,
        compression_threshold: float = 0.8,   # 超过80%触发压缩
        summary_model_fn: Optional[Any] = None,  # 摘要模型函数
    ):
        self.max_tokens = max_tokens
        self.compression_threshold = compression_threshold
        self.summary_model_fn = summary_model_fn
        self.messages: list[ContextMessage] = []
        self._total_tokens = 0

    def reset(self) -> None:
        """重置上下文状态（防止跨调用状态累积）"""
        self.messages.clear()
        self._total_tokens = 0

    @property
    def usage_ratio(self) -> float:
        """当前使用率"""
        return self._total_tokens / self.max_tokens if self.max_tokens > 0 else 0

    @property
    def total_tokens(self) -> int:
        return self._total_tokens

    def add_message(self, message: ContextMessage) -> None:
        """添加消息到上下文"""
        if message.token_estimate == 0:
            message.token_estimate = self._estimate_tokens(message.content)

        self.messages.append(message)
        self._total_tokens += message.token_estimate

        # 检查是否需要压缩
        if self.usage_ratio >= self.compression_threshold:
            self.compact()

    def add_system_rule(self, content: str) -> None:
        """添加系统规则（最高优先级，不可压缩）"""
        self.add_message(ContextMessage(
            role="system",
            content=content,
            priority=1,
            compressible=False,
        ))

    def add_user_input(self, content: str) -> None:
        """添加用户输入（高优先级）"""
        self.add_message(ContextMessage(
            role="user",
            content=content,
            priority=2,
        ))

    def add_tool_result(self, content: str, tool_name: str = "") -> None:
        """添加工具结果（可压缩，使用 user 角色以兼容各 LLM API）"""
        prefix = f"[工具 {tool_name} 返回结果]" if tool_name else "[工具返回结果]"
        self.add_message(ContextMessage(
            role="user",
            content=f"{prefix}: {content}",
            priority=8,
            compressible=True,
        ))

    def add_assistant_response(self, content: str) -> None:
        """添加助手回复"""
        self.add_message(ContextMessage(
            role="assistant",
            content=content,
            priority=6,
        ))

    def compact(self) -> int:
        """
        压缩上下文（方法论 §17.2 淘汰优先级）

        优先淘汰：
        1. 旧的工具原始输出（保留摘要即可）
        2. 中间推理过程（保留结论即可）
        3. 早期对话轮次的细节

        最后淘汰：
        4. 系统规则和项目约定
        5. 当前任务的计划和进度
        6. 用户最新的输入和指令
        """
        if self.usage_ratio < self.compression_threshold:
            return 0

        tokens_freed = 0
        target_usage = 0.6  # 压缩到60%
        target_tokens = int(self.max_tokens * target_usage)
        tokens_to_free = self._total_tokens - target_tokens

        # 按优先级排序（高priority数字 = 低优先级 = 先淘汰）
        compressible = [
            (i, msg) for i, msg in enumerate(self.messages)
            if msg.compressible and msg.priority >= 7
        ]
        # 按时间从旧到新排序
        compressible.sort(key=lambda x: x[1].timestamp)

        for idx, msg in compressible:
            if tokens_freed >= tokens_to_free:
                break

            # 压缩为摘要
            original_tokens = msg.token_estimate
            summary = self._summarize_message(msg)
            summary_tokens = self._estimate_tokens(summary)

            msg.content = summary
            msg.token_estimate = summary_tokens
            tokens_freed += (original_tokens - summary_tokens)

        self._total_tokens -= tokens_freed
        return tokens_freed

    def _summarize_message(self, msg: ContextMessage) -> str:
        """将消息压缩为摘要"""
        content = msg.content
        if len(content) <= 200:
            return content

        # 简单截断+标注（生产环境应用摘要模型）
        return f"[已压缩] {content[:150]}..."

    def _estimate_tokens(self, text: str) -> int:
        """估算文本的token数（粗略：中文1字≈2token，英文1词≈1.3token）"""
        # 简化估算
        chinese_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
        other_chars = len(text) - chinese_chars
        return int(chinese_chars * 2 + other_chars * 0.4)

    def get_context_for_model(self) -> list[dict[str, str]]:
        """获取当前上下文（用于发送给模型）"""
        return [
            {"role": msg.role, "content": msg.content}
            for msg in self.messages
        ]

    def get_stats(self) -> dict:
        """获取上下文统计信息"""
        return {
            "total_messages": len(self.messages),
            "total_tokens": self._total_tokens,
            "max_tokens": self.max_tokens,
            "usage_ratio": round(self.usage_ratio, 3),
            "compressible_count": sum(1 for m in self.messages if m.compressible),
        }
