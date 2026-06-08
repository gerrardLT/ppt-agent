"""
文档解析工具
支持 PDF / DOCX / TXT 文档内容提取，用于上传文档后融入 PPT 生成流程
"""
import logging
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class DocumentContent:
    """文档解析结果"""
    text: str                            # 提取的完整文本内容
    file_name: str = ""                  # 原始文件名
    file_type: str = ""                  # pdf / docx / txt
    page_count: int = 1                  # PDF 页数（TXT/DOCX 为 1）
    has_tables: bool = False             # 是否包含表格（DOCX）
    char_count: int = 0                  # 字符数
    summary: str = ""                    # 内容摘要（前 500 字）

    def truncate(self, max_chars: int = 8000) -> str:
        """返回截断后的文本（用于注入 prompt，防止超出上下文窗口）"""
        if len(self.text) <= max_chars:
            return self.text
        return self.text[:max_chars] + f"\n\n... [已截断，原文共 {len(self.text)} 字符]"


class DocumentParser:
    """文档解析器 — 支持 PDF / DOCX / TXT"""

    SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".text", ".md"}

    async def parse(self, file_path: str, file_type: Optional[str] = None) -> DocumentContent:
        """
        解析文档，返回 DocumentContent

        Args:
            file_path: 文档绝对路径
            file_type: 文件类型（pdf/docx/txt），None 时从扩展名推断

        Returns:
            DocumentContent 包含提取的文本

        Raises:
            ValueError: 不支持的文件类型
            FileNotFoundError: 文件不存在
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"文档不存在: {file_path}")

        if not file_type:
            file_type = self._detect_type(path)

        logger.info(f"开始解析文档: {path.name} (类型={file_type})")

        if file_type == "pdf":
            return await self._parse_pdf(path)
        elif file_type == "docx":
            return await self._parse_docx(path)
        elif file_type == "doc":
            # .doc 是旧版二进制格式，python-docx 不支持
            # 先尝试 docx 解析，失败则回退文本
            logger.warning(".doc 为旧版格式，尝试解析中...")
            return await self._parse_doc(path)
        elif file_type in ("txt", "text", "md"):
            return await self._parse_text(path)
        else:
            raise ValueError(f"不支持的文档类型: {file_type}")

    def _detect_type(self, path: Path) -> str:
        """从文件扩展名推断类型"""
        ext = path.suffix.lower()
        type_map = {
            ".pdf": "pdf",
            ".docx": "docx",
            ".doc": "doc",
            ".txt": "txt",
            ".text": "txt",
            ".md": "txt",
        }
        ft = type_map.get(ext)
        if not ft:
            raise ValueError(f"无法识别的文件扩展名: {ext}")
        return ft

    async def _parse_pdf(self, path: Path) -> DocumentContent:
        """解析 PDF — 使用 PyMuPDF (fitz)"""
        try:
            import fitz  # PyMuPDF
        except ImportError:
            logger.warning("PyMuPDF 未安装，回退到文本读取")
            return await self._parse_text(path)

        try:
            doc = fitz.open(str(path))
            pages_text = []
            for page in doc:
                pages_text.append(page.get_text())
            doc.close()

            full_text = "\n\n".join(pages_text).strip()
            logger.info(f"PDF 解析完成: {len(pages_text)} 页, {len(full_text)} 字符")

            return DocumentContent(
                text=full_text,
                file_name=path.name,
                file_type="pdf",
                page_count=len(pages_text),
                char_count=len(full_text),
                summary=full_text[:500] if full_text else "",
            )
        except Exception as e:
            logger.error(f"PDF 解析失败: {e}")
            # 回退：尝试以纯文本读取
            return await self._parse_text(path)

    async def _parse_doc(self, path: Path) -> DocumentContent:
        """解析旧版 .doc 格式 — 尝试 antiword / python-docx 回退"""
        # 1. 尝试 antiword（如果已安装）
        import subprocess
        try:
            result = subprocess.run(
                ['antiword', str(path)],
                capture_output=True, timeout=30
            )
            if result.returncode == 0:
                text = result.stdout.decode('utf-8', errors='replace').strip()
                if len(text) > 50:
                    logger.info(f".doc 解析成功 (antiword): {len(text)} 字符")
                    return DocumentContent(
                        text=text, file_name=path.name, file_type="doc",
                        page_count=1, char_count=len(text),
                        summary=text[:500],
                    )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        # 2. 回退：尝试以 GBK/UTF-8 读文本（.doc 二进制会乱码，但比报错好）
        logger.warning(f".doc 文件无法正确解析，将尝试文本提取")
        return await self._parse_text(path)

    async def _parse_docx(self, path: Path) -> DocumentContent:
        """解析 DOCX — 使用 python-docx"""
        try:
            import docx
        except ImportError:
            logger.warning("python-docx 未安装，回退到文本读取")
            return await self._parse_text(path)

        try:
            doc = docx.Document(str(path))

            paragraphs = []
            has_tables = False

            for para in doc.paragraphs:
                text = para.text.strip()
                if text:
                    paragraphs.append(text)

            # 提取表格内容
            tables_text = []
            if doc.tables:
                has_tables = True
                for i, table in enumerate(doc.tables):
                    rows_data = []
                    for row in table.rows:
                        row_cells = [cell.text.strip() for cell in row.cells]
                        rows_data.append(" | ".join(row_cells))
                    if rows_data:
                        tables_text.append(f"\n[表格 {i+1}]\n" + "\n".join(rows_data))

            full_text = "\n".join(paragraphs)
            if tables_text:
                full_text += "\n\n" + "\n".join(tables_text)
            full_text = full_text.strip()

            logger.info(f"DOCX 解析完成: {len(paragraphs)} 段落, {len(doc.tables)} 表格, {len(full_text)} 字符")

            return DocumentContent(
                text=full_text,
                file_name=path.name,
                file_type="docx",
                page_count=1,
                has_tables=has_tables,
                char_count=len(full_text),
                summary=full_text[:500] if full_text else "",
            )
        except Exception as e:
            logger.error(f"DOCX 解析失败: {e}")
            return await self._parse_text(path)

    async def _parse_text(self, path: Path) -> DocumentContent:
        """解析纯文本 / Markdown"""
        try:
            # 尝试 UTF-8
            full_text = path.read_text(encoding="utf-8").strip()
        except UnicodeDecodeError:
            # 回退 GBK（中文 Windows 常见）
            full_text = path.read_text(encoding="gbk", errors="replace").strip()

        ext = path.suffix.lower()
        file_type = "md" if ext == ".md" else "txt"

        logger.info(f"文本解析完成: {len(full_text)} 字符")

        return DocumentContent(
            text=full_text,
            file_name=path.name,
            file_type=file_type,
            page_count=1,
            char_count=len(full_text),
            summary=full_text[:500] if full_text else "",
        )

    def is_supported(self, file_path: str) -> bool:
        """检查文件是否为支持的类型"""
        return Path(file_path).suffix.lower() in self.SUPPORTED_EXTENSIONS


# 全局单例
document_parser = DocumentParser()
