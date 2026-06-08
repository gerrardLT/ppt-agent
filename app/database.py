"""
SQLite 持久化存储
"""
import json
import time
import aiosqlite
from typing import Optional
from pathlib import Path

from app.config import settings


DB_PATH = None  # 延迟初始化


def _get_db_path() -> str:
    return settings.database_path


async def init_db():
    """初始化数据库，创建表"""
    db_path = _get_db_path()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    async with aiosqlite.connect(db_path) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                preferences TEXT DEFAULT '{}',
                status TEXT DEFAULT 'created',
                current_phase TEXT DEFAULT 'intent',
                phase_status TEXT DEFAULT 'pending',
                phases_output TEXT DEFAULT '{}',
                error TEXT DEFAULT NULL,
                revision_feedback TEXT DEFAULT NULL,
                brand_id TEXT DEFAULT NULL,
                created_at REAL,
                updated_at REAL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS brands (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                logo_path TEXT DEFAULT NULL,
                logo_data_uri TEXT DEFAULT NULL,
                primary_color TEXT NOT NULL,
                secondary_color TEXT NOT NULL,
                accent_color TEXT DEFAULT NULL,
                bg_preference TEXT DEFAULT 'auto',
                created_at REAL
            )
        """)
        await db.commit()


async def create_project(project_id: str, topic: str, preferences: dict) -> dict:
    """创建新项目"""
    now = time.time()
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """INSERT INTO projects (id, topic, preferences, status, current_phase, phase_status, phases_output, created_at, updated_at)
               VALUES (?, ?, ?, 'created', 'intent', 'pending', '{}', ?, ?)""",
            (project_id, topic, json.dumps(preferences, ensure_ascii=False), now, now)
        )
        await db.commit()

    return {
        "id": project_id,
        "topic": topic,
        "preferences": preferences,
        "status": "created",
        "current_phase": "intent",
        "phase_status": "pending",
        "phases_output": {},
        "error": None,
        "revision_feedback": None,
        "created_at": now,
        "updated_at": now,
    }


async def get_project(project_id: str) -> Optional[dict]:
    """获取项目"""
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        )
        row = await cursor.fetchone()

    if not row:
        return None

    return _row_to_dict(row)


async def update_project(project_id: str, **fields) -> bool:
    """更新项目字段"""
    if not fields:
        return False

    db_path = _get_db_path()
    fields["updated_at"] = time.time()

    # 特殊处理 JSON 字段
    for key in ("preferences", "phases_output"):
        if key in fields and isinstance(fields[key], (dict, list)):
            fields[key] = json.dumps(fields[key], ensure_ascii=False, default=str)

    set_clause = ", ".join(f"{k} = ?" for k in fields.keys())
    values = list(fields.values()) + [project_id]

    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            f"UPDATE projects SET {set_clause} WHERE id = ?",
            values
        )
        await db.commit()

    return True


async def list_projects(limit: int = 50) -> list[dict]:
    """列出所有项目"""
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM projects ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        rows = await cursor.fetchall()

    return [_row_to_dict(row) for row in rows]


async def delete_project(project_id: str) -> bool:
    """删除单个项目"""
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            "DELETE FROM projects WHERE id = ?", (project_id,)
        )
        await db.commit()
        return cursor.rowcount > 0


async def delete_projects(project_ids: list[str]) -> int:
    """批量删除多个项目，返回实际删除数量"""
    if not project_ids:
        return 0
    db_path = _get_db_path()
    placeholders = ",".join("?" for _ in project_ids)

    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            f"DELETE FROM projects WHERE id IN ({placeholders})",
            project_ids,
        )
        await db.commit()
        return cursor.rowcount


async def delete_all_projects() -> int:
    """删除所有项目，返回实际删除数量"""
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute("DELETE FROM projects")
        await db.commit()
        return cursor.rowcount


def _row_to_dict(row) -> dict:
    """将数据库行转换为字典"""
    data = dict(row)
    # 解析 JSON 字段
    for key in ("preferences", "phases_output"):
        if key in data and isinstance(data[key], str):
            try:
                data[key] = json.loads(data[key])
            except (json.JSONDecodeError, TypeError):
                data[key] = {}
    return data


# ── Brands CRUD ──────────────────────────────────────────


async def create_brand(brand_id: str, name: str, primary_color: str, secondary_color: str,
                       logo_path: str = None, logo_data_uri: str = None,
                       accent_color: str = None, bg_preference: str = "auto") -> dict:
    """创建品牌配置"""
    now = time.time()
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """INSERT INTO brands (id, name, logo_path, logo_data_uri, primary_color,
               secondary_color, accent_color, bg_preference, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (brand_id, name, logo_path, logo_data_uri, primary_color,
             secondary_color, accent_color, bg_preference, now)
        )
        await db.commit()

    return {
        "id": brand_id,
        "name": name,
        "logo_path": logo_path,
        "logo_data_uri": logo_data_uri,
        "primary_color": primary_color,
        "secondary_color": secondary_color,
        "accent_color": accent_color,
        "bg_preference": bg_preference,
        "created_at": now,
    }


async def get_brand(brand_id: str) -> Optional[dict]:
    """获取品牌配置"""
    db_path = _get_db_path()

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM brands WHERE id = ?", (brand_id,)
        )
        row = await cursor.fetchone()

    return dict(row) if row else None
