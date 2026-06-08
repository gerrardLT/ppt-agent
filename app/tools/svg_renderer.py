"""
SVG渲染工具
SVG验证、后处理、设计Token注入
"""
import re
import logging
from typing import Optional
from dataclasses import dataclass

from app.models.design_tokens import DesignToken, PREMIUM_DARK

logger = logging.getLogger(__name__)


@dataclass
class SVGValidationResult:
    """SVG验证结果"""
    valid: bool
    errors: list[str]
    warnings: list[str]
    fixed_svg: Optional[str] = None  # 修复后的SVG


class SVGRenderer:
    """SVG渲染与验证工具"""

    REQUIRED_VIEWBOX = "0 0 1280 720"
    SVG_NAMESPACE = "http://www.w3.org/2000/svg"

    def validate(self, svg_content: str) -> SVGValidationResult:
        """
        验证SVG内容

        检查：
        1. viewBox 必须是 0 0 1280 720
        2. 有正确的 xmlns
        3. 基本结构完整
        """
        errors = []
        warnings = []

        if not svg_content or not svg_content.strip():
            return SVGValidationResult(valid=False, errors=["SVG内容为空"], warnings=[])

        # 检查是否包含 <svg> 标签
        if "<svg" not in svg_content:
            errors.append("缺少 <svg> 标签")
            return SVGValidationResult(valid=False, errors=errors, warnings=warnings)

        # 检查闭合标签
        if "</svg>" not in svg_content:
            errors.append("缺少 </svg> 闭合标签")

        # 检查 viewBox
        viewbox_match = re.search(r'viewBox\s*=\s*["\']([^"\']+)["\']', svg_content)
        if not viewbox_match:
            errors.append("缺少 viewBox 属性")
        elif viewbox_match.group(1) != self.REQUIRED_VIEWBOX:
            warnings.append(
                f"viewBox 应为 '{self.REQUIRED_VIEWBOX}'，"
                f"实际为 '{viewbox_match.group(1)}'"
            )

        # 检查 xmlns
        if 'xmlns="http://www.w3.org/2000/svg"' not in svg_content:
            if "xmlns" not in svg_content:
                warnings.append("缺少 xmlns 命名空间声明")

        valid = len(errors) == 0

        # 尝试修复
        fixed_svg = None
        if warnings and not errors:
            fixed_svg = self._auto_fix(svg_content)

        return SVGValidationResult(
            valid=valid,
            errors=errors,
            warnings=warnings,
            fixed_svg=fixed_svg,
        )

    def _auto_fix(self, svg_content: str) -> str:
        """自动修复常见问题"""
        fixed = svg_content

        # 修复 viewBox
        viewbox_match = re.search(r'viewBox\s*=\s*["\']([^"\']+)["\']', fixed)
        if viewbox_match and viewbox_match.group(1) != self.REQUIRED_VIEWBOX:
            fixed = fixed.replace(
                f'viewBox="{viewbox_match.group(1)}"',
                f'viewBox="{self.REQUIRED_VIEWBOX}"'
            )
        elif not viewbox_match:
            # 在 <svg 标签中添加 viewBox
            fixed = fixed.replace("<svg", f'<svg viewBox="{self.REQUIRED_VIEWBOX}"', 1)

        # 添加 xmlns
        if 'xmlns=' not in fixed:
            fixed = fixed.replace("<svg", f'<svg xmlns="{self.SVG_NAMESPACE}"', 1)

        return fixed

    def inject_design_token(self, svg_content: str, token: DesignToken) -> str:
        """
        注入设计Token到SVG

        替换占位符变量为实际的设计值
        """
        replacements = {
            "background": token.background,
            "card_fill": token.card_fill,
            "card_border": token.card_border,
            "text_primary": token.text_primary,
            "text_secondary": token.text_secondary,
            "accent_primary": token.accent_primary,
            "accent_secondary": token.accent_secondary,
            "accent_warm": token.accent_warm,
            "card_radius": token.card_radius,
            "card_gap": token.card_gap,
            "page_padding": token.page_padding,
        }

        result = svg_content
        for placeholder, value in replacements.items():
            result = result.replace(placeholder, value)

        return result

    def generate_base_template(self, token: DesignToken) -> str:
        """生成基础SVG模板（带设计Token）"""
        # 处理背景：可能是渐变或纯色
        bg = token.background
        if "linear-gradient" in bg:
            # 提取渐变色
            colors = re.findall(r'#[0-9A-Fa-f]{6}', bg)
            bg_style = f"""
    <defs>
        <linearGradient id="bg-gradient" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" style="stop-color:{colors[0] if colors else '#0B1120'}"/>
            <stop offset="100%" style="stop-color:{colors[1] if len(colors) > 1 else '#0F172A'}"/>
        </linearGradient>
    </defs>
    <rect width="1280" height="720" fill="url(#bg-gradient)"/>"""
        else:
            bg_style = f'    <rect width="1280" height="720" fill="{bg}"/>'

        template = f'''<svg xmlns="{self.SVG_NAMESPACE}" viewBox="{self.REQUIRED_VIEWBOX}" width="100%" height="100%" style="font-family: 'PingFang SC', 'Microsoft YaHei', system-ui, -apple-system, sans-serif;">
{bg_style}

    <!-- Content Area -->

</svg>'''

        return template

    def post_process(self, svg_content: str) -> str:
        """
        SVG后处理：修复常见AI生成错误
        """
        result = svg_content

        # 1. 修复未闭合的标签
        # 自闭合标签修复
        self_closing_tags = ["rect", "circle", "ellipse", "line", "path", "image", "use"]
        for tag in self_closing_tags:
            # 找到没有闭合的标签
            pattern = rf'(<{tag}\b[^>]*[^/])>'
            result = re.sub(pattern, rf'\1/>', result)

        # 2. 修复常见的属性错误
        # 移除无效的 style 属性值
        result = re.sub(r'style\s*=\s*""', '', result)

        # 3. 确保有闭合标签
        if "</svg>" not in result and "<svg" in result:
            result += "\n</svg>"

        return result
