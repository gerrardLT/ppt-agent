"""
Theme Matcher — 精确主题评分引擎 + 自适应覆写引擎

三步流程：
1. 从 Intent 结果中提取 doc_attributes（LLM 分析，不选主题）
2. 对 20 个主题逐一评分排序（确定性算法，不依赖 LLM）
3. 基于属性差异微调主题参数（自适应覆写）
"""
import logging
from dataclasses import dataclass, field
from typing import Optional

from app.models.design_tokens import (
    DesignToken,
    ThemeProfile,
    ThemeType,
    THEME_PROFILES,
    get_theme,
)

logger = logging.getLogger(__name__)

# ── 评分权重配置 ─────────────────────────────────────────────
_WEIGHT_INDUSTRY = 0.35
_WEIGHT_TONE = 0.25
_WEIGHT_FORMALITY = 0.20
_WEIGHT_AUDIENCE = 0.10
_WEIGHT_PURPOSE = 0.10

# 如果 Top-1 和 Top-2 得分差距低于此阈值，记录 secondary_theme
_SECONDARY_THRESHOLD = 1.5


@dataclass
class ThemeMatchResult:
    """主题匹配结果"""
    primary_theme: str          # 得分最高的主题 key
    secondary_theme: str = ""   # 第二高分的主题 key（差距 < 阈值时填充）
    match_score: float = 0.0    # 最高得分
    confidence: str = "medium"  # high / medium / low
    reasoning: str = ""         # 选择理由
    scores: dict[str, float] = field(default_factory=dict)  # 所有主题得分


# ── 评分引擎 ─────────────────────────────────────────────────

def match_theme(doc_attributes: dict) -> ThemeMatchResult:
    """
    根据文档属性对 20 个主题进行多维评分，返回最佳匹配。

    doc_attributes 结构:
    {
        "industries": ["education", "government"],
        "tone": ["warm", "formal"],
        "formality_level": 3,
        "audience_type": "teachers",
        "age_group": "adults",
        "purpose": "teaching",
        "explicit_style": null
    }
    """
    doc_industries = set(doc_attributes.get("industries", []))
    doc_tone = set(doc_attributes.get("tone", []))
    doc_formality = doc_attributes.get("formality_level", 3)
    doc_audience = doc_attributes.get("audience_type", "")
    doc_age_group = doc_attributes.get("age_group", "")
    doc_purpose = doc_attributes.get("purpose", "")
    explicit_style = doc_attributes.get("explicit_style")

    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}

    for theme_key, profile in THEME_PROFILES.items():
        reason_parts: list[str] = []
        score = 0.0

        # ── 1. 行业匹配 (35%) ──
        industry_set = set(profile.industries)
        if doc_industries:
            industry_overlap = doc_industries & industry_set
            industry_score = (len(industry_overlap) / len(doc_industries)) * 10
            if industry_overlap:
                reason_parts.append(f"行业命中{industry_overlap}")
        else:
            # 文档无行业信息时，通用主题得满分
            industry_score = 10.0 if "general" in industry_set else 3.0
        score += industry_score * _WEIGHT_INDUSTRY

        # ── 2. 调性匹配 (25%) ──
        tone_set = set(profile.tone)
        if doc_tone:
            tone_overlap = doc_tone & tone_set
            tone_score = (len(tone_overlap) / len(doc_tone)) * 10
            if tone_overlap:
                reason_parts.append(f"调性命中{tone_overlap}")
        else:
            tone_score = 5.0  # 无调性信息时给中间分
        score += tone_score * _WEIGHT_TONE

        # ── 3. 正式度匹配 (20%) ──
        formality_mid = (profile.formality_range[0] + profile.formality_range[1]) / 2
        formality_diff = abs(doc_formality - formality_mid)
        formality_score = max(0, 10 - formality_diff * 3)
        if formality_diff < 0.5:
            reason_parts.append(f"正式度完美匹配")
        elif formality_diff <= 1.0:
            reason_parts.append(f"正式度接近")
        score += formality_score * _WEIGHT_FORMALITY

        # ── 4. 受众匹配 (10%) ──
        audience_set = set(profile.audience_types)
        if doc_audience and doc_audience in audience_set:
            audience_score = 10.0
            reason_parts.append(f"受众匹配:{doc_audience}")
        elif doc_audience:
            # 部分匹配：如 teachers 在 students/parents/teachers 中
            audience_score = 5.0 if any(
                doc_audience in a or a in doc_audience
                for a in audience_set
            ) else 0.0
        else:
            audience_score = 5.0
        score += audience_score * _WEIGHT_AUDIENCE

        # ── 5. 目的匹配 (10%) ──
        purpose_set = set(profile.purposes)
        if doc_purpose and doc_purpose in purpose_set:
            purpose_score = 10.0
            reason_parts.append(f"目的匹配:{doc_purpose}")
        elif doc_purpose:
            purpose_score = 0.0
        else:
            purpose_score = 5.0
        score += purpose_score * _WEIGHT_PURPOSE

        # ── 6. 年龄组加分（额外维度，非加权） ──
        if doc_age_group and doc_age_group in profile.age_groups:
            score += 0.5  # 微额加分

        # ── 7. explicit_style 精确匹配加分 ──
        if explicit_style and explicit_style == theme_key:
            score += 3.0  # 用户显式指定时大幅加分
            reason_parts.append("用户显式指定")

        scores[theme_key] = round(score, 2)
        reasons[theme_key] = reason_parts

    # ── 排序并选出 Top 2 ──
    sorted_themes = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    top1_key, top1_score = sorted_themes[0]
    top2_key, top2_score = sorted_themes[1] if len(sorted_themes) > 1 else ("", 0)

    # 确定 secondary_theme
    secondary = ""
    if top2_key and (top1_score - top2_score) < _SECONDARY_THRESHOLD:
        secondary = top2_key

    # 确定 confidence
    if top1_score >= 6.0 and (top1_score - top2_score) >= 2.0:
        confidence = "high"
    elif top1_score >= 4.0:
        confidence = "medium"
    else:
        confidence = "low"

    # 构建 reasoning
    top1_reasons = reasons.get(top1_key, [])
    reasoning = f"Top1: {top1_key}({top1_score:.1f}分) — {', '.join(top1_reasons) if top1_reasons else '综合最优'}"
    if secondary:
        top2_reasons = reasons.get(top2_key, [])
        reasoning += f"\nTop2: {top2_key}({top2_score:.1f}分) — {', '.join(top2_reasons) if top2_reasons else '次优'}"

    result = ThemeMatchResult(
        primary_theme=top1_key,
        secondary_theme=secondary,
        match_score=top1_score,
        confidence=confidence,
        reasoning=reasoning,
        scores=scores,
    )

    logger.info(f"[主题匹配] {result.reasoning}")
    if secondary:
        logger.info(f"[主题匹配] 检测到次要主题: {secondary}，将用于自适应覆写")

    return result


# ── 自适应覆写引擎 ─────────────────────────────────────────────

def apply_adaptive_overrides(
    token: DesignToken,
    doc_attrs: dict,
    match: ThemeMatchResult,
) -> DesignToken:
    """
    根据文档属性与主题的偏差，微调 DesignToken 字段。

    原则：只覆写「偏差明显」的维度，保持主题主体不变。
    """
    data = token.model_dump()
    profile = THEME_PROFILES.get(match.primary_theme)
    doc_formality = doc_attrs.get("formality_level", 3)
    doc_age_group = doc_attrs.get("age_group", "")
    doc_purpose = doc_attrs.get("purpose", "")

    overrides_applied: list[str] = []

    # ── 0. explicit_style 前置处理：覆写 archetype 并重新派生 ──
    # 必须在自适应覆写之前执行，因为 derive_from_archetype 依赖 model_fields_set
    # 而 DesignToken(**data) 会将所有字段标记为显式设置
    explicit_style = doc_attrs.get("explicit_style")
    if explicit_style and explicit_style in THEME_PROFILES:
        target_profile = THEME_PROFILES[explicit_style]
        data["archetype"] = target_profile.archetype
        overrides_applied.append(f"explicit_style: archetype → {target_profile.archetype}")
        # 移除原型派生字段，让 derive_from_archetype 从新原型重新填充
        _archetype_fields = [
            "edge_style", "decoration_style", "layout_principle", "title_treatment",
            "visual_elements", "shadow_level", "line_height_title", "line_height_body",
            "letter_spacing_title", "letter_spacing_body", "texture_style",
            "texture_opacity", "chart_palette_style", "backdrop_filter",
            "use_gradient_text", "content_density",
        ]
        for field in _archetype_fields:
            data.pop(field, None)
        # 重建 token（仅含非原型字段） → derive 从新原型填充 → dump 完整数据
        tmp_token = DesignToken(**data)
        from app.models.design_tokens import derive_from_archetype
        tmp_token = derive_from_archetype(tmp_token)
        data = tmp_token.model_dump()

    # ── 1. 正式度偏差覆写 ──
    if profile:
        formality_mid = (profile.formality_range[0] + profile.formality_range[1]) / 2
        formality_gap = doc_formality - formality_mid

        if formality_gap >= 1.5:
            # 文档比主题默认更正式 → 锐化边缘，增强阴影
            data["edge_style"] = "sharp"
            if data.get("shadow_level") in ("none", "subtle"):
                data["shadow_level"] = "elevated"
            data["title_treatment"] = "highlight_bar"
            overrides_applied.append("formality↑: sharp edges, elevated shadow, highlight_bar title")

        elif formality_gap <= -1.5:
            # 文档比主题默认更随意 → 圆化边缘，降低密度
            data["edge_style"] = "rounded"
            data["content_density"] = "spacious"
            data["shadow_level"] = "subtle"
            overrides_applied.append("formality↓: rounded edges, spacious density, subtle shadow")

    # ── 2. 年龄组覆写 ──
    if doc_age_group == "children":
        data["chart_palette_style"] = "pastel"
        # 增加趣味性装饰
        current_elements = data.get("visual_elements", [])
        if "playful_dots" not in current_elements and "soft_bubbles" not in current_elements:
            current_elements.append("playful_dots")
            data["visual_elements"] = current_elements
        data["content_density"] = "spacious"
        overrides_applied.append("age=children: pastel charts, playful decorations, spacious")

    elif doc_age_group == "seniors":
        # 老年人：增大字号暗示（通过行高）
        data["line_height_body"] = max(data.get("line_height_body", 1.5), 1.7)
        data["line_height_title"] = max(data.get("line_height_title", 1.1), 1.3)
        overrides_applied.append("age=seniors: increased line height for readability")

    # ── 3. 目的覆写 ──
    if doc_purpose == "care":
        # 关怀/育人目的 → 增加温暖感
        data["content_density"] = "spacious"
        if data.get("texture_style") == "none":
            data["texture_style"] = "noise"
            data["texture_opacity"] = 0.02
        overrides_applied.append("purpose=care: spacious layout, subtle texture")

    # ── 4. Secondary Theme 借维度覆写 ──
    if match.secondary_theme:
        secondary_profile = THEME_PROFILES.get(match.secondary_theme)
        if secondary_profile and profile:
            # 如果 secondary 比 primary 更正式，借用 title_treatment
            sec_formality_mid = (secondary_profile.formality_range[0] + secondary_profile.formality_range[1]) / 2
            pri_formality_mid = (profile.formality_range[0] + profile.formality_range[1]) / 2

            if sec_formality_mid > pri_formality_mid + 1.0:
                # secondary 更正式 → 借用 highlight_bar 标题处理
                data["title_treatment"] = "highlight_bar"
                overrides_applied.append(
                    f"secondary({match.secondary_theme}): borrowed highlight_bar title"
                )

            # 如果 secondary 的调性更 warm/hopeful → 借用 chart_palette
            sec_warm_tones = {"warm", "hopeful", "inspirational", "gentle"}
            if set(secondary_profile.tone) & sec_warm_tones and not (set(profile.tone) & sec_warm_tones):
                data["chart_palette_style"] = "pastel"
                overrides_applied.append(
                    f"secondary({match.secondary_theme}): borrowed pastel chart palette"
                )

    # ── 5. 重新构建 DesignToken ──
    new_token = DesignToken(**data)

    if overrides_applied:
        logger.info(f"[自适应覆写] {token.theme_name}: {'; '.join(overrides_applied)}")
    else:
        logger.info(f"[自适应覆写] {token.theme_name}: 无覆写，使用主题默认值")

    return new_token


# ── 便捷入口 ────────────────────────────────────────────────

def resolve_theme(doc_attributes: dict) -> DesignToken:
    """
    一步到位：从文档属性到最终 DesignToken。

    流程：评分 → 获取基础主题 → 自适应覆写 → 返回最终 token。
    """
    if not doc_attributes:
        logger.info("[resolve_theme] 无 doc_attributes，使用默认 premium_dark")
        return get_theme(ThemeType.PREMIUM_DARK)

    # Step 1: 评分匹配
    match = match_theme(doc_attributes)

    # Step 2: 获取基础主题（已通过 get_theme 应用原型派生 + 兼容性验证）
    try:
        theme_type = ThemeType(match.primary_theme)
    except ValueError:
        logger.warning(f"无效的主题值: {match.primary_theme!r}，回退到 premium_dark")
        theme_type = ThemeType.PREMIUM_DARK
    token = get_theme(theme_type)

    # Step 3: 自适应覆写
    token = apply_adaptive_overrides(token, doc_attributes, match)

    logger.info(
        f"[resolve_theme] 最终主题: {token.theme_name} | "
        f"archetype={token.archetype} | confidence={match.confidence}"
    )

    return token
