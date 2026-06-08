"""
结构化日志配置
支持 JSON 格式（生产）和彩色文本格式（开发）
"""
import sys
import logging
import logging.handlers
from pathlib import Path
from typing import Optional

from app.config import settings


class JsonFormatter(logging.Formatter):
    """JSON格式日志（生产环境）"""

    def format(self, record: logging.LogRecord) -> str:
        import json
        import time
        
        log_data = {
            "timestamp": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        
        if record.exc_info and record.exc_info[0]:
            log_data["exception"] = self.formatException(record.exc_info)
        
        # 额外字段
        if hasattr(record, "phase"):
            log_data["phase"] = record.phase
        if hasattr(record, "project_id"):
            log_data["project_id"] = record.project_id
            
        return json.dumps(log_data, ensure_ascii=False)


class ColorFormatter(logging.Formatter):
    """彩色文本格式（开发环境）"""
    
    COLORS = {
        "DEBUG": "\033[36m",     # cyan
        "INFO": "\033[32m",      # green
        "WARNING": "\033[33m",   # yellow
        "ERROR": "\033[31m",     # red
        "CRITICAL": "\033[35m",  # magenta
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelname, "")
        reset = self.RESET
        
        # 格式: [时间] LEVEL module: message
        time_str = self.formatTime(record, "%H:%M:%S")
        msg = record.getMessage()
        
        formatted = f"{color}[{time_str}] {record.levelname:<8}{reset} {record.name}: {msg}"
        
        if record.exc_info and record.exc_info[0]:
            formatted += f"\n{self.formatException(record.exc_info)}"
            
        return formatted


def setup_logging(
    level: Optional[str] = None,
    log_format: Optional[str] = None,
    log_file: Optional[str] = None,
):
    """
    初始化日志系统
    
    Args:
        level: 日志级别 (DEBUG/INFO/WARNING/ERROR)
        log_format: 格式 (json/text)
        log_file: 日志文件路径
    """
    level = level or settings.log_level
    log_format = log_format or settings.log_format
    log_file = log_file or settings.log_file
    
    # 根日志器
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    
    # 清除现有handlers
    root_logger.handlers.clear()
    
    # 控制台handler
    console_handler = logging.StreamHandler(sys.stdout)
    if log_format == "json":
        console_handler.setFormatter(JsonFormatter())
    else:
        console_handler.setFormatter(ColorFormatter())
    console_handler.setLevel(getattr(logging, level.upper(), logging.INFO))
    root_logger.addHandler(console_handler)
    
    # 文件handler（如果配置了日志文件）
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        
        file_handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=5,
            encoding="utf-8",
        )
        # 文件始终用JSON格式
        file_handler.setFormatter(JsonFormatter())
        file_handler.setLevel(logging.DEBUG)
        root_logger.addHandler(file_handler)
    
    # 设置各模块日志级别
    _configure_module_levels(level)
    
    logging.getLogger(__name__).info(
        f"日志系统已初始化: level={level}, format={log_format}, file={log_file or 'none'}"
    )


def _configure_module_levels(default_level: str):
    """配置各模块的日志级别"""
    module_levels = {
        "app.agents": "INFO",
        "app.tools.llm": "INFO",
        "app.tools.search": "INFO",
        "app.engine": "DEBUG" if default_level == "DEBUG" else "INFO",
        "app.api": "INFO",
        "app.orchestrator": "INFO",
        "agent.trace": "DEBUG",   # AgentTracer 专用 logger
        # 第三方库降低级别
        "httpx": "WARNING",
        "httpcore": "WARNING",
        "uvicorn.access": "WARNING" if default_level != "DEBUG" else "INFO",
    }
    
    for module, level in module_levels.items():
        logging.getLogger(module).setLevel(getattr(logging, level))


class AgentTracer:
    """
    结构化 Agent 决策追踪器（方法论 §15 可观测性）

    记录四类数据：
      1. 决策日志（路由决策 / 能力包 / 模型选择）
      2. 工具执行日志（工具名 / 参数 / 耗时 / 结果）
      3. 质量信号（阶段完成率 / token 消耗 / 成本）
      4. 阶段完成记录（有分此阶段的完整轨迹）
    """
    _logger = logging.getLogger("agent.trace")

    @classmethod
    def log_decision(
        cls,
        project_id: str,
        phase: str,
        decision_type: str,   # "routing" | "capability" | "model_selection" | "permission"
        details: dict,
    ) -> None:
        """记录决策日志：路由决策、能力包构建、模型选择"""
        cls._logger.info(
            f"[DECISION] project={project_id} phase={phase} type={decision_type}",
            extra={"project_id": project_id, "phase": phase,
                   "decision_type": decision_type, **details},
        )

    @classmethod
    def log_tool_call(
        cls,
        project_id: str,
        phase: str,
        tool_name: str,
        success: bool,
        elapsed_ms: float,
        permission: str = "allow",  # "allow" | "ask" | "deny"
        error: str = "",
    ) -> None:
        """记录工具调用日志"""
        cls._logger.info(
            f"[TOOL] project={project_id} phase={phase} tool={tool_name} "
            f"success={success} permission={permission} elapsed={elapsed_ms:.0f}ms",
            extra={"project_id": project_id, "phase": phase, "tool_name": tool_name,
                   "success": success, "elapsed_ms": elapsed_ms,
                   "permission": permission, "error": error},
        )

    @classmethod
    def log_phase_complete(
        cls,
        project_id: str,
        phase: str,
        duration_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        model_used: str = "",
        used_fallback: bool = False,
    ) -> None:
        """记录阶段完成：duration / token 消耗 / 成本"""
        cls._logger.info(
            f"[PHASE_DONE] project={project_id} phase={phase} "
            f"duration={duration_ms:.0f}ms tokens={input_tokens+output_tokens} "
            f"cost=${cost_usd:.6f} model={model_used} fallback={used_fallback}",
            extra={"project_id": project_id, "phase": phase,
                   "duration_ms": duration_ms, "input_tokens": input_tokens,
                   "output_tokens": output_tokens, "cost_usd": cost_usd,
                   "model_used": model_used, "used_fallback": used_fallback},
        )

    @classmethod
    def log_error_recovery(
        cls,
        project_id: str,
        phase: str,
        failure_type: str,
        strategy: str,
        success: bool,
        attempt: int,
    ) -> None:
        """记录错误恢复日志"""
        cls._logger.warning(
            f"[RECOVERY] project={project_id} phase={phase} "
            f"failure={failure_type} strategy={strategy} "
            f"success={success} attempt={attempt}",
            extra={"project_id": project_id, "phase": phase,
                   "failure_type": failure_type, "strategy": strategy,
                   "recovery_success": success, "attempt": attempt},
        )

    @classmethod
    def log_metric(
        cls,
        project_id: str,
        metric_type: str,  # "phase" | "project" | "qa_fix" | "error"
        details: dict,
    ) -> None:
        """记录结构化指标数据（供 MetricsCollector 聚合）"""
        cls._logger.info(
            f"[METRIC] project={project_id} type={metric_type} "
            + " ".join(f"{k}={v}" for k, v in details.items()),
            extra={"project_id": project_id, "metric_type": metric_type, **details},
        )
