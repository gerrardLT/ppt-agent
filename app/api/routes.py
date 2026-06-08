"""
PPT Agent REST API 路由
"""
import uuid
import time
import logging
import shutil
from typing import Optional
from pathlib import Path

from fastapi import APIRouter, HTTPException, BackgroundTasks, UploadFile, File, Form
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.models.state import StateMachine, Phase, PhaseStatus
from app.engine.checkpoint import CheckpointManager
from app.feedback.progress import ProgressTracker
from app.feedback.reporter import Reporter
from app.orchestrator import Orchestrator
from app.config import settings as app_settings
from app import database as db
from app.engine.metrics import metrics_collector

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["PPT Agent"])

# 进度追踪器保留内存（实时临时数据）
progress_trackers: dict[str, ProgressTracker] = {}


class GenerateRequest(BaseModel):
    topic: str
    preferences: dict = {}
    auto_advance: bool = True
    brand_id: Optional[str] = None


class ReviseRequest(BaseModel):
    feedback: str
    target_phase: Optional[str] = None


class AnswerRequest(BaseModel):
    answers: dict  # {"q1": "面向投资人", "q2": "重点展示技术架构", "q3": "标准版12-18页"}


class ChatRequest(BaseModel):
    message: str
    project_id: Optional[str] = None


# ── 品牌管理 ─────────────────────────────────────────────

_BRAND_UPLOAD_DIR = Path(app_settings.output_dir) / "_brands"
_ACCEPTED_LOGO_TYPES = {"image/png", "image/jpeg", "image/svg+xml", "image/webp"}
_MAX_LOGO_SIZE = 5 * 1024 * 1024  # 5MB


@router.post("/brands")
async def create_brand(
    name: str = Form(...),
    primary_color: str = Form(...),
    secondary_color: str = Form(...),
    accent_color: str = Form(None),
    bg_preference: str = Form("auto"),
    logo: UploadFile = File(None),
):
    """创建品牌配置：上传 logo + 品牌色，返回 brand_id"""
    import base64
    import mimetypes

    brand_id = str(uuid.uuid4())[:8]
    logo_path = None
    logo_data_uri = None

    # 处理 logo 上传
    if logo and logo.filename:
        # 验证格式
        content_type = logo.content_type or mimetypes.guess_type(logo.filename)[0] or ""
        if content_type not in _ACCEPTED_LOGO_TYPES:
            raise HTTPException(400, f"不支持的 logo 格式: {content_type}，仅支持 PNG/JPG/SVG/WebP")

        # 读取文件
        content = await logo.read()
        if len(content) > _MAX_LOGO_SIZE:
            raise HTTPException(400, f"Logo 文件过大 ({len(content)} bytes)，最大 5MB")

        # 保存文件
        brand_dir = _BRAND_UPLOAD_DIR / brand_id
        brand_dir.mkdir(parents=True, exist_ok=True)

        ext = Path(logo.filename).suffix.lower() or ".png"
        logo_path = str(brand_dir / f"logo{ext}")
        Path(logo_path).write_bytes(content)

        # 转换为 base64 data URI
        mime = content_type
        b64 = base64.b64encode(content).decode("ascii")
        logo_data_uri = f"data:{mime};base64,{b64}"

    # 验证颜色格式
    import re
    hex_pattern = re.compile(r"^#[0-9A-Fa-f]{6}$")
    if not hex_pattern.match(primary_color):
        raise HTTPException(400, f"主色格式无效: {primary_color}，需要 #RRGGBB 格式")
    if not hex_pattern.match(secondary_color):
        raise HTTPException(400, f"次色格式无效: {secondary_color}，需要 #RRGGBB 格式")
    if accent_color and not hex_pattern.match(accent_color):
        raise HTTPException(400, f"强调色格式无效: {accent_color}，需要 #RRGGBB 格式")

    # 存储到数据库
    result = await db.create_brand(
        brand_id=brand_id,
        name=name,
        primary_color=primary_color,
        secondary_color=secondary_color,
        logo_path=logo_path,
        logo_data_uri=logo_data_uri,
        accent_color=accent_color,
        bg_preference=bg_preference,
    )

    logger.info(f"品牌创建成功: {name} (id={brand_id}, logo={'有' if logo_path else '无'})")
    return result


@router.get("/brands/{brand_id}")
async def get_brand(brand_id: str):
    """获取品牌配置"""
    brand_data = await db.get_brand(brand_id)
    if not brand_data:
        raise HTTPException(status_code=404, detail="品牌不存在")
    return brand_data


# ── PPT 生成 ─────────────────────────────────────────────


@router.post("/generate")
async def generate_ppt(request: GenerateRequest, background_tasks: BackgroundTasks):
    """启动新的PPT生成任务（JSON 格式）"""
    project_id = str(uuid.uuid4())[:8]
    await db.create_project(project_id, request.topic, request.preferences)
    progress_trackers[project_id] = ProgressTracker()

    # 如果指定了品牌，存储 brand_id 到项目
    if request.brand_id:
        await db.update_project(project_id, brand_id=request.brand_id)

    # 后台启动第一个阶段
    background_tasks.add_task(_run_phase, project_id, auto_advance=request.auto_advance)

    return {
        "project_id": project_id,
        "status": "created",
        "message": f"PPT生成任务已创建，主题：{request.topic}",
        "current_phase": "intent",
    }


@router.post("/generate-with-files")
async def generate_ppt_with_files(
    background_tasks: BackgroundTasks,
    topic: str = Form(...),
    auto_advance: bool = Form(True),
    brand_id: str = Form(None),
    files: list[UploadFile] = File(default=[]),
):
    """启动新的PPT生成任务，支持上传文档（multipart/form-data）

    支持文件类型：PDF、DOCX、TXT、MD
    """
    from app.tools.document_parser import document_parser, DocumentContent

    project_id = str(uuid.uuid4())[:8]
    preferences: dict = {}
    uploaded_docs: list[dict] = []

    # 保存并解析上传文件
    if files:
        uploads_dir = Path(app_settings.output_dir) / project_id / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)

        for uploaded_file in files:
            if not uploaded_file.filename:
                continue

            # 安全检查：文件名消毒
            safe_name = Path(uploaded_file.filename).name.replace("..", "_")
            save_path = uploads_dir / safe_name

            if not document_parser.is_supported(str(save_path)):
                logger.warning(f"跳过不支持的文件类型: {safe_name}")
                continue

            # 保存文件
            content = await uploaded_file.read()
            save_path.write_bytes(content)
            logger.info(f"文件已保存: {save_path} ({len(content)} bytes)")

            # 解析文档
            try:
                doc_content = await document_parser.parse(str(save_path))
                uploaded_docs.append({
                    "file_name": safe_name,
                    "file_type": doc_content.file_type,
                    "page_count": doc_content.page_count,
                    "char_count": doc_content.char_count,
                    "has_tables": doc_content.has_tables,
                    "text": doc_content.text,
                    "summary": doc_content.summary,
                    "path": str(save_path),
                })
                logger.info(f"文档解析成功: {safe_name} ({doc_content.char_count} 字符)")
            except Exception as e:
                logger.warning(f"文档解析失败 ({safe_name}): {e}")

    if uploaded_docs:
        preferences["uploaded_docs"] = uploaded_docs
        logger.info(f"项目 {project_id} 共上传解析了 {len(uploaded_docs)} 个文档")

    await db.create_project(project_id, topic, preferences)
    progress_trackers[project_id] = ProgressTracker()

    if brand_id:
        await db.update_project(project_id, brand_id=brand_id)

    background_tasks.add_task(_run_phase, project_id, auto_advance=auto_advance)

    return {
        "project_id": project_id,
        "status": "created",
        "message": f"PPT生成任务已创建，主题：{topic}" + (
            f"，已上传 {len(uploaded_docs)} 个文档" if uploaded_docs else ""
        ),
        "current_phase": "intent",
        "uploaded_docs": [
            {"file_name": d["file_name"], "file_type": d["file_type"],
             "char_count": d["char_count"], "page_count": d["page_count"]}
            for d in uploaded_docs
        ],
    }


@router.post("/parse-documents")
async def parse_documents(files: list[UploadFile] = File(...)):
    """独立文档解析接口：上传文件并返回解析结果（不创建项目）"""
    from app.tools.document_parser import document_parser
    from app.tools.llm import LLMClient
    import tempfile

    llm = LLMClient()

    async def _llm_summarize(text: str, file_name: str) -> str:
        """调用 LLM 生成文档摘要，失败时回退截断"""
        if len(text) < 200:
            return text
        truncated = text[:6000]  # 最多给 LLM 6000 字做输入
        try:
            resp = await llm.generate_with_messages(
                [
                    {"role": "system", "content": "你是一个文档摘要助手。用中文为给定文档生成一段简洁准确的摘要，突出核心主题、关键数据和主要结论。不超过 200 字。直接输出摘要内容，不要加前缀。"},
                    {"role": "user", "content": f"文档名称：{file_name}\n\n文档内容：\n{truncated}"},
                ],
                max_tokens=300,
                temperature=0.3,
            )
            if resp.success and resp.content.strip():
                return resp.content.strip()
        except Exception as e:
            logger.warning(f"LLM 摘要生成失败: {e}")
        # 回退
        return text[:500]

    results = []
    try:
        for uploaded_file in files:
            if not uploaded_file.filename:
                continue

            ext = Path(uploaded_file.filename).suffix.lower()
            if ext.lstrip('.') not in ('pdf', 'docx', 'doc', 'txt', 'text', 'md'):
                results.append({
                    "file_name": uploaded_file.filename,
                    "error": f"不支持的文件类型: {ext}",
                })
                continue

            # 写入临时文件进行解析
            tmp_path = None
            try:
                content = await uploaded_file.read()
                with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                    tmp.write(content)
                    tmp_path = tmp.name

                doc = await document_parser.parse(tmp_path)

                # LLM 智能摘要
                summary = await _llm_summarize(doc.text, doc.file_name or uploaded_file.filename)

                results.append({
                    "file_name": doc.file_name or uploaded_file.filename,
                    "file_type": doc.file_type,
                    "page_count": doc.page_count,
                    "char_count": doc.char_count,
                    "has_tables": doc.has_tables,
                    "summary": summary,
                    "text": doc.text,  # 返回完整解析文本
                })
            except Exception as e:
                logger.warning(f"文档解析失败 ({uploaded_file.filename}): {e}")
                results.append({
                    "file_name": uploaded_file.filename,
                    "error": str(e),
                })
            finally:
                # 确保临时文件始终被清理
                if tmp_path:
                    Path(tmp_path).unlink(missing_ok=True)
    finally:
        await llm.close()

    # 从所有文档摘要中生成主题建议
    suggested_topic = ""
    try:
        summaries = [r.get("summary", "") for r in results if r.get("summary") and not r.get("error")]
        if summaries:
            combined = "\n".join(f"- {s[:200]}" for s in summaries[:3])
            topic_resp = await llm.generate_with_messages(
                [
                    {"role": "system", "content": "根据以下文档摘要，生成一个简短的PPT主题建议（不超过15个字）。只输出主题文字，不要加引号或前缀。"},
                    {"role": "user", "content": combined},
                ],
                max_tokens=50,
                temperature=0.3,
            )
            if topic_resp.success and topic_resp.content.strip():
                suggested_topic = topic_resp.content.strip().strip('"\'')
    except Exception as e:
        logger.warning(f"主题建议生成失败: {e}")

    return {"documents": results, "suggested_topic": suggested_topic}


@router.get("/project/{project_id}")
async def get_project(project_id: str):
    """获取项目状态"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    # 提取上传文档摘要（不含完整 text，只返回元数据）
    raw_docs = project.get("preferences", {}).get("uploaded_docs", [])
    uploaded_docs = [
        {
            "file_name": d.get("file_name", ""),
            "file_type": d.get("file_type", ""),
            "page_count": d.get("page_count", 0),
            "char_count": d.get("char_count", 0),
            "has_tables": d.get("has_tables", False),
            "summary": d.get("summary", ""),
        }
        for d in raw_docs
    ] if raw_docs else None

    return {
        "id": project_id,
        "topic": project["topic"],
        "status": project["status"],
        "current_phase": project["current_phase"],
        "phase_status": project["phase_status"],
        "phases_output": {k: _summarize_output(v) for k, v in project["phases_output"].items()},
        "inquiry_data": project.get("preferences", {}).get("_inquiry_data"),
        "uploaded_docs": uploaded_docs,
        "created_at": project["created_at"],
        "updated_at": project["updated_at"],
    }


@router.post("/project/{project_id}/confirm")
async def confirm_phase(project_id: str, background_tasks: BackgroundTasks):
    """确认当前阶段，推进到下一步"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    if project["phase_status"] != "waiting_user":
        raise HTTPException(status_code=400, detail=f"当前阶段状态为 {project['phase_status']}，无法确认")

    # 推进到下一阶段
    sm = StateMachine(
        current_phase=Phase(project["current_phase"]),
        phase_status=PhaseStatus.COMPLETED,
    )
    if sm.advance():
        # 推进到 completed 阶段时，标记项目完成
        if sm.current_phase == Phase.COMPLETED:
            await db.update_project(project_id,
                current_phase="completed",
                phase_status="completed",
                status="completed",
            )
            await _record_project_metrics(project_id)
            return {"message": "所有阶段已完成", "status": "completed"}

        await db.update_project(project_id,
            current_phase=sm.current_phase.value,
            phase_status=sm.phase_status.value,
        )
        background_tasks.add_task(_run_phase, project_id)
        return {"message": "已确认，进入下一阶段", "current_phase": sm.current_phase.value}
    else:
        await db.update_project(project_id, status="completed")
        return {"message": "所有阶段已完成", "status": "completed"}


@router.post("/project/{project_id}/revise")
async def revise_phase(project_id: str, request: ReviseRequest, background_tasks: BackgroundTasks):
    """修改当前阶段的输出"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    if project["phase_status"] != "waiting_user":
        raise HTTPException(status_code=400, detail="当前阶段未等待用户确认")

    await db.update_project(project_id,
        phase_status="pending",
        revision_feedback=request.feedback,
    )
    background_tasks.add_task(_run_phase, project_id)
    return {"message": "已收到修改意见，正在重新执行当前阶段", "current_phase": project["current_phase"]}


@router.post("/project/{project_id}/answer")
async def answer_inquiry(project_id: str, request: AnswerRequest, background_tasks: BackgroundTasks):
    """回答 Intent 阶段的追问问题，重新执行 Intent 解析"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    if project["current_phase"] != "intent":
        raise HTTPException(status_code=400, detail="当前不在 intent 阶段")

    if project["phase_status"] != "waiting_user":
        raise HTTPException(status_code=400, detail=f"当前阶段状态为 {project['phase_status']}，无法接收回答")

    # 校验追问是否真正触发过
    existing_prefs = project.get("preferences", {}) or {}
    if "_inquiry_data" not in existing_prefs:
        raise HTTPException(status_code=400, detail="当前项目未触发追问，无法接收回答")

    # 将用户回答存入 preferences
    await db.update_project(project_id,
        phase_status="pending",
        preferences={**existing_prefs, "inquiry_answers": request.answers},
    )

    # 重新执行 Intent 阶段
    background_tasks.add_task(_run_phase, project_id, auto_advance=True)

    return {
        "message": "已收到您的回答，正在分析需求...",
        "current_phase": "intent",
    }


@router.post("/project/{project_id}/rollback")
async def rollback_phase(project_id: str, background_tasks: BackgroundTasks):
    """回退到上一个阶段"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    # 已完成项目不允许回退
    if project.get("status") == "completed" or project.get("current_phase") == "completed":
        raise HTTPException(status_code=400, detail="项目已完成，无法回退")

    # 正在处理中的项目不允许回退
    _check_not_in_progress(project)

    phase_order = [p.value for p in Phase]
    current_idx = phase_order.index(project["current_phase"])
    if current_idx <= 0:
        raise HTTPException(status_code=400, detail="已在第一个阶段，无法回退")

    prev_phase = phase_order[current_idx - 1]
    await db.update_project(project_id,
        current_phase=prev_phase,
        phase_status="pending",
    )
    background_tasks.add_task(_run_phase, project_id)
    return {"message": f"已回退到 {prev_phase} 阶段", "current_phase": prev_phase}


@router.get("/project/{project_id}/output")
async def get_output(project_id: str):
    """获取最终输出"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    if project["status"] != "completed":
        raise HTTPException(status_code=400, detail="项目尚未完成")

    reporter = Reporter()
    report = reporter.generate_report(
        project_id=project_id,
        topic=project["topic"],
        phases_output=project["phases_output"],
    )

    design_output = project["phases_output"].get("design", [])

    # 判断输出类型: PNG路径列表(新) 或 SVG字符串列表(旧)
    png_urls = []
    svgs = []
    animated_urls = []
    if design_output:
        if isinstance(design_output, list) and design_output:
            first = design_output[0]
            if isinstance(first, str) and (first.endswith('.png') or first.endswith('.jpg')):
                # 新流程: PNG 文件路径列表
                for i, png_path in enumerate(design_output):
                    png_urls.append(f"/api/project/{project_id}/slides/page_{i+1:02d}.png")
                    animated_urls.append(f"/api/project/{project_id}/animated/page_{i+1:02d}.html")
            else:
                # 旧流程: SVG 字符串列表
                svgs = design_output

    return {
        "project_id": project_id,
        "report": reporter.format_report_text(report),
        "svgs": svgs,
        "png_urls": png_urls,
        "animated_urls": animated_urls,
        "qa_score": report.qa_score,
        "qa_passed": report.qa_passed,
    }


@router.get("/project/{project_id}/slides/{filename}")
async def get_slide_image(project_id: str, filename: str):
    """获取幻灯片PNG图片"""
    import re
    # 安全检查: 只允许 page_XX.png 格式
    if not re.match(r'^page_\d{2}\.png$', filename):
        raise HTTPException(status_code=400, detail="无效的文件名")

    # 验证项目存在
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    from app.config import settings as app_settings
    from pathlib import Path
    slide_path = Path(app_settings.output_dir) / project_id / "slides" / filename
    if not slide_path.exists():
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(str(slide_path), media_type="image/png")


@router.get("/project/{project_id}/animated/{filename}")
async def get_animated_slide(project_id: str, filename: str):
    """获取动画 HTML 幻灯片"""
    import re as _re
    # 安全检查: 只允许 page_XX.html 格式
    if not _re.match(r'^page_\d{2}\.html$', filename):
        raise HTTPException(status_code=400, detail="无效的文件名")

    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    from app.config import settings as app_settings
    from pathlib import Path
    html_path = Path(app_settings.output_dir) / project_id / "slides_animated" / filename
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="动画文件不存在")
    return FileResponse(str(html_path), media_type="text/html; charset=utf-8")


@router.get("/project/{project_id}/animated-viewer")
async def animated_viewer(project_id: str):
    """返回全屏 iframe 动画播放器 HTML"""
    import re as _re

    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    from app.config import settings as app_settings
    from pathlib import Path
    animated_dir = Path(app_settings.output_dir) / project_id / "slides_animated"
    html_files = sorted(animated_dir.glob("page_*.html")) if animated_dir.exists() else []

    if not html_files:
        raise HTTPException(status_code=404, detail="无动画文件")

    total_pages = len(html_files)
    base_url = f"/api/project/{project_id}/animated"

    viewer_html = f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>演示模式</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ background:#0B1120; font-family:system-ui,sans-serif; overflow:hidden; height:100vh; }}
#viewer {{ width:100%; height:100%; position:relative; }}
#slide-frame {{ width:100%; height:100%; border:none; background:#0F172A; }}
#controls {{ position:fixed; bottom:0; left:0; right:0; height:56px; background:rgba(11,17,32,0.95);
  display:flex; align-items:center; justify-content:center; gap:16px; z-index:10;
  border-top:1px solid rgba(255,255,255,0.06); backdrop-filter:blur(8px); }}
.nav-btn {{ background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.1); color:#F8FAFC;
  width:40px; height:40px; border-radius:8px; cursor:pointer; display:flex; align-items:center;
  justify-content:center; transition:all 0.15s; }}
.nav-btn:hover {{ background:rgba(255,255,255,0.15); }}
.nav-btn:disabled {{ opacity:0.3; cursor:default; }}
#page-info {{ color:#94A3B8; font-size:14px; min-width:80px; text-align:center; }}
#close-btn {{ position:fixed; top:12px; right:12px; z-index:10; background:rgba(255,255,255,0.08);
  border:1px solid rgba(255,255,255,0.1); color:#F8FAFC; width:36px; height:36px; border-radius:8px;
  cursor:pointer; display:flex; align-items:center; justify-content:center; transition:all 0.15s; }}
#close-btn:hover {{ background:rgba(255,255,255,0.2); }}
</style>
</head>
<body>
<button id="close-btn" onclick="window.close()" title="关闭 (ESC)">
  <svg width="18" height="18" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" d="M6 18L18 6M6 6l12 12"/>
  </svg>
</button>
<div id="viewer">
  <iframe id="slide-frame" src="{base_url}/page_01.html"></iframe>
</div>
<div id="controls">
  <button class="nav-btn" id="prev-btn" onclick="go(-1)" disabled>
    <svg width="18" height="18" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
      <path stroke-linecap="round" d="M15 19l-7-7 7-7"/>
    </svg>
  </button>
  <span id="page-info">1 / {total_pages}</span>
  <button class="nav-btn" id="next-btn" onclick="go(1)">
    <svg width="18" height="18" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
      <path stroke-linecap="round" d="M9 5l7 7-7 7"/>
    </svg>
  </button>
</div>
<script>
let cur = 1, total = {total_pages};
const frame = document.getElementById('slide-frame');
const info = document.getElementById('page-info');
const prevBtn = document.getElementById('prev-btn');
const nextBtn = document.getElementById('next-btn');

function go(delta) {{
  const next = cur + delta;
  if (next < 1 || next > total) return;
  cur = next;
  const page = String(cur).padStart(2, '0');
  frame.src = '{base_url}/page_' + page + '.html';
  info.textContent = cur + ' / ' + total;
  prevBtn.disabled = cur <= 1;
  nextBtn.disabled = cur >= total;
}}

document.addEventListener('keydown', function(e) {{
  if (e.key === 'Escape') window.close();
  if (e.key === 'ArrowLeft') go(-1);
  if (e.key === 'ArrowRight') go(1);
}});
</script>
</body>
</html>"""

    from fastapi.responses import HTMLResponse
    return HTMLResponse(viewer_html)


@router.get("/project/{project_id}/download")
async def download_pptx(project_id: str, format: str = "image"):
    """下载导出的 PPTX 文件

    Args:
        format: 导出格式
            - image (默认): PNG 嵌入，每页全页图片，100% 视觉保真
            - editable: 可编辑 PPTX，原生 shapes，文字可选中/编辑
    """
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    design_output = project["phases_output"].get("design", [])
    if not design_output:
        raise HTTPException(status_code=400, detail="尚无设计稿可导出")

    from app.tools.pptx_exporter import PPTXExporter
    pptx_exporter = PPTXExporter()

    # ---- 可编辑 PPTX (format=editable) ----
    if format == "editable":
        html_debug_dir = Path(app_settings.output_dir) / project_id / "html_debug"
        if html_debug_dir.exists() and list(html_debug_dir.glob("page_*.html")):
            editable_result = await pptx_exporter.export_editable(
                project_id, html_debug_dir, project["topic"]
            )
            if editable_result:
                logger.info(f"可编辑 PPTX 导出成功 ({editable_result['pages']} 页)")
                filename = f"{project['topic'][:20]}_可编辑.pptx"
                return FileResponse(
                    path=editable_result["path"],
                    filename=filename,
                    media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )
            logger.warning("可编辑导出失败，fallback 到 PNG 方案")
        else:
            logger.warning("html_debug 目录不存在，fallback 到 PNG 方案")

    # ---- PNG 嵌入 PPTX (format=image 或 editable fallback) ----
    slides_dir = Path(app_settings.output_dir) / project_id / "slides"
    png_paths = sorted(str(p) for p in slides_dir.glob("page_*.png")) if slides_dir.exists() else []

    if png_paths:
        result = await pptx_exporter.export_from_images(project_id, png_paths, project["topic"])
    elif isinstance(design_output, list) and design_output:
        first = design_output[0]
        if isinstance(first, str) and (first.endswith('.png') or first.endswith('.jpg')):
            result = await pptx_exporter.export_from_images(project_id, design_output, project["topic"])
        else:
            result = await pptx_exporter.export(project_id, design_output, project["topic"])
    else:
        raise HTTPException(status_code=400, detail="设计稿格式不支持")

    file_path = result["path"]
    filename = f"{project['topic'][:20]}.{result['format']}"

    return FileResponse(
        path=file_path,
        filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation" if result["format"] == "pptx" else "application/zip",
    )


@router.get("/project/{project_id}/progress")
async def get_progress(project_id: str):
    """获取实时进度"""
    tracker = progress_trackers.get(project_id)
    if not tracker:
        raise HTTPException(status_code=404, detail="项目不存在")

    events = tracker.get_latest(20)
    return {
        "events": [
            {
                "level": e.level.value,
                "message": e.message,
                "phase": e.phase,
                "progress": e.progress,
                "timestamp": e.timestamp,
            }
            for e in events
        ]
    }


def _get_thumbnail_url(project: dict) -> str | None:
    """获取项目缩略图URL（第一页幻灯片PNG）"""
    if project.get("status") != "completed":
        return None
    design_output = project.get("phases_output", {}).get("design", [])
    if not design_output:
        return None
    # 检查是否有PNG文件
    if isinstance(design_output, list) and design_output:
        first = design_output[0]
        if isinstance(first, str) and (first.endswith('.png') or first.endswith('.jpg')):
            return f"/api/project/{project['id']}/slides/page_01.png"
    return None


@router.get("/projects")
async def list_projects():
    """列出所有项目"""
    projects = await db.list_projects()
    return {
        "projects": [
            {
                "id": p["id"], "topic": p["topic"], "status": p["status"],
                "current_phase": p["current_phase"], "created_at": p["created_at"],
                "thumbnail_url": _get_thumbnail_url(p),
            }
            for p in projects
        ]
    }


# ========== 删除功能 ==========

import re as _re
_SAFE_ID_PATTERN = _re.compile(r'^[0-9a-f]{8}$')  # uuid4()[:8] 格式


class BatchDeleteRequest(BaseModel):
    ids: list[str]


def _cleanup_project_files(project_id: str):
    """清理项目的输出文件和检查点文件
    内置 ID 格式校验，防止路径遍历攻击
    """
    # 安全校验：只允许 uuid4()[:8] 格式的 ID
    if not _SAFE_ID_PATTERN.match(project_id):
        logger.warning(f"拒绝清理非法 project_id (格式不安全): {project_id!r}")
        return

    try:
        # 清理输出目录 (slides, html_debug, assets)
        output_dir = Path(app_settings.output_dir) / project_id
        if output_dir.exists():
            shutil.rmtree(output_dir, ignore_errors=True)
            logger.info(f"已清理项目输出目录: {output_dir}")

        # 清理检查点文件
        checkpoint_file = Path(app_settings.checkpoint_dir) / f"{project_id}.json"
        if checkpoint_file.exists():
            checkpoint_file.unlink()
            logger.info(f"已清理检查点文件: {checkpoint_file}")

        # 清理内存中的进度追踪器
        progress_trackers.pop(project_id, None)
    except Exception as e:
        logger.warning(f"清理项目 {project_id} 文件失败: {e}")


def _check_not_in_progress(project: dict):
    """检查项目是否正在处理中，若是则抛出异常"""
    if project.get("phase_status") == "in_progress" or project.get("status") == "processing":
        raise HTTPException(status_code=409, detail="项目正在处理中，请等待完成后再删除")


@router.delete("/project/{project_id}")
async def delete_project(project_id: str):
    """删除单个项目（数据库 + 文件）"""
    project = await db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    success = await db.delete_project(project_id)
    if not success:
        raise HTTPException(status_code=500, detail="删除失败")

    _cleanup_project_files(project_id)
    return {"message": f"项目 {project_id} 已删除", "id": project_id}


@router.post("/projects/batch-delete")
async def batch_delete_projects(request: BatchDeleteRequest):
    """批量删除多个项目"""
    if not request.ids:
        raise HTTPException(status_code=400, detail="未提供要删除的项目 ID")

    # 安全校验：只允许合法格式的 ID，防止路径遍历
    invalid_ids = [pid for pid in request.ids if not _SAFE_ID_PATTERN.match(pid)]
    if invalid_ids:
        raise HTTPException(status_code=400, detail=f"无效的项目 ID 格式: {', '.join(repr(i) for i in invalid_ids)}")

    deleted_count = await db.delete_projects(request.ids)

    # 只清理实际从 DB 删除的项目文件（DB 不存在的项目不会执行文件清理）
    for project_id in request.ids:
        _cleanup_project_files(project_id)

    return {"message": f"已删除 {deleted_count} 个项目", "deleted_count": deleted_count}


@router.delete("/projects")
async def delete_all_projects():
    """一键删除所有项目"""
    # 先获取所有项目 ID 用于文件清理
    projects = await db.list_projects()
    all_ids = [p["id"] for p in projects]

    deleted_count = await db.delete_all_projects()

    # 清理所有项目的文件
    for project_id in all_ids:
        _cleanup_project_files(project_id)

    return {"message": f"已删除全部 {deleted_count} 个项目", "deleted_count": deleted_count}


async def _run_phase(project_id: str, auto_advance: bool = False):
    """后台执行当前阶段（通过编排器）"""
    try:
        project = await db.get_project(project_id)
        if not project:
            return

        phase = Phase(project["current_phase"])
        # 防御：已完成项目不再执行
        if phase == Phase.COMPLETED:
            logger.info(f"项目 {project_id} 已完成，跳过执行")
            return
        await db.update_project(project_id, phase_status="in_progress", status="processing")

        tracker = progress_trackers.get(project_id)
        orchestrator = Orchestrator(progress_tracker=tracker)

        result = await orchestrator.execute_phase(project, phase)

        if result["success"]:
            output = result["output"]

            # 检测 inquiry 暂停信号（Intent 阶段的需求追问）
            if isinstance(output, dict) and output.get("_needs_inquiry"):
                inquiry_data = {
                    "questions": output.get("questions", []),
                    "search_context": output.get("_search_context", ""),
                }
                existing_prefs = project.get("preferences", {}) or {}
                await db.update_project(project_id,
                    phase_status="waiting_user",
                    preferences={**existing_prefs, "_inquiry_data": inquiry_data},
                )
                if tracker:
                    await tracker.emit_phase_complete(phase.value,
                        message="需要您回答几个问题以便更好地制作PPT")
                # 不存储到 phases_output，不 auto_advance
                return

            # 正常流程
            phases_output = project["phases_output"]
            phases_output[phase.value] = output
            await db.update_project(project_id,
                phase_status="waiting_user",
                phases_output=phases_output,
            )
            if tracker:
                await tracker.emit_phase_complete(phase.value)

            # 自动推进到下一阶段
            if auto_advance:
                await _auto_advance(project_id, auto_advance=True)
        else:
            await db.update_project(project_id,
                phase_status="failed",
                status="failed",
                error=result.get("error", "未知错误"),
            )
            if tracker:
                await tracker.emit_progress(f"执行失败: {result.get('error')}", phase=phase.value)
    except Exception as e:
        logger.error(f"_run_phase 异常 (project={project_id}): {e}", exc_info=True)
        try:
            await db.update_project(project_id, phase_status="failed", status="failed", error=str(e))
        except Exception:
            pass


async def _auto_advance(project_id: str, auto_advance: bool = True):
    """自动推进到下一阶段"""
    try:
        project = await db.get_project(project_id)
        if not project or project["phase_status"] != "waiting_user":
            return

        sm = StateMachine(current_phase=Phase(project["current_phase"]), phase_status=PhaseStatus.COMPLETED)
        if sm.advance():
            # 如果推进到 completed 阶段，标记项目完成而非尝试执行
            if sm.current_phase == Phase.COMPLETED:
                await db.update_project(project_id, current_phase="completed", phase_status="completed", status="completed")
                # T7: 记录项目级指标
                await _record_project_metrics(project_id)
            else:
                await db.update_project(project_id, current_phase=sm.current_phase.value, phase_status="pending")
                await _run_phase(project_id, auto_advance=auto_advance)
        else:
            await db.update_project(project_id, status="completed")
    except Exception as e:
        logger.error(f"_auto_advance 异常 (project={project_id}): {e}", exc_info=True)
        try:
            await db.update_project(project_id, phase_status="failed", status="failed", error=str(e))
        except Exception:
            pass


async def _chat_continue(project_id: str):
    """Chat 端点的 continue 逻辑（复用 confirm_phase 的状态机逻辑）"""
    try:
        project = await db.get_project(project_id)
        if not project or project["phase_status"] != "waiting_user":
            return

        sm = StateMachine(current_phase=Phase(project["current_phase"]), phase_status=PhaseStatus.COMPLETED)
        if sm.advance():
            if sm.current_phase == Phase.COMPLETED:
                await db.update_project(project_id, current_phase="completed", phase_status="completed", status="completed")
                await _record_project_metrics(project_id)
            else:
                await db.update_project(project_id, current_phase=sm.current_phase.value, phase_status="pending")
                await _run_phase(project_id)
        else:
            await db.update_project(project_id, status="completed")
    except Exception as e:
        logger.error(f"_chat_continue 异常 (project={project_id}): {e}", exc_info=True)
        try:
            await db.update_project(project_id, phase_status="failed", status="failed", error=str(e))
        except Exception:
            pass


@router.post("/chat")
async def chat(request: ChatRequest, background_tasks: BackgroundTasks):
    """自然语言交互端点 - 经过感知层路由"""
    orchestrator = Orchestrator()

    # 如果有项目ID，获取项目上下文
    project = None
    if request.project_id:
        project = await db.get_project(request.project_id)

    if not project:
        project = {"id": "", "topic": "", "status": "none", "current_phase": "intent", "phase_status": "pending", "phases_output": {}}

    # 通过编排器处理输入
    action_result = await orchestrator.handle_input(request.message, project)
    action = action_result["action"]

    if action == "generate":
        # 新建项目
        gen_data = action_result["result"]
        project_id = str(uuid.uuid4())[:8]
        preferences = {}
        if gen_data.get("page_count"):
            preferences["page_count"] = gen_data["page_count"]
        if gen_data.get("style"):
            preferences["style"] = gen_data["style"]

        await db.create_project(project_id, gen_data["topic"], preferences)
        progress_trackers[project_id] = ProgressTracker()
        background_tasks.add_task(_run_phase, project_id)
        return {
            "action": "generate",
            "project_id": project_id,
            "message": f"开始生成: {gen_data['topic']}",
            "plan": action_result.get("plan"),  # C5: 将执行计划返回给前端
        }

    elif action == "continue":
        if not request.project_id:
            raise HTTPException(400, "需要指定 project_id")
        if project.get("phase_status") != "waiting_user":
            return {"action": "continue", "message": "当前状态无法继续", "error": True}
        background_tasks.add_task(_chat_continue, request.project_id)
        return {"action": "continue", "message": "已确认，继续下一阶段"}

    elif action == "revise":
        if not request.project_id:
            raise HTTPException(400, "需要指定 project_id")
        if project.get("phase_status") not in ("waiting_user",):
            return {"action": "revise", "message": "当前状态无法修改", "error": True}
        feedback = action_result["result"]["feedback"]
        await db.update_project(request.project_id, phase_status="pending", revision_feedback=feedback)
        background_tasks.add_task(_run_phase, request.project_id)
        return {"action": "revise", "message": "已收到修改意见，重新执行中"}

    elif action == "rollback":
        if not request.project_id:
            raise HTTPException(400, "需要指定 project_id")
        # 已完成项目不允许回退
        if project.get("status") == "completed" or project.get("current_phase") == "completed":
            return {"action": "rollback", "message": "项目已完成，无法回退"}
        # 正在处理中的项目不允许回退
        if project.get("phase_status") == "in_progress" or project.get("status") == "processing":
            return {"action": "rollback", "message": "项目正在处理中，请等待完成后再回退", "error": True}
        # 复用现有 rollback 逻辑
        phase_order = [p.value for p in Phase]
        current_idx = phase_order.index(project["current_phase"])
        if current_idx <= 0:
            return {"action": "rollback", "message": "已在第一个阶段，无法回退"}
        prev_phase = phase_order[current_idx - 1]
        await db.update_project(request.project_id, current_phase=prev_phase, phase_status="pending")
        background_tasks.add_task(_run_phase, request.project_id)
        return {"action": "rollback", "message": f"已回退到 {prev_phase}"}

    elif action == "status":
        return {"action": "status", "data": action_result["result"]}

    elif action == "export":
        return {"action": "export", "message": "请使用 GET /api/project/{id}/output 获取导出"}

    return {"action": "unknown", "message": "未能理解您的意图，请尝试输入PPT主题或使用 /generate 命令"}


# ========== 可观测性 ==========

@router.get("/metrics")
async def get_metrics(time_range: str = "7d"):
    """获取聚合指标（生成总数、成功率、平均耗时/成本等）

    Args:
        time_range: 时间范围，支持 1d/7d/30d
    """
    range_map = {"1d": 86400, "7d": 86400 * 7, "30d": 86400 * 30}
    seconds = range_map.get(time_range, 86400 * 7)
    summary = metrics_collector.get_summary(time_range_seconds=seconds)
    return summary


@router.get("/metrics/{project_id}")
async def get_project_metrics(project_id: str):
    """获取单个项目的详细指标"""
    detail = metrics_collector.get_project_detail(project_id)
    return detail


async def _record_project_metrics(project_id: str):
    """T7: 项目完成时记录项目级指标"""
    try:
        project = await db.get_project(project_id)
        if not project:
            return

        phases_output = project.get("phases_output", {})
        qa_data = phases_output.get("qa", {})
        qa_score = qa_data.get("total_score", 0) if isinstance(qa_data, dict) else 0
        design_output = phases_output.get("design", [])
        page_count = len(design_output) if isinstance(design_output, list) else 0

        # 计算修复轮数
        fix_rounds = 0
        if isinstance(qa_data, dict):
            fix_rounds = qa_data.get("fix_rounds", 0)

        # 使用 metrics_collector 的阶段数据计算总耗时和成本
        project_detail = metrics_collector.get_project_detail(project_id)
        total_cost = sum(p.get("cost_usd", 0) for p in project_detail.get("phases", []))
        total_duration = sum(p.get("duration_ms", 0) for p in project_detail.get("phases", []))

        metrics_collector.record_project(
            project_id=project_id,
            total_duration_ms=total_duration,
            total_cost_usd=total_cost,
            qa_score=qa_score,
            page_count=page_count,
            fix_rounds=fix_rounds,
            success=True,
            phases_completed=list(phases_output.keys()),
        )
        logger.info(
            f"项目指标已记录: {project_id} qa={qa_score} pages={page_count} "
            f"cost=${total_cost:.6f} duration={total_duration:.0f}ms"
        )
    except Exception as e:
        logger.warning(f"记录项目指标失败 ({project_id}): {e}")


def _summarize_output(output) -> dict:
    """摘要化输出（避免返回过多数据）"""
    if isinstance(output, dict):
        return {k: str(v)[:200] if isinstance(v, str) and len(str(v)) > 200 else v
                for k, v in output.items() if k != "svg_content"}
    elif isinstance(output, list):
        return {"count": len(output), "preview": str(output[0])[:200] if output else ""}
    return {"value": str(output)[:200]}
