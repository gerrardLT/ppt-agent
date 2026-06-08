"""
统一LLM调用接口
支持多模型（OpenAI/Gemini/Anthropic）通过配置切换
支持fallback机制、Token计数、成本跟踪
"""
import time
import json
import logging
from typing import Any, Optional
from dataclasses import dataclass, field

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class LLMUsage:
    """Token使用统计"""
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    model: str = ""
    elapsed_ms: float = 0


@dataclass
class LLMResponse:
    """LLM响应"""
    content: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    success: bool = True
    error: Optional[str] = None
    model_used: str = ""
    # 记录本次是否切换到了 fallback 模型
    used_fallback: bool = False


class LLMClient:
    """统一LLM客户端"""

    # 各模型的成本（per 1M tokens, USD）
    COST_MAP = {
        "gpt-4o": {"input": 2.5, "output": 10.0},
        "gpt-4o-mini": {"input": 0.15, "output": 0.6},
        "gemini-2.0-flash": {"input": 0.075, "output": 0.3},
        "gemini-1.5-pro": {"input": 1.25, "output": 5.0},
        "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},
    }

    def __init__(self):
        self._total_usage: list[LLMUsage] = []
        self._http_client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=120.0)
        return self._http_client

    async def close(self):
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    async def generate_with_messages(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        provider: Optional[str] = None,
    ) -> LLMResponse:
        """
        多轮对话接口 - 支持上下文回填的微回合循环

        Args:
            messages: OpenAI 格式的消息列表
                [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}]
            model: 模型名称
            temperature: 温度
            max_tokens: 最大输出 token 数
            provider: 提供商
        """
        provider = provider or settings.llm_provider
        try:
            response = await self._call_provider_messages(
                provider=provider,
                messages=messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            self._total_usage.append(response.usage)
            return response
        except Exception as e:
            logger.warning(f"多轮调用失败 ({provider}): {e}")
            fallback = settings.fallback_llm_provider
            if fallback and fallback != provider:
                logger.info(f"切换到 fallback 模型: {fallback}")
                try:
                    response = await self._call_provider_messages(
                        provider=fallback,
                        messages=messages,
                        model=None,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    response.used_fallback = True
                    self._total_usage.append(response.usage)
                    return response
                except Exception as fe:
                    logger.error(f"Fallback 也失败: {fe}")
                    return LLMResponse(content="", success=False,
                                      error=f"主模型和Fallback均失败: {e} / {fe}")
            return LLMResponse(content="", success=False, error=str(e))

    async def _call_provider_messages(
        self,
        provider: str,
        messages: list[dict],
        model: Optional[str],
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        """将 messages 列表转发给对应提供商"""
        # 提取 system prompt 和 user/assistant 消息
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        system_prompt = "\n\n".join(system_parts)
        # 非 system 消息直接转发（保持完整多轮历史）
        non_system = [m for m in messages if m["role"] != "system"]
        if provider == "openai":
            return await self._call_openai_messages(
                messages=non_system, system_prompt=system_prompt,
                model=model, temperature=temperature, max_tokens=max_tokens
            )
        elif provider == "gemini":
            return await self._call_gemini(
                prompt=non_system[-1]["content"] if non_system else "",
                system_prompt=system_prompt,
                model=model, temperature=temperature, max_tokens=max_tokens
            )
        elif provider == "anthropic":
            return await self._call_anthropic(
                prompt=non_system[-1]["content"] if non_system else "",
                system_prompt=system_prompt,
                model=model, temperature=temperature, max_tokens=max_tokens
            )
        else:
            raise ValueError(f"不支持的提供商: {provider}")

    async def _call_openai_messages(
        self, messages: list[dict], system_prompt: str, model: Optional[str],
        temperature: float, max_tokens: int
    ) -> LLMResponse:
        """支持完整 messages 列表的 OpenAI 调用（多轮上下文）"""
        model = model or settings.openai_model
        client = await self._get_client()
        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})
        full_messages.extend(messages)
        start = time.time()
        resp = await client.post(
            f"{settings.openai_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json={"model": model, "messages": full_messages,
                  "temperature": temperature, "max_tokens": max_tokens},
        )
        elapsed = (time.time() - start) * 1000
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        usage_data = data.get("usage", {})
        usage = LLMUsage(
            input_tokens=usage_data.get("prompt_tokens", 0),
            output_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0),
            model=model, elapsed_ms=elapsed,
            estimated_cost_usd=self._estimate_cost(
                model, usage_data.get("prompt_tokens", 0), usage_data.get("completion_tokens", 0)
            ),
        )
        return LLMResponse(content=content, usage=usage, model_used=model)

    async def generate(
        self,
        prompt: str,
        system_prompt: str = "",
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        provider: Optional[str] = None,
    ) -> LLMResponse:
        """
        生成文本

        Args:
            prompt: 用户提示
            system_prompt: 系统提示
            model: 模型名称（不指定则用配置默认）
            temperature: 温度
            max_tokens: 最大输出token
            provider: 提供商（不指定则用配置默认）
        """
        provider = provider or settings.llm_provider

        try:
            response = await self._call_provider(
                provider=provider,
                prompt=prompt,
                system_prompt=system_prompt,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            self._total_usage.append(response.usage)
            return response

        except Exception as e:
            logger.warning(f"主模型调用失败 ({provider}): {e}")

            # Fallback 机制
            fallback = settings.fallback_llm_provider
            if fallback and fallback != provider:
                logger.info(f"切换到 fallback 模型: {fallback}")
                try:
                    response = await self._call_provider(
                        provider=fallback,
                        prompt=prompt,
                        system_prompt=system_prompt,
                        model=None,  # 使用fallback的默认模型
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    self._total_usage.append(response.usage)
                    return response
                except Exception as fallback_error:
                    logger.error(f"Fallback 模型也失败: {fallback_error}")
                    return LLMResponse(
                        content="",
                        success=False,
                        error=f"主模型和Fallback模型均失败: {e} / {fallback_error}",
                    )

            return LLMResponse(content="", success=False, error=str(e))

    async def generate_structured(
        self,
        prompt: str,
        system_prompt: str = "",
        model: Optional[str] = None,
        temperature: float = 0.3,
    ) -> dict:
        """
        生成结构化JSON输出

        在prompt中要求模型输出JSON，解析后返回
        """
        full_prompt = f"{prompt}\n\n请以有效的JSON格式输出，不要包含其他文本。"

        response = await self.generate(
            prompt=full_prompt,
            system_prompt=system_prompt,
            model=model,
            temperature=temperature,
        )

        if not response.success:
            return {"error": response.error, "success": False}

        # 尝试解析JSON
        content = response.content.strip()

        # 移除可能的markdown代码块标记
        if content.startswith("```json"):
            content = content[7:]
        if content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()

        try:
            return json.loads(content)
        except json.JSONDecodeError as e:
            logger.warning(f"JSON解析失败: {e}, 原始内容: {content[:200]}")
            return {"error": f"JSON解析失败: {e}", "raw_content": content, "success": False}

    async def _call_provider(
        self,
        provider: str,
        prompt: str,
        system_prompt: str,
        model: Optional[str],
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        """调用指定提供商"""
        if provider == "openai":
            return await self._call_openai(prompt, system_prompt, model, temperature, max_tokens)
        elif provider == "gemini":
            return await self._call_gemini(prompt, system_prompt, model, temperature, max_tokens)
        elif provider == "anthropic":
            return await self._call_anthropic(prompt, system_prompt, model, temperature, max_tokens)
        else:
            raise ValueError(f"不支持的LLM提供商: {provider}")

    async def _call_openai(
        self, prompt: str, system_prompt: str, model: Optional[str],
        temperature: float, max_tokens: int
    ) -> LLMResponse:
        """调用OpenAI兼容接口"""
        model = model or settings.openai_model
        client = await self._get_client()

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        start = time.time()
        resp = await client.post(
            f"{settings.openai_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json={
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )
        elapsed = (time.time() - start) * 1000

        resp.raise_for_status()
        data = resp.json()

        content = data["choices"][0]["message"]["content"]
        usage_data = data.get("usage", {})

        usage = LLMUsage(
            input_tokens=usage_data.get("prompt_tokens", 0),
            output_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0),
            model=model,
            elapsed_ms=elapsed,
            estimated_cost_usd=self._estimate_cost(
                model, usage_data.get("prompt_tokens", 0), usage_data.get("completion_tokens", 0)
            ),
        )

        return LLMResponse(content=content, usage=usage, model_used=model)

    def _is_gemini_native(self) -> bool:
        """判断是否使用Google原生Gemini API（非第三方代理）"""
        return "googleapis.com" in settings.gemini_base_url

    async def _call_gemini(
        self, prompt: str, system_prompt: str, model: Optional[str],
        temperature: float, max_tokens: int
    ) -> LLMResponse:
        """调用Gemini接口，自动识别原生API或OpenAI兼容代理"""
        model = model or settings.gemini_model

        if self._is_gemini_native():
            return await self._call_gemini_native(prompt, system_prompt, model, temperature, max_tokens)
        else:
            return await self._call_gemini_openai_compat(prompt, system_prompt, model, temperature, max_tokens)

    async def _call_gemini_native(
        self, prompt: str, system_prompt: str, model: str,
        temperature: float, max_tokens: int
    ) -> LLMResponse:
        """调用Google原生Gemini API (generateContent)"""
        client = await self._get_client()

        contents = []
        if system_prompt:
            contents.append({"role": "user", "parts": [{"text": system_prompt}]})
            contents.append({"role": "model", "parts": [{"text": "明白，我会遵循这些规则。"}]})
        contents.append({"role": "user", "parts": [{"text": prompt}]})

        start = time.time()
        resp = await client.post(
            f"{settings.gemini_base_url}/models/{model}:generateContent",
            params={"key": settings.gemini_api_key},
            json={
                "contents": contents,
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_tokens,
                },
            },
        )
        elapsed = (time.time() - start) * 1000

        resp.raise_for_status()
        data = resp.json()

        content = data["candidates"][0]["content"]["parts"][0]["text"]
        usage_meta = data.get("usageMetadata", {})

        usage = LLMUsage(
            input_tokens=usage_meta.get("promptTokenCount", 0),
            output_tokens=usage_meta.get("candidatesTokenCount", 0),
            total_tokens=usage_meta.get("totalTokenCount", 0),
            model=model,
            elapsed_ms=elapsed,
            estimated_cost_usd=self._estimate_cost(
                model, usage_meta.get("promptTokenCount", 0), usage_meta.get("candidatesTokenCount", 0)
            ),
        )

        return LLMResponse(content=content, usage=usage, model_used=model)

    async def _call_gemini_openai_compat(
        self, prompt: str, system_prompt: str, model: str,
        temperature: float, max_tokens: int
    ) -> LLMResponse:
        """通过OpenAI兼容代理调用Gemini (chat/completions)"""
        client = await self._get_client()

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        start = time.time()
        resp = await client.post(
            f"{settings.gemini_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.gemini_api_key}"},
            json={
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )
        elapsed = (time.time() - start) * 1000

        resp.raise_for_status()
        data = resp.json()

        content = data["choices"][0]["message"]["content"]
        usage_data = data.get("usage", {})

        usage = LLMUsage(
            input_tokens=usage_data.get("prompt_tokens", 0),
            output_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0),
            model=model,
            elapsed_ms=elapsed,
            estimated_cost_usd=self._estimate_cost(
                model, usage_data.get("prompt_tokens", 0), usage_data.get("completion_tokens", 0)
            ),
        )

        return LLMResponse(content=content, usage=usage, model_used=model)

    async def _call_anthropic(
        self, prompt: str, system_prompt: str, model: Optional[str],
        temperature: float, max_tokens: int
    ) -> LLMResponse:
        """调用Anthropic接口"""
        model = model or settings.anthropic_model
        client = await self._get_client()

        start = time.time()
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_prompt:
            body["system"] = system_prompt

        resp = await client.post(
            f"{settings.anthropic_base_url}/v1/messages",
            headers={
                "x-api-key": settings.anthropic_api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
        )
        elapsed = (time.time() - start) * 1000

        resp.raise_for_status()
        data = resp.json()

        content = data["content"][0]["text"]
        usage_data = data.get("usage", {})

        usage = LLMUsage(
            input_tokens=usage_data.get("input_tokens", 0),
            output_tokens=usage_data.get("output_tokens", 0),
            total_tokens=usage_data.get("input_tokens", 0) + usage_data.get("output_tokens", 0),
            model=model,
            elapsed_ms=elapsed,
            estimated_cost_usd=self._estimate_cost(
                model, usage_data.get("input_tokens", 0), usage_data.get("output_tokens", 0)
            ),
        )

        return LLMResponse(content=content, usage=usage, model_used=model)

    def _estimate_cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        """估算API调用成本"""
        costs = self.COST_MAP.get(model, {"input": 1.0, "output": 3.0})
        return (input_tokens * costs["input"] + output_tokens * costs["output"]) / 1_000_000

    def get_total_cost(self) -> dict:
        """获取总成本统计"""
        total_input = sum(u.input_tokens for u in self._total_usage)
        total_output = sum(u.output_tokens for u in self._total_usage)
        total_cost = sum(u.estimated_cost_usd for u in self._total_usage)
        return {
            "total_calls": len(self._total_usage),
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "total_cost_usd": round(total_cost, 6),
        }
