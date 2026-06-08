from typing import Optional
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """全局配置类，从环境变量读取配置"""

    # LLM 相关配置
    llm_provider: str = "openai"
    openai_api_key: Optional[str] = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o"

    gemini_api_key: Optional[str] = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = "gemini-2.0-flash"

    anthropic_api_key: Optional[str] = None
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_model: str = "claude-sonnet-4-20250514"

    fallback_llm_provider: str = "gemini"

    # 分角色模型配置（不设置则复用主模型）
    # 规划模型：用于 INTENT/ARCHITECT/QA 等高推理需求阶段
    planning_model: Optional[str] = None
    # 摘要模型：用于搜索结果压缩、进度摘要等低成本任务
    summary_model: Optional[str] = None

    # 搜索相关配置
    search_strategy: str = "multi_engine"  # multi_engine | single
    search_provider: str = "tavily"  # 单引擎模式时的默认引擎
    tavily_api_key: Optional[str] = None
    firecrawl_api_key: Optional[str] = None
    exa_api_key: Optional[str] = None

    # AI 图片生成（SiliconFlow 硅基流动）
    siliconflow_api_key: Optional[str] = None
    siliconflow_model: str = "black-forest-labs/FLUX.1-schnell"  # 默认模型

    # Research 深度配置
    research_max_reflection_rounds: int = 2    # 覆盖度反思最大轮数
    research_deep_read_count: int = 5          # 深度读取的来源数量

    # 服务器配置
    host: str = "0.0.0.0"
    port: int = 8000

    # 路径配置
    output_dir: str = "./output"
    checkpoint_dir: str = "./checkpoints"

    # 日志配置
    log_level: str = "INFO"
    log_file: str = "./logs/app.log"
    log_format: str = "text"  # json / text

    # 数据库配置
    database_path: str = "./data/ppt_agent.db"

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }


settings = Settings()
