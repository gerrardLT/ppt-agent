"""
品牌配置数据模型
"""
from pydantic import BaseModel, Field
from typing import Optional


class BrandConfig(BaseModel):
    """品牌配置 — 用户上传 logo + 品牌色，生成匹配的 DesignToken"""
    id: str                                       # UUID
    name: str                                     # 品牌名称
    logo_path: Optional[str] = None               # uploads/brands/{id}/logo.png
    logo_data_uri: Optional[str] = None           # base64 data URI（用于注入 HTML）
    primary_color: str                            # 主色 hex（如 #2563EB）
    secondary_color: str                          # 次色 hex
    accent_color: Optional[str] = None            # 强调色 hex（可选）
    bg_preference: str = "auto"                   # "light" | "dark" | "auto"
    created_at: float = 0.0
