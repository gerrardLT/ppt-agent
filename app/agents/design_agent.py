"""
Design Agent - HTML+Playwright 幻灯片生成
使用 HTML+CSS 布局，Playwright 渲染为 PNG (1280x720)
彻底解决 SVG 直出的空页面问题
"""
import os
import re
import json
import hashlib
import asyncio
import logging
from typing import Any, Optional
from pathlib import Path

from app.agents.base_agent import BaseAgent
from app.tools.llm import LLMResponse
from app.tools.asset_search import AssetSearchClient
from app.tools.animation import inject_animation_css
from app.models.state import Phase
from app.models.design_tokens import DesignToken, get_theme, ThemeType, PREMIUM_DARK
from app.models.schemas import PPTOutline, PPTPage, VisualAsset, AssetType
from prompts.design import DESIGN_SYSTEM_PROMPT, DESIGN_PAGE_TEMPLATE, FALLBACK_HTML_TEMPLATE

logger = logging.getLogger(__name__)


class DesignAgent(BaseAgent):
    def __init__(self, theme: ThemeType = ThemeType.PREMIUM_DARK, **kwargs):
        super().__init__(phase=Phase.DESIGN, **kwargs)
        self.theme = get_theme(theme)
        self.theme_type = theme.value  # 存储主题字符串值，供配图风格适配使用
        self.asset_client = AssetSearchClient()

    def _build_decoration_guide(self) -> str:
        """根据主题的 decoration_style 生成具体的装饰元素指南"""
        style = getattr(self.theme, 'decoration_style', 'shapes')
        elements = getattr(self.theme, 'visual_elements', [])
        
        guides = {
            'shapes': '使用几何形状作为装饰元素：圆形、矩形、三角形等，放置在页面角落或边缘作为视觉锚点',
            'lines': '使用线条装饰：水平分割线、垂直线条、对角线等，用强调色或次要色',
            'dots': '使用圆点装饰：小圆点阵列、散点分布、点状分割线',
            'gradient_orbs': '使用渐变光球/光晕装饰：大面积径向渐变、模糊光斑，放置在页面边缘或背景中',
            'neon': '使用霓虹发光装饰：border + box-shadow glow、扫描线纹理、发光边缘效果',
            'none': '极简风格，不使用装饰元素，依靠留白、字体大小和颜色对比形成层次',
        }
        
        guide = guides.get(style, guides['shapes'])
        
        if elements:
            elem_desc = '、'.join(elements)
            guide += f'\n推荐装饰元素: {elem_desc}'
        
        return guide

    def _build_shadow_instruction(self) -> str:
        """根据 shadow_level 生成 CSS 阴影指令"""
        level = getattr(self.theme, 'shadow_level', 'subtle')
        instructions = {
            'none': '不使用 box-shadow，保持平面化设计',
            'subtle': '微阴影: box-shadow: 0 1px 3px rgba(0,0,0,0.08)，仅用于卡片容器，营造轻微层次',
            'elevated': '抬升阴影: box-shadow: 0 4px 12px rgba(0,0,0,0.12), 0 1px 3px rgba(0,0,0,0.06)，用于主要卡片，营造明显层次感',
            'dramatic': '戏剧性阴影: box-shadow: 0 20px 40px rgba(0,0,0,0.2), 0 8px 16px rgba(0,0,0,0.1)，用于强调重要元素，营造强烈深度',
        }
        return instructions.get(level, instructions['subtle'])

    def _build_texture_instruction(self) -> str:
        """根据 texture_style 生成纹理背景指令"""
        style = getattr(self.theme, 'texture_style', 'none')
        opacity = getattr(self.theme, 'texture_opacity', 0.0)
        if style == 'none' or opacity == 0:
            return '不使用背景纹理，保持纯色或渐变背景'
        instructions = {
            'noise': f'噪点纹理: 在背景上叠加 opacity:{opacity} 的 SVG 噪点图案，增加质感',
            'grain': f'颗粒纹理: 在背景上叠加 opacity:{opacity} 的颗粒图案，模拟纸张质感',
            'pattern': f'几何图案: 在背景上叠加 opacity:{opacity} 的几何图案（点阵/网格/斜线）',
            'dot_grid': f'点阵图案: 在背景上叠加 opacity:{opacity} 的均匀圆点网格',
        }
        return instructions.get(style, '不使用背景纹理')

    def _build_density_instruction(self) -> str:
        """根据 content_density 生成信息密度指令"""
        density = getattr(self.theme, 'content_density', 'balanced')
        instructions = {
            'compact': '紧凑密度: 每页 8-12 个内容块，元素间距 12-16px，信息密集，适合数据页',
            'balanced': '平衡密度: 每页 5-8 个内容块，元素间距 20px，信息适中',
            'spacious': '宽松密度: 每页不超过 5 个内容块，大面积留白，元素间距 24-32px，营造呼吸感',
        }
        return instructions.get(density, instructions['balanced'])

    def _build_backdrop_filter_instruction(self) -> str:
        """根据 backdrop_filter 生成毛玻璃指令"""
        bf = getattr(self.theme, 'backdrop_filter', '')
        if bf:
            return f'可使用 backdrop-filter: {bf} 创建毛玻璃效果，用于卡片或覆盖层，背景: {self.theme.card_fill}; backdrop-filter: {bf};'
        return '不使用 backdrop-filter 毛玻璃效果'

    def _build_gradient_text_instruction(self) -> str:
        """根据 use_gradient_text 生成渐变文字指令"""
        if getattr(self.theme, 'use_gradient_text', False):
            return f'封面和大标题可使用渐变文字: background: linear-gradient(135deg, {self.theme.accent_primary}, {self.theme.accent_secondary}); -webkit-background-clip: text; -webkit-text-fill-color: transparent;'
        return '不使用渐变文字效果，保持纯色文字'

    def _build_chart_palette_instruction(self) -> str:
        """根据 chart_palette_style 生成图表配色指令"""
        style = getattr(self.theme, 'chart_palette_style', 'vibrant')
        instructions = {
            'muted': '柔和配色: 图表使用低饱和度色彩，如 #94A3B8, #CBD5E1, #A78BFA，适合正式报告',
            'vibrant': '鲜艳配色: 图表使用高饱和度色彩，如强调色1、强调色2、暖色，适合科技/创业主题',
            'pastel': '粉彩配色: 图表使用柔和粉彩色，如 #FCA5A5, #A78BFA, #6EE7B7，适合教育/健康主题',
            'mono': '单色配色: 图表使用强调色的不同深度，如 #1E293B, #475569, #94A3B8，适合极简/编辑风',
        }
        return instructions.get(style, instructions['vibrant'])

    def _build_all_new_params(self) -> dict:
        """构建所有新维度的 prompt 参数字典"""
        return {
            'shadow_instruction': self._build_shadow_instruction(),
            'line_height_title': getattr(self.theme, 'line_height_title', 1.1),
            'line_height_body': getattr(self.theme, 'line_height_body', 1.5),
            'letter_spacing_title': getattr(self.theme, 'letter_spacing_title', '0'),
            'letter_spacing_body': getattr(self.theme, 'letter_spacing_body', '0'),
            'texture_instruction': self._build_texture_instruction(),
            'density_instruction': self._build_density_instruction(),
            'backdrop_filter_instruction': self._build_backdrop_filter_instruction(),
            'gradient_text_instruction': self._build_gradient_text_instruction(),
            'chart_palette_instruction': self._build_chart_palette_instruction(),
        }

    def build_system_prompt(self, context: dict) -> str:
        available_images = context.get("_available_images_text", "无可用图片")
        base = DESIGN_SYSTEM_PROMPT.format(
            theme_name=self.theme.theme_name,
            background=self.theme.background,
            card_fill=self.theme.card_fill,
            card_border=self.theme.card_border,
            text_primary=self.theme.text_primary,
            text_secondary=self.theme.text_secondary,
            accent_primary=self.theme.accent_primary,
            accent_secondary=self.theme.accent_secondary,
            card_radius=self.theme.card_radius,
            page_padding=self.theme.page_padding,
            available_images=available_images,
            edge_style=getattr(self.theme, 'edge_style', 'rounded'),
            decoration_style=getattr(self.theme, 'decoration_style', 'shapes'),
            decoration_guide=self._build_decoration_guide(),
            layout_principle=getattr(self.theme, 'layout_principle', 'cards'),
            title_treatment=getattr(self.theme, 'title_treatment', 'standard'),
            **self._build_all_new_params(),
        )
        ctx_prefix = getattr(self, "_ctx_prefix", "")
        return f"{ctx_prefix}\n\n{base}" if ctx_prefix else base

    def build_user_prompt(self, context: dict) -> str:
        return ""

    @staticmethod
    def _find_best_research(page_title: str, entries: list[tuple[str, list[str]]], threshold: float = 0.3) -> list[str]:
        """模糊匹配：根据页面标题查找最相关的研究数据点

        使用字符级重叠率（Jaccard相似度）匹配，超过阈值则返回对应的数据点。
        """
        if not page_title or not entries:
            return []

        page_chars = set(page_title.replace(" ", "").replace("\n", ""))
        best_score = 0.0
        best_points: list[str] = []

        for research_title, data_points in entries:
            research_chars = set(research_title.replace(" ", "").replace("\n", ""))
            if not research_chars:
                continue
            intersection = page_chars & research_chars
            union = page_chars | research_chars
            score = len(intersection) / len(union) if union else 0
            if score > best_score:
                best_score = score
                best_points = data_points

        return best_points if best_score >= threshold else []

    async def run(self, context: dict) -> list[str]:
        """覆盖 run 方法: 资源获取 → HTML生成 → Playwright渲染 → PNG列表

        支持定向重做：如果 context 中包含 redo_pages，只重新生成指定页面
        """
        self._ctx_prefix = context.get("_context_prefix", "")
        outline = context.get("outline")
        planning = context.get("planning", {})
        project_id = context.get("_project_id", "default")
        self._brand_logo_data_uri = context.get("_brand_logo_data_uri", "")
        self._brand_name = context.get("_brand_name", "")

        # 构建研究数据查找表：title → data_points，用于 Design 生成时注入真实数据
        self._research_entries: list[tuple[str, list[str]]] = []
        for r in context.get("research_data", []):
            if isinstance(r, dict):
                t = r.get("page_title", "")
                dps = r.get("data_points", [])
            else:
                t = getattr(r, "page_title", "")
                dps = getattr(r, "data_points", []) or []
            if t:
                self._research_entries.append((t, dps or []))

        # 检查是否为定向重做模式
        redo_pages = context.get("redo_pages", [])
        qa_feedback = context.get("qa_feedback", {})

        all_pages = self._extract_all_pages(outline)
        total = len(all_pages)

        if redo_pages:
            logger.info(f"Design Agent 定向重做模式: 重做页面 {redo_pages}, QA反馈: {qa_feedback}")

        await self.progress.emit_progress(
            f"Design Agent 开始: " + (
                f"重做 {len(redo_pages)} 页" if redo_pages
                else f"获取视觉资源 + 生成 {total} 页HTML + Playwright渲染"
            ),
            phase=self.phase.value,
            progress=0.0,
        )

        try:
            # Step 1: 获取视觉资源
            page_assets = await self._acquire_assets(context, planning, project_id)

            await self.progress.emit_progress(
                f"视觉资源获取完成，开始生成 {total} 页设计稿",
                phase=self.phase.value,
                progress=0.15,
            )

            # Step 2+3: 逐页生成 HTML + 渲染为 PNG
            slides_dir = Path(settings.output_dir) / project_id / "slides"
            slides_dir.mkdir(parents=True, exist_ok=True)

            # T6: 并行 HTML 生成 + 串行 Playwright 渲染
            redo_set = set(redo_pages)  # 定向重做的页面集合 (0-based index)
            qa_feedback_text = ""
            if qa_feedback:
                issues = qa_feedback.get("issues", [])
                qa_feedback_text = "\n".join(
                    f"- 第{iss.get('page', '?')}页: {iss.get('issue', '')}"
                    for iss in issues
                )

            # --- Phase A: 顺序准备每页数据（planning, images, prev_layouts） ---
            page_tasks: list[dict] = []  # 每页的任务参数
            planned_layouts: list[str] = []  # 从 planning 提取所有页的布局提示
            for i, page in enumerate(all_pages):
                page_planning = {}
                if isinstance(planning, dict):
                    pages_list = planning.get("pages", [])
                    if i < len(pages_list):
                        page_planning = pages_list[i]
                planned_layouts.append(page_planning.get("layout_hint", ""))

                # 检查是否为跳过渲染的页面
                skip = False
                if redo_set and (i not in redo_set and (i+1) not in redo_set):
                    existing_png = slides_dir / f"page_{i+1:02d}.png"
                    if existing_png.exists():
                        skip = True

                page_image_list = page_assets.get(i + 1, [])
                if not page_image_list:
                    page_image_list = page_assets.get(i, [])
                page_images_text = self._format_images_for_prompt(page_image_list)

                is_redo = bool(redo_set and (i in redo_set or (i+1) in redo_set))
                # T5+T6 fix: 预计算每页的 QA 反馈前缀，避免并发竞态
                qa_prefix = ""
                if is_redo and qa_feedback_text:
                    qa_prefix = (
                        f"[QA反馈 - 请修复以下问题]\n{qa_feedback_text}\n"
                        f"[请根据反馈修复上述问题，保持主题风格一致]"
                    )
                page_tasks.append({
                    "index": i,
                    "page": page,
                    "page_planning": page_planning,
                    "page_images_text": page_images_text,
                    "skip": skip,
                    "is_redo": is_redo,
                    "qa_prefix": qa_prefix,
                })

            # 从 planned_layouts 计算每页的 prev_layouts（前 2 页的计划布局）
            def get_prev_layouts(idx: int) -> list[str]:
                if idx <= 0:
                    return []
                start = max(0, idx - 2)
                return planned_layouts[start:idx]

            # --- Phase B: 并行 HTML 生成（Semaphore=3） ---
            html_results: list[str | None] = [None] * total
            sem = asyncio.Semaphore(3)

            async def _gen_one(task: dict) -> tuple[int, str | None]:
                idx = task["index"]
                if task["skip"]:
                    return idx, None

                async with sem:
                    await self.progress.emit_progress(
                        f"正在生成第 {idx+1}/{total} 页: {task['page'].get('title', '')}",
                        phase=self.phase.value,
                        progress=0.15 + (idx / total) * 0.75,
                    )

                    prev = get_prev_layouts(idx)
                    # T5+T6 fix: QA 前缀通过参数传递，消除并发竞态
                    # 模糊匹配查找研究数据点
                    page_title = task['page'].get('title', '')
                    matched_points = self._find_best_research(page_title, self._research_entries)

                    html = await self._generate_page_html(
                        task["page"], task["page_planning"], idx, total,
                        task["page_images_text"], prev,
                        qa_prefix=task.get("qa_prefix", ""),
                        research_points=matched_points,
                    )

                    # 统一注入页码
                    html = self._inject_page_number(html, idx + 1, total)
                    return idx, html

            await self.progress.emit_progress(
                f"并行生成 {sum(1 for t in page_tasks if not t['skip'])} 页 HTML（并发度=3）",
                phase=self.phase.value,
                progress=0.20,
            )

            results = await asyncio.gather(*[_gen_one(t) for t in page_tasks])
            for idx, html in results:
                html_results[idx] = html

            # --- Phase C: 顺序保存调试 HTML ---
            debug_dir = slides_dir.parent / "html_debug"
            debug_dir.mkdir(parents=True, exist_ok=True)
            for i, html in enumerate(html_results):
                if html is not None:
                    with open(debug_dir / f"page_{i+1:02d}.html", "w", encoding="utf-8") as f:
                        f.write(html)

            # --- Phase D: 保存动画 HTML（注入 CSS 动画样式） ---
            animated_dir = slides_dir.parent / "slides_animated"
            animated_dir.mkdir(parents=True, exist_ok=True)
            for i, html in enumerate(html_results):
                if html is not None:
                    animated_html = self._wrap_html_document(html)
                    animated_html = inject_animation_css(animated_html)
                    (animated_dir / f"page_{i+1:02d}.html").write_text(
                        animated_html, encoding="utf-8"
                    )
            saved_count = sum(1 for h in html_results if h is not None)
            logger.info(f"已保存 {saved_count} 个动画 HTML 到 {animated_dir}")

            html_pages = html_results

            # 批量 Playwright 渲染
            await self.progress.emit_progress(
                f"HTML 生成完成，正在 Playwright 渲染 {len(html_pages)} 页为 PNG...",
                phase=self.phase.value,
                progress=0.92,
            )

            png_paths = await self._render_all_html_to_png(html_pages, slides_dir, all_pages)

            await self.progress.emit_progress(
                f"Design Agent 完成，共渲染 {len(png_paths)} 页PNG",
                phase=self.phase.value,
                progress=1.0,
            )

            return png_paths
        finally:
            await self.asset_client.close()

    # ========== 资源获取 ==========

    async def _acquire_assets(
        self,
        context: dict,
        planning: dict,
        project_id: str,
    ) -> dict[int, list[dict]]:
        """
        从 planning 输出中提取视觉资源需求，批量搜索+下载

        Returns:
            {page_index: [asset_dict, ...]} 映射
        """
        if not isinstance(planning, dict):
            return {}

        pages_list = planning.get("pages", [])
        if not pages_list:
            return {}

        # 收集所有页面的资源需求
        all_requirements = []
        for page_plan in pages_list:
            page_idx = page_plan.get("page_index", 0)
            assets = page_plan.get("visual_assets", [])
            for asset in assets:
                asset["page_index"] = page_idx
                all_requirements.append(asset)

        if not all_requirements:
            logger.info("无视觉资源需求，跳过搜索")
            return {}

        # 限制总数，避免搜索时间过长
        all_requirements = all_requirements[:15]

        save_dir = os.path.join(settings.output_dir, project_id, "assets")

        # 提取全局视觉风格描述符（从 Planning 输出）
        global_style = ""
        if isinstance(planning, dict):
            global_style = planning.get("global_style_descriptor", "")
        if global_style:
            logger.info(f"全局视觉风格: {global_style[:60]}...")

        # 生成项目 seed（基于 project_id hash，保证同一项目所有图片风格一致）
        project_seed = int(hashlib.md5(project_id.encode()).hexdigest(), 16) % 999999999
        logger.info(f"项目 seed: {project_seed}")

        logger.info(f"开始批量获取 {len(all_requirements)} 个视觉资源")
        acquired = await self.asset_client.batch_acquire_assets(
            asset_requirements=all_requirements,
            save_dir=save_dir,
            max_concurrent=3,
            theme=self.theme_type,
            global_style=global_style,
            seed=project_seed,
        )

        # 按 page_index 归组
        page_assets: dict[int, list[dict]] = {}
        for asset in acquired:
            idx = asset.get("page_index", 0)
            if idx not in page_assets:
                page_assets[idx] = []
            page_assets[idx].append(asset)

        total_downloaded = sum(len(v) for v in page_assets.values())
        logger.info(f"资源获取完成: {total_downloaded} 张图片分配到 {len(page_assets)} 页, keys={list(page_assets.keys())}")
        return page_assets

    def _format_images_for_prompt(self, image_list: list[dict]) -> str:
        """格式化图片列表为 prompt 文本 — 使用绝对路径"""
        if not image_list:
            return "无可用图片"

        lines = []
        for i, img in enumerate(image_list):
            raw_path = img.get("local_path") or img.get("url", "")
            # 确保使用绝对路径，Playwright 才能找到文件
            if raw_path and not os.path.isabs(raw_path):
                raw_path = os.path.abspath(raw_path)
            alt = img.get("alt_text", img.get("description", ""))
            asset_type = img.get("asset_type", "photo")
            lines.append(f"  图片{i+1} [{asset_type}]: {raw_path} ({alt})")
        return "\n".join(lines)

    # ========== HTML 生成 ==========

    async def _generate_page_html(
        self, page: dict, planning: dict, index: int, total: int, page_images_text: str,
        prev_layouts: list[str] | None = None,
        qa_prefix: str = "",
        research_points: list[str] | None = None,
    ) -> str:
        """生成单页 HTML
    
        Args:
            qa_prefix: QA 修复反馈前缀（T5 定向重做时注入，并发安全）
            research_points: 匹配的研究数据点，用于注入真实内容
        """
        # 如果有研究数据点且大纲 content 不够丰富，用研究数据增强
        page_content = page.get("content", [])
        if research_points and len(research_points) > len(page_content):
            # 大纲内容较少时，补充研究数据点
            enriched = list(page_content)
            for dp in research_points:
                dp_str = str(dp)
                clean = (dp_str
                         .replace("[\u9ad8\u53ef\u4fe1]", "")
                         .replace("[\u4e2d\u53ef\u4fe1]", "")
                         .replace("[\u9700\u9a8c\u8bc1]", "")
                         .replace("[\u5f85\u786e\u8ba4]", "")
                         .strip())
                if clean and clean not in enriched:
                    enriched.append(clean)
            page_content = enriched

        # 提取 action_title 和 chart_type（优先从 planning 取，回退到 outline）
        action_title = planning.get("action_title", "") or page.get("action_title", "") or ""
        chart_type = planning.get("chart_type", "none") or page.get("chart_type", "none") or "none"
    
        prev_layouts_str = ", ".join(prev_layouts) if prev_layouts else "\u65e0"
        prompt = DESIGN_PAGE_TEMPLATE.format(
            page_title=page.get("title", ""),
            action_title=action_title,
            page_content=json.dumps(page_content, ensure_ascii=False),
            narrative_role=page.get("narrative_role", "progressive"),
            design_weight=page.get("design_weight", "medium"),
            emotion_level=page.get("emotion_level", 3),
            page_index=index + 1,
            total_pages=total,
            layout_hint=planning.get("layout_hint", "two_column"),
            chart_type=chart_type,
            page_images=page_images_text,
            prev_layouts=prev_layouts_str,
        )

        # 品牌 Logo 注入：封面页和第一页注入 Logo HTML 提示
        brand_logo = getattr(self, "_brand_logo_data_uri", "")
        brand_name = getattr(self, "_brand_name", "")
        if brand_logo and index == 0:
            prompt += (
                f"\n\n品牌 Logo（必须在封面页显著位置展示）：\n"
                f'<img src="{brand_logo}" alt="{brand_name} logo" '
                f'style="max-height:60px;max-width:200px;object-fit:contain" />\n'
                f"请将 Logo 放在封面页顶部左侧或中央偏上位置。"
            )
        elif brand_logo and page.get("narrative_role") == "climax":
            prompt += (
                f"\n\n品牌 Logo（小尺寸水印，放在页面右下角）：\n"
                f'<img src="{brand_logo}" alt="{brand_name} logo" '
                f'style="max-height:24px;max-width:80px;object-fit:contain;opacity:0.6" />'
            )

        # 构建 system prompt (带可用图片列表)
        available_images_all = page_images_text
        system_prompt = DESIGN_SYSTEM_PROMPT.format(
            theme_name=self.theme.theme_name,
            background=self.theme.background,
            card_fill=self.theme.card_fill,
            card_border=self.theme.card_border,
            text_primary=self.theme.text_primary,
            text_secondary=self.theme.text_secondary,
            accent_primary=self.theme.accent_primary,
            accent_secondary=self.theme.accent_secondary,
            card_radius=self.theme.card_radius,
            page_padding=self.theme.page_padding,
            available_images=available_images_all,
            edge_style=getattr(self.theme, 'edge_style', 'rounded'),
            decoration_style=getattr(self.theme, 'decoration_style', 'shapes'),
            decoration_guide=self._build_decoration_guide(),
            layout_principle=getattr(self.theme, 'layout_principle', 'cards'),
            title_treatment=getattr(self.theme, 'title_treatment', 'standard'),
            **self._build_all_new_params(),
        )
        ctx_prefix = getattr(self, "_ctx_prefix", "")
        if ctx_prefix:
            system_prompt = f"{ctx_prefix}\n\n{system_prompt}"
        if qa_prefix:
            system_prompt = f"{qa_prefix}\n\n{system_prompt}"

        response = await self.llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            max_tokens=8192,
            temperature=0.8,
        )

        if not response.success:
            logger.warning(f"第{index+1}页HTML生成失败: {response.error}")
            return self._fallback_html(page)

        html = self._extract_html(response.content)

        if not html or not html.strip():
            logger.warning(f"第{index+1}页HTML为空，使用兜底模板")
            return self._fallback_html(page)

        # 后处理: 如果 LLM 没有嵌入图片，程序化注入
        html = self._ensure_images_injected(html, page_images_text, index, total)

        return html

    def _extract_html(self, content: str) -> str:
        """从 LLM 响应中提取 HTML"""
        if not content:
            return ""

        # 尝试从代码块中提取
        match = re.search(r'```(?:html)?\s*([\s\S]*?)```', content)
        if match:
            html = match.group(1).strip()
            if '<div' in html and '<img' in html.lower():
                return html
            if '<div' in html:
                return html

        # 如果内容直接是 HTML（必须包含 <div 标签）
        if '<div' in content:
            # 找到最外层的 div
            start = content.find('<div')
            # 找到最后一个 </div>
            end = content.rfind('</div>')
            if start >= 0 and end > start:
                extracted = content[start:end + 6]
                # 确保提取的是真正的 HTML，而非文字描述
                tag_count = extracted.count('<div') + extracted.count('</div>')
                if tag_count >= 4:  # 至少有一些结构
                    return extracted

        return ""

    def _fallback_html(self, page: dict) -> str:
        """兜底 HTML 模板"""
        title = page.get("title", "")
        content = " ".join(page.get("content", []))[:200] if page.get("content") else ""
        return FALLBACK_HTML_TEMPLATE.format(page_title=title, page_content=content)

    # ========== 页码注入 ==========

    def _inject_page_number(self, html: str, page_index: int, total: int) -> str:
        """
        统一注入页码到 HTML。
        封面页 (page_index==0 即 i+1==1 时传入的是1) 不注入。
        页码位置、字体、颜色由主题 Token 控制。
        """
        if page_index <= 1:
            # 封面页不注入页码（page_index 传入的是 i+1，封面=1）
            return html

        color = self.theme.page_number_color or self.theme.text_secondary
        font_size = self.theme.page_number_font_size
        position = self.theme.page_number_position

        # 根据位置确定 CSS
        if position == "bottom-center":
            pos_style = f"bottom:24px;left:50%;transform:translateX(-50%)"
        elif position == "bottom-left":
            pos_style = f"bottom:24px;left:36px"
        else:  # bottom-right (default)
            pos_style = f"bottom:24px;right:36px"

        pn_html = (
            f'<div style="position:absolute;{pos_style};'
            f'font-size:{font_size};color:{color};'
            f'font-family:inherit;opacity:0.7;letter-spacing:0.5px;'
            f'pointer-events:none;z-index:9999;">'
            f'{page_index} / {total}</div>'
        )

        # 在最外层 div 的末尾插入页码
        # 找最后一个 </div> 并在它前面插入
        last_close = html.rfind('</div>')
        if last_close >= 0:
            html = html[:last_close] + pn_html + html[last_close:]
        return html

    # ========== 图片注入后处理 ==========

    def _ensure_images_injected(self, html: str, page_images_text: str, page_index: int, total_pages: int) -> str:
        """确保 HTML 中包含大面积展示的图片，小图片会被替换/增强"""
        if not page_images_text or page_images_text == "无可用图片":
            return html

        image_paths = self._parse_image_paths(page_images_text)
        if not image_paths:
            return html

        # 检查现有 <img> 标签是否指向有效文件
        has_valid_img = self._has_valid_img_tags(html)
        has_large_img = self._has_large_img_tags(html)
        logger.info(f"_ensure_images_injected page={page_index+1}: has_valid_img={has_valid_img}, "
                    f"has_large_img={has_large_img}, images={len(image_paths)}, text前60={page_images_text[:60]}")

        is_cover = page_index == 0
        is_ending = page_index >= total_pages - 2

        if has_valid_img and has_large_img:
            logger.debug(f"第{page_index+1}页: LLM 已嵌入大面积有效图片，清理覆盖层后返回")
            html = self._strip_image_overlays(html)
            return html

        # 策略: 移除LLM生成的小图片，注入大面积图片面板
        if is_cover or is_ending:
            # 封面/结束页: 始终注入全屏背景图
            logger.info(f"第{page_index+1}页: 封面/结束页，注入全屏背景图")
            html = self._remove_small_img_tags(html)
            html = self._inject_image_elements(html, image_paths, page_index, total_pages)
        elif not has_valid_img:
            # 完全没有有效图片或路径无效
            if '<img' in html.lower():
                logger.info(f"第{page_index+1}页: LLM <img> 路径无效，替换并注入大面积图片")
                html = self._replace_broken_img_tags(html, image_paths)
            else:
                logger.info(f"第{page_index+1}页: 无 <img> 标签，注入大面积图片面板")
            html = self._inject_image_elements(html, image_paths, page_index, total_pages)
        else:
            # 有有效路径但图片太小 → 移除小图 + 注入大面积面板
            logger.info(f"第{page_index+1}页: 有有效图片但尺寸不足，移除小图并注入大面积面板")
            html = self._remove_small_img_tags(html)
            html = self._inject_image_elements(html, image_paths, page_index, total_pages)

        return html

    def _has_large_img_tags(self, html: str) -> bool:
        """检查 HTML 中是否有大面积展示的图片（宽>=300px 且 高>=200px）"""
        # 查找所有 <img> 标签及其父容器
        img_tags = re.findall(r'<img[^>]*>', html, re.IGNORECASE)
        if not img_tags:
            return False

        for tag in img_tags:
            # 检查 img 自身或父容器的 width/height 样式
            w = self._extract_dimension(tag, 'width')
            h = self._extract_dimension(tag, 'height')
            # 也检查父容器 div 的尺寸
            if w and w >= 300 and h and h >= 200:
                return True
            if w and w >= 300:  # 有宽度但高度可能用百分比
                return True
            if h and h >= 200:  # 有高度但宽度可能用百分比
                return True

        # 检查是否有 100%/大面积 background-image 的 div
        bg_divs = re.findall(r'<div[^>]*background[^>]*>', html, re.IGNORECASE)
        for div in bg_divs:
            if '100%' in div:
                return True
            w = self._extract_dimension(div, 'width')
            h = self._extract_dimension(div, 'height')
            if w and w >= 300:
                return True

        # 检查是否有使用 width:100% 或大百分比的 img
        for tag in img_tags:
            if re.search(r'width\s*:\s*(100|[5-9]\d|4[0-9])%', tag):
                return True

        return False

    def _extract_dimension(self, tag: str, prop: str) -> int | None:
        """从 style 属性中提取像素尺寸"""
        # 匹配 width:500px 或 width="500" 等
        patterns = [
            rf'{prop}\s*:\s*(\d+)\s*px',
            rf'{prop}=["\']?(\d+)',
        ]
        for pat in patterns:
            m = re.search(pat, tag, re.IGNORECASE)
            if m:
                return int(m.group(1))
        return None

    def _remove_small_img_tags(self, html: str) -> str:
        """移除 HTML 中所有 <img> 标签（为大面板注入做准备）"""
        return re.sub(r'<img[^>]*/?>', '', html, flags=re.IGNORECASE)

    def _strip_image_overlays(self, html: str) -> str:
        """清除图片上的覆盖层，确保图片 100% 可见
        1. 移除 <img> 标签上的 opacity 属性（禁止压低图片透明度）
        2. 移除覆盖在图片上的全屏绝对定位遮罩 div
        """
        # 1. 移除 <img> 标签中的 opacity 属性
        def remove_img_opacity(match):
            tag = match.group(0)
            tag = re.sub(r'\bopacity\s*:\s*[\d.]+\s*;?', '', tag)
            return tag
        html = re.sub(r'<img[^>]*>', remove_img_opacity, html, flags=re.IGNORECASE)

        # 2. 移除覆盖在图片上方的全屏绝对定位遮罩 div
        #    特征: position:absolute + top:0 + left:0 + width:100% + height:100%
        #    且紧跟在 <img> 标签之后
        def remove_overlay_after_img(match):
            full = match.group(0)
            img_tag = match.group(1)
            div_tag = match.group(2)
            # 检查 div 是否是全屏覆盖层
            if (re.search(r'position\s*:\s*absolute', div_tag, re.IGNORECASE) and
                re.search(r'top\s*:\s*0', div_tag, re.IGNORECASE) and
                re.search(r'left\s*:\s*0', div_tag, re.IGNORECASE)):
                # 检查宽度是否≥90%
                w_match = re.search(r'width\s*:\s*(\d+)%', div_tag, re.IGNORECASE)
                h_match = re.search(r'height\s*:\s*(\d+)%', div_tag, re.IGNORECASE)
                if (w_match and int(w_match.group(1)) >= 90 and
                    h_match and int(h_match.group(1)) >= 90):
                    logger.debug("移除图片上方全屏遮罩层")
                    return img_tag  # 只保留 img，移除遮罩 div
            return full
        html = re.sub(
            r'(<img[^>]*>)\s*(<div[^>]*>)(?:.*?</div>)?',
            remove_overlay_after_img,
            html,
            flags=re.IGNORECASE | re.DOTALL
        )

        return html

    def _has_valid_img_tags(self, html: str) -> bool:
        """检查 HTML 中的 <img> src 是否指向有效的本地文件"""
        img_srcs = re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE)
        if not img_srcs:
            return False
        for src in img_srcs:
            # file:// URL → 提取本地路径
            if src.startswith('file:///'):
                local_path = src[8:].replace('/', os.sep)
                if os.path.exists(local_path):
                    return True
            # 绝对路径
            elif os.path.isabs(src) and os.path.exists(src):
                return True
            # 相对路径
            elif os.path.exists(src):
                return True
        return False

    def _replace_broken_img_tags(self, html: str, image_paths: list[dict]) -> str:
        """替换无效的 <img> src 为正确的 file:// URL"""
        idx = [0]
        def replacer(match):
            tag = match.group(0)
            if idx[0] < len(image_paths):
                abs_path = image_paths[idx[0]]["abs_path"]
                file_url = f"file:///{abs_path.replace(os.sep, '/')}"
                tag = re.sub(r'src=["\'][^"\']*["\']', f'src="{file_url}"', tag, count=1)
                idx[0] += 1
            return tag
        html = re.sub(r'<img[^>]+>', replacer, html, flags=re.IGNORECASE)
        return html

    def _inject_image_elements(self, html: str, image_paths: list[dict], page_index: int, total_pages: int) -> str:
        """向 HTML 中注入新的图片元素（大面积展示）"""
        primary_img = image_paths[0]
        abs_path = primary_img["abs_path"]
        file_url = f"file:///{abs_path.replace(os.sep, '/')}"

        # 封面页/结束页 → 全屏背景图（保持可见，不做低透明度遮挡）
        is_cover = page_index == 0
        is_ending = page_index >= total_pages - 2
        if is_cover or is_ending:
            img_overlay = (
                f'<div style="position:absolute;top:0;left:0;width:100%;height:100%;'
                f'background:url(\'{file_url}\') center/cover no-repeat;'
                f'opacity:0.5;z-index:0;pointer-events:none;"></div>'
            )
            html = self._inject_after_opening_div(html, img_overlay)
        else:
            secondary_url = None
            if len(image_paths) > 1:
                secondary_url = f"file:///{image_paths[1]['abs_path'].replace(os.sep, '/')}"
            img_panel = self._build_image_panel(file_url, secondary_url, page_index)
            html = self._inject_before_closing_div(html, img_panel)
        return html

    def _parse_image_paths(self, images_text: str) -> list[dict]:
        """从 prompt 文本中解析图片路径"""
        results = []
        for line in images_text.strip().split('\n'):
            line = line.strip()
            if not line:
                continue
            # 格式: 图片1 [photo]: D:\path\to\img.png (alt text)
            match = re.search(r'\]:\s*(.+?)\s*\(', line)
            if match:
                raw_path = match.group(1).strip()
                if not os.path.isabs(raw_path):
                    raw_path = os.path.abspath(raw_path)
                if os.path.exists(raw_path):
                    asset_type_match = re.search(r'\[(\w+)\]', line)
                    asset_type = asset_type_match.group(1) if asset_type_match else "photo"
                    results.append({"abs_path": raw_path, "type": asset_type})
        return results

    def _build_image_panel(self, primary_url: str, secondary_url: str | None, page_index: int) -> str:
        """构建内容页图片面板（大面积展示）"""
        if secondary_url:
            # 双图布局: 右侧上下排列，更大尺寸
            return (
                f'<div style="position:absolute;right:36px;top:60px;width:480px;height:600px;'
                f'display:flex;flex-direction:column;gap:12px;z-index:1;">'
                f'<div style="flex:1;border-radius:16px;overflow:hidden;box-shadow:0 8px 32px rgba(0,0,0,0.4);">'
                f'<img src="{primary_url}" style="width:100%;height:100%;object-fit:cover;" />'
                f'</div>'
                f'<div style="flex:1;border-radius:16px;overflow:hidden;box-shadow:0 8px 32px rgba(0,0,0,0.4);">'
                f'<img src="{secondary_url}" style="width:100%;height:100%;object-fit:cover;" />'
                f'</div>'
                f'</div>'
            )
        else:
            # 单图布局: 右侧大图，更宽更高
            return (
                f'<div style="position:absolute;right:36px;top:60px;width:500px;height:600px;'
                f'border-radius:16px;overflow:hidden;z-index:1;'
                f'box-shadow:0 8px 32px rgba(0,0,0,0.4);">'
                f'<img src="{primary_url}" style="width:100%;height:100%;object-fit:cover;" />'
                f'</div>'
            )

    def _inject_after_opening_div(self, html: str, injection: str) -> str:
        """在最外层 <div ...> 后插入内容"""
        match = re.search(r'(<div[^>]*>)', html)
        if match:
            pos = match.end()
            return html[:pos] + injection + html[pos:]
        return html

    def _inject_before_closing_div(self, html: str, injection: str) -> str:
        """在最后一个 </div> 前插入内容"""
        pos = html.rfind('</div>')
        if pos >= 0:
            return html[:pos] + injection + html[pos:]
        return html

    # ========== Playwright 渲染 ==========

    async def _render_all_html_to_png(
        self,
        html_pages: list[str],
        slides_dir: Path,
        all_pages: list[dict],
    ) -> list[str]:
        """批量将 HTML 渲染为 PNG（Playwright sync API + asyncio.to_thread）"""
        return await asyncio.to_thread(
            self._render_html_sync, html_pages, slides_dir, all_pages
        )

    def _render_html_sync(
        self,
        html_pages: list[str],
        slides_dir: Path,
        all_pages: list[dict],
    ) -> list[str]:
        """同步 Playwright 渲染（在独立线程中运行）
        使用 page.goto() 加载本地 HTML 文件，确保 file:/// 图片能正常加载
        （page.set_content() 创建的 about:blank 页面无法加载本地图片）
        """
        import tempfile
        from playwright.sync_api import sync_playwright

        png_paths = []

        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})

                for i, html_content in enumerate(html_pages):
                    png_path = slides_dir / f"page_{i+1:02d}.png"

                    # 定向重做模式：跳过无需重做的页面（html_content=None，使用已有 PNG）
                    if html_content is None:
                        if png_path.exists():
                            png_paths.append(str(png_path))
                            logger.debug(f"第{i+1}页跳过渲染（使用已有 PNG）")
                        else:
                            logger.warning(f"第{i+1}页无 HTML 且无已有 PNG")
                        continue

                    try:
                        # 包装 HTML 为完整文档
                        full_html = self._wrap_html_document(html_content)

                        # 写入临时 HTML 文件，用 goto() 加载（解决 set_content 无法加载本地图片的问题）
                        tmp_html = slides_dir / f"_tmp_render_{i+1:02d}.html"
                        tmp_html.write_text(full_html, encoding="utf-8")
                        file_url = f"file:///{str(tmp_html).replace(os.sep, '/')}"
                        page.goto(file_url, wait_until="networkidle")
                        page.wait_for_timeout(300)  # 等待渲染完成

                        page.screenshot(path=str(png_path), full_page=False)
                        png_paths.append(str(png_path))
                        logger.debug(f"第{i+1}页渲染成功: {png_path}")

                        # 清理临时 HTML
                        try:
                            tmp_html.unlink()
                        except Exception:
                            pass

                    except Exception as e:
                        logger.warning(f"第{i+1}页Playwright渲染失败: {e}")
                        # 使用兜底 HTML 重试一次
                        try:
                            page_data = all_pages[i] if i < len(all_pages) else {}
                            fallback = self._fallback_html(page_data)
                            full_html = self._wrap_html_document(fallback)
                            tmp_html = slides_dir / f"_tmp_render_{i+1:02d}_fallback.html"
                            tmp_html.write_text(full_html, encoding="utf-8")
                            file_url = f"file:///{str(tmp_html).replace(os.sep, '/')}"
                            page.goto(file_url, wait_until="networkidle")
                            page.wait_for_timeout(200)
                            page.screenshot(path=str(png_path), full_page=False)
                            png_paths.append(str(png_path))
                            logger.info(f"第{i+1}页使用兜底模板渲染成功")
                            try:
                                tmp_html.unlink()
                            except Exception:
                                pass
                        except Exception as e2:
                            logger.error(f"第{i+1}页兜底渲染也失败: {e2}")

            finally:
                browser.close()

        return png_paths

    def _wrap_html_document(self, html_body: str) -> str:
        """将 HTML 片段包装为完整文档（供 Playwright 渲染）"""
        if os.name == 'nt':
            # Windows: 将绝对路径和相对路径都转为 file:/// 格式
            # 1. 已有盘符的绝对路径: D:\path → file:///D:/path
            html_body = re.sub(
                r'(src=")([A-Za-z]:[\\/][^"]+)(")',
                lambda m: f'{m.group(1)}file:///{m.group(2).replace(os.sep, "/")}{m.group(3)}'
                if not m.group(2).startswith('file:') else m.group(0),
                html_body
            )
            # 2. 相对路径 (如 output/xxx/assets/yyy.png) → 转绝对路径再转 file:///
            html_body = re.sub(
                r'(src=")(?!file:|https?://|data:)([^"]+\.png|[^"]+\.jpg|[^"]+\.jpeg|[^"]+\.webp)(")',
                lambda m: f'{m.group(1)}file:///{os.path.abspath(m.group(2)).replace(os.sep, "/")}{m.group(3)}',
                html_body
            )

        return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ width: 1280px; height: 720px; overflow: hidden; }}
</style>
</head>
<body>
{html_body}
</body>
</html>"""

    # ========== 辅助方法 ==========

    def _extract_all_pages(self, outline) -> list[dict]:
        """从大纲提取所有页面"""
        pages = []
        if not outline:
            return pages

        if isinstance(outline, dict):
            cover = outline.get("cover", {})
            cover_page = dict(cover) if cover else {}
            cover_page.setdefault("title", "封面")
            cover_page.setdefault("narrative_role", "climax")
            cover_page.setdefault("design_weight", "high")
            cover_page.setdefault("emotion_level", 5)
            pages.append(cover_page)

            toc = outline.get("table_of_contents", {})
            toc_page = dict(toc) if toc else {}
            toc_page.setdefault("title", "目录")
            toc_page.setdefault("narrative_role", "transition")
            toc_page.setdefault("design_weight", "medium")
            toc_page.setdefault("emotion_level", 2)
            pages.append(toc_page)

            for part in outline.get("parts", []):
                for page in part.get("pages", []):
                    if isinstance(page, dict):
                        pages.append(page)
                    else:
                        pages.append(page.model_dump())

            end = outline.get("end_page", {})
            end_page = dict(end) if end else {}
            end_page.setdefault("title", "谢谢")
            end_page.setdefault("narrative_role", "breath")
            end_page.setdefault("design_weight", "low")
            end_page.setdefault("emotion_level", 3)
            pages.append(end_page)
        else:
            pages.append(outline.cover.model_dump())
            pages.append(outline.table_of_contents.model_dump())
            for part in outline.parts:
                for page in part.pages:
                    pages.append(page.model_dump())
            pages.append(outline.end_page.model_dump())

        return pages

    async def parse_output(self, response: LLMResponse, context: dict) -> Any:
        return None

    def _get_max_tokens(self) -> int:
        return 8192


# 需要在模块级别导入 settings
from app.config import settings
