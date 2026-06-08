"""
Brand Generator — 品牌色 → DesignToken 生成算法

核心逻辑：
1. 从品牌主色/次色派生完整 DesignToken 色彩体系
2. 根据主色亮度自动决定深色/浅色背景
3. 确保文字与背景的对比度达标（WCAG AA）
"""
import logging
from typing import Optional

from app.models.design_tokens import DesignToken
from app.models.brand import BrandConfig

logger = logging.getLogger(__name__)


# ── 色彩工具函数 ─────────────────────────────────────────────


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """将 hex 颜色转换为 RGB 元组"""
    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return (0, 0, 0)
    return (
        int(hex_color[0:2], 16),
        int(hex_color[2:4], 16),
        int(hex_color[4:6], 16),
    )


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    """将 RGB 元组转换为 hex 颜色"""
    return f"#{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"


def _relative_luminance(hex_color: str) -> float:
    """计算颜色的相对亮度（WCAG 2.0 公式）

    返回 0.0（黑）到 1.0（白）之间的值。
    """
    r, g, b = _hex_to_rgb(hex_color)

    def _linearize(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _linearize(r) + 0.7152 * _linearize(g) + 0.0722 * _linearize(b)


def _contrast_ratio(color1: str, color2: str) -> float:
    """计算两个颜色之间的对比度"""
    l1 = _relative_luminance(color1)
    l2 = _relative_luminance(color2)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _adjust_brightness(hex_color: str, factor: float) -> str:
    """调整颜色亮度，factor > 1 变亮，factor < 1 变暗"""
    r, g, b = _hex_to_rgb(hex_color)
    r = int(r * factor)
    g = int(g * factor)
    b = int(b * factor)
    return _rgb_to_hex(r, g, b)


def _mix_colors(color1: str, color2: str, ratio: float = 0.5) -> str:
    """混合两个颜色，ratio 为 color1 的占比"""
    r1, g1, b1 = _hex_to_rgb(color1)
    r2, g2, b2 = _hex_to_rgb(color2)
    r = int(r1 * ratio + r2 * (1 - ratio))
    g = int(g1 * ratio + g2 * (1 - ratio))
    b = int(b1 * ratio + b2 * (1 - ratio))
    return _rgb_to_hex(r, g, b)


def _is_dark(hex_color: str) -> bool:
    """判断颜色是否为深色（亮度 < 0.5）"""
    return _relative_luminance(hex_color) < 0.5


# ── 品牌 Token 生成 ─────────────────────────────────────────


def generate_brand_token(brand: BrandConfig, base_token: DesignToken) -> DesignToken:
    """将品牌色覆盖到已有 DesignToken 上。

    算法逻辑：
    1. 根据 bg_preference（或主色亮度自动推断）决定深色/浅色模式
    2. 品牌主色 → accent_primary
    3. 品牌次色 → accent_secondary
    4. 自动派生 background, card_fill, card_border, text_primary, text_secondary
    5. 确保文字对比度 ≥ 4.5:1（WCAG AA）

    Args:
        brand: 品牌配置（主色、次色、强调色、背景偏好）
        base_token: 基础主题 Token（保留其排版/结构属性）

    Returns:
        新的 DesignToken（品牌色覆盖，其余属性保留）
    """
    data = base_token.model_dump()
    primary = brand.primary_color
    secondary = brand.secondary_color
    accent = brand.accent_color

    # ── 1. 决定深色/浅色模式 ──
    primary_lum = _relative_luminance(primary)
    if brand.bg_preference == "dark":
        dark_mode = True
    elif brand.bg_preference == "light":
        dark_mode = False
    else:
        # auto：如果主色偏亮则用深色背景（形成对比），否则用浅色背景
        dark_mode = primary_lum > 0.4

    # ── 2. 核心色彩映射 ──
    data["accent_primary"] = primary
    data["accent_secondary"] = secondary
    data["accent_warm"] = accent or _adjust_brightness(secondary, 1.3 if dark_mode else 0.8)

    # ── 3. 背景/卡片/文字自动派生 ──
    if dark_mode:
        # 深色模式
        data["background"] = "#0F172A"
        data["card_fill"] = "rgba(30, 41, 59, 0.8)"
        data["card_border"] = "rgba(51, 65, 85, 0.5)"
        data["text_primary"] = "#F8FAFC"
        data["text_secondary"] = "#94A3B8"

        # 如果主色太暗导致在深色背景上对比度不够，提亮颜色
        if _contrast_ratio(primary, "#0F172A") < 3.0:
            data["accent_primary"] = _adjust_brightness(primary, 1.5)

        # 次色对比度检查
        if _contrast_ratio(secondary, "#0F172A") < 3.0:
            data["accent_secondary"] = _adjust_brightness(secondary, 1.5)
    else:
        # 浅色模式
        data["background"] = "#FFFFFF"
        data["card_fill"] = "#F8FAFC"
        data["card_border"] = "#E2E8F0"
        data["text_primary"] = "#1E293B"
        data["text_secondary"] = "#64748B"

        # 主色在浅色背景上对比度检查
        if _contrast_ratio(primary, "#FFFFFF") < 3.0:
            data["accent_primary"] = _adjust_brightness(primary, 0.6)

        if _contrast_ratio(secondary, "#FFFFFF") < 3.0:
            data["accent_secondary"] = _adjust_brightness(secondary, 0.6)

    # ── 4. 主题名称 ──
    data["theme_name"] = f"Brand: {brand.name}"

    logger.info(
        f"品牌 Token 生成完成: {brand.name} | "
        f"mode={'dark' if dark_mode else 'light'} | "
        f"accent={data['accent_primary']} / {data['accent_secondary']}"
    )

    return DesignToken(**data)


def build_brand_context(brand: BrandConfig) -> dict:
    """构建品牌相关的 context 注入数据，供 Design Agent 使用。

    Returns:
        dict 包含 _brand_logo_data_uri, _brand_name 等
    """
    ctx = {"_brand_name": brand.name}
    if brand.logo_data_uri:
        ctx["_brand_logo_data_uri"] = brand.logo_data_uri
    return ctx
