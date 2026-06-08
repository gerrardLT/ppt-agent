"""
PPTX导出工具
将SVG设计稿转换为PowerPoint文件

策略：
- 优先使用 cairosvg 将 SVG 转为 PNG，再嵌入为全页图片
- cairosvg不可用时 fallback 为打包SVG文件输出（zip）
"""
import os
import io
import json
import shutil
import zipfile
import logging
import asyncio
from pathlib import Path
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)

# 尝试导入可选依赖
try:
    from pptx import Presentation
    from pptx.util import Inches, Pt, Emu
    from pptx.enum.text import PP_ALIGN
    HAS_PPTX = True
except ImportError:
    HAS_PPTX = False
    logger.warning("python-pptx 未安装，PPTX导出不可用")

try:
    import cairosvg
    HAS_CAIROSVG = True
except (ImportError, OSError) as e:
    HAS_CAIROSVG = False
    logger.warning(f"cairosvg 不可用（{e}），将使用备选渲染方案")

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False
    logger.warning("playwright 未安装，将使用占位符导出")


class PPTXExporter:
    """PPTX导出器"""

    # 16:9 比例
    SLIDE_WIDTH = 12192000   # 12192000 EMU = 9.144 inches (标准宽屏)
    SLIDE_HEIGHT = 6858000   # 6858000 EMU = 5.143 inches

    def __init__(self, output_dir: Optional[str] = None):
        self.output_dir = Path(output_dir or settings.output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def can_export_pptx(self) -> bool:
        """检查是否支持PPTX导出"""
        return HAS_PPTX

    def can_render_svg(self) -> bool:
        """检查是否支持SVG渲染为图片（cairosvg 或 playwright）"""
        return HAS_CAIROSVG or HAS_PLAYWRIGHT

    async def export(
        self,
        project_id: str,
        svgs: list[str],
        topic: str = "Presentation",
    ) -> dict:
        """
        导出PPT（兼容旧接口 - SVG输入）

        Returns:
            {"format": "pptx|zip", "path": "文件路径", "size_bytes": int}
        """
        project_dir = self.output_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)

        if HAS_PPTX and HAS_CAIROSVG:
            return await self._export_pptx_with_images(project_id, svgs, topic, project_dir)
        elif HAS_PPTX and HAS_PLAYWRIGHT:
            return await self._export_pptx_with_playwright(project_id, svgs, topic, project_dir)
        elif HAS_PPTX:
            return await self._export_pptx_placeholder(project_id, svgs, topic, project_dir)
        else:
            return await self._export_svg_zip(project_id, svgs, topic, project_dir)

    async def export_editable(
        self,
        project_id: str,
        html_dir: Path,
        topic: str = "Presentation",
    ) -> dict:
        """HTML → 可编辑 PPTX（原生 shapes，文字可选中/编辑）

        使用 Playwright 坐标刮取器 (Coordinate Scraper) 在真实浏览器中渲染 HTML，
        精确提取每个元素的 getComputedStyle + getBoundingClientRect，
        然后用 python-pptx 生成原生可编辑 PPTX。

        Returns:
            {"format": "pptx", "path": ..., "pages": int, "editable": True} 或 None
        """
        if not HAS_PPTX:
            logger.warning("可编辑导出: python-pptx 不可用")
            return None
        if not HAS_PLAYWRIGHT:
            logger.warning("可编辑导出: Playwright 不可用")
            return None

        project_dir = self.output_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)

        html_files = sorted(html_dir.glob("page_*.html"))
        if not html_files:
            logger.warning(f"可编辑导出: 未找到 HTML 文件: {html_dir}")
            return None

        # 加载坐标刮取器 JS
        scraper_path = Path(__file__).parent.parent.parent / "scripts" / "coordinate_scraper.js"
        if not scraper_path.exists():
            logger.warning(f"可编辑导出: 刮取器脚本不存在: {scraper_path}")
            return None

        scraper_js = scraper_path.read_text(encoding='utf-8')

        # 在独立线程中运行 Playwright (sync API)
        return await asyncio.to_thread(
            self._export_editable_sync,
            project_dir, html_files, scraper_js, topic,
        )

    def _export_editable_sync(
        self,
        project_dir: Path,
        html_files: list,
        scraper_js: str,
        topic: str,
    ) -> dict | None:
        """同步方法：混合层叠导出 — PNG视觉底层 + 透明文本框叠加

        策略：
        1. Playwright 渲染每页并截图为高分辨率 PNG（视觉底层）
        2. 坐标刮取器提取文本元素的位置和样式
        3. python-pptx 生成：PNG 作为全页背景 + 透明文本框叠加在上方
        4. 用户看到完美视觉效果，同时可以选中/复制/编辑文本
        """
        from pptx import Presentation
        from pptx.util import Inches, Pt, Emu
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN
        from playwright.sync_api import sync_playwright
        import tempfile

        all_slides_data = []
        png_screenshots = []

        logger.info(f"可编辑导出: 开始混合刮取 {len(html_files)} 个 HTML 页面")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})

                for i, html_file in enumerate(html_files):
                    file_url = html_file.resolve().as_uri()
                    try:
                        page.goto(file_url, wait_until="networkidle", timeout=15000)
                    except Exception:
                        try:
                            page.goto(file_url, wait_until="load", timeout=10000)
                        except Exception as e:
                            logger.warning(f"第{i+1}页加载失败: {e}")
                            all_slides_data.append(None)
                            png_screenshots.append(None)
                            continue

                    page.wait_for_timeout(300)

                    # 先刮取文本数据（文字可见时）
                    try:
                        result = page.evaluate(f"""
                            (() => {{
                                {scraper_js}
                                return scrapePage(null);
                            }})()
                        """)
                        all_slides_data.append(result)
                        el_count = result.get('elementCount', 0) if result else 0
                        logger.info(f"  第{i+1}页: {el_count} 个元素")
                    except Exception as e:
                        logger.warning(f"  第{i+1}页刮取失败: {e}")
                        all_slides_data.append(None)

                    # 截图前隐藏所有文字，使 PNG 只保留视觉背景
                    page.evaluate("""
                        (() => {
                            const style = document.createElement('style');
                            style.id = '__pptx_hide_text';
                            style.textContent = '* { color: transparent !important; text-shadow: none !important; }';
                            document.head.appendChild(style);
                        })()
                    """)
                    page.wait_for_timeout(100)

                    # 截图为高分辨率 PNG（无文字视觉底层）
                    tmp_png = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
                    tmp_path = tmp_png.name
                    tmp_png.close()
                    try:
                        page.screenshot(path=tmp_path, full_page=False)
                        png_screenshots.append(tmp_path)
                    except Exception as e:
                        logger.warning(f"第{i+1}页截图失败: {e}")
                        png_screenshots.append(None)
                        try:
                            os.unlink(tmp_path)
                        except Exception:
                            pass

                    # 恢复文字（以防后续页面复用页面上下文）
                    page.evaluate("""
                        (() => {
                            const s = document.getElementById('__pptx_hide_text');
                            if (s) s.remove();
                        })()
                    """)
            finally:
                browser.close()

        # ---- 用 python-pptx 生成混合层叠 PPTX ----
        prs = Presentation()
        prs.slide_width = Emu(self.SLIDE_WIDTH)
        prs.slide_height = Emu(self.SLIDE_HEIGHT)
        blank_layout = prs.slide_layouts[6]

        slide_w_in = self.SLIDE_WIDTH / 914400
        slide_h_in = self.SLIDE_HEIGHT / 914400
        pages_generated = 0

        for i, (slide_data, png_path) in enumerate(zip(all_slides_data, png_screenshots)):
            slide = prs.slides.add_slide(blank_layout)

            # ---- 层1: PNG 视觉底层 ----
            if png_path and Path(png_path).exists():
                try:
                    slide.shapes.add_picture(
                        png_path,
                        left=Emu(0), top=Emu(0),
                        width=Emu(self.SLIDE_WIDTH),
                        height=Emu(self.SLIDE_HEIGHT),
                    )
                except Exception as e:
                    logger.warning(f"第{i+1}页 PNG 嵌入失败: {e}")
                    if not slide_data:
                        self._add_placeholder_slide(slide, f"第{i+1}页 - 导出失败")
                        continue

            if not slide_data or 'elements' not in slide_data:
                if png_path and Path(png_path).exists():
                    pages_generated += 1  # PNG-only 的幻灯片也计入
                continue

            # ---- 层2: 透明文本框叠加 ----
            root_w = slide_data.get('rootWidth', 1280)
            root_h = slide_data.get('rootHeight', 720)
            root_w_in = root_w / 96
            root_h_in = root_h / 96
            scale_x = slide_w_in / root_w_in if root_w_in > 0 else 1
            scale_y = slide_h_in / root_h_in if root_h_in > 0 else 1
            scale = min(scale_x, scale_y)
            off_x = (slide_w_in - root_w_in * scale) / 2
            off_y = (slide_h_in - root_h_in * scale) / 2

            text_count = 0
            used_rects = []  # 用于去重的已使用文本框矩形 (x, y, w, h, zIndex)

            for el in slide_data.get('elements', []):
                if el.get('type') != 'text':
                    continue

                text = el.get('text', '').strip()
                if not text:
                    continue

                # 过滤装饰性小文本（如引号“"”、装饰符号等）
                # 这些元素通常是绝对定位的，与正文重叠
                if len(text) <= 3 and el.get('w', 1) < 0.5 and el.get('h', 1) < 0.5:
                    continue

                try:
                    ex = el['x'] * scale + off_x
                    ey = el['y'] * scale + off_y
                    ew = el['w'] * scale
                    eh = el['h'] * scale

                    ex = max(0, min(ex, slide_w_in - 0.1))
                    ey = max(0, min(ey, slide_h_in - 0.1))
                    ew = max(0.2, min(ew, slide_w_in - ex))
                    eh = max(0.2, min(eh, slide_h_in - ey))

                    el_z = el.get('zIndex', 0)

                    # 重叠检测：与已放置的文本框重叠超过 50% 则跳过
                    # 但如果当前元素 zIndex 更高，则强制放置（替换低优先级元素）
                    new_area = ew * eh
                    skip = False
                    for (ux, uy, uw, uh, uz) in used_rects:
                        ix = max(ex, ux)
                        iy = max(ey, uy)
                        ix2 = min(ex + ew, ux + uw)
                        iy2 = min(ey + eh, uy + uh)
                        if ix2 > ix and iy2 > iy:
                            overlap_area = (ix2 - ix) * (iy2 - iy)
                            if overlap_area / new_area > 0.5:
                                # 高 zIndex 元素优先：不跳过
                                if el_z > uz:
                                    break
                                skip = True
                                break
                    if skip:
                        continue
                    used_rects.append((ex, ey, ew, eh, el_z))

                    txBox = slide.shapes.add_textbox(
                        Inches(ex), Inches(ey), Inches(ew), Inches(eh),
                    )
                    tf = txBox.text_frame
                    tf.word_wrap = True

                    # 消除文本框内边距（PowerPoint默认~91440 EMU ≈ 0.1 inch）
                    # 否则文字被向内挤压，导致溢出/重叠
                    tf.margin_left = 0
                    tf.margin_right = 0
                    tf.margin_top = 0
                    tf.margin_bottom = 0
                    # 关闭自动调整，防止 PPT 改变框体大小
                    tf.auto_size = None

                    # 文本框透明背景（不遮挡底层 PNG）
                    txBox.fill.background()
                    # 移除边框线
                    txBox.line.fill.background()

                    # 获取行高信息（用于设置 PPTX 行距）
                    line_height_px = el.get('lineHeight', 0)
                    font_size_px = el.get('fontSize', 14)
                    # 计算行距比例（PPTX 用百分比，1000 = 100%）
                    if line_height_px > 0 and font_size_px > 0:
                        line_spacing_pct = int((line_height_px / font_size_px) * 100)
                    else:
                        line_spacing_pct = 100  # 默认 100%（紧凑）

                    # 字号微调：缩小 5% 补偿浏览器与 PowerPoint 的字体度量差异
                    size_adjust = 0.95

                    # 设置文本内容和样式
                    text_parts = el.get('textParts')
                    if text_parts and len(text_parts) > 1:
                        first = True
                        for part in text_parts:
                            if first:
                                para = tf.paragraphs[0]
                                first = False
                            else:
                                para = tf.add_paragraph()
                            run = para.add_run()
                            run.text = part.get('text', '')
                            opts = part.get('options', {})
                            fs = opts.get('fontSize', 14)
                            run.font.size = Pt(int(fs * size_adjust))
                            run.font.bold = opts.get('bold', False)
                            run.font.italic = opts.get('italic', False)
                            color_hex = opts.get('color', '000000')
                            if len(color_hex) == 6:
                                run.font.color.rgb = RGBColor(
                                    int(color_hex[0:2], 16),
                                    int(color_hex[2:4], 16),
                                    int(color_hex[4:6], 16),
                                )
                            # 设置行距
                            para.line_spacing = Pt(int(fs * size_adjust * line_spacing_pct / 100))
                    else:
                        # 简单文本 - 不再按 \n 拆分（刮取器已规范化空白）
                        full_text = el.get('text', '')
                        para = tf.paragraphs[0]
                        para.text = full_text
                        fs = el.get('fontSize', 14)
                        para.font.size = Pt(int(fs * size_adjust))
                        para.font.bold = el.get('bold', False)
                        para.font.italic = el.get('italic', False)
                        color_hex = el.get('color', '000000')
                        if len(color_hex) == 6:
                            try:
                                para.font.color.rgb = RGBColor(
                                    int(color_hex[0:2], 16),
                                    int(color_hex[2:4], 16),
                                    int(color_hex[4:6], 16),
                                )
                            except Exception:
                                pass
                        # 设置行距
                        para.line_spacing = Pt(int(fs * size_adjust * line_spacing_pct / 100))

                    # 文本对齐
                    align = el.get('align', 'left')
                    for para in tf.paragraphs:
                        if align in ('center', '-webkit-center'):
                            para.alignment = PP_ALIGN.CENTER
                        elif align in ('right', 'end'):
                            para.alignment = PP_ALIGN.RIGHT
                        elif align == 'justify':
                            para.alignment = PP_ALIGN.JUSTIFY
                        # 'left'/'start' 使用默认，不显式设置

                    # 垂直居中：当文本框高度明显大于文字实际高度时，设为垂直居中
                    font_pt = el.get('fontSize', 14)
                    text_lines = 1  # 已规范化为单行
                    est_text_h = font_pt * 1.4 / 72  # 估算文字高度 (inches)
                    if eh > est_text_h * 1.8:
                        from pptx.enum.text import MSO_ANCHOR
                        tf.paragraphs[0].space_before = Pt(0)
                        tf.paragraphs[0].space_after = Pt(0)
                        try:
                            txBox.text_frame.word_wrap = True
                            # 垂直居中
                            from pptx.oxml.ns import qn
                            txBody = txBox.text_frame._txBody
                            bodyPr = txBody.find(qn('a:bodyPr'))
                            if bodyPr is not None:
                                bodyPr.set('anchor', 'ctr')
                        except Exception:
                            pass

                    text_count += 1
                except Exception as e:
                    logger.debug(f"  第{i+1}页文本叠加失败: {e}")

            logger.info(f"  第{i+1}页: PNG + {text_count} 个透明文本框")
            pages_generated += 1

        # 清理临时截图文件
        for png_path in png_screenshots:
            if png_path:
                try:
                    os.unlink(png_path)
                except Exception:
                    pass

        output_path = project_dir / "presentation_editable.pptx"
        prs.save(str(output_path))

        logger.info(f"可编辑 PPTX 生成成功: {output_path} ({pages_generated} 页)")
        return {
            "format": "pptx",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": pages_generated,
            "editable": True,
        }

    async def export_from_images(
        self,
        project_id: str,
        png_paths: list[str],
        topic: str = "Presentation",
    ) -> dict:
        """
        从PNG图片列表直接生成PPTX（新接口 - Design Agent输出PNG）

        Args:
            project_id: 项目ID
            png_paths: PNG文件路径列表
            topic: 演示主题

        Returns:
            {"format": "pptx", "path": "文件路径", "size_bytes": int, "pages": int}
        """
        if not HAS_PPTX:
            # python-pptx 不可用，打包PNG为ZIP
            project_dir = self.output_dir / project_id
            project_dir.mkdir(parents=True, exist_ok=True)
            return await self._export_png_zip(project_dir, png_paths, topic)

        from pptx import Presentation
        from pptx.util import Emu

        project_dir = self.output_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)

        prs = Presentation()
        prs.slide_width = Emu(self.SLIDE_WIDTH)
        prs.slide_height = Emu(self.SLIDE_HEIGHT)
        blank_layout = prs.slide_layouts[6]

        for png_path in png_paths:
            slide = prs.slides.add_slide(blank_layout)
            try:
                slide.shapes.add_picture(
                    png_path,
                    left=Emu(0),
                    top=Emu(0),
                    width=Emu(self.SLIDE_WIDTH),
                    height=Emu(self.SLIDE_HEIGHT),
                )
            except Exception as e:
                logger.warning(f"PNG嵌入失败 ({png_path}): {e}")
                self._add_placeholder_slide(slide, f"图片嵌入失败: {Path(png_path).name}")

        output_path = project_dir / "presentation.pptx"
        prs.save(str(output_path))

        return {
            "format": "pptx",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": len(png_paths),
        }

    async def _export_png_zip(
        self, project_dir: Path, png_paths: list[str], topic: str
    ) -> dict:
        """python-pptx不可用时，打包 PNG 为 ZIP"""
        output_path = project_dir / "presentation_slides.zip"
        with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for i, png_path in enumerate(png_paths):
                arcname = f"page_{i+1:02d}.png"
                zf.write(png_path, arcname)
        return {
            "format": "zip",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": len(png_paths),
            "note": "python-pptx未安装，已导出为PNG打包文件",
        }

    async def _export_pptx_with_images(
        self, project_id: str, svgs: list[str], topic: str, project_dir: Path
    ) -> dict:
        """方案A：SVG → PNG → PPTX"""
        from pptx import Presentation
        from pptx.util import Emu

        prs = Presentation()
        prs.slide_width = Emu(self.SLIDE_WIDTH)
        prs.slide_height = Emu(self.SLIDE_HEIGHT)

        # 使用空白布局
        blank_layout = prs.slide_layouts[6]  # 空白布局

        for i, svg_content in enumerate(svgs):
            slide = prs.slides.add_slide(blank_layout)

            try:
                # SVG → PNG
                png_data = cairosvg.svg2png(
                    bytestring=svg_content.encode('utf-8'),
                    output_width=1280,
                    output_height=720,
                )

                # PNG → Slide背景图
                img_stream = io.BytesIO(png_data)
                slide.shapes.add_picture(
                    img_stream,
                    left=Emu(0),
                    top=Emu(0),
                    width=Emu(self.SLIDE_WIDTH),
                    height=Emu(self.SLIDE_HEIGHT),
                )
            except Exception as e:
                logger.warning(f"第{i+1}页SVG渲染失败: {e}，使用占位符")
                self._add_placeholder_slide(slide, f"第{i+1}页 - 渲染失败: {str(e)[:50]}")

        output_path = project_dir / "presentation.pptx"
        prs.save(str(output_path))

        return {
            "format": "pptx",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": len(svgs),
        }

    async def _export_pptx_with_playwright(
        self, project_id: str, svgs: list[str], topic: str, project_dir: Path
    ) -> dict:
        """方案B：使用Playwright无头浏览器将SVG渲染为PNG，再嵌入PPTX
        注意：Playwright使用sync API + asyncio.to_thread避免事件循环兼容问题
        """
        import asyncio
        return await asyncio.to_thread(
            self._render_svgs_sync, svgs, project_dir
        )

    def _render_svgs_sync(
        self, svgs: list[str], project_dir: Path
    ) -> dict:
        """同步方法：在独立线程中运行Playwright渲染SVG"""
        from pptx import Presentation
        from pptx.util import Emu
        from playwright.sync_api import sync_playwright
        import tempfile

        prs = Presentation()
        prs.slide_width = Emu(self.SLIDE_WIDTH)
        prs.slide_height = Emu(self.SLIDE_HEIGHT)

        blank_layout = prs.slide_layouts[6]

        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})

                for i, svg_content in enumerate(svgs):
                    slide = prs.slides.add_slide(blank_layout)

                    try:
                        # 将SVG内容设置为页面内容
                        page.set_content(svg_content)
                        page.wait_for_timeout(200)

                        # 截图为PNG
                        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                            tmp_path = tmp.name

                        page.screenshot(path=tmp_path, full_page=False)

                        # 嵌入为全页图片
                        slide.shapes.add_picture(
                            tmp_path,
                            left=Emu(0),
                            top=Emu(0),
                            width=Emu(self.SLIDE_WIDTH),
                            height=Emu(self.SLIDE_HEIGHT),
                        )

                        # 清理临时文件
                        try:
                            os.unlink(tmp_path)
                        except Exception:
                            pass

                    except Exception as e:
                        logger.warning(f"第{i+1}页SVG渲染失败(Playwright): {e}")
                        self._add_placeholder_slide(slide, f"第{i+1}页 - 渲染失败: {str(e)[:50]}")
                        # 清理可能残留的临时文件
                        try:
                            os.unlink(tmp_path)
                        except Exception:
                            pass

            finally:
                browser.close()

        output_path = project_dir / "presentation.pptx"
        prs.save(str(output_path))

        return {
            "format": "pptx",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": len(svgs),
        }

    async def _export_pptx_placeholder(
        self, project_id: str, svgs: list[str], topic: str, project_dir: Path
    ) -> dict:
        """方案B：无cairosvg时，创建含文本占位的PPTX + 单独SVG文件"""
        from pptx import Presentation
        from pptx.util import Emu

        prs = Presentation()
        prs.slide_width = Emu(self.SLIDE_WIDTH)
        prs.slide_height = Emu(self.SLIDE_HEIGHT)

        blank_layout = prs.slide_layouts[6]

        # 保存SVG文件
        svg_dir = project_dir / "svgs"
        svg_dir.mkdir(exist_ok=True)

        for i, svg_content in enumerate(svgs):
            slide = prs.slides.add_slide(blank_layout)
            self._add_placeholder_slide(slide, f"第{i+1}页 - 请查看 svgs/page_{i+1:02d}.svg")

            # 保存SVG文件
            svg_path = svg_dir / f"page_{i+1:02d}.svg"
            svg_path.write_text(svg_content, encoding='utf-8')

        output_path = project_dir / "presentation.pptx"
        prs.save(str(output_path))

        return {
            "format": "pptx",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": len(svgs),
            "note": "cairosvg不可用，SVG文件已单独保存在svgs/目录",
        }

    async def _export_svg_zip(
        self, project_id: str, svgs: list[str], topic: str, project_dir: Path
    ) -> dict:
        """方案C：打包SVG为ZIP"""
        output_path = project_dir / "presentation_svgs.zip"

        with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for i, svg_content in enumerate(svgs):
                zf.writestr(f"page_{i+1:02d}.svg", svg_content)

            # 添加一个索引文件
            index = f"# {topic}\n\n共 {len(svgs)} 页SVG设计稿\n\n"
            index += "\n".join([f"- page_{i+1:02d}.svg" for i in range(len(svgs))])
            zf.writestr("README.md", index)

        return {
            "format": "zip",
            "path": str(output_path),
            "size_bytes": output_path.stat().st_size,
            "pages": len(svgs),
            "note": "python-pptx未安装，已导出为SVG打包文件",
        }

    def _add_placeholder_slide(self, slide, text: str):
        """添加占位文本到幻灯片"""
        from pptx.util import Inches, Pt
        from pptx.enum.text import PP_ALIGN

        txBox = slide.shapes.add_textbox(
            Inches(1), Inches(2.5), Inches(8), Inches(1.5)
        )
        tf = txBox.text_frame
        tf.text = text
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        tf.paragraphs[0].font.size = Pt(18)


# 全局导出器实例
exporter = PPTXExporter()
