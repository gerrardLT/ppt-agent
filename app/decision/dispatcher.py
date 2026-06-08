"""
Agent调度器（已废弃 — 功能已由 orchestrator.py 统一承担）

此模块保留为向后兼容参考。所有新代码应使用 orchestrator.Orchestrator。
orchestrator.py 已完整覆盖本模块的职责：
  - 阶段调度 → Orchestrator.execute_phase()
  - 状态管理 → StateMachine (app.models.state)
  - 能力包构建 → CapabilityBuilder (app.decision.capability)
  - 错误恢复 → ErrorRecovery (app.engine.error_recovery)
"""
import time
import uuid
from typing import Any, Optional, Callable
from dataclasses import dataclass, field

from app.models.state import Phase, PhaseStatus, StateMachine
from app.decision.capability import CapabilityBuilder, CapabilityEnvelope
from app.decision.planner import TaskPlanner, PlanResult


@dataclass
class DispatchResult:
    """调度结果"""
    phase: Phase
    status: PhaseStatus
    output: Any = None
    error: Optional[str] = None
    duration_ms: float = 0
    waiting_user: bool = False


class AgentDispatcher:
    """Agent调度器 - 编排6个Agent的执行"""

    def __init__(self):
        self.state_machine = StateMachine()
        self.capability_builder = CapabilityBuilder()
        self.planner = TaskPlanner()
        self.dispatch_history: list[DispatchResult] = []
        self._agent_registry: dict[Phase, Any] = {}  # Agent实例注册表

    def register_agent(self, phase: Phase, agent: Any) -> None:
        """注册Agent到对应阶段"""
        self._agent_registry[phase] = agent

    async def dispatch_current_phase(
        self,
        context: dict[str, Any],
        on_progress: Optional[Callable] = None,
    ) -> DispatchResult:
        """调度当前阶段的Agent执行"""
        current_phase = self.state_machine.current_phase

        # 构建能力包
        envelope = self.capability_builder.build(current_phase)

        # 获取对应Agent
        agent = self._agent_registry.get(current_phase)
        if not agent:
            return DispatchResult(
                phase=current_phase,
                status=PhaseStatus.FAILED,
                error=f"未注册 {current_phase.value} 阶段的Agent",
            )

        # 更新状态
        self.state_machine.phase_status = PhaseStatus.IN_PROGRESS

        start_time = time.time()

        try:
            # 执行Agent
            result = await agent.run(context=context, envelope=envelope)

            elapsed = (time.time() - start_time) * 1000

            # 标记等待用户确认
            self.state_machine.phase_status = PhaseStatus.WAITING_USER

            dispatch_result = DispatchResult(
                phase=current_phase,
                status=PhaseStatus.WAITING_USER,
                output=result,
                duration_ms=elapsed,
                waiting_user=True,
            )

        except Exception as e:
            elapsed = (time.time() - start_time) * 1000
            self.state_machine.phase_status = PhaseStatus.FAILED

            dispatch_result = DispatchResult(
                phase=current_phase,
                status=PhaseStatus.FAILED,
                error=str(e),
                duration_ms=elapsed,
            )

        self.dispatch_history.append(dispatch_result)
        return dispatch_result

    def confirm_and_advance(self) -> bool:
        """用户确认当前阶段，推进到下一步"""
        if self.state_machine.phase_status == PhaseStatus.WAITING_USER:
            self.state_machine.phase_status = PhaseStatus.COMPLETED
            return self.state_machine.advance()
        return False

    def rollback_to(self, phase: Phase) -> bool:
        """回退到指定阶段"""
        return self.state_machine.rollback_to(phase)

    def get_current_state(self) -> dict:
        """获取当前调度状态"""
        return {
            "current_phase": self.state_machine.current_phase.value,
            "phase_status": self.state_machine.phase_status.value,
            "retry_count": self.state_machine.retry_count,
            "next_phase": (
                self.state_machine.get_next_phase().value
                if self.state_machine.get_next_phase()
                else None
            ),
            "dispatch_count": len(self.dispatch_history),
        }
