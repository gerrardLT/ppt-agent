"""
视觉资源搜索系统
优先级: SiliconFlow AI 生图 → 搜索引擎找图 → 兜底
"""
import os
import re
import asyncio
import hashlib
import logging
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class ImageResult:
    """图片搜索结果"""
    url: str                          # 图片直接链接(下载后变为本地路径)
    download_url: str                 # 原始下载链接
    width: int = 0
    height: int = 0
    alt_text: str = ""
    source: str = ""                  # tavily/exa/web
    content_type: str = ""


class AssetSearchClient:
    """视觉资源搜索客户端 — 复用现有搜索引擎"""

    # 常见图片扩展名
    IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

    # 各类型通用风格修饰后缀
    STYLE_SUFFIX = {
        "photo": "professional photography, cinematic lighting, shallow depth of field, sharp focus, 4K ultra HD quality",
        "background": "seamless background, clean minimalist composition, subtle gradient, high resolution wallpaper",
        "illustration": "flat design illustration, clean vector art, vibrant colors, modern graphic design style",
        "icon": "simple flat icon, clean geometric lines, single color, centered composition, minimalist design",
    }

    # 主题感知风格修饰 — AI生成配图时追加到 prompt 末尾，确保图片风格与PPT主题一致
    THEME_IMAGE_STYLE = {
        "premium_dark": "dark moody atmosphere, cool blue tones, dramatic lighting",
        "clean_light": "bright clean environment, natural daylight, airy minimal feel",
        "warm_corporate": "warm professional setting, soft warm lighting, muted elegant tones",
        "tech_neon": "futuristic neon-lit environment, glowing cyan and purple accents, high-tech atmosphere",
        "nature_calm": "natural green environment, soft daylight, organic earthy tones, peaceful serene",
        "creative_bold": "bold vibrant setting, high contrast colors, dynamic magenta and yellow accents",
        "minimal_mono": "ultra-minimalist white environment, single accent color, Apple-style clean composition",
        "editorial_bold": "high contrast black and white, editorial magazine style, strong typography feel",
        "luxury_gold": "luxurious dark setting, golden warm highlights, premium elegant atmosphere",
        "gradient_modern": "soft pastel gradients, modern startup feel, vibrant yet clean composition",
        "soft_pastel": "gentle pastel colors, soft diffused lighting, warm friendly atmosphere",
        "government_red": "formal official setting, red and blue accents, authoritative professional tone",
        "consulting_navy": "corporate boardroom setting, deep navy tones, strategic analytical atmosphere, clean data-driven",
        "real_estate_luxury": "luxury interior or architecture, warm golden tones, high-end property photography",
        "medical_blue": "clean medical environment, bright blue-white tones, clinical professional lighting",
        "food_warmth": "warm appetizing setting, rich brown and orange tones, food photography lighting",
        "travel_vivid": "vibrant travel destination, bright natural sunlight, colorful cultural atmosphere",
        "sports_energy": "dynamic energetic setting, high contrast red and orange, motion blur action feel",
        "nonprofit_hope": "hopeful warm community setting, natural green tones, soft inspiring sunlight",
        "cyberpunk_dark": "cyberpunk neon-lit city, dark purple atmosphere, glowing pink and cyan accents",
    }

    def __init__(self):
        self._http_client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=30.0,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            )
        return self._http_client

    def _enhance_prompt(self, query: str, asset_type: str = "photo", image_prompt: str = "", theme: str = "", global_style: str = "") -> str:
        """
        将简短搜索词 + 类型风格修饰 + 主题风格 + 全局风格 → 高质量生图 prompt

        策略:
        - 有 global_style 时，拼接到 prompt 最前面（最高优先级，保证跨图风格统一）
        - 有 image_prompt 时，以其为主体追加风格后缀
        - 无 image_prompt 时，以 search_query 为主体追加风格后缀
        - 追加主题风格修饰，确保配图与PPT主题一致
        """
        base = image_prompt.strip() if image_prompt else query.strip()
        if not base:
            return query

        # 通用质量修饰（避免重复追加）
        quality_suffix = "high quality, professional, 4K resolution, highly detailed"

        # 类型特定风格
        type_style = self.STYLE_SUFFIX.get(asset_type, self.STYLE_SUFFIX["photo"])

        # 避免 prompt 过长（Flux schnell 最佳区间 30-80 词）
        word_count = len(base.split())
        # 主题风格修饰（始终追加，确保配图与主题一致）
        theme_style = self.THEME_IMAGE_STYLE.get(theme, "")

        # 构建主体 + 类型 + 主题部分
        if word_count > 50:
            parts = [base, quality_suffix]
            if theme_style:
                parts.append(theme_style)
        elif word_count > 20:
            parts = [base, type_style]
            if theme_style:
                parts.append(theme_style)
        else:
            parts = [base, type_style, quality_suffix]
            if theme_style:
                parts.append(theme_style)

        # 全局风格描述符拼接到最前面（最高优先级）
        if global_style:
            return global_style.strip() + ", " + ", ".join(parts)
        return ", ".join(parts)

    async def close(self):
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    # ========== 搜索方法 ==========

    async def search_images(
        self,
        query: str,
        max_results: int = 5,
    ) -> list[ImageResult]:
        """
        使用现有搜索引擎搜索图片（单次 Tavily 调用同时获取直接图片URL + 页面URL）

        策略:
        1. Tavily include_images=true — 一次调用同时获取 images[] 和 results[].url
        2. 从 results[].url 指向的页面中用 Jina Reader 提取更多图片
        """
        all_results: list[ImageResult] = []
        page_urls: list[str] = []

        # 单次 Tavily 调用：获取直接图片 + 相关页面URL
        if settings.tavily_api_key:
            try:
                client = await self._get_client()
                resp = await client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": settings.tavily_api_key,
                        "query": query,
                        "max_results": max(5, max_results),
                        "search_depth": "basic",
                        "include_images": True,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                # 提取 Tavily 直接返回的图片URL
                for img_url in data.get("images", []):
                    if isinstance(img_url, str) and self._is_valid_image_url(img_url):
                        all_results.append(ImageResult(
                            url=img_url,
                            download_url=img_url,
                            source="tavily",
                            alt_text=query,
                        ))

                # 从搜索结果中提取页面URL（供后续 Jina 提取）和直接图片URL
                for item in data.get("results", []):
                    url = item.get("url", "")
                    if self._is_image_url(url):
                        all_results.append(ImageResult(
                            url=url,
                            download_url=url,
                            source="tavily",
                            alt_text=item.get("title", query),
                        ))
                    elif url and url.startswith("http"):
                        page_urls.append(url)

                logger.info(f"Tavily 搜索 '{query}': {len(all_results)} 直接图片, {len(page_urls)} 页面")
            except Exception as e:
                logger.warning(f"Tavily 搜索失败: {e}")

        # 从页面中提取更多图片（复用上面已获取的 page_urls，无需再次调用 Tavily）
        if len(all_results) < max_results and page_urls:
            for page_url in page_urls[:3]:
                images = await self._extract_images_from_page(page_url)
                for img_url in images:
                    all_results.append(ImageResult(
                        url=img_url,
                        download_url=img_url,
                        source="web",
                        alt_text=query,
                    ))
                if len(all_results) >= max_results * 2:
                    break

        # 去重
        seen = set()
        unique = []
        for r in all_results:
            key = hashlib.md5(r.url.encode()).hexdigest()[:12]
            if key not in seen and self._is_valid_image_url(r.url):
                seen.add(key)
                unique.append(r)

        logger.info(f"图片搜索 '{query}': {len(unique)} 个有效结果")
        return unique[:max_results]

    async def _extract_images_from_page(self, url: str) -> list[str]:
        """使用 Jina Reader 读取页面，提取其中的图片URL（支持相对路径转绝对路径）"""
        try:
            client = await self._get_client()
            resp = await client.get(
                f"https://r.jina.ai/{url}",
                headers={"Accept": "text/markdown"},
            )
            if resp.status_code != 200:
                return []

            content = resp.text
            # 从 Markdown 中提取图片: ![alt](url) — 包含相对路径
            md_images = re.findall(r'!\[[^\]]*\]\(([^\s\)]+)\)', content)
            # 也从 HTML img 标签中提取（包含相对路径）
            html_images = re.findall(r'<img[^>]+src=["\']?([^\s"\'>]+)', content)

            all_images = md_images + html_images

            # 过滤并解析图片URL
            valid = []
            for img_url in all_images:
                img_url = img_url.rstrip(')')
                # 将相对路径转为绝对路径
                if img_url.startswith('//'):
                    img_url = 'https:' + img_url
                elif not img_url.startswith('http'):
                    # 统一处理 '/' 开头的绝对路径和 'images/...' 等相对路径
                    img_url = urljoin(url, img_url)
                # 跳过 data: URI 和无效路径
                if not img_url.startswith('http'):
                    continue
                if self._is_valid_image_url(img_url):
                    valid.append(img_url)

            return valid[:5]
        except Exception as e:
            logger.debug(f"页面图片提取失败 ({url[:60]}...): {e}")
            return []

    # ========== AI 生图（SiliconFlow）==========

    async def generate_image(
        self,
        prompt: str,
        save_dir: str,
        filename: Optional[str] = None,
        seed: Optional[int] = None,
    ) -> Optional[ImageResult]:
        """
        使用 SiliconFlow API 生成图片

        Args:
            prompt: 图片描述（英文效果更好）
            save_dir: 保存目录
            filename: 文件名（可选）
            seed: 固定种子（同一 PPT 所有图片使用同一个 seed 可保证风格一致）

        Returns:
            ImageResult，失败返回 None
        """
        if not settings.siliconflow_api_key:
            return None

        try:
            client = await self._get_client()
            req_json = {
                "model": settings.siliconflow_model,
                "prompt": prompt,
                "image_size": "1024x1024",
            }
            if seed is not None:
                req_json["seed"] = seed
            resp = await client.post(
                "https://api.siliconflow.com/v1/images/generations",
                headers={
                    "Authorization": f"Bearer {settings.siliconflow_api_key}",
                    "Content-Type": "application/json",
                },
                json=req_json,
                timeout=120.0,  # 生图可能较慢（~9s）
            )

            if resp.status_code != 200:
                logger.warning(f"SiliconFlow 生图失败 HTTP {resp.status_code}: {resp.text[:200]}")
                return None

            data = resp.json()

            # SiliconFlow .com 返回 {"images": [{"url": "..."}], "timings": {...}, "seed": ...}
            images_data = data.get("images", [])
            if not images_data:
                # 兼容 OpenAI 格式 {"data": [{"url": "..."}]}
                images_data = data.get("data", [])

            if not images_data:
                logger.warning("SiliconFlow 返回空图片列表")
                return None

            image_url = images_data[0].get("url", "")
            if not image_url:
                b64 = images_data[0].get("b64_json", "")
                if b64:
                    # base64 编码的图片，直接保存
                    import base64
                    save_path = Path(save_dir)
                    save_path.mkdir(parents=True, exist_ok=True)
                    if not filename:
                        prompt_hash = hashlib.md5(prompt.encode()).hexdigest()[:12]
                        filename = f"gen_{prompt_hash}.png"
                    file_path = save_path / filename
                    file_path.write_bytes(base64.b64decode(b64))
                    logger.info(f"SiliconFlow 生图成功(base64): {file_path}")
                    return ImageResult(
                        url=str(file_path),
                        download_url=str(file_path),
                        width=1024,
                        height=1024,
                        alt_text=prompt,
                        source="siliconflow",
                    )
                logger.warning("SiliconFlow 返回无有效图片数据")
                return None

            # URL 模式：下载图片（SiliconFlow URL 1小时过期，必须立即下载）
            local_path = await self.download_image(image_url, save_dir, filename)
            if local_path:
                logger.info(f"SiliconFlow 生图成功: {local_path}")
                return ImageResult(
                    url=local_path,
                    download_url=image_url,
                    width=1024,
                    height=1024,
                    alt_text=prompt,
                    source="siliconflow",
                )

            return None
        except Exception as e:
            logger.warning(f"SiliconFlow 生图异常: {e}")
            return None

    # ========== 下载方法 ==========

    # 图片大小限制
    MAX_IMAGE_SIZE = 20 * 1024 * 1024  # 20MB
    MIN_IMAGE_SIZE = 1024              # 1KB

    async def download_image(
        self,
        url: str,
        save_dir: str,
        filename: Optional[str] = None,
    ) -> Optional[str]:
        """
        下载图片到本地

        Returns:
            本地文件路径，失败返回 None
        """
        if not url:
            return None

        save_path = Path(save_dir)
        save_path.mkdir(parents=True, exist_ok=True)

        if not filename:
            url_hash = hashlib.md5(url.encode()).hexdigest()[:12]
            ext = self._guess_extension(url)
            filename = f"{url_hash}{ext}"

        file_path = save_path / filename

        if file_path.exists() and file_path.stat().st_size > 0:
            logger.debug(f"图片已缓存: {file_path}")
            return str(file_path)

        try:
            client = await self._get_client()
            resp = await client.get(url)

            if resp.status_code != 200:
                logger.debug(f"图片下载HTTP {resp.status_code}: {url[:60]}")
                return None

            # 检查文件大小上限（防止恶意大文件耗尽磁盘/内存）
            content_length = resp.headers.get("content-length")
            if content_length and int(content_length) > self.MAX_IMAGE_SIZE:
                logger.debug(f"图片过大 (Content-Length: {content_length}): {url[:60]}")
                return None

            # 验证是图片内容（content-type 和 URL 扩展名必须至少一个匹配）
            content_type = resp.headers.get("content-type", "")
            is_image_content = "image" in content_type
            is_image_ext = self._is_image_url(url)
            if not is_image_content and not is_image_ext:
                logger.debug(f"非图片内容 ({content_type}): {url[:60]}")
                return None

            # 检查实际下载大小
            if len(resp.content) > self.MAX_IMAGE_SIZE:
                logger.debug(f"图片过大 ({len(resp.content)} bytes): {url[:60]}")
                return None

            # 检查文件大小下限（至少1KB才算有效图片）
            if len(resp.content) < self.MIN_IMAGE_SIZE:
                logger.debug(f"图片过小 ({len(resp.content)} bytes): {url[:60]}")
                return None

            file_path.write_bytes(resp.content)
            logger.debug(f"图片下载成功: {file_path} ({len(resp.content)} bytes)")
            return str(file_path)
        except Exception as e:
            logger.debug(f"图片下载失败 ({url[:60]}...): {e}")
            return None

    # ========== 组合方法 ==========

    async def search_and_download(
        self,
        query: str,
        save_dir: str,
        max_results: int = 1,
        image_prompt: str = "",
        asset_type: str = "photo",
        theme: str = "",
        global_style: str = "",
        seed: Optional[int] = None,
    ) -> list[ImageResult]:
        """
        获取图片: AI生图优先 → 搜索引擎兜底

        Args:
            query: 简短搜索关键词（用于搜索引擎）
            save_dir: 保存目录
            max_results: 最大结果数
            image_prompt: 详细生图提示词（可选，优先用于AI生图）
            asset_type: 资源类型（photo|background|illustration|icon）
            theme: 设计主题名称（用于配图风格适配）
            global_style: 全局视觉风格描述符（30-50词英文，所有图片统一前缀）
            seed: 固定种子（同一 PPT 所有图片使用同一个 seed）
        """
        downloaded = []

        # 策略1: AI 生图（如果配置了 SiliconFlow）
        if settings.siliconflow_api_key:
            # 构建增强 prompt: image_prompt 优先，search_query 兜底，global_style 拼最前
            enhanced_prompt = self._enhance_prompt(
                query=query,
                asset_type=asset_type,
                image_prompt=image_prompt,
                theme=theme,
                global_style=global_style,
            )
            logger.debug(f"生图prompt: {enhanced_prompt}")

            for i in range(max_results):
                filename = f"gen_{hashlib.md5(f'{query}_{i}'.encode()).hexdigest()[:12]}.png"
                result = await self.generate_image(
                    prompt=enhanced_prompt,
                    save_dir=save_dir,
                    filename=filename,
                    seed=seed,
                )
                if result:
                    downloaded.append(result)
                if len(downloaded) >= max_results:
                    break

            if downloaded:
                logger.info(f"AI生图 '{query}': {len(downloaded)}/{max_results} 成功")
                return downloaded

            logger.info(f"AI生图失败，回退搜索引擎: '{query}'")

        # 策略2: 搜索引擎找图（兜底）
        results = await self.search_images(query, max_results=max_results * 3)

        if not results:
            return []

        for result in results:
            if len(downloaded) >= max_results:
                break
            local_path = await self.download_image(result.download_url, save_dir)
            if local_path:
                result.url = local_path
                # 尝试读取实际图片尺寸
                try:
                    from PIL import Image
                    with Image.open(local_path) as img:
                        result.width, result.height = img.size
                except Exception:
                    pass  # PIL 不可用或图片损坏，保留 0
                downloaded.append(result)

        logger.info(f"搜索引擎找图 '{query}': {len(downloaded)}/{max_results} 成功")
        return downloaded

    async def batch_acquire_assets(
        self,
        asset_requirements: list[dict],
        save_dir: str,
        max_concurrent: int = 3,
        theme: str = "",
        global_style: str = "",
        seed: Optional[int] = None,
    ) -> list[dict]:
        """
        批量获取视觉资源

        Args:
            asset_requirements: [{"page_index": 1, "asset_type": "photo", "search_query": "..."}]
            save_dir: 保存目录
            max_concurrent: 最大并发下载数
            theme: 设计主题名称（用于配图风格适配）
            global_style: 全局视觉风格描述符（30-50词英文，所有图片统一前缀）
            seed: 固定种子（同一 PPT 所有图片使用同一个 seed，保证风格一致）

        Returns:
            填充了 url/local_path 的资源列表
        """
        if not asset_requirements:
            return []

        semaphore = asyncio.Semaphore(max_concurrent)
        results = []

        async def _acquire_one(req: dict) -> dict:
            async with semaphore:
                query = req.get("search_query", "")
                if not query:
                    return req

                # 优先使用 image_prompt（详细生图描述），search_query 作兜底
                image_prompt = req.get("image_prompt", "")
                asset_type = req.get("asset_type", "photo")

                images = await self.search_and_download(
                    query=query,
                    save_dir=save_dir,
                    max_results=1,
                    image_prompt=image_prompt,
                    asset_type=asset_type,
                    theme=theme,
                    global_style=global_style,
                    seed=seed,
                )

                if images:
                    img = images[0]
                    req["url"] = img.url
                    req["local_path"] = img.url  # 下载后 url 已是本地路径
                    req["alt_text"] = img.alt_text
                    req["source"] = img.source
                    req["width"] = img.width
                    req["height"] = img.height

                return req

        tasks = [_acquire_one(req) for req in asset_requirements]
        acquired = await asyncio.gather(*tasks, return_exceptions=True)

        for item in acquired:
            if isinstance(item, Exception):
                logger.warning(f"资源获取失败: {item}")
                continue
            results.append(item)

        logger.info(f"批量资源获取: {len(results)}/{len(asset_requirements)} 成功")
        return results

    # ========== 工具方法 ==========

    def _is_valid_image_url(self, url: str) -> bool:
        """判断URL是否为有效的图片URL"""
        if not url or not url.startswith("http"):
            return False
        # 排除明显非图片URL（仅匹配路径中的子串，避免误杀合法图片）
        exclude_patterns = [
            'logo', 'icon', 'favicon', 'avatar', 'sprite',
            'pixel', 'tracking', 'analytics', 'ads',
            '.svg', '.gif', '1x1', 'spacer',
        ]
        url_lower = url.lower()
        for pattern in exclude_patterns:
            if pattern in url_lower:
                return False
        # 至少包含一个路径分隔符
        return '/' in url.split('://', 1)[-1]

    def _is_image_url(self, url: str) -> bool:
        """判断URL是否直接指向图片文件"""
        url_lower = url.lower().split('?')[0]
        return any(url_lower.endswith(ext) for ext in self.IMAGE_EXTENSIONS)

    def _guess_extension(self, url: str) -> str:
        """从URL推断文件扩展名"""
        url_path = url.lower().split('?')[0]
        for ext in self.IMAGE_EXTENSIONS:
            if url_path.endswith(ext):
                return ext
        return ".jpg"  # 默认


# 全局实例
asset_client = AssetSearchClient()
