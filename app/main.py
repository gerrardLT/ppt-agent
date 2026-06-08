import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.api.routes import router as api_router
from app.api.websocket import ws_router
from app.database import init_db
from app.logging_config import setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # Startup
    setup_logging()
    os.makedirs(settings.output_dir, exist_ok=True)
    os.makedirs(settings.checkpoint_dir, exist_ok=True)
    await init_db()
    yield
    # Shutdown: 清理资源（如需要）


app = FastAPI(
    title="PPT Agent API",
    lifespan=lifespan,
)

# CORS 中间件（开发环境允许所有来源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 注册API路由
app.include_router(api_router)
app.include_router(ws_router)


@app.get("/health")
async def health_check():
    """健康检查端点"""
    return {"status": "ok", "service": "PPT Agent API"}
