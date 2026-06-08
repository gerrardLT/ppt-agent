"""CSS 动画工具库 — 为幻灯片 HTML 注入逐步揭示动画"""

import re

# ============================================================
# 动画 CSS 定义
# ============================================================

ANIMATION_CSS = """
/* === 幻灯片动画系统 === */

/* 基础关键帧 */
@keyframes fadeIn {
  from { opacity: 0 }
  to { opacity: 1 }
}

@keyframes slideUp {
  from { opacity: 0; transform: translateY(30px) }
  to { opacity: 1; transform: translateY(0) }
}

@keyframes slideLeft {
  from { opacity: 0; transform: translateX(-30px) }
  to { opacity: 1; transform: translateX(0) }
}

@keyframes slideRight {
  from { opacity: 0; transform: translateX(30px) }
  to { opacity: 1; transform: translateX(0) }
}

@keyframes scaleIn {
  from { opacity: 0; transform: scale(0.9) }
  to { opacity: 1; transform: scale(1) }
}

@keyframes rotateIn {
  from { opacity: 0; transform: rotate(-5deg) scale(0.95) }
  to { opacity: 1; transform: rotate(0) scale(1) }
}

/* 动画类 — 可叠加使用 */
.anim-fade { animation: fadeIn 0.6s ease-out both }
.anim-slide-up { animation: slideUp 0.6s ease-out both }
.anim-slide-left { animation: slideLeft 0.6s ease-out both }
.anim-slide-right { animation: slideRight 0.6s ease-out both }
.anim-scale { animation: scaleIn 0.5s ease-out both }
.anim-rotate { animation: rotateIn 0.6s ease-out both }

/* 延迟阶梯 — 逐步揭示效果 */
.anim-d1 { animation-delay: 0.15s }
.anim-d2 { animation-delay: 0.3s }
.anim-d3 { animation-delay: 0.45s }
.anim-d4 { animation-delay: 0.6s }
.anim-d5 { animation-delay: 0.75s }
.anim-d6 { animation-delay: 0.9s }
.anim-d7 { animation-delay: 1.05s }
.anim-d8 { animation-delay: 1.2s }
.anim-d9 { animation-delay: 1.35s }
.anim-d10 { animation-delay: 1.5s }
.anim-d11 { animation-delay: 1.65s }
.anim-d12 { animation-delay: 1.8s }

/* 特殊效果 */
.anim-slow { animation-duration: 1.2s }
.anim-fast { animation-duration: 0.3s }

/* 减少动画偏好 */
@media (prefers-reduced-motion: reduce) {
  .anim-fade, .anim-slide-up, .anim-slide-left,
  .anim-slide-right, .anim-scale, .anim-rotate {
    animation: none !important;
    opacity: 1 !important;
    transform: none !important;
  }
}
"""


def inject_animation_css(html: str) -> str:
    """将动画 CSS 注入到 HTML 文档的 <style> 标签中

    支持两种情况:
    1. 已有 <style> 标签 — 追加到末尾
    2. 无 <style> 标签 — 在 <head> 后插入新 <style>

    Args:
        html: 完整的 HTML 文档字符串

    Returns:
        注入动画 CSS 后的 HTML
    """
    if not html or ANIMATION_CSS not in html:
        # 检查是否已有 <style> 标签
        style_match = re.search(r'</style>\s*</head>', html, re.IGNORECASE)
        if style_match:
            # 在最后一个 </style> 前追加动画 CSS
            return html.replace(
                style_match.group(0),
                f'{ANIMATION_CSS}</style>\n</head>'
            )
        else:
            # 在 <head> 后插入新的 <style> 块
            head_match = re.search(r'<head[^>]*>', html, re.IGNORECASE)
            if head_match:
                insert_pos = head_match.end()
                return (
                    html[:insert_pos]
                    + f'\n<style>{ANIMATION_CSS}</style>'
                    + html[insert_pos:]
                )

    return html


def has_animation_classes(html: str) -> bool:
    """检查 HTML 中是否包含动画类（anim-* 前缀）"""
    return bool(re.search(r'class="[^"]*anim-', html))
