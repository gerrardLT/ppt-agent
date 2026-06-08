from pydantic import BaseModel
from enum import Enum
from typing import Optional
from dataclasses import dataclass, field
import logging

logger = logging.getLogger(__name__)


class StyleArchetype(str, Enum):
    """风格原型 — 每个原型定义一套内部协调的视觉维度组合"""
    GLASSMORPHISM = "glassmorphism"       # 毛玻璃 · 柔和层次 · Apple/Linear
    EDITORIAL = "editorial"               # 杂志 · 锐利分割 · NYT/Medium
    NEON_CYBER = "neon_cyber"             # 霓虹 · 发光锐利 · Stripe/Cyberpunk
    ORGANIC_WARM = "organic_warm"         # 有机 · 圆润温暖 · Airbnb/Notion
    MINIMAL_MONO = "minimal_mono"         # 极简 · 留白无饰 · Tesla/Muji
    BOLD_GRAPHIC = "bold_graphic"         # 大胆 · 色块几何 · Spotify/Nike


# ── 风格原型预设 ──────────────────────────────────────────────
# 每个预设是一个经过验证的维度组合，保证内部一致性
ARCHETYPE_PRESETS: dict[str, dict] = {
    "glassmorphism": {
        "edge_style": "rounded",
        "decoration_style": "gradient_orbs",
        "layout_principle": "cards",
        "title_treatment": "gradient",
        "visual_elements": ["gradient_mesh", "floating_orbs"],
        "shadow_level": "elevated",
        "line_height_title": 1.1,
        "line_height_body": 1.6,
        "letter_spacing_title": "-0.02em",
        "letter_spacing_body": "0",
        "texture_style": "none",
        "texture_opacity": 0.0,
        "chart_palette_style": "vibrant",
        "backdrop_filter": "blur(20px) saturate(1.8)",
        "use_gradient_text": True,
        "content_density": "spacious",
    },
    "editorial": {
        "edge_style": "sharp",
        "decoration_style": "lines",
        "layout_principle": "editorial",
        "title_treatment": "highlight_bar",
        "visual_elements": ["thick_dividers", "color_blocks", "number_badges"],
        "shadow_level": "none",
        "line_height_title": 1.0,
        "line_height_body": 1.5,
        "letter_spacing_title": "-0.03em",
        "letter_spacing_body": "0.01em",
        "texture_style": "none",
        "texture_opacity": 0.0,
        "chart_palette_style": "mono",
        "backdrop_filter": "",
        "use_gradient_text": False,
        "content_density": "balanced",
    },
    "neon_cyber": {
        "edge_style": "sharp",
        "decoration_style": "neon",
        "layout_principle": "cards",
        "title_treatment": "gradient",
        "visual_elements": ["neon_borders", "scan_lines", "glow_effects"],
        "shadow_level": "dramatic",
        "line_height_title": 1.0,
        "line_height_body": 1.5,
        "letter_spacing_title": "0.05em",
        "letter_spacing_body": "0",
        "texture_style": "none",
        "texture_opacity": 0.0,
        "chart_palette_style": "vibrant",
        "backdrop_filter": "",
        "use_gradient_text": True,
        "content_density": "balanced",
    },
    "organic_warm": {
        "edge_style": "rounded",
        "decoration_style": "dots",
        "layout_principle": "split",
        "title_treatment": "standard",
        "visual_elements": ["organic_shapes", "dot_accents", "soft_curves"],
        "shadow_level": "subtle",
        "line_height_title": 1.2,
        "line_height_body": 1.6,
        "letter_spacing_title": "0",
        "letter_spacing_body": "0",
        "texture_style": "noise",
        "texture_opacity": 0.03,
        "chart_palette_style": "pastel",
        "backdrop_filter": "",
        "use_gradient_text": False,
        "content_density": "spacious",
    },
    "minimal_mono": {
        "edge_style": "sharp",
        "decoration_style": "none",
        "layout_principle": "editorial",
        "title_treatment": "highlight_bar",
        "visual_elements": ["thin_rules", "whitespace"],
        "shadow_level": "none",
        "line_height_title": 1.0,
        "line_height_body": 1.5,
        "letter_spacing_title": "-0.02em",
        "letter_spacing_body": "0",
        "texture_style": "none",
        "texture_opacity": 0.0,
        "chart_palette_style": "muted",
        "backdrop_filter": "",
        "use_gradient_text": False,
        "content_density": "spacious",
    },
    "bold_graphic": {
        "edge_style": "mixed",
        "decoration_style": "shapes",
        "layout_principle": "full_bleed",
        "title_treatment": "gradient",
        "visual_elements": ["bold_shapes", "color_splashes", "geometric_accents"],
        "shadow_level": "dramatic",
        "line_height_title": 1.0,
        "line_height_body": 1.5,
        "letter_spacing_title": "-0.03em",
        "letter_spacing_body": "0",
        "texture_style": "none",
        "texture_opacity": 0.0,
        "chart_palette_style": "vibrant",
        "backdrop_filter": "",
        "use_gradient_text": True,
        "content_density": "balanced",
    },
}

# ── 兼容性矩阵 ──────────────────────────────────────────────
# True = 合法组合, False = 不推荐的冲突组合
_COMPATIBILITY: dict[tuple[str, str], bool] = {
    ("sharp", "neon"): True,
    ("sharp", "gradient_orbs"): False,    # 锐利边缘 + 柔和光晕 = 冲突
    ("sharp", "dots"): False,              # 锐利边缘 + 柔和圆点 = 冲突
    ("rounded", "neon"): False,            # 圆角 + 霓虹发光 = 冲突
    ("rounded", "lines"): False,           # 圆角 + 硬线条 = 冲突
    ("rounded", "gradient_orbs"): True,
    ("rounded", "dots"): True,
    ("mixed", "gradient_orbs"): True,
    ("mixed", "lines"): True,
    ("mixed", "dots"): True,
    ("mixed", "shapes"): True,
}

# 纹理 × 装饰风格 兼容性
_TEXTURE_COMPAT: dict[tuple[str, str], bool] = {
    ("noise", "none"): False,              # 纹理 + 极简装饰 = 冲突
    ("noise", "neon"): False,              # 噪点 + 霓虹 = 冲突
    ("grain", "none"): False,
    ("pattern", "neon"): False,
    ("dot_grid", "neon"): False,
}


class ThemeType(str, Enum):
    PREMIUM_DARK = "premium_dark"
    CLEAN_LIGHT = "clean_light"
    WARM_CORPORATE = "warm_corporate"
    TECH_NEON = "tech_neon"
    NATURE_CALM = "nature_calm"
    CREATIVE_BOLD = "creative_bold"
    MINIMAL_MONO = "minimal_mono"
    EDITORIAL_BOLD = "editorial_bold"
    LUXURY_GOLD = "luxury_gold"
    GRADIENT_MODERN = "gradient_modern"
    SOFT_PASTEL = "soft_pastel"
    GOVERNMENT_RED = "government_red"
    CONSULTING_NAVY = "consulting_navy"
    REAL_ESTATE_LUXURY = "real_estate_luxury"
    MEDICAL_BLUE = "medical_blue"
    FOOD_WARMTH = "food_warmth"
    TRAVEL_VIVID = "travel_vivid"
    SPORTS_ENERGY = "sports_energy"
    NONPROFIT_HOPE = "nonprofit_hope"
    CYBERPUNK_DARK = "cyberpunk_dark"


class DesignToken(BaseModel):
    """设计Token - 控制PPT整体视觉风格"""
    theme_name: str
    background: str
    card_fill: str
    card_border: str
    text_primary: str
    text_secondary: str
    accent_primary: str
    accent_secondary: str
    accent_warm: str = ""
    font_title: str
    font_subtitle: str
    font_body: str
    card_radius: str
    card_gap: str
    page_padding: str
    page_number_font_size: str = "12px"
    page_number_color: str = ""    # 空则用 text_secondary
    page_number_position: str = "bottom-right"  # bottom-right | bottom-center | bottom-left

    # ── 风格原型（高层选择，派生其余维度） ──
    archetype: str = "glassmorphism"     # StyleArchetype 值

    # ── 结构风格维度（从原型派生） ──
    edge_style: str = "rounded"          # rounded | sharp | mixed
    decoration_style: str = "shapes"     # shapes | lines | dots | gradient_orbs | neon | none
    layout_principle: str = "cards"      # cards | editorial | full_bleed | split
    title_treatment: str = "standard"    # standard | gradient | outline | highlight_bar
    visual_elements: list[str] = []      # 装饰元素列表

    # ── 阴影系统（从原型派生） ──
    shadow_level: str = "subtle"         # none | subtle | elevated | dramatic

    # ── 排版细粒度（从原型派生） ──
    line_height_title: float = 1.1
    line_height_body: float = 1.5
    letter_spacing_title: str = "0"
    letter_spacing_body: str = "0"

    # ── 纹理（从原型派生） ──
    texture_style: str = "none"          # none | noise | grain | pattern | dot_grid
    texture_opacity: float = 0.0

    # ── 数据可视化（从原型派生） ──
    chart_palette_style: str = "vibrant" # muted | vibrant | pastel | mono

    # ── 高级效果（从原型派生） ──
    backdrop_filter: str = ""
    use_gradient_text: bool = False

    # ── 信息密度（从原型派生） ──
    content_density: str = "balanced"    # compact | balanced | spacious


# 预定义主题
PREMIUM_DARK = DesignToken(
    theme_name="Premium Dark",
    archetype="glassmorphism",
    background="linear-gradient(135deg, #0B1120, #0F172A)",
    card_fill="rgba(30, 41, 59, 0.8)",
    card_border="rgba(51, 65, 85, 0.5)",
    text_primary="#F8FAFC",
    text_secondary="#94A3B8",
    accent_primary="#38BDF8",
    accent_secondary="#818CF8",
    accent_warm="#FBBF24",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="16px",
    card_gap="20px",
    page_padding="40px",
    edge_style="mixed",
    decoration_style="gradient_orbs",
    layout_principle="cards",
    title_treatment="gradient",
    visual_elements=["glow_lines", "gradient_mesh"],
)

CLEAN_LIGHT = DesignToken(
    theme_name="Clean Light",
    archetype="editorial",
    background="#FFFFFF",
    card_fill="#F8FAFC",
    card_border="#E2E8F0",
    text_primary="#1E293B",
    text_secondary="#64748B",
    accent_primary="#2563EB",
    accent_secondary="#7C3AED",
    accent_warm="",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="12px",
    card_gap="16px",
    page_padding="48px",
    edge_style="sharp",
    decoration_style="lines",
    layout_principle="editorial",
    title_treatment="highlight_bar",
    visual_elements=["thin_rules", "color_bars"],
)

# 新增主题: Warm Corporate（暖色商务）
WARM_CORPORATE = DesignToken(
    theme_name="Warm Corporate",
    archetype="editorial",
    background="#F5F0EB",
    card_fill="#FFFFFF",
    card_border="#E0D8CE",
    text_primary="#1E293B",
    text_secondary="#64748B",
    accent_primary="#1E3A5F",
    accent_secondary="#0D7377",
    accent_warm="#B45309",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="12px",
    card_gap="20px",
    page_padding="48px",
    edge_style="mixed",
    decoration_style="lines",
    layout_principle="split",
    title_treatment="standard",
    visual_elements=["warm_dividers", "subtle_textures"],
)

# 新增主题: Tech Neon（科技霓虹）
TECH_NEON = DesignToken(
    theme_name="Tech Neon",
    archetype="neon_cyber",
    background="linear-gradient(135deg, #0A0E1A, #111827)",
    card_fill="rgba(17, 24, 39, 0.85)",
    card_border="rgba(55, 65, 81, 0.6)",
    text_primary="#F9FAFB",
    text_secondary="#9CA3AF",
    accent_primary="#00D4FF",
    accent_secondary="#A855F7",
    accent_warm="#F472B6",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="12px",
    card_gap="20px",
    page_padding="40px",
    edge_style="sharp",
    decoration_style="neon",
    layout_principle="cards",
    title_treatment="gradient",
    visual_elements=["neon_borders", "glow_effects", "scan_lines"],
)

# 新增主题: Nature Calm（自然宁静）
NATURE_CALM = DesignToken(
    theme_name="Nature Calm",
    archetype="organic_warm",
    background="#FAFAF9",
    card_fill="#FFFFFF",
    card_border="#E7E5E4",
    text_primary="#1C1917",
    text_secondary="#78716C",
    accent_primary="#0D9488",
    accent_secondary="#059669",
    accent_warm="#D97706",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="16px",
    card_gap="20px",
    page_padding="48px",
    edge_style="rounded",
    decoration_style="dots",
    layout_principle="split",
    title_treatment="standard",
    visual_elements=["organic_shapes", "leaf_dividers"],
)

# 新增主题: Creative Bold（创意大胆）
CREATIVE_BOLD = DesignToken(
    theme_name="Creative Bold",
    archetype="bold_graphic",
    background="#0F0F0F",
    card_fill="rgba(30, 30, 30, 0.9)",
    card_border="rgba(60, 60, 60, 0.5)",
    text_primary="#FAFAFA",
    text_secondary="#A1A1AA",
    accent_primary="#DB2777",
    accent_secondary="#EAB308",
    accent_warm="#F97316",
    font_title="PingFang SC Semibold, 32-42px",
    font_subtitle="PingFang SC Medium, 18-24px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="16px",
    card_gap="20px",
    page_padding="40px",
    edge_style="mixed",
    decoration_style="gradient_orbs",
    layout_principle="full_bleed",
    title_treatment="gradient",
    visual_elements=["bold_shapes", "color_splashes"],
)

# 新增主题: Minimal Mono（极简单色）— Tesla/Apple 风格
MINIMAL_MONO = DesignToken(
    theme_name="Minimal Mono",
    archetype="minimal_mono",
    background="#FFFFFF",
    card_fill="#F9FAFB",
    card_border="#F3F4F6",
    text_primary="#111827",
    text_secondary="#6B7280",
    accent_primary="#2563EB",
    accent_secondary="#111827",
    accent_warm="",
    font_title="PingFang SC Semibold, 32-42px",
    font_subtitle="PingFang SC Regular, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="8px",
    card_gap="24px",
    page_padding="56px",
    edge_style="sharp",
    decoration_style="none",
    layout_principle="editorial",
    title_treatment="highlight_bar",
    visual_elements=["thin_rules", "whitespace"],
)

# 新增主题: Editorial Bold（编辑风大胆）— 杂志/编辑风
EDITORIAL_BOLD = DesignToken(
    theme_name="Editorial Bold",
    archetype="editorial",
    background="#FAFAFA",
    card_fill="#FFFFFF",
    card_border="#1F2937",
    text_primary="#0F172A",
    text_secondary="#475569",
    accent_primary="#0F172A",
    accent_secondary="#DC2626",
    accent_warm="#EA580C",
    font_title="PingFang SC Semibold, 36-48px",
    font_subtitle="PingFang SC Medium, 18-24px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="0px",
    card_gap="20px",
    page_padding="48px",
    edge_style="sharp",
    decoration_style="lines",
    layout_principle="editorial",
    title_treatment="highlight_bar",
    visual_elements=["thick_dividers", "color_blocks", "number_badges"],
)

# 新增主题: Luxury Gold（奢华金）— 高端品牌
LUXURY_GOLD = DesignToken(
    theme_name="Luxury Gold",
    archetype="bold_graphic",
    background="#0C0C0C",
    card_fill="rgba(20, 20, 20, 0.9)",
    card_border="rgba(212, 175, 55, 0.3)",
    text_primary="#FAFAF9",
    text_secondary="#A8A29E",
    accent_primary="#D4AF37",
    accent_secondary="#C0A060",
    accent_warm="#B8860B",
    font_title="PingFang SC Semibold, 30-40px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="4px",
    card_gap="24px",
    page_padding="48px",
    edge_style="sharp",
    decoration_style="shapes",
    layout_principle="full_bleed",
    title_treatment="gradient",
    visual_elements=["gold_borders", "symmetry_lines"],
)

# 新增主题: Gradient Modern（渐变现代）— SaaS/创业
GRADIENT_MODERN = DesignToken(
    theme_name="Gradient Modern",
    archetype="glassmorphism",
    background="linear-gradient(160deg, #EEF2FF, #FDF2F8, #FFF7ED)",
    card_fill="rgba(255, 255, 255, 0.85)",
    card_border="rgba(226, 232, 240, 0.8)",
    text_primary="#1E293B",
    text_secondary="#64748B",
    accent_primary="#6366F1",
    accent_secondary="#EC4899",
    accent_warm="#F59E0B",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="20px",
    card_gap="20px",
    page_padding="40px",
    edge_style="mixed",
    decoration_style="gradient_orbs",
    layout_principle="full_bleed",
    title_treatment="gradient",
    visual_elements=["floating_orbs", "mesh_gradients"],
)

# 新增主题: Soft Pastel（柔和粉彩）— 教育/儿童/健康
SOFT_PASTEL = DesignToken(
    theme_name="Soft Pastel",
    archetype="organic_warm",
    background="#FFFBF5",
    card_fill="#FFFFFF",
    card_border="#FDE68A",
    text_primary="#1C1917",
    text_secondary="#78716C",
    accent_primary="#8B5CF6",
    accent_secondary="#EC4899",
    accent_warm="#F59E0B",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="24px",
    card_gap="20px",
    page_padding="48px",
    edge_style="rounded",
    decoration_style="dots",
    layout_principle="cards",
    title_treatment="standard",
    visual_elements=["playful_dots", "soft_bubbles"],
)

# 新增主题: Government Red（政务红）— 政府/官方/正式
GOVERNMENT_RED = DesignToken(
    theme_name="Government Red",
    archetype="minimal_mono",
    background="#FAFAFA",
    card_fill="#FFFFFF",
    card_border="#E5E7EB",
    text_primary="#1F2937",
    text_secondary="#6B7280",
    accent_primary="#DC2626",
    accent_secondary="#1E40AF",
    accent_warm="#B91C1C",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="4px",
    card_gap="20px",
    page_padding="48px",
    edge_style="sharp",
    decoration_style="lines",
    layout_principle="split",
    title_treatment="standard",
    visual_elements=["formal_borders", "badge_icons"],
)

# 新增主题: Consulting Navy（咨询风）— McKinsey/BCG 咨询风格
CONSULTING_NAVY = DesignToken(
    theme_name="Consulting Navy",
    archetype="editorial",
    background="#FFFFFF",
    card_fill="#F8F9FA",
    card_border="#DEE2E6",
    text_primary="#212529",
    text_secondary="#6C757D",
    accent_primary="#003366",
    accent_secondary="#2E86AB",
    accent_warm="#A23B72",
    font_title="PingFang SC Semibold, 26-32px",
    font_subtitle="PingFang SC Medium, 16-20px",
    font_body="PingFang SC Regular, 12-14px",
    card_radius="4px",
    card_gap="16px",
    page_padding="48px",
    edge_style="mixed",
    decoration_style="lines",
    layout_principle="split",
    title_treatment="standard",
    visual_elements=["navy_headers", "data_lines"],
)

# 新增主题: Real Estate Luxury（地产奢华）— 房地产/高端物业
REAL_ESTATE_LUXURY = DesignToken(
    theme_name="Real Estate Luxury",
    archetype="bold_graphic",
    background="#1B2838",
    card_fill="rgba(35, 50, 65, 0.9)",
    card_border="rgba(192, 160, 96, 0.3)",
    text_primary="#FAFAF9",
    text_secondary="#A8A29E",
    accent_primary="#C0A060",
    accent_secondary="#1B3A5C",
    accent_warm="#8B6914",
    font_title="PingFang SC Semibold, 30-40px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="4px",
    card_gap="24px",
    page_padding="48px",
    edge_style="sharp",
    decoration_style="shapes",
    layout_principle="full_bleed",
    title_treatment="gradient",
    visual_elements=["gold_accents", "architectural_lines"],
)

# 新增主题: Medical Blue（医疗蓝）— 医疗/制药/生物技术
MEDICAL_BLUE = DesignToken(
    theme_name="Medical Blue",
    archetype="organic_warm",
    background="#F0F7FF",
    card_fill="#FFFFFF",
    card_border="#D1E3F6",
    text_primary="#1A365D",
    text_secondary="#5A7CA5",
    accent_primary="#2B6CB0",
    accent_secondary="#38A169",
    accent_warm="#DD6B20",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="12px",
    card_gap="20px",
    page_padding="48px",
    edge_style="rounded",
    decoration_style="dots",
    layout_principle="cards",
    title_treatment="standard",
    visual_elements=["medical_crosses", "soft_waves"],
)

# 新增主题: Food Warmth（美食暖调）— 餐饮/食品/咖啡
FOOD_WARMTH = DesignToken(
    theme_name="Food Warmth",
    archetype="organic_warm",
    background="#FDF6EC",
    card_fill="#FFFFFF",
    card_border="#E8D5B7",
    text_primary="#3E2723",
    text_secondary="#795548",
    accent_primary="#BF360C",
    accent_secondary="#F57C00",
    accent_warm="#4E342E",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="16px",
    card_gap="20px",
    page_padding="40px",
    edge_style="rounded",
    decoration_style="shapes",
    layout_principle="cards",
    title_treatment="standard",
    visual_elements=["warm_circles", "steam_wisps"],
)

# 新增主题: Travel Vivid（旅行鲜艳）— 旅游/文化/探索
TRAVEL_VIVID = DesignToken(
    theme_name="Travel Vivid",
    archetype="organic_warm",
    background="#FAFAFA",
    card_fill="#FFFFFF",
    card_border="#E0E0E0",
    text_primary="#212121",
    text_secondary="#757575",
    accent_primary="#00897B",
    accent_secondary="#FF6F00",
    accent_warm="#1565C0",
    font_title="PingFang SC Semibold, 28-38px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="16px",
    card_gap="20px",
    page_padding="40px",
    edge_style="rounded",
    decoration_style="dots",
    layout_principle="cards",
    title_treatment="standard",
    visual_elements=["stamp_badges", "dotted_paths"],
)

# 新增主题: Sports Energy（运动能量）— 体育/电竞/健身
SPORTS_ENERGY = DesignToken(
    theme_name="Sports Energy",
    archetype="neon_cyber",
    background="#121212",
    card_fill="rgba(30, 30, 30, 0.9)",
    card_border="rgba(60, 60, 60, 0.5)",
    text_primary="#FAFAFA",
    text_secondary="#BDBDBD",
    accent_primary="#FF1744",
    accent_secondary="#FF9100",
    accent_warm="#76FF03",
    font_title="PingFang SC Semibold, 32-44px",
    font_subtitle="PingFang SC Medium, 18-24px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="8px",
    card_gap="16px",
    page_padding="40px",
    edge_style="sharp",
    decoration_style="shapes",
    layout_principle="full_bleed",
    title_treatment="outline",
    visual_elements=["angular_cuts", "energy_bursts"],
)

# 新增主题: Nonprofit Hope（公益希望）— 公益/慈善/NGO
NONPROFIT_HOPE = DesignToken(
    theme_name="Nonprofit Hope",
    archetype="organic_warm",
    background="#FFFFFF",
    card_fill="#F1F8E9",
    card_border="#C8E6C9",
    text_primary="#1B5E20",
    text_secondary="#558B2F",
    accent_primary="#2E7D32",
    accent_secondary="#FF8F00",
    accent_warm="#0277BD",
    font_title="PingFang SC Semibold, 28-36px",
    font_subtitle="PingFang SC Medium, 18-22px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="16px",
    card_gap="20px",
    page_padding="48px",
    edge_style="rounded",
    decoration_style="dots",
    layout_principle="split",
    title_treatment="standard",
    visual_elements=["hope_rays", "circle_unions"],
)

# 新增主题: Cyberpunk Dark（赛博朋克）— 游戏/音乐/夜生活
CYBERPUNK_DARK = DesignToken(
    theme_name="Cyberpunk Dark",
    archetype="neon_cyber",
    background="#0D0221",
    card_fill="rgba(20, 5, 50, 0.9)",
    card_border="rgba(255, 0, 128, 0.3)",
    text_primary="#F0E6FF",
    text_secondary="#B388FF",
    accent_primary="#FF0080",
    accent_secondary="#00F0FF",
    accent_warm="#FFE600",
    font_title="PingFang SC Semibold, 32-44px",
    font_subtitle="PingFang SC Medium, 18-24px",
    font_body="PingFang SC Regular, 14-16px",
    card_radius="0px",
    card_gap="16px",
    page_padding="40px",
    edge_style="sharp",
    decoration_style="neon",
    layout_principle="cards",
    title_treatment="gradient",
    visual_elements=["neon_borders", "scan_lines", "glitch_accents"],
)

THEME_REGISTRY: dict[str, DesignToken] = {
    ThemeType.PREMIUM_DARK: PREMIUM_DARK,
    ThemeType.CLEAN_LIGHT: CLEAN_LIGHT,
    ThemeType.WARM_CORPORATE: WARM_CORPORATE,
    ThemeType.TECH_NEON: TECH_NEON,
    ThemeType.NATURE_CALM: NATURE_CALM,
    ThemeType.CREATIVE_BOLD: CREATIVE_BOLD,
    ThemeType.MINIMAL_MONO: MINIMAL_MONO,
    ThemeType.EDITORIAL_BOLD: EDITORIAL_BOLD,
    ThemeType.LUXURY_GOLD: LUXURY_GOLD,
    ThemeType.GRADIENT_MODERN: GRADIENT_MODERN,
    ThemeType.SOFT_PASTEL: SOFT_PASTEL,
    ThemeType.GOVERNMENT_RED: GOVERNMENT_RED,
    ThemeType.CONSULTING_NAVY: CONSULTING_NAVY,
    ThemeType.REAL_ESTATE_LUXURY: REAL_ESTATE_LUXURY,
    ThemeType.MEDICAL_BLUE: MEDICAL_BLUE,
    ThemeType.FOOD_WARMTH: FOOD_WARMTH,
    ThemeType.TRAVEL_VIVID: TRAVEL_VIVID,
    ThemeType.SPORTS_ENERGY: SPORTS_ENERGY,
    ThemeType.NONPROFIT_HOPE: NONPROFIT_HOPE,
    ThemeType.CYBERPUNK_DARK: CYBERPUNK_DARK,
}


# ── 主题画像（ThemeProfile）──────────────────────────────────────
# 描述每个主题的“性格”，用于主题评分引擎进行精确匹配


@dataclass
class ThemeProfile:
    """主题画像 — 描述一个主题的适用场景、调性和受众特征"""
    theme_key: str                               # ThemeType.value 如 "soft_pastel"
    industries: list[str] = field(default_factory=list)      # 行业标签
    tone: list[str] = field(default_factory=list)            # 情感调性
    formality_range: tuple[int, int] = (2, 4)               # 正式程度范围 1=随意 5=极正式
    audience_types: list[str] = field(default_factory=list)  # 受众类型
    age_groups: list[str] = field(default_factory=list)      # 年龄组: children/youth/adults/seniors
    purposes: list[str] = field(default_factory=list)        # 目的: teaching/report/pitch/inspire...
    archetype: str = ""                                        # 风格原型
    keywords: list[str] = field(default_factory=list)        # 中文关键词辅助匹配


THEME_PROFILES: dict[str, ThemeProfile] = {
    "premium_dark": ThemeProfile(
        theme_key="premium_dark",
        industries=["technology", "saas", "ai", "general"],
        tone=["modern", "professional", "sleek"],
        formality_range=(2, 4),
        audience_types=["investors", "tech_professionals", "general"],
        age_groups=["adults"],
        purposes=["pitch", "report", "sharing", "intro"],
        archetype="glassmorphism",
        keywords=["科技", "通用", "暗色", "专业", "现代"],
    ),
    "clean_light": ThemeProfile(
        theme_key="clean_light",
        industries=["education", "business", "general"],
        tone=["clean", "professional", "clear"],
        formality_range=(2, 4),
        audience_types=["students", "colleagues", "general_public"],
        age_groups=["adults", "youth"],
        purposes=["teaching", "report", "sharing"],
        archetype="editorial",
        keywords=["简洁", "明亮", "清晰", "教学", "通用"],
    ),
    "warm_corporate": ThemeProfile(
        theme_key="warm_corporate",
        industries=["business", "finance", "consulting"],
        tone=["warm", "professional", "trustworthy"],
        formality_range=(3, 5),
        audience_types=["colleagues", "managers", "clients"],
        age_groups=["adults"],
        purposes=["report", "pitch", "review"],
        archetype="editorial",
        keywords=["商务", "金融", "汇报", "温暖", "信任"],
    ),
    "tech_neon": ThemeProfile(
        theme_key="tech_neon",
        industries=["technology", "ai", "internet", "gaming"],
        tone=["futuristic", "energetic", "innovative"],
        formality_range=(1, 3),
        audience_types=["developers", "tech_enthusiasts", "young_adults"],
        age_groups=["youth", "adults"],
        purposes=["pitch", "sharing", "demo"],
        archetype="neon_cyber",
        keywords=["科技", "AI", "互联网", "未来", "创新"],
    ),
    "nature_calm": ThemeProfile(
        theme_key="nature_calm",
        industries=["health", "wellness", "sustainability", "education"],
        tone=["calm", "natural", "trustworthy"],
        formality_range=(2, 4),
        audience_types=["general_public", "patients", "students"],
        age_groups=["adults", "seniors"],
        purposes=["teaching", "care", "inspire"],
        archetype="organic_warm",
        keywords=["健康", "自然", "可持续", "医疗", "教育"],
    ),
    "creative_bold": ThemeProfile(
        theme_key="creative_bold",
        industries=["marketing", "design", "advertising", "media"],
        tone=["bold", "creative", "energetic"],
        formality_range=(1, 3),
        audience_types=["creative_professionals", "marketers", "general_public"],
        age_groups=["youth", "adults"],
        purposes=["pitch", "inspire", "demo"],
        archetype="bold_graphic",
        keywords=["创意", "营销", "品牌", "大胆", "设计"],
    ),
    "minimal_mono": ThemeProfile(
        theme_key="minimal_mono",
        industries=["technology", "design", "product"],
        tone=["minimal", "sleek", "sophisticated"],
        formality_range=(2, 4),
        audience_types=["designers", "product_managers", "general_public"],
        age_groups=["adults"],
        purposes=["demo", "sharing", "intro"],
        archetype="minimal_mono",
        keywords=["极简", "产品", "发布", "苹果", "特斯拉"],
    ),
    "editorial_bold": ThemeProfile(
        theme_key="editorial_bold",
        industries=["media", "journalism", "publishing", "design"],
        tone=["bold", "editorial", "intellectual"],
        formality_range=(2, 4),
        audience_types=["readers", "creative_professionals", "general_public"],
        age_groups=["adults"],
        purposes=["sharing", "report", "inspire"],
        archetype="editorial",
        keywords=["杂志", "编辑", "媒体", "出版", "深度"],
    ),
    "luxury_gold": ThemeProfile(
        theme_key="luxury_gold",
        industries=["luxury", "fashion", "jewelry", "premium_services"],
        tone=["luxurious", "elegant", "exclusive"],
        formality_range=(3, 5),
        audience_types=["high_net_worth", "luxury_consumers", "clients"],
        age_groups=["adults", "seniors"],
        purposes=["pitch", "intro", "inspire"],
        archetype="bold_graphic",
        keywords=["奢侈品", "高端", "品牌", "奢华", "尊贵"],
    ),
    "gradient_modern": ThemeProfile(
        theme_key="gradient_modern",
        industries=["saas", "startup", "technology", "fintech"],
        tone=["modern", "friendly", "innovative"],
        formality_range=(1, 3),
        audience_types=["investors", "startup_founders", "early_adopters"],
        age_groups=["youth", "adults"],
        purposes=["pitch", "demo", "intro"],
        archetype="glassmorphism",
        keywords=["SaaS", "创业", "现代", "渐变", "互联网"],
    ),
    "soft_pastel": ThemeProfile(
        theme_key="soft_pastel",
        industries=["education", "children", "health", "parenting"],
        tone=["warm", "playful", "gentle"],
        formality_range=(1, 3),
        audience_types=["students", "parents", "teachers"],
        age_groups=["children", "youth"],
        purposes=["teaching", "inspire", "care"],
        archetype="organic_warm",
        keywords=["教育", "儿童", "柔和", "温暖", "幼儿园", "小学"],
    ),
    "government_red": ThemeProfile(
        theme_key="government_red",
        industries=["government", "politics", "public_sector", "law"],
        tone=["formal", "authoritative", "serious"],
        formality_range=(4, 5),
        audience_types=["government_officials", "public", "colleagues"],
        age_groups=["adults", "seniors"],
        purposes=["report", "review", "sharing"],
        archetype="minimal_mono",
        keywords=["政务", "政府", "官方", "正式", "党建", "红色"],
    ),
    "consulting_navy": ThemeProfile(
        theme_key="consulting_navy",
        industries=["consulting", "strategy", "finance", "analytics"],
        tone=["professional", "analytical", "authoritative"],
        formality_range=(3, 5),
        audience_types=["executives", "managers", "clients"],
        age_groups=["adults"],
        purposes=["report", "pitch", "review"],
        archetype="editorial",
        keywords=["咨询", "战略", "分析", "报告", "绩效"],
    ),
    "real_estate_luxury": ThemeProfile(
        theme_key="real_estate_luxury",
        industries=["real_estate", "architecture", "interior_design", "construction"],
        tone=["luxurious", "sophisticated", "aspirational"],
        formality_range=(3, 5),
        audience_types=["property_buyers", "investors", "high_net_worth"],
        age_groups=["adults", "seniors"],
        purposes=["pitch", "intro", "demo"],
        archetype="bold_graphic",
        keywords=["房地产", "地产", "楼盘", "物业", "建筑"],
    ),
    "medical_blue": ThemeProfile(
        theme_key="medical_blue",
        industries=["medical", "pharmaceutical", "biotech", "healthcare"],
        tone=["professional", "clean", "trustworthy"],
        formality_range=(3, 5),
        audience_types=["medical_professionals", "patients", "investors"],
        age_groups=["adults", "seniors"],
        purposes=["report", "teaching", "pitch"],
        archetype="organic_warm",
        keywords=["医疗", "制药", "生物", "医院", "临床"],
    ),
    "food_warmth": ThemeProfile(
        theme_key="food_warmth",
        industries=["food", "beverage", "hospitality", "agriculture"],
        tone=["warm", "appetizing", "cozy"],
        formality_range=(1, 3),
        audience_types=["food_lovers", "consumers", "business_partners"],
        age_groups=["adults"],
        purposes=["pitch", "intro", "inspire"],
        archetype="organic_warm",
        keywords=["餐饮", "美食", "咖啡", "食品", "烹饪"],
    ),
    "travel_vivid": ThemeProfile(
        theme_key="travel_vivid",
        industries=["tourism", "culture", "hospitality", "media"],
        tone=["vivid", "adventurous", "cultural"],
        formality_range=(1, 3),
        audience_types=["travelers", "culture_enthusiasts", "general_public"],
        age_groups=["youth", "adults"],
        purposes=["inspire", "sharing", "intro"],
        archetype="organic_warm",
        keywords=["旅游", "旅行", "文化", "探索", "风景"],
    ),
    "sports_energy": ThemeProfile(
        theme_key="sports_energy",
        industries=["sports", "gaming", "fitness", "entertainment"],
        tone=["energetic", "dynamic", "competitive"],
        formality_range=(1, 2),
        audience_types=["athletes", "gamers", "young_adults"],
        age_groups=["youth", "adults"],
        purposes=["pitch", "inspire", "demo"],
        archetype="neon_cyber",
        keywords=["体育", "运动", "电竞", "健身", "活力"],
    ),
    "nonprofit_hope": ThemeProfile(
        theme_key="nonprofit_hope",
        industries=["nonprofit", "charity", "social_welfare", "education"],
        tone=["hopeful", "warm", "inspirational"],
        formality_range=(2, 4),
        audience_types=["donors", "volunteers", "general_public", "teachers"],
        age_groups=["adults"],
        purposes=["inspire", "teaching", "care"],
        archetype="organic_warm",
        keywords=["公益", "慈善", "希望", "扶贫", "乡村", "志愿"],
    ),
    "cyberpunk_dark": ThemeProfile(
        theme_key="cyberpunk_dark",
        industries=["gaming", "music", "nightlife", "entertainment"],
        tone=["dark", "edgy", "futuristic"],
        formality_range=(1, 2),
        audience_types=["gamers", "music_lovers", "young_adults"],
        age_groups=["youth", "adults"],
        purposes=["demo", "inspire", "intro"],
        archetype="neon_cyber",
        keywords=["赛博朋克", "游戏", "音乐", "夜生活", "暗黑"],
    ),
}


def _is_dark_background(background: str) -> bool:
    """粗略判断背景是否为暗色"""
    bg = background.lower()
    if any(c in bg for c in ["#0", "#1", "#2", "rgb(1", "rgb(2", "linear-gradient(135deg, #0", "#0d", "#0b", "#0f", "#0c", "#12", "#1b"]):
        return True
    if any(c in bg for c in ["#ff", "#fe", "#fd", "#fa", "#f8", "#f5", "#f0", "#fff"]):
        return False
    return "dark" in bg or "black" in bg or "#0" in bg[:3]


def derive_from_archetype(token: DesignToken) -> DesignToken:
    """从风格原型派生所有细粒度维度。

    规则：如果主题手动设置了某字段（不是默认值），保留手动值；
    否则从原型预设中填充。
    """
    archetype_val = token.archetype
    preset = ARCHETYPE_PRESETS.get(archetype_val)
    if not preset:
        logger.warning(f"未知风格原型: {archetype_val}，跳过派生")
        return token

    # 原型字段列表（从原型派生的字段）
    _archetype_fields = [
        "edge_style", "decoration_style", "layout_principle", "title_treatment",
        "visual_elements", "shadow_level", "line_height_title", "line_height_body",
        "letter_spacing_title", "letter_spacing_body", "texture_style",
        "texture_opacity", "chart_palette_style", "backdrop_filter",
        "use_gradient_text", "content_density",
    ]

    data = token.model_dump()
    set_fields = token.model_fields_set  # Pydantic 精确追踪的显式设置字段集

    for field in _archetype_fields:
        if field in preset and field not in set_fields:
            data[field] = preset[field]

    return DesignToken(**data)


def validate_token_compatibility(token: DesignToken) -> list[str]:
    """验证维度组合合法性，返回警告列表。

    不阻止生成，仅记录警告，帮助开发者发现潜在问题。
    """
    warnings = []

    # 检查 edge_style × decoration_style
    pair = (token.edge_style, token.decoration_style)
    if pair in _COMPATIBILITY and not _COMPATIBILITY[pair]:
        warnings.append(
            f"[边缘×装饰] {token.edge_style} + {token.decoration_style} "
            f"是不推荐的组合，可能产生视觉冲突"
        )

    # 检查 texture_style × decoration_style
    tex_pair = (token.texture_style, token.decoration_style)
    if tex_pair in _TEXTURE_COMPAT and not _TEXTURE_COMPAT[tex_pair]:
        warnings.append(
            f"[纹理×装饰] {token.texture_style} + {token.decoration_style} "
            f"是不推荐的组合"
        )

    # 检查极简风格不应有重阴影
    if token.decoration_style == "none" and token.shadow_level == "dramatic":
        warnings.append("[极简×阴影] 极简装饰风格不应搭配戏剧性阴影")

    # 检查极简风格不应有纹理
    if token.decoration_style == "none" and token.texture_style != "none":
        warnings.append("[极简×纹理] 极简装饰风格不应搭配纹理")

    for w in warnings:
        logger.warning(f"主题 {token.theme_name}: {w}")

    return warnings


def get_theme(theme_type: ThemeType) -> DesignToken:
    """获取主题，自动应用风格原型派生和兼容性验证"""
    token = THEME_REGISTRY[theme_type]
    token = derive_from_archetype(token)
    warnings = validate_token_compatibility(token)
    if warnings:
        logger.warning(f"主题 {token.theme_name} 有 {len(warnings)} 个兼容性警告")
    return token
