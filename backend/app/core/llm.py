"""DeepSeek Chat Completions。统一禁用思考模式，不发送订单详情、密钥或索引全文。"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from time import perf_counter
from typing import Any

from openai import APIConnectionError, APIError, APIStatusError, OpenAI

from app.config import settings

_trace: ContextVar[list | None] = ContextVar("llm_trace", default=None)
_stream: ContextVar[Callable[[str], None] | None] = ContextVar("llm_stream", default=None)


class LLMError(RuntimeError):
    """上游只对外展示可公开的短提示，不包含密钥、请求对象或响应正文。"""


@contextmanager
def observe(sink: Callable[[str], None] | None = None) -> Iterator[list]:
    calls = []
    token = _trace.set(calls)
    streaming = _stream.set(sink)
    try:
        yield calls
    finally:
        _trace.reset(token)
        _stream.reset(streaming)


@lru_cache(maxsize=1)
def _get_client() -> OpenAI:
    if not settings.llm_api_key:
        raise LLMError("尚未配置 DeepSeek 密钥。")
    return OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=20.0, max_retries=0)


def _record_usage(stats: dict, obj: Any) -> None:
    if getattr(obj, "model", None):
        stats["response_model"] = obj.model
    usage = getattr(obj, "usage", None)
    if usage is not None:
        stats["input_tokens"] = usage.prompt_tokens
        stats["output_tokens"] = usage.completion_tokens
        stats["reasoning_tokens"] = getattr(
            getattr(usage, "completion_tokens_details", None), "reasoning_tokens", None
        )


def _failure(exc: APIError) -> LLMError:
    if isinstance(exc, APIStatusError):
        if exc.status_code == 401:
            return LLMError("DeepSeek 认证失败。")
        if exc.status_code == 402:
            return LLMError("DeepSeek 账户额度不足。")
        if exc.status_code == 429:
            return LLMError("DeepSeek 当前请求较多。")
    if isinstance(exc, APIConnectionError):
        return LLMError("暂时无法连接 DeepSeek。")
    return LLMError("DeepSeek 暂时未能完成请求。")


def web_search(messages: list[dict]) -> dict:
    """核对服务端搜索记录和引用后再展示正文，不提前转发未验证的流片段。"""
    if not settings.model_available or not settings.web_enabled:
        raise LLMError("未配置 DeepSeek 或已关闭联网搜索。")
    client = _get_client()
    stats = {"model": settings.llm_model, "thinking": False, "format": "web", "stream": False, "ok": False}
    trace = _trace.get()
    if trace is not None:
        trace.append(stats)
    started = perf_counter()
    try:
        response = client.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
            tools=[{"type": "deepseek_web_search"}],
            extra_body={"thinking": {"type": "disabled"}},
            timeout=float(settings.model_timeout + 15),
        )
        _record_usage(stats, response)
        if not response.choices or response.choices[0].finish_reason != "stop":
            raise LLMError("联网查询未完成，请稍后重试。")
        stats["ok"] = True
        return response.choices[0].message.model_dump()
    except APIError as exc:
        stats["status"] = getattr(exc, "status_code", None)
        raise _failure(exc) from None
    finally:
        stats["ms"] = round((perf_counter() - started) * 1000)


def _send(messages: list[dict], schema: dict | None, temperature: float, streaming: bool) -> Iterator[str]:
    if not settings.model_available:
        raise LLMError("未配置 DeepSeek 或已停用模型。")
    client = _get_client()
    args = {
        "timeout": float(settings.model_timeout),
        "model": settings.llm_model,
        "temperature": temperature,
        "max_tokens": 650 if schema else 380,
        "messages": messages,
        "stream": streaming,
        # 官方 OpenAI 兼容接口的扩展参数，全部请求共用，不依赖服务默认值。
        "extra_body": {"thinking": {"type": "disabled"}},
    }
    if schema is not None:
        description = "仅返回 JSON，结构须满足以下 JSON Schema。不要添加 Markdown 或解释。\n" + json.dumps(
            schema, ensure_ascii=False, separators=(",", ":")
        )
        args["messages"] = [{"role": "system", "content": description}, *messages]
        args["response_format"] = {"type": "json_object"}
    if streaming:
        args["stream_options"] = {"include_usage": True}
    stats = {
        "model": settings.llm_model,
        "thinking": False,
        "format": "json" if schema else "text",
        "stream": streaming,
        "ok": False,
    }
    trace = _trace.get()
    if trace is not None:
        trace.append(stats)
    started = perf_counter()
    try:
        response = client.chat.completions.create(**args)
        if streaming:
            with response:
                for part in response:
                    _record_usage(stats, part)
                    if part.choices and part.choices[0].delta.content:
                        token = part.choices[0].delta.content
                        if _stream.get():
                            _stream.get()(token)
                        yield token
        else:
            _record_usage(stats, response)
            if not response.choices or not response.choices[0].message.content:
                raise LLMError("DeepSeek 返回了空结果。")
            yield response.choices[0].message.content
        stats["ok"] = True
    except APIError as exc:
        stats["status"] = getattr(exc, "status_code", None)
        raise _failure(exc) from None
    finally:
        stats["ms"] = round((perf_counter() - started) * 1000)


def chat(
    messages: list[dict], stream: bool = False, json_schema: dict | None = None, temperature: float = 0.2
) -> str | Iterator[str]:
    chunks = _send(messages, json_schema, temperature, stream)
    return chunks if stream else "".join(chunks)
