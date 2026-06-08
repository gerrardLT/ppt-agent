"""
任务规划器
复杂任务先规划，简单任务直接执行（方法论 §7）
"""
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum

from app.models.state import Phase


class TaskComplexity(str, Enum):
    SIMPLE = "simple"      # 1-2步，直接执行
    MEDIUM = "medium"      # 3-5步，轻量规划
    COMPLEX = "complex"    # 跨模块，完整规划


@dataclass
class PlanStep:
    """规划步骤"""
    step_id: int
    phase: Phase
    description: str
    dependencies: list[int] = field(default_factory=list)
    verification: str = ""


@dataclass
class PlanResult:
    """规划结果"""
    complexity: TaskComplexity
    steps: list[PlanStep] = field(default_factory=list)
    estimated_phases: list[Phase] = field(default_factory=list)
    requires_user_confirm: bool = True


class TaskPlanner:
    """任务规划器"""

    def plan(
        self,
        topic: str,
        current_phase: Phase = Phase.INTENT,
        is_revision: bool = False,
        target_phase: Optional[Phase] = None,
    ) -> PlanResult:
        """
        制定执行计划

        简单请求（单页修改）→直接执行
        完整生成→5步流水线
        """

        # 修订模式：只需要从当前阶段重新执行
        if is_revision and target_phase:
            return self._plan_revision(current_phase, target_phase)

        # 完整生成流程
        if current_phase == Phase.INTENT:
            return self._plan_full_generation(topic)

        # 从中间阶段继续
        return self._plan_continue(current_phase)

    def _plan_full_generation(self, topic: str) -> PlanResult:
        """完整生成流程规划"""
        steps = [
            PlanStep(
                step_id=1,
                phase=Phase.INTENT,
                description="需求理解：联网调研背景 + 生成需求单 + 判断叙事类型",
                verification="需求单已确认，叙事类型已确定",
            ),
            PlanStep(
                step_id=2,
                phase=Phase.RESEARCH,
                description="资料检索：基于大纲逐一检索，获取数据点和案例",
                dependencies=[1],
                verification="每页至少2个数据点，来源已标注",
            ),
            PlanStep(
                step_id=3,
                phase=Phase.ARCHITECT,
                description="大纲规划：金字塔原理 + 叙事弧线 + 页间关系建模",
                dependencies=[2],
                verification="结构化JSON大纲已生成，用户已确认",
            ),
            PlanStep(
                step_id=4,
                phase=Phase.PLANNING,
                description="策划稿生成：选择Bento Grid布局 + 内容分配 + 层级标注",
                dependencies=[3],
                verification="白色策划稿SVG已生成，布局合理",
            ),
            PlanStep(
                step_id=5,
                phase=Phase.DESIGN,
                description="设计稿渲染：注入设计Token + 生成最终SVG",
                dependencies=[4],
                verification="设计稿SVG已生成，视觉效果一致",
            ),
            PlanStep(
                step_id=6,
                phase=Phase.QA,
                description="质量保障：三维评估（内容+设计+连贯），>=85分通过",
                dependencies=[5],
                verification="质量评分>=85，不合格页已重新生成",
            ),
        ]

        return PlanResult(
            complexity=TaskComplexity.COMPLEX,
            steps=steps,
            estimated_phases=[Phase.INTENT, Phase.RESEARCH, Phase.ARCHITECT,
                            Phase.PLANNING, Phase.DESIGN, Phase.QA],
            requires_user_confirm=True,
        )

    def _plan_continue(self, current_phase: Phase) -> PlanResult:
        """从当前阶段继续的规划"""
        phase_order = [Phase.INTENT, Phase.RESEARCH, Phase.ARCHITECT,
                      Phase.PLANNING, Phase.DESIGN, Phase.QA]

        # 防御：已完成或不在流水线中的阶段，返回空计划
        if current_phase not in phase_order:
            return PlanResult(
                complexity=TaskComplexity.SIMPLE,
                steps=[],
                estimated_phases=[],
                requires_user_confirm=False,
            )

        current_idx = phase_order.index(current_phase)
        remaining = phase_order[current_idx:]

        steps = [
            PlanStep(
                step_id=i + 1,
                phase=phase,
                description=f"继续执行 {phase.value} 阶段",
                dependencies=[i] if i > 0 else [],
            )
            for i, phase in enumerate(remaining)
        ]

        return PlanResult(
            complexity=TaskComplexity.MEDIUM if len(remaining) <= 3 else TaskComplexity.COMPLEX,
            steps=steps,
            estimated_phases=remaining,
            requires_user_confirm=True,
        )

    def _plan_revision(self, current_phase: Phase, target_phase: Phase) -> PlanResult:
        """修订模式规划"""
        return PlanResult(
            complexity=TaskComplexity.SIMPLE,
            steps=[
                PlanStep(
                    step_id=1,
                    phase=target_phase,
                    description=f"重新执行 {target_phase.value} 阶段",
                )
            ],
            estimated_phases=[target_phase],
            requires_user_confirm=True,
        )
