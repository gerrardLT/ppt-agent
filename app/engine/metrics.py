"""
指标聚合器 - 可观测性增强
记录阶段级和项目级指标，提供聚合查询接口
"""
import time
import logging
import statistics
from dataclasses import dataclass, field, asdict
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class PhaseMetric:
    """单次阶段执行指标"""
    project_id: str
    phase: str
    duration_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    success: bool = True
    model_used: str = ""
    fix_round: int = 0        # QA 自动修复轮次（0=首次执行）
    timestamp: float = field(default_factory=time.time)


@dataclass
class ProjectMetric:
    """单个项目完成指标"""
    project_id: str
    total_duration_ms: float
    total_cost_usd: float
    qa_score: float = 0.0
    page_count: int = 0
    fix_rounds: int = 0       # 共执行了多少轮 QA 修复
    success: bool = True
    phases_completed: list[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)


class MetricsCollector:
    """指标聚合器 - 内存存储 + 聚合查询"""

    _instance: Optional["MetricsCollector"] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._phase_metrics = []
            cls._instance._project_metrics = []
        return cls._instance

    def __init__(self):
        # 防止重复初始化
        if not hasattr(self, "_phase_metrics"):
            self._phase_metrics: list[PhaseMetric] = []
            self._project_metrics: list[ProjectMetric] = []

    def record_phase(
        self,
        project_id: str,
        phase: str,
        duration_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        success: bool = True,
        model_used: str = "",
        fix_round: int = 0,
    ) -> None:
        """记录阶段级指标"""
        metric = PhaseMetric(
            project_id=project_id,
            phase=phase,
            duration_ms=duration_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            success=success,
            model_used=model_used,
            fix_round=fix_round,
        )
        self._phase_metrics.append(metric)
        logger.debug(
            f"[METRIC] phase={phase} project={project_id} "
            f"duration={duration_ms:.0f}ms tokens={input_tokens+output_tokens} "
            f"cost=${cost_usd:.6f} success={success}"
        )

    def record_project(
        self,
        project_id: str,
        total_duration_ms: float,
        total_cost_usd: float,
        qa_score: float = 0.0,
        page_count: int = 0,
        fix_rounds: int = 0,
        success: bool = True,
        phases_completed: list[str] | None = None,
    ) -> None:
        """记录项目级指标"""
        metric = ProjectMetric(
            project_id=project_id,
            total_duration_ms=total_duration_ms,
            total_cost_usd=total_cost_usd,
            qa_score=qa_score,
            page_count=page_count,
            fix_rounds=fix_rounds,
            success=success,
            phases_completed=phases_completed or [],
        )
        self._project_metrics.append(metric)
        logger.debug(
            f"[METRIC] project_done={project_id} "
            f"duration={total_duration_ms:.0f}ms cost=${total_cost_usd:.6f} "
            f"qa={qa_score} pages={page_count} success={success}"
        )

    def get_summary(self, time_range_seconds: int = 86400 * 7) -> dict:
        """
        聚合查询：返回指定时间范围内的指标摘要

        Args:
            time_range_seconds: 时间范围（秒），默认 7 天

        Returns:
            聚合指标字典
        """
        now = time.time()
        cutoff = now - time_range_seconds

        # 过滤时间范围内的指标
        phase_in_range = [m for m in self._phase_metrics if m.timestamp >= cutoff]
        project_in_range = [m for m in self._project_metrics if m.timestamp >= cutoff]

        # 阶段级聚合
        phase_stats: dict[str, dict] = {}
        for m in phase_in_range:
            if m.phase not in phase_stats:
                phase_stats[m.phase] = {
                    "count": 0,
                    "success_count": 0,
                    "durations": [],
                    "costs": [],
                    "tokens": [],
                }
            stats = phase_stats[m.phase]
            stats["count"] += 1
            if m.success:
                stats["success_count"] += 1
            stats["durations"].append(m.duration_ms)
            stats["costs"].append(m.cost_usd)
            stats["tokens"].append(m.input_tokens + m.output_tokens)

        # 计算各阶段统计
        phase_summary = {}
        for phase, stats in phase_stats.items():
            durations = stats["durations"]
            costs = stats["costs"]
            phase_summary[phase] = {
                "count": stats["count"],
                "success_rate": stats["success_count"] / max(stats["count"], 1),
                "avg_duration_ms": round(statistics.mean(durations), 1) if durations else 0,
                "p95_duration_ms": round(sorted(durations)[int(len(durations) * 0.95)], 1) if durations else 0,
                "avg_cost_usd": round(statistics.mean(costs), 6) if costs else 0,
                "total_tokens": sum(stats["tokens"]),
            }

        # 项目级聚合
        project_durations = [m.total_duration_ms for m in project_in_range]
        project_costs = [m.total_cost_usd for m in project_in_range]
        qa_scores = [m.qa_score for m in project_in_range if m.qa_score > 0]

        return {
            "time_range_seconds": time_range_seconds,
            "total_projects": len(project_in_range),
            "project_success_rate": (
                sum(1 for m in project_in_range if m.success) / max(len(project_in_range), 1)
            ),
            "avg_project_duration_ms": round(statistics.mean(project_durations), 1) if project_durations else 0,
            "avg_project_cost_usd": round(statistics.mean(project_costs), 6) if project_costs else 0,
            "avg_qa_score": round(statistics.mean(qa_scores), 1) if qa_scores else 0,
            "qa_pass_rate": (
                sum(1 for s in qa_scores if s >= 85) / max(len(qa_scores), 1)
            ),
            "total_phases_executed": len(phase_in_range),
            "phase_summary": phase_summary,
            "total_tokens_used": sum(m.input_tokens + m.output_tokens for m in phase_in_range),
            "total_cost_usd": round(sum(m.cost_usd for m in phase_in_range), 6),
        }

    def get_project_detail(self, project_id: str) -> dict:
        """获取单个项目的详细指标"""
        phases = [m for m in self._phase_metrics if m.project_id == project_id]
        projects = [m for m in self._project_metrics if m.project_id == project_id]

        return {
            "project_id": project_id,
            "phase_count": len(phases),
            "phases": [
                {
                    "phase": m.phase,
                    "duration_ms": m.duration_ms,
                    "tokens": m.input_tokens + m.output_tokens,
                    "cost_usd": m.cost_usd,
                    "success": m.success,
                    "fix_round": m.fix_round,
                }
                for m in phases
            ],
            "project": projects[0].__dict__ if projects else None,
        }

    def reset(self) -> None:
        """清空所有指标（测试用）"""
        self._phase_metrics.clear()
        self._project_metrics.clear()


# 全局单例
metrics_collector = MetricsCollector()
