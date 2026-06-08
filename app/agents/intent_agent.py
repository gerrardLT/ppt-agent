"""
Intent Agent - 意图识别 + 需求追问
Phase 1 (Inquiry): 快速搜索了解主题 → 判断是否需要追问 → 推送追问
Phase 2 (Enriched): 结合搜索上下文 + 用户回答 → 输出完整 IntentResult
"""
import json
import logging
from typing import Any

from app.agents.base_agent import BaseAgent
from app.tools.llm import LLMResponse
from app.tools.search import SearchClient
from app.models.state import Phase
from app.models.schemas import IntentResult, NarrativeType
from prompts.intent import (
    INTENT_SYSTEM_PROMPT,
    INTENT_USER_TEMPLATE,
    INQUIRY_SYSTEM_PROMPT,
    INQUIRY_USER_TEMPLATE,
    ENRICHED_INTENT_TEMPLATE,
)

logger = logging.getLogger(__name__)


class IntentAgent(BaseAgent):
    def __init__(self, **kwargs):
        super().__init__(phase=Phase.INTENT, **kwargs)
        self._search_client = SearchClient()

    def build_system_prompt(self, context: dict) -> str:
        return INTENT_SYSTEM_PROMPT

    def build_user_prompt(self, context: dict) -> str:
        user_input = context.get("user_input", "")
        preferences = context.get("preferences", {})
        return INTENT_USER_TEMPLATE.format(
            user_input=user_input,
            page_count=preferences.get("page_count", "10-15"),
            style=preferences.get("style", "auto"),
        )

    async def run(self, context: dict) -> Any:
        """覆盖 run 方法: 双模式运行

        模式1 (有追问答案): 增强模式 — 结合搜索+用户回答输出完整意图
        模式2 (无追问答案): 追问模式 — 快速搜索 → 判断 → 追问或直接输出
        """
        self._ctx_prefix = context.get("_context_prefix", "")

        # 检查是否有上传文档
        uploaded_docs = context.get("uploaded_docs", [])
        has_docs = bool(uploaded_docs)

        # 检查是否有用户追问答案
        inquiry_answers = context.get("inquiry_answers")
        if inquiry_answers:
            logger.info("IntentAgent: 增强模式（含追问答案）")
            return await self._run_enriched(context, inquiry_answers)

        # Phase 1: 快速搜索 + 判断是否需要追问
        topic = context.get("user_input", "")
        logger.info(f"IntentAgent: 追问模式 — 快速搜索主题 '{topic}'")

        await self.progress.emit_progress(
            "正在了解您的主题...",
            phase=self.phase.value,
            progress=0.2,
        )

        search_context = await self._quick_search(topic)

        await self.progress.emit_progress(
            "分析需求明确度...",
            phase=self.phase.value,
            progress=0.4,
        )

        inquiry = await self._generate_inquiry(topic, search_context)

        # 如果有上传文档，强制插入文档模式追问
        if has_docs:
            doc_question = self._build_doc_mode_question(uploaded_docs)
            questions = inquiry.get("questions", [])
            questions.insert(0, doc_question)  # 插在最前面
            inquiry["questions"] = questions
            inquiry["needs_inquiry"] = True  # 有文档时必须追问
            logger.info(f"IntentAgent: 检测到 {len(uploaded_docs)} 个上传文档，插入文档模式追问")

        if not inquiry.get("needs_inquiry", False):
            # 主题足够具体，跳过追问，直接输出意图
            logger.info("IntentAgent: 需求足够明确，跳过追问")
            return await self._run_direct(context, search_context)

        # 推送追问给前端
        questions = inquiry.get("questions", [])
        await self.progress.emit_structure(
            message="需要了解更多细节来制作更好的PPT",
            phase=self.phase.value,
            progress=0.5,
            data={
                "type": "inquiry",
                "questions": questions,
            },
        )

        logger.info(f"IntentAgent: 需要追问，生成了 {len(questions)} 个问题")

        # 返回 inquiry 标记（不存入 phases_output）
        return {
            "_needs_inquiry": True,
            "questions": questions,
            "_search_context": search_context,
        }

    # ========== 文档模式追问 ==========

    def _build_doc_mode_question(self, uploaded_docs: list[dict]) -> dict:
        """构建文档使用模式追问问题"""
        doc_names = ", ".join(d.get("file_name", "") for d in uploaded_docs)
        total_chars = sum(d.get("char_count", 0) for d in uploaded_docs)
        return {
            "id": "doc_mode",
            "question": (
                f"您上传了文档（{doc_names}，共约 {total_chars} 字符）。"
                f"请问您希望如何基于这些文档生成 PPT？"
            ),
            "type": "select",
            "options": [
                {"value": "doc_only", "label": "仅基于文档内容", "description": "完全使用上传文档的内容，不进行互联网搜索"},
                {"value": "doc_primary", "label": "文档为主 + 补充搜索", "description": "以文档内容为主体，补充网络搜索获取最新数据"},
                {"value": "doc_reference", "label": "仅供参考", "description": "文档仅作为背景参考，主要通过互联网研究主题"},
            ],
        }

    # ========== 快速搜索 ==========

    async def _quick_search(self, topic: str) -> str:
        """快速搜索主题，返回摘要文本（最多3条结果）"""
        try:
            response = await self._search_client.search(topic, max_results=3)
            if not response.success or not response.results:
                return "（搜索未返回结果）"

            lines = []
            for i, result in enumerate(response.results[:3], 1):
                title = result.title or "无标题"
                snippet = (result.snippet or "")[:200]
                lines.append(f"{i}. {title}\n   {snippet}")

            return "\n".join(lines)
        except Exception as e:
            logger.warning(f"快速搜索失败: {e}")
            return "（搜索失败，将基于主题本身进行分析）"
        finally:
            await self._search_client.close()

    # ========== 追问生成 ==========

    async def _generate_inquiry(self, topic: str, search_context: str) -> dict:
        """调用 LLM 判断是否需要追问并生成问题"""
        try:
            user_prompt = INQUIRY_USER_TEMPLATE.format(
                user_input=topic,
                search_context=search_context,
            )
            response = await self.llm.generate(
                prompt=user_prompt,
                system_prompt=INQUIRY_SYSTEM_PROMPT,
                temperature=0.4,
            )

            content = response.content.strip()
            # 清理 markdown 标记
            if content.startswith("```json"):
                content = content[7:]
            if content.startswith("```"):
                content = content[3:]
            if content.endswith("```"):
                content = content[:-3]
            content = content.strip()

            data = json.loads(content)
            return data
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(f"追问生成失败: {e}，跳过追问直接输出意图")
            return {"needs_inquiry": False, "questions": []}

    # ========== 直接输出（跳过追问）==========

    async def _run_direct(self, context: dict, search_context: str) -> IntentResult:
        """不需要追问时，用搜索上下文增强原始意图解析"""
        user_input = context.get("user_input", "")
        preferences = context.get("preferences", {})

        # 仅在有实质搜索结果时才注入上下文，避免对详细输入产生干扰
        skip_markers = ("（搜索未返回结果）", "（搜索失败")
        if search_context and not any(search_context.startswith(m) for m in skip_markers):
            augmented_input = f"{user_input}\n\n参考背景信息:\n{search_context}"
        else:
            augmented_input = user_input

        user_prompt = INTENT_USER_TEMPLATE.format(
            user_input=augmented_input,
            page_count=preferences.get("page_count", "10-15"),
            style=preferences.get("style", "auto"),
        )

        response = await self.llm.generate(
            system_prompt=INTENT_SYSTEM_PROMPT,
            prompt=user_prompt,
            temperature=0.5,
        )

        return await self.parse_output(response, context)

    # ========== 增强模式（含追问答案）==========

    async def _run_enriched(self, context: dict, answers: dict) -> IntentResult:
        """结合搜索上下文 + 用户追问回答，输出完整意图"""
        user_input = context.get("user_input", "")
        preferences = context.get("preferences", {})

        # 从 preferences 中获取之前保存的搜索上下文和原始问题
        inquiry_data = preferences.get("_inquiry_data", {})
        search_context = inquiry_data.get("search_context", "")
        original_questions = inquiry_data.get("questions", [])

        # 构建问答文本
        qa_lines = []
        for q in original_questions:
            qid = q.get("id", "")
            question = q.get("question", "")
            answer = answers.get(qid, "未回答")
            qa_lines.append(f"- Q: {question}\n  A: {answer}")
        inquiry_qa = "\n".join(qa_lines) if qa_lines else "（无追问回答）"

        user_prompt = ENRICHED_INTENT_TEMPLATE.format(
            user_input=user_input,
            search_context=search_context or "（无搜索上下文）",
            inquiry_qa=inquiry_qa,
            page_count=preferences.get("page_count", "10-15"),
            style=preferences.get("style", "auto"),
        )

        response = await self.llm.generate(
            system_prompt=INTENT_SYSTEM_PROMPT,
            prompt=user_prompt,
            temperature=0.5,
        )

        return await self.parse_output(response, context)

    # ========== 原有解析逻辑（兼容）==========

    async def parse_output(self, response: LLMResponse, context: dict) -> IntentResult:
        """解析意图识别结果"""
        content = response.content.strip()

        # 清理markdown标记
        if content.startswith("```json"):
            content = content[7:]
        if content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()

        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            # fallback: 使用结构化生成重试
            data = await self.llm.generate_structured(
                prompt=f"根据以下内容提取意图信息:\n{response.content}",
                system_prompt="输出JSON格式的意图解析结果，包含: topic, narrative_type, background_summary, requirements, page_count_range",
            )

        return IntentResult(
            topic=data.get("topic", context.get("user_input", "")),
            narrative_type=NarrativeType(data.get("narrative_type", "knowledge_sharing")),
            background_summary=data.get("background_summary", ""),
            requirements=data.get("requirements", {}),
            page_count_range=tuple(data.get("page_count_range", [10, 15])),
            recommended_theme=data.get("recommended_theme", "premium_dark"),
            doc_attributes=data.get("doc_attributes", {}),
        )

    def _get_temperature(self) -> float:
        return 0.5  # 意图识别需要更精确
