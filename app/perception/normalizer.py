"""
输入归一化
识别用户意图类型，提取结构化参数
"""
import re
from typing import Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class InputMode(str, Enum):
    COMMAND = "command"       # 斜杠命令
    PROMPT = "prompt"        # 自然语言
    CONTINUE = "continue"    # 继续上一步


@dataclass
class NormalizedInput:
    """归一化后的输入"""
    raw: str
    mode: InputMode = InputMode.PROMPT
    command: Optional[str] = None
    args: Optional[str] = None
    topic: Optional[str] = None
    # 提取的偏好参数
    page_count: Optional[int] = None
    style_preference: Optional[str] = None
    attachments: list[str] = field(default_factory=list)


class InputNormalizer:
    """输入归一化器"""

    # 命令模式正则
    COMMAND_PATTERN = re.compile(r'^/(\w+)\s*(.*)?$', re.DOTALL)

    # 继续类关键字
    CONTINUE_KEYWORDS = {"继续", "continue", "下一步", "确认", "ok", "好的", "可以"}

    # 修改类关键字
    REVISE_KEYWORDS = {"修改", "改一下", "调整", "revise", "update", "重新"}

    # 回退类关键字
    ROLLBACK_KEYWORDS = {"回退", "返回", "rollback", "重来", "从头"}

    def normalize(self, raw_input: str) -> NormalizedInput:
        """归一化用户输入"""
        raw = raw_input.strip()

        if not raw:
            return NormalizedInput(raw="", mode=InputMode.PROMPT)

        # 1. 检测斜杠命令
        cmd_match = self.COMMAND_PATTERN.match(raw)
        if cmd_match:
            command = cmd_match.group(1).lower()
            args = (cmd_match.group(2) or "").strip()
            return NormalizedInput(
                raw=raw,
                mode=InputMode.COMMAND,
                command=command,
                args=args if args else None,
                topic=args if command == "generate" else None,
            )

        # 2. 检测继续类指令
        if raw.lower() in self.CONTINUE_KEYWORDS or self._is_continue(raw):
            return NormalizedInput(
                raw=raw,
                mode=InputMode.CONTINUE,
                command="continue",
            )

        # 3. 检测修改类指令
        if self._starts_with_any(raw, self.REVISE_KEYWORDS):
            return NormalizedInput(
                raw=raw,
                mode=InputMode.COMMAND,
                command="revise",
                args=raw,
            )

        # 4. 检测回退类指令
        if self._starts_with_any(raw, self.ROLLBACK_KEYWORDS):
            return NormalizedInput(
                raw=raw,
                mode=InputMode.COMMAND,
                command="rollback",
                args=raw,
            )

        # 5. 普通主题输入
        result = NormalizedInput(raw=raw, mode=InputMode.PROMPT, topic=raw)

        # 尝试提取页数偏好
        page_match = re.search(r'(\d+)\s*[页张]', raw)
        if page_match:
            result.page_count = int(page_match.group(1))

        # 提取风格偏好
        if "暗色" in raw or "dark" in raw.lower():
            result.style_preference = "premium_dark"
        elif "亮色" in raw or "light" in raw.lower() or "简洁" in raw:
            result.style_preference = "clean_light"

        return result

    def _is_continue(self, text: str) -> bool:
        """判断是否是继续类输入"""
        text_lower = text.lower().strip()
        return text_lower in self.CONTINUE_KEYWORDS

    def _starts_with_any(self, text: str, keywords: set) -> bool:
        """检查文本是否以任一关键字开头"""
        text_lower = text.lower()
        return any(text_lower.startswith(kw) for kw in keywords)
