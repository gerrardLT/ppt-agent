from enum import Enum
from typing import Optional
from pydantic import BaseModel


class Phase(str, Enum):
    INTENT = "intent"
    RESEARCH = "research"
    ARCHITECT = "architect"
    PLANNING = "planning"
    DESIGN = "design"
    QA = "qa"
    COMPLETED = "completed"


class PhaseStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    WAITING_USER = "waiting_user"  # 等待用户确认
    COMPLETED = "completed"
    FAILED = "failed"


class StateMachine(BaseModel):
    current_phase: Phase = Phase.INTENT
    phase_status: PhaseStatus = PhaseStatus.PENDING
    retry_count: int = 0
    max_retries: int = 3

    def can_advance(self) -> bool:
        return self.phase_status == PhaseStatus.COMPLETED

    def advance(self) -> bool:
        """推进到下一个阶段"""
        phase_order = list(Phase)
        current_idx = phase_order.index(self.current_phase)
        if current_idx < len(phase_order) - 1 and self.can_advance():
            self.current_phase = phase_order[current_idx + 1]
            self.phase_status = PhaseStatus.PENDING
            self.retry_count = 0
            return True
        return False

    def rollback_to(self, phase: Phase) -> bool:
        """回退到指定阶段"""
        phase_order = list(Phase)
        target_idx = phase_order.index(phase)
        current_idx = phase_order.index(self.current_phase)
        if target_idx <= current_idx:
            self.current_phase = phase
            self.phase_status = PhaseStatus.PENDING
            self.retry_count = 0
            return True
        return False

    def get_next_phase(self) -> Optional[Phase]:
        """获取下一个阶段"""
        phase_order = list(Phase)
        current_idx = phase_order.index(self.current_phase)
        if current_idx < len(phase_order) - 1:
            return phase_order[current_idx + 1]
        return None
