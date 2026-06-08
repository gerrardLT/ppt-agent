"""
进度反馈管理
分层反馈：进度/结构/最终（方法论 §14）
"""
import time
import asyncio
from typing import Optional, Callable, Any
from dataclasses import dataclass, field
from enum import Enum


class FeedbackLevel(str, Enum):
    PROGRESS = "progress"      # 进度反馈："正在检索资料..."
    STRUCTURE = "structure"    # 结构反馈："已完成3/5部分"
    PHASE_COMPLETE = "phase"   # 阶段完成："Research Agent 已完成"
    FINAL = "final"            # 最终反馈：完整结果


@dataclass
class ProgressEvent:
    """进度事件"""
    level: FeedbackLevel
    message: str
    phase: str = ""
    progress: float = 0.0  # 0-1
    data: Any = None
    timestamp: float = field(default_factory=time.time)


class ProgressTracker:
    """进度追踪器"""

    def __init__(self):
        self.events: list[ProgressEvent] = []
        self._listeners: list[Callable] = []

    def add_listener(self, callback: Callable) -> None:
        """添加进度监听器"""
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable) -> None:
        """移除监听器"""
        if callback in self._listeners:
            self._listeners.remove(callback)

    async def emit(self, event: ProgressEvent) -> None:
        """发送进度事件"""
        self.events.append(event)
        for listener in self._listeners:
            try:
                if asyncio.iscoroutinefunction(listener):
                    await listener(event)
                else:
                    listener(event)
            except Exception:
                pass

    async def emit_progress(self, message: str, phase: str = "", progress: float = 0.0) -> None:
        """发送进度消息"""
        await self.emit(ProgressEvent(
            level=FeedbackLevel.PROGRESS,
            message=message,
            phase=phase,
            progress=progress,
        ))

    async def emit_structure(self, message: str, phase: str = "", progress: float = 0.0, data: Any = None) -> None:
        """发送结构反馈"""
        await self.emit(ProgressEvent(
            level=FeedbackLevel.STRUCTURE,
            message=message,
            phase=phase,
            progress=progress,
            data=data,
        ))

    async def emit_phase_complete(self, phase: str, message: str = "", data: Any = None) -> None:
        """发送阶段完成通知"""
        await self.emit(ProgressEvent(
            level=FeedbackLevel.PHASE_COMPLETE,
            message=message or f"{phase} 阶段已完成，等待确认",
            phase=phase,
            progress=1.0,
            data=data,
        ))

    async def emit_final(self, message: str, data: Any = None) -> None:
        """发送最终结果"""
        await self.emit(ProgressEvent(
            level=FeedbackLevel.FINAL,
            message=message,
            progress=1.0,
            data=data,
        ))

    def get_latest(self, count: int = 10) -> list[ProgressEvent]:
        """获取最近的事件"""
        return self.events[-count:]
