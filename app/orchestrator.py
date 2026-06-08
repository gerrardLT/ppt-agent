"""
流程编排器
串联感知层、决策层、执行层、反馈层
形成完整的 normalizer → router → capability → context → agent → error_recovery → feedback 链路
"""
import time
import uuid
import logging
from typing import Any, Optional

from app.perception.normalizer import InputNormalizer, NormalizedInput, InputMode
from app.perception.router import Router, RouteHandler, RouteResult
from app.perception.context_builder import ContextBuilder
from app.decision.capability import CapabilityBuilder
from app.decision.planner import TaskPlanner, PlanResult
from app.decision.permission import PermissionEngine
from app.engine.error_recovery import ErrorRecovery, FailureType, RecoveryStrategy
from app.engine.checkpoint import CheckpointManager, StepResult
from app.models.state import Phase, PhaseStatus, StateMachine
from app.feedback.progress import ProgressTracker
from app.tools.llm import LLMClient
from app.logging_config import AgentTracer
from app.engine.metrics import metrics_collector
from app import database as db

logger = logging.getLogger(__name__)


class Orchestrator:
    """流程编排器 - 串联四层架构"""

    def __init__(self, progress_tracker: Optional[ProgressTracker] = None):
        self.normalizer = InputNormalizer()
        self.router = Router()
        self.context_builder = ContextBuilder()      # P0: 上下文构建器
        self.capability_builder = CapabilityBuilder()
        self.planner = TaskPlanner()                 # P0: 任务规划器
        self.permission_engine = PermissionEngine()  # P1: 权限策略引擎
        self.error_recovery = ErrorRecovery(max_retries=3)
        self.checkpoint_mgr = CheckpointManager()
        self.progress = progress_tracker or ProgressTracker()

    async def handle_input(self, raw_input: str, project: dict) -> dict:
        """
        处理用户输入的完整链路
        
        Returns:
            {"action": "...", "result": ..., "plan": ..., "request_id": "..."}
        """
        project_id = project.get("id", "")
        # §15.1: request_id 串联全链路日志
        request_id = str(uuid.uuid4())[:8]

        # 1. 感知层：归一化
        normalized = self.normalizer.normalize(raw_input)
        logger.info(f"[{request_id}] 归一化结果: mode={normalized.mode}, command={normalized.command}")

        # 2. 感知层：路由
        route = self.router.route(normalized)
        logger.info(f"[{request_id}] 路由结果: handler={route.handler}, risk={route.risk_level}")

        # 记录路由决策日志（带 request_id）
        AgentTracer.log_decision(
            project_id=project_id,
            phase=project.get("current_phase", "input"),
            decision_type="routing",
            details={
                "request_id": request_id,
                "input_mode": normalized.mode,
                "command": normalized.command or "",
                "handler": route.handler.value,
                "risk_level": route.risk_level,
                "granted_tools": route.granted_tools,
            },
        )

        # 3. 根据路由分发
        if route.handler == RouteHandler.STATUS:
            return {"action": "status", "result": self._get_status(project), "request_id": request_id}
        
        elif route.handler == RouteHandler.EXPORT:
            return {"action": "export", "result": {"project_id": project["id"]}, "request_id": request_id}
        
        elif route.handler == RouteHandler.ROLLBACK:
            return {"action": "rollback", "result": None, "request_id": request_id}
        
        elif route.handler == RouteHandler.CONTINUE:
            return {"action": "continue", "result": None, "request_id": request_id}
        
        elif route.handler == RouteHandler.REVISE:
            return {"action": "revise", "result": {"feedback": normalized.args or raw_input}, "request_id": request_id}
        
        elif route.handler in (RouteHandler.GENERATE, RouteHandler.MODEL_UNDERSTAND):
            topic = normalized.topic or raw_input
            # 调用 TaskPlanner 生成执行计划
            plan = self.planner.plan(topic=topic)
            logger.info(
                f"[{request_id}] 任务规划完成: complexity={plan.complexity.value}, "
                f"steps={[s.phase.value for s in plan.steps]}"
            )
            # 记录规划决策
            AgentTracer.log_decision(
                project_id=project_id,
                phase="planning",
                decision_type="task_planning",
                details={
                    "request_id": request_id,
                    "complexity": plan.complexity.value,
                    "phases": [s.phase.value for s in plan.steps],
                    "requires_user_confirm": plan.requires_user_confirm,
                },
            )
            return {
                "action": "generate",
                "result": {
                    "topic": topic,
                    "page_count": normalized.page_count,
                    "style": normalized.style_preference,
                },
                "plan": {
                    "complexity": plan.complexity.value,
                    "steps": [
                        {"phase": s.phase.value, "description": s.description,
                         "verification": s.verification}
                        for s in plan.steps
                    ],
                },
                "request_id": request_id,
            }
        
        return {"action": "unknown", "result": None, "request_id": request_id}

    async def execute_phase(self, project: dict, phase: Phase) -> dict:
        """
        执行指定阶段 - 带错误恢复的完整流程
        
        1. 构建能力包 + 记录能力包决策
        2. 构建上下文（ContextBuilder 生成前缀）
        3. 初始化反馈（§14 - 告知用户当前状态和能力）
        4. 执行Agent
        5. 错误恢复（如果失败）
        6. 保存检查点 + 记录阶段完成
        """
        project_id = project.get("id", "")
        request_id = str(uuid.uuid4())[:8]
        phase_start = time.time()

        # 1. 决策层：构建能力包
        envelope = self.capability_builder.build(phase)
        logger.info(
            f"[{request_id}] 能力包: phase={phase.value}, tools={envelope.allowed_tools}, "
            f"max_calls={envelope.max_tool_calls}, model={envelope.model_override or 'default'}"
        )
        # 记录能力包决策（带 request_id）
        AgentTracer.log_decision(
            project_id=project_id,
            phase=phase.value,
            decision_type="capability",
            details={
                "request_id": request_id,
                "allowed_tools": envelope.allowed_tools,
                "disallowed_tools": envelope.disallowed_tools,
                "risk_level": envelope.risk_level.value,
                "model_override": envelope.model_override or "",
                "fallback_model": envelope.fallback_model or "",
            },
        )

        # 2. 构建执行上下文（ContextBuilder 生成上下文前缀）
        context = self._build_context(project, phase)
        context["_request_id"] = request_id  # 注入 request_id 供 Agent 内部日志使用

        # 3. §14 初始化反馈：告知用户当前在哪、有哪些能力、当前模式
        step_plan = self.planner.plan(topic=project["topic"], current_phase=phase)
        completed_phases = list(project.get("phases_output", {}).keys())
        await self.progress.emit_structure(
            message=f"开始执行 {phase.value} 阶段",
            phase=phase.value,
            progress=0.05,
            data={
                "initialization": {
                    "current_phase": phase.value,
                    "completed_phases": completed_phases,
                    "remaining_phases": [
                        p.value for p in Phase
                        if p not in (Phase.COMPLETED, phase)
                        and p.value not in completed_phases
                    ],
                    "allowed_tools": envelope.allowed_tools,
                    "model": envelope.model_override or "default",
                    "complexity": step_plan.complexity.value,
                    "steps_remaining": len(step_plan.estimated_phases),
                },
            },
        )

        max_attempts = 3
        last_error = None
        llm_usage = None

        for attempt in range(max_attempts):
            try:
                await self.progress.emit_progress(
                    f"执行 {phase.value} 阶段" + (f"（第{attempt+1}次尝试）" if attempt > 0 else ""),
                    phase=phase.value,
                    progress=0.1,
                )

                result, cost_stats = await self._run_agent(phase, context, envelope)

                # FIX-2: 反幻觉校验（从 context 中获取 _run_agent 回填的 tool_results）
                if result is not None:
                    tool_results = context.get("last_tool_results", [])
                    hallucination_warnings = self.error_recovery.validate_no_hallucination(
                        tool_results, str(result)
                    )
                    if hallucination_warnings:
                        logger.warning(f"[{request_id}] 幻觉警告: {hallucination_warnings}")
                        # 将警告注入上下文，防止后续阶段基于幻觉数据做决策
                        context["_hallucination_warnings"] = hallucination_warnings

                # §7.4 计划修正协议：检查当前阶段结果是否影响后续计划
                plan_adjustment = self._check_plan_adjustment(
                    phase=phase,
                    result=result,
                    project=project,
                    request_id=request_id,
                )
                if plan_adjustment:
                    await self.progress.emit_structure(
                        message=f"计划调整: {plan_adjustment['reason']}",
                        phase=phase.value,
                        progress=0.95,
                        data={"plan_adjustment": plan_adjustment},
                    )

                # 4. 保存检查点（包含较丰富的上下文快照）
                await self.checkpoint_mgr.create_checkpoint(
                    project_id=project_id,
                    phase=phase,
                    phase_status=PhaseStatus.COMPLETED,
                    completed_steps=[
                        StepResult(
                            step_name=phase.value,
                            phase=phase.value,
                            success=True,
                            output=str(result)[:500] if result else "",
                        )
                    ],
                    pending_steps=[
                        p.value for p in Phase
                        if p != Phase.COMPLETED
                        and p.value not in project.get("phases_output", {})
                        and p != phase
                    ],
                    context_snapshot={
                        "request_id": request_id,
                        "topic": project["topic"],
                        "phase": phase.value,
                        "attempt": attempt,
                    },
                )

                # 5. 记录阶段完成追踪（包含真实 token/成本数据）
                duration_ms = (time.time() - phase_start) * 1000
                AgentTracer.log_phase_complete(
                    project_id=project_id,
                    phase=phase.value,
                    duration_ms=duration_ms,
                    input_tokens=cost_stats.get("total_input_tokens", 0),
                    output_tokens=cost_stats.get("total_output_tokens", 0),
                    cost_usd=cost_stats.get("total_cost_usd", 0.0),
                    model_used=envelope.model_override or "default",
                )

                # T7: 记录阶段级指标
                fix_round = context.get("_fix_round", 0)
                metrics_collector.record_phase(
                    project_id=project_id,
                    phase=phase.value,
                    duration_ms=duration_ms,
                    input_tokens=cost_stats.get("total_input_tokens", 0),
                    output_tokens=cost_stats.get("total_output_tokens", 0),
                    cost_usd=cost_stats.get("total_cost_usd", 0.0),
                    success=True,
                    model_used=envelope.model_override or "default",
                    fix_round=fix_round,
                )
                AgentTracer.log_metric(
                    project_id=project_id,
                    metric_type="phase",
                    details={"phase": phase.value, "duration_ms": round(duration_ms), "fix_round": fix_round},
                )

                await self.progress.emit_progress(
                    f"{phase.value} 阶段完成",
                    phase=phase.value,
                    progress=1.0,
                )

                # QA 自动修复闭环：如果 QA 评分不达标，尝试自动修复
                if phase == Phase.QA and isinstance(result, dict):
                    result = await self._maybe_auto_fix(
                        project, phase, result, context, envelope, request_id
                    )

                return {"success": True, "output": result, "request_id": request_id}

            except Exception as e:
                last_error = e
                logger.warning(f"[{request_id}] {phase.value} 阶段执行失败 (attempt {attempt+1}): {e}")

                # T7: 记录失败指标
                duration_ms = (time.time() - phase_start) * 1000
                metrics_collector.record_phase(
                    project_id=project_id,
                    phase=phase.value,
                    duration_ms=duration_ms,
                    success=False,
                    model_used=envelope.model_override or "default",
                )

                # 错误分类和恢复
                failure = self.error_recovery.classify_failure(e, {"phase": phase.value, "attempt": attempt})
                strategy = self.error_recovery.determine_strategy(failure)

                logger.info(f"[{request_id}] 错误类型: {failure.failure_type}, 恢复策略: {strategy}")
                AgentTracer.log_error_recovery(
                    project_id=project_id,
                    phase=phase.value,
                    failure_type=failure.failure_type.value,
                    strategy=strategy.value,
                    success=False,
                    attempt=attempt + 1,
                )

                if strategy == RecoveryStrategy.RETRY:
                    failure.retry_count = attempt
                    recovery = await self.error_recovery.execute_recovery(
                        failure, strategy,
                        retry_fn=lambda: self._run_agent(phase, context, envelope),
                    )
                    if recovery.success:
                        retry_output = recovery.result
                        if isinstance(retry_output, tuple):
                            retry_output = retry_output[0]
                        AgentTracer.log_error_recovery(
                            project_id=project_id, phase=phase.value,
                            failure_type=failure.failure_type.value,
                            strategy=strategy.value, success=True, attempt=attempt + 1,
                        )
                        return {"success": True, "output": retry_output, "request_id": request_id}
                    continue

                elif strategy == RecoveryStrategy.SWITCH_MODEL:
                    fallback = envelope.fallback_model
                    if fallback:
                        context["_use_fallback"] = True
                        logger.info(f"[{request_id}] 切换模型: {envelope.model_override or 'default'} → {fallback}")
                        try:
                            result, cost_stats = await self._run_agent(
                                phase, context, envelope,
                                capability_overrides={"model_override": fallback},
                            )
                            AgentTracer.log_error_recovery(
                                project_id=project_id, phase=phase.value,
                                failure_type=failure.failure_type.value,
                                strategy=strategy.value, success=True, attempt=attempt + 1,
                            )
                            return {"success": True, "output": result, "request_id": request_id}
                        except Exception as fallback_err:
                            logger.warning(f"[{request_id}] fallback 模型也失败: {fallback_err}")
                            last_error = fallback_err
                    else:
                        logger.warning(f"[{request_id}] 无 fallback_model 配置，跳过模型切换")
                    continue

                elif strategy == RecoveryStrategy.BREAK_LOOP:
                    return {"success": False, "error": "检测到死循环，已终止", "partial": True, "request_id": request_id}

                elif strategy == RecoveryStrategy.ABORT:
                    break

        return {"success": False, "error": str(last_error), "request_id": request_id}

    async def _maybe_auto_fix(
        self,
        project: dict,
        phase: Phase,
        result: Any,
        context: dict,
        envelope: Any,
        request_id: str,
        fix_round: int = 0,
    ) -> Any:
        """
        QA 自动修复闭环：如果 QA 评分不通过且有 redo_pages，
        自动触发 Design Agent 重做不合格页面（最多 2 轮）

        Returns:
            修复后的 QA 结果，或原结果
        """
        MAX_FIX_ROUNDS = 2

        # 只在 QA 阶段且结果不达标时触发
        if phase != Phase.QA:
            return result

        if not isinstance(result, dict):
            return result

        redo_pages = result.get("redo_pages", [])
        total_score = result.get("total_score", 100)

        if total_score >= 85 or not redo_pages:
            result["fix_rounds"] = fix_round  # T7: 记录已经进行的修复轮数
            return result

        if fix_round >= MAX_FIX_ROUNDS:
            logger.warning(f"[{request_id}] QA 自动修复达到最大轮数 ({MAX_FIX_ROUNDS})，放弃修复")
            result["fix_rounds"] = fix_round  # T7: 记录已经进行的修复轮数
            return result

        logger.info(
            f"[{request_id}] QA 自动修复触发: 分数={total_score}, "
            f"重做页面={redo_pages}, 轮次={fix_round+1}/{MAX_FIX_ROUNDS}"
        )

        await self.progress.emit_progress(
            f"质量评分 {total_score}/100 未达标，自动修复第 {fix_round+1} 轮，"
            f"重做 {len(redo_pages)} 页",
            phase=phase.value,
            progress=0.85,
        )

        # 构建修复上下文
        fix_context = dict(context)
        fix_context["redo_pages"] = redo_pages
        fix_context["qa_feedback"] = {
            "total_score": total_score,
            "issues": result.get("issues", []),
            "suggestions": result.get("suggestions", []),
        }
        fix_context["_fix_round"] = fix_round + 1

        try:
            # 重新执行 Design Agent（只重做指定页面）
            design_output, _ = await self._run_agent(Phase.DESIGN, fix_context, envelope)

            # 更新项目的 design 输出
            phases_output = project.get("phases_output", {})
            phases_output["design"] = design_output
            project["phases_output"] = phases_output

            # 重新执行 QA
            qa_result, _ = await self._run_agent(Phase.QA, fix_context, envelope)

            # 递归尝试修复（如果仍不达标）
            return await self._maybe_auto_fix(
                project, Phase.QA, qa_result, fix_context, envelope,
                request_id, fix_round + 1
            )

        except Exception as e:
            logger.error(f"[{request_id}] QA 自动修复失败: {e}")
            return result  # 修复失败，返回原结果

    async def _run_agent(self, phase: Phase, context: dict, envelope,
                         capability_overrides: Optional[dict] = None) -> tuple:
        """执行对应阶段的Agent

        Args:
            phase: 执行阶段
            context: 上下文（会在执行后注入 tool_results）
            envelope: 能力包
            capability_overrides: 能力包覆盖项（如 fallback 模型切换）

        Returns:
            (result, cost_stats) 元组
        """
        llm_client = LLMClient()

        try:
            agent_kwargs = dict(
                llm_client=llm_client,
                progress_tracker=self.progress,
                capability_overrides=capability_overrides,
            )

            if phase == Phase.INTENT:
                from app.agents.intent_agent import IntentAgent
                agent = IntentAgent(**agent_kwargs)
                result = await agent.run(context)
                output = result.model_dump() if hasattr(result, 'model_dump') else result

            elif phase == Phase.RESEARCH:
                from app.agents.research_agent import ResearchAgent
                agent = ResearchAgent(**agent_kwargs)
                result = await agent.run(context)
                output = [r.model_dump() if hasattr(r, 'model_dump') else r for r in result]

            elif phase == Phase.ARCHITECT:
                from app.agents.architect_agent import ArchitectAgent
                agent = ArchitectAgent(**agent_kwargs)
                result = await agent.run(context)
                output = result.model_dump() if hasattr(result, 'model_dump') else result

            elif phase == Phase.PLANNING:
                from app.agents.planning_agent import PlanningAgent
                agent = PlanningAgent(**agent_kwargs)
                output = await agent.run(context)

            elif phase == Phase.DESIGN:
                from app.agents.design_agent import DesignAgent
                from app.models.design_tokens import ThemeType
                from app.decision.theme_matcher import match_theme, apply_adaptive_overrides
                from app.decision.brand_generator import generate_brand_token, build_brand_context
                from app.models.brand import BrandConfig

                intent_result = context.get("intent_result", {})
                doc_attrs = intent_result.get("doc_attributes", {})

                if doc_attrs:
                    # 新流程：文档属性 → 评分匹配 → 自适应覆写
                    match_result = match_theme(doc_attrs)
                    try:
                        theme = ThemeType(match_result.primary_theme)
                    except ValueError:
                        logger.warning(f"无效的主题值: {match_result.primary_theme!r}，回退到 premium_dark")
                        theme = ThemeType.PREMIUM_DARK
                    logger.info(
                        f"[{context.get('_request_id', '')}] Design Agent 主题匹配: "
                        f"{theme.value} (confidence={match_result.confidence}, score={match_result.match_score:.1f})"
                    )
                    agent = DesignAgent(theme=theme, **agent_kwargs)
                    # 应用自适应覆写
                    agent.theme = apply_adaptive_overrides(agent.theme, doc_attrs, match_result)
                else:
                    # 回退流程：直接使用 recommended_theme（向后兼容）
                    theme_str = intent_result.get("recommended_theme", "premium_dark")
                    try:
                        theme = ThemeType(theme_str)
                    except ValueError:
                        logger.warning(f"无效的主题值: {theme_str!r}，回退到 premium_dark")
                        theme = ThemeType.PREMIUM_DARK
                    logger.info(f"[{context.get('_request_id', '')}] Design Agent 使用主题: {theme.value}")
                    agent = DesignAgent(theme=theme, **agent_kwargs)

                # ── 品牌覆盖（如果项目关联了品牌配置） ──
                brand_id = context.get("brand_id")
                if brand_id:
                    brand_data = await db.get_brand(brand_id)
                    if brand_data:
                        brand = BrandConfig(**brand_data)
                        agent.theme = generate_brand_token(brand, agent.theme)
                        brand_ctx = build_brand_context(brand)
                        context.update(brand_ctx)
                        logger.info(f"[{context.get('_request_id', '')}] 已应用品牌覆盖: {brand.name}")
                    else:
                        logger.warning(f"brand_id={brand_id} 不存在，跳过品牌覆盖")

                output = await agent.run(context)

            elif phase == Phase.QA:
                from app.agents.qa_agent import QAAgent
                agent = QAAgent(**agent_kwargs)
                result = await agent.run(context)
                output = result.model_dump() if hasattr(result, 'model_dump') else result

            else:
                raise ValueError(f"未知阶段: {phase.value}")

            # FIX-2: 从 Agent 循环历史中提取工具结果，供反幻觉校验使用
            tool_results = []
            for turn in agent.loop.turn_history:
                for r in turn.tool_results:
                    tool_results.append({
                        "tool": r.tool_name,
                        "success": r.success,
                        "data": str(r.data)[:500] if r.data else "",
                    })
            if tool_results:
                context["last_tool_results"] = tool_results

            # 在关闭前先捕获本阶段的完整 token 用量与成本
            cost_stats = llm_client.get_total_cost()
            return output, cost_stats

        finally:
            await llm_client.close()

    def _build_context(self, project: dict, phase: Phase = None) -> dict:
        """
        构建 Agent 执行上下文

        通过 ContextBuilder 构建包含四类上下文的前缀字符串，
        注入到 _context_prefix 键，每个 Agent 的 build_system_prompt 会自动拼接它。

        §5: 当用户说"继续"时，补全上一轮未完成的计划、最近工具结果、失败原因。
        """
        current_phase = phase or Phase(project.get("current_phase", "intent"))
        phase_status_str = project.get("phase_status", "pending")
        phases_output = project.get("phases_output", {})
        completed_phases = list(phases_output.keys())

        # §5.3: 构建历史摘要（包含已完成阶段的关键信息）
        history_summary = [f"{p} 阶段已完成" for p in completed_phases]

        # §5.1: 补全上一轮未完成的计划和失败原因
        last_phase_result = project.get("_last_phase_result")
        last_error = project.get("_last_error")
        if last_error:
            history_summary.append(f"上一阶段失败原因: {str(last_error)[:200]}")
        if last_phase_result and isinstance(last_phase_result, dict):
            if last_phase_result.get("plan_adjustment"):
                history_summary.append(
                    f"计划调整: {last_phase_result['plan_adjustment'].get('reason', '')}"
                )

        # 使用 ContextBuilder 构建完整的 AgentContext
        agent_ctx = self.context_builder.build(
            topic=project["topic"],
            current_phase=current_phase,
            phase_status=PhaseStatus(phase_status_str),
            allowed_tools=self.capability_builder.build(current_phase).allowed_tools,
            user_preferences=project.get("preferences", {}),
            completed_phases=completed_phases,
            history_summary=history_summary,
        )

        # 将 AgentContext 序列化为前缀字符串——将被拼接到每个 Agent 的 system_prompt 头部
        ctx_prefix = self.context_builder.to_system_prompt_context(agent_ctx)

        return {
            "_context_prefix": ctx_prefix,
            "_project_id": project.get("id", ""),
            "brand_id": project.get("brand_id"),
            "topic": project["topic"],
            "preferences": project.get("preferences", {}),
            "user_input": project["topic"],
            "intent_result": phases_output.get("intent", {}),
            "research_data": phases_output.get("research", []),
            "outline": phases_output.get("architect"),
            "planning": phases_output.get("planning", {}),
            "design_svgs": phases_output.get("design", []),
            "narrative_type": phases_output.get("intent", {}).get("narrative_type", "knowledge_sharing"),
            "revision_feedback": project.get("revision_feedback"),
            # 追问答案（Intent 阶段需求追问后的用户回答）
            "inquiry_answers": project.get("preferences", {}).get("inquiry_answers"),
            # 上传文档内容（文档上传场景）— 截断防止超出 LLM token 限制
            "uploaded_docs": self._truncate_docs(project.get("preferences", {}).get("uploaded_docs", [])),
            # §5: 隐式补全 — 上一阶段结果和错误（供“继续”场景使用）
            "_last_phase_result": last_phase_result,
            "_last_error": last_error,
            "_completed_phases": completed_phases,
        }

    def _check_plan_adjustment(
        self,
        phase: Phase,
        result: Any,
        project: dict,
        request_id: str = "",
    ) -> Optional[dict]:
        """
        §7.4 计划修正协议

        当执行中发现新证据与计划冲突时：
        - 小调整 → 直接修正并继续（记录日志）
        - 大调整 → 通过 emit_structure 呈现新方案

        Returns:
            None 表示无需调整；dict 表示调整详情
        """
        if not result:
            return None

        phases_output = project.get("phases_output", {})

        # 检测场景 1: 意图阶段发现主题不适合生成PPT（如纯闲聊）
        if phase == Phase.INTENT and isinstance(result, dict):
            narrative = result.get("narrative_type", "")
            if narrative == "not_suitable":
                logger.info(f"[{request_id}] 计划修正: 主题不适合PPT生成")
                return {
                    "type": "abort",
                    "reason": "当前主题不适合生成PPT，建议选择更具体的知识性主题",
                    "affected_phases": [],
                }

        # 检测场景 2: 研究阶段数据不足，需要调整后续规划
        if phase == Phase.RESEARCH and isinstance(result, list):
            total_data_points = sum(len(r.get("data_points", [])) if isinstance(r, dict) else 0 for r in result)
            if total_data_points < 5:
                logger.info(f"[{request_id}] 计划修正: 研究数据不足({total_data_points}个数据点)")
                return {
                    "type": "adjust",
                    "reason": f"研究数据较少（{total_data_points}个数据点），设计阶段将适当简化",
                    "affected_phases": ["design", "qa"],
                    "adjustment": "减少页数或补充搜索",
                }

        # 检测场景 3: QA 评分不通过，需要回退重做
        if phase == Phase.QA and isinstance(result, dict):
            score = result.get("total_score", 100)
            if score < 85:
                failed_pages = [
                    issue.get("page", -1)
                    for issue in result.get("issues", [])
                ]
                logger.info(f"[{request_id}] 计划修正: QA评分{score}<85, 需重做页面 {failed_pages}")
                return {
                    "type": "redo",
                    "reason": f"质量评分 {score}/100 未达标，需要重新生成 {len(failed_pages)} 页",
                    "affected_phases": ["design"],
                    "adjustment": f"重新生成第 {failed_pages} 页",
                }

        return None

    def _get_status(self, project: dict) -> dict:
        """获取项目状态摘要"""
        return {
            "id": project["id"],
            "topic": project["topic"],
            "status": project["status"],
            "current_phase": project["current_phase"],
            "phase_status": project["phase_status"],
        }

    @staticmethod
    def _truncate_docs(docs: list, max_chars: int = 8000) -> list:
        """截断上传文档内容，防止超出 LLM token 限制"""
        if not docs:
            return docs
        result = []
        for doc in docs:
            if isinstance(doc, dict):
                d = dict(doc)
                text = d.get("text", "")
                if len(text) > max_chars:
                    d["text"] = text[:max_chars] + f"\n...[截断，原文共 {len(text)} 字符]"
                result.append(d)
            else:
                result.append(doc)
        return result
