"""
检查点机制
每完成一个子任务落盘进度，支持从检查点恢复
"""
import json
import time
import os
from typing import Any, Optional
from dataclasses import dataclass, field, asdict
from pathlib import Path

from app.config import settings
from app.models.state import Phase, PhaseStatus


@dataclass
class StepResult:
    """单步执行结果"""
    step_name: str
    phase: str
    success: bool
    output: Any = None
    error: Optional[str] = None
    timestamp: float = field(default_factory=time.time)


@dataclass
class Checkpoint:
    """检查点数据结构"""
    project_id: str
    phase: str
    phase_status: str
    completed_steps: list[dict] = field(default_factory=list)
    pending_steps: list[str] = field(default_factory=list)
    context_snapshot: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    version: int = 1

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Checkpoint":
        return cls(**data)


class CheckpointManager:
    """检查点管理器"""

    def __init__(self, checkpoint_dir: Optional[str] = None):
        self.checkpoint_dir = Path(checkpoint_dir or settings.checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def _get_checkpoint_path(self, project_id: str) -> Path:
        return self.checkpoint_dir / f"{project_id}.json"

    async def save(self, checkpoint: Checkpoint) -> str:
        """保存检查点到磁盘"""
        path = self._get_checkpoint_path(checkpoint.project_id)
        data = checkpoint.to_dict()

        # 写入临时文件再重命名，保证原子性
        tmp_path = path.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)

        # 原子重命名
        if os.name == 'nt':  # Windows
            if path.exists():
                path.unlink()
        tmp_path.rename(path)

        return str(path)

    async def load(self, project_id: str) -> Optional[Checkpoint]:
        """从磁盘加载检查点"""
        path = self._get_checkpoint_path(project_id)
        if not path.exists():
            return None

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        return Checkpoint.from_dict(data)

    async def delete(self, project_id: str) -> bool:
        """删除检查点"""
        path = self._get_checkpoint_path(project_id)
        if path.exists():
            path.unlink()
            return True
        return False

    async def list_checkpoints(self) -> list[str]:
        """列出所有检查点的项目ID"""
        return [
            p.stem for p in self.checkpoint_dir.glob("*.json")
        ]

    async def create_checkpoint(
        self,
        project_id: str,
        phase: Phase,
        phase_status: PhaseStatus,
        completed_steps: list[StepResult],
        pending_steps: list[str],
        context_snapshot: dict,
    ) -> Checkpoint:
        """创建并保存检查点"""
        checkpoint = Checkpoint(
            project_id=project_id,
            phase=phase.value,
            phase_status=phase_status.value,
            completed_steps=[asdict(s) for s in completed_steps],
            pending_steps=pending_steps,
            context_snapshot=context_snapshot,
        )
        await self.save(checkpoint)
        return checkpoint
