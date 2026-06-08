"""
WebSocket 实时通信
推送PPT生成进度
"""
import asyncio
import json
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.feedback.progress import ProgressEvent

ws_router = APIRouter()

# 活跃连接管理
active_connections: dict[str, list[WebSocket]] = {}


class ConnectionManager:
    """WebSocket连接管理器"""

    def __init__(self):
        self.connections: dict[str, list[WebSocket]] = {}

    async def connect(self, project_id: str, websocket: WebSocket):
        await websocket.accept()
        if project_id not in self.connections:
            self.connections[project_id] = []
        self.connections[project_id].append(websocket)

    def disconnect(self, project_id: str, websocket: WebSocket):
        if project_id in self.connections:
            if websocket in self.connections[project_id]:
                self.connections[project_id].remove(websocket)
            if not self.connections[project_id]:
                del self.connections[project_id]

    async def broadcast(self, project_id: str, message: dict):
        """向项目的所有连接广播消息"""
        if project_id not in self.connections:
            return

        disconnected = []
        for ws in self.connections[project_id]:
            try:
                await ws.send_json(message)
            except Exception:
                disconnected.append(ws)

        for ws in disconnected:
            self.disconnect(project_id, ws)


manager = ConnectionManager()


def create_ws_listener(project_id: str):
    """创建WebSocket进度监听器"""
    async def listener(event: ProgressEvent):
        await manager.broadcast(project_id, {
            "type": "progress",
            "level": event.level.value,
            "message": event.message,
            "phase": event.phase,
            "progress": event.progress,
            "timestamp": event.timestamp,
            "data": event.data,
        })
    return listener


@ws_router.websocket("/ws/{project_id}")
async def websocket_endpoint(websocket: WebSocket, project_id: str):
    """WebSocket端点 - 实时推送进度"""
    from app.api.routes import progress_trackers
    from app import database as db

    await manager.connect(project_id, websocket)

    # 注册进度监听
    tracker = progress_trackers.get(project_id)
    listener = create_ws_listener(project_id)
    if tracker:
        tracker.add_listener(listener)

    try:
        # 发送当前状态
        project = await db.get_project(project_id)
        if project:
            await websocket.send_json({
                "type": "status",
                "project_id": project_id,
                "current_phase": project["current_phase"],
                "phase_status": project["phase_status"],
            })

        # 保持连接，监听客户端消息
        while True:
            data = await websocket.receive_text()

            # 处理客户端命令
            try:
                msg = json.loads(data)
                msg_type = msg.get("type", "")

                if msg_type == "ping":
                    await websocket.send_json({"type": "pong"})
                elif msg_type == "get_status":
                    project = await db.get_project(project_id)
                    if project:
                        await websocket.send_json({
                            "type": "status",
                            "current_phase": project["current_phase"],
                            "phase_status": project["phase_status"],
                        })
            except json.JSONDecodeError:
                pass

    except WebSocketDisconnect:
        pass
    finally:
        if tracker:
            tracker.remove_listener(listener)
        manager.disconnect(project_id, websocket)
