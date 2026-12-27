from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import Settings, get_settings

logger = logging.getLogger("twiggy.llm")

# Optional per-turn status callback so Genie can stream "Genie is waiting a moment..."
# immediately while sleeping on a short 429 retry-after delay.
retry_status_notifier: ContextVar[Callable[[str], None] | None] = ContextVar(
    "retry_status_notifier", default=None
)

SHORT_RETRY_WAIT_SEC = 8.0


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider fails (HTTP error, auth/model error, or transport error)."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "unknown",
        model: str = "unknown",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.status_code = status_code


class LLMServiceBusyError(LLMProviderError):
    """Raised when the LLM provider is rate-limited (429), overloaded, or timed out."""


def _extract_error_code(resp: httpx.Response) -> str:
    """Return a short non-sensitive error code from provider JSON without URLs or secrets."""
    try:
        body = resp.json()
    except ValueError:
        return f"http_{resp.status_code}"
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            code = err.get("code") or err.get("status") or err.get("type")
            if code:
                return str(code)
    return f"http_{resp.status_code}"


def _parse_retry_delay_seconds(resp: httpx.Response) -> float | None:
    """Extract server-requested retry delay from Retry-After header or JSON error body."""
    header = resp.headers.get("retry-after")
    if header:
        cleaned = header.strip()
        try:
            return max(0.0, float(cleaned))
        except ValueError:
            pass

    try:
        body = resp.json()
    except ValueError:
        return None

    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            details = err.get("details")
            if isinstance(details, list):
                for item in details:
                    if isinstance(item, dict) and isinstance(item.get("retryDelay"), str):
                        m = re.match(r"^\s*(\d+(?:\.\d+)?)s\s*$", item["retryDelay"])
                        if m:
                            return max(0.0, float(m.group(1)))
            msg = err.get("message")
            if isinstance(msg, str):
                m_ms = re.search(
                    r"(?:retry|try\s+again)\s+in\s+(\d+(?:\.\d+)?)ms", msg, re.IGNORECASE
                )
                if m_ms:
                    return max(0.0, float(m_ms.group(1)) / 1000.0)
                m = re.search(
                    r"(?:retry|try\s+again)\s+in\s+(\d+(?:\.\d+)?)s", msg, re.IGNORECASE
                )
                if m:
                    return max(0.0, float(m.group(1)))
    return None


async def _post_with_retry(
    url: str,
    *,
    json_body: dict[str, Any],
    headers: dict[str, str] | None = None,
    provider_name: str = "unknown",
    model: str = "unknown",
    max_retries: int = 1,
    max_wait_sec: float = SHORT_RETRY_WAIT_SEC,
    total_timeout_sec: float = 15.0,
) -> dict[str, Any]:
    """POST with bounded retries, respecting short server retry-after & total time limit.

    Logs provider, model, attempt, and status code without ever logging API keys or raw URLs.
    """
    deadline = time.monotonic() + total_timeout_sec
    total_attempts = 1 + max(0, max_retries)

    for attempt in range(total_attempts):
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            logger.warning(
                "LLM call aborted provider=%s model=%s attempt=%d status=timeout_budget_exceeded",
                provider_name,
                model,
                attempt + 1,
            )
            raise LLMServiceBusyError(
                "LLM request exceeded total retry time limit.",
                provider=provider_name,
                model=model,
                status_code=408,
            )

        per_req_timeout = min(12.0, remaining)
        try:
            async with httpx.AsyncClient(timeout=per_req_timeout) as client:
                resp = await client.post(url, headers=headers, json=json_body)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            kind = "timeout" if isinstance(exc, httpx.TimeoutException) else "network_error"
            logger.warning(
                "LLM request failed provider=%s model=%s attempt=%d status=%s",
                provider_name,
                model,
                attempt + 1,
                kind,
            )
            if attempt < max_retries:
                wait_sec = min(1.5 * (attempt + 1), max(0.0, deadline - time.monotonic() - 1.0))
                if wait_sec > 0:
                    await asyncio.sleep(wait_sec)
                    continue
            raise LLMServiceBusyError(
                f"LLM provider {provider_name} timed out or had a network error.",
                provider=provider_name,
                model=model,
                status_code=504,
            ) from exc

        if 200 <= resp.status_code < 300:
            logger.info(
                "LLM request provider=%s model=%s attempt=%d status=%d",
                provider_name,
                model,
                attempt + 1,
                resp.status_code,
            )
            return dict(resp.json())

        if resp.status_code in (429, 502, 503, 504):
            err_code = _extract_error_code(resp)
            server_delay = _parse_retry_delay_seconds(resp)
            logger.warning(
                "LLM request busy provider=%s model=%s attempt=%d status=%d code=%s retry_after=%s",
                provider_name,
                model,
                attempt + 1,
                resp.status_code,
                err_code,
                f"{server_delay:.2f}s" if server_delay is not None else "none",
            )
            if attempt < max_retries:
                wait_sec = server_delay if server_delay is not None else 1.5 * (attempt + 1)
                remaining_after = deadline - time.monotonic()
                # Only wait and retry when retry-after is short and fits inside total budget.
                if wait_sec <= max_wait_sec and wait_sec <= max(0.0, remaining_after - 1.0):
                    if wait_sec > 0:
                        if resp.status_code == 429:
                            notifier = retry_status_notifier.get()
                            if notifier is not None:
                                notifier("Genie is waiting a moment...")
                        await asyncio.sleep(wait_sec)
                    continue
            raise LLMServiceBusyError(
                f"LLM provider {provider_name} returned HTTP {resp.status_code}.",
                provider=provider_name,
                model=model,
                status_code=resp.status_code,
            )

        # Non-retryable provider error (e.g., 401 Unauthorized, 404 model_not_found, 400).
        err_code = _extract_error_code(resp)
        logger.error(
            "LLM request error provider=%s model=%s attempt=%d status=%d code=%s",
            provider_name,
            model,
            attempt + 1,
            resp.status_code,
            err_code,
        )
        raise LLMProviderError(
            f"LLM provider {provider_name} failed with HTTP {resp.status_code} ({err_code}).",
            provider=provider_name,
            model=model,
            status_code=resp.status_code,
        )

    raise LLMServiceBusyError(
        f"LLM provider {provider_name} is busy after retries.",
        provider=provider_name,
        model=model,
        status_code=429,
    )

# Approximate USD per 1M tokens for cost reporting in evals/metrics.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "qwen/qwen3.8-27b": (0.15, 0.60),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.15, 0.60))
    return (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    finish_reason: str = ""
    model: str = ""
    raw_assistant_parts: list[dict[str, Any]] | None = None

    @property
    def estimated_cost_usd(self) -> float:
        return estimate_cost_usd(self.model, self.input_tokens, self.output_tokens)


class LLMProvider(ABC):
    """Minimal provider interface so Gemini, Groq, or test mocks swap cleanly."""

    @abstractmethod
    async def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        raise NotImplementedError


def _sanitize_schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert JSON Schema from MCP/Pydantic into Gemini-compatible function parameter schema."""
    defs = schema.get("$defs") or schema.get("definitions") or {}

    def _clean(node: Any) -> Any:
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref_name = node["$ref"].split("/")[-1]
            if ref_name in defs:
                return _clean(defs[ref_name])
            return {"type": "STRING"}

        # Handle Pydantic Optional[...] -> anyOf: [{...}, {"type": "null"}]
        if "anyOf" in node:
            non_null = [opt for opt in node["anyOf"] if opt.get("type") != "null"]
            if non_null:
                cleaned = _clean(non_null[0])
                if "description" in node and "description" not in cleaned:
                    cleaned["description"] = node["description"]
                return cleaned
            return {"type": "STRING"}

        out: dict[str, Any] = {}
        t = node.get("type")
        if isinstance(t, list):
            non_null_t = [x for x in t if x != "null"]
            t = non_null_t[0] if non_null_t else "string"
        type_map = {
            "object": "OBJECT",
            "string": "STRING",
            "integer": "INTEGER",
            "number": "NUMBER",
            "boolean": "BOOLEAN",
            "array": "ARRAY",
        }
        if isinstance(t, str) and t.lower() in type_map:
            out["type"] = type_map[t.lower()]
        elif "properties" in node:
            out["type"] = "OBJECT"

        if "description" in node:
            out["description"] = str(node["description"])
        if "enum" in node:
            out["enum"] = [str(v) for v in node["enum"] if v is not None]
        if "properties" in node and isinstance(node["properties"], dict):
            out["properties"] = {k: _clean(v) for k, v in node["properties"].items()}
        if "required" in node and isinstance(node["required"], list):
            out["required"] = [str(r) for r in node["required"]]
        if "items" in node:
            out["items"] = _clean(node["items"])
        return out

    cleaned_root = _clean(schema)
    if "type" not in cleaned_root:
        cleaned_root["type"] = "OBJECT"
    return cleaned_root


class GeminiProvider(LLMProvider):
    provider_name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        max_output_tokens: int = 1024,
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required when using Gemini")
        self.api_key = api_key
        self.model = model
        self.max_output_tokens = max_output_tokens

    async def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = msg["role"]
            if role == "user":
                contents.append({"role": "user", "parts": [{"text": msg["content"]}]})
            elif role == "assistant":
                if msg.get("raw_parts"):
                    contents.append({"role": "model", "parts": msg["raw_parts"]})
                else:
                    parts: list[dict[str, Any]] = []
                    if msg.get("content"):
                        parts.append({"text": msg["content"]})
                    for tc in msg.get("tool_calls") or []:
                        parts.append(
                            {
                                "functionCall": {
                                    "name": tc["name"],
                                    "args": tc.get("arguments") or {},
                                },
                                # Required by Gemini 2.5+ when replaying tool calls originated by
                                # another provider (e.g., Groq -> Gemini mid-turn fallback).
                                "thoughtSignature": "skip_thought_signature_validator",
                            }
                        )
                    if parts:
                        contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                payload = msg["content"]
                try:
                    parsed = json.loads(payload) if isinstance(payload, str) else payload
                except json.JSONDecodeError:
                    parsed = {"result": payload}
                if not isinstance(parsed, dict):
                    parsed = {"result": parsed}
                fr_part = {
                    "functionResponse": {
                        "name": msg["name"],
                        "response": parsed,
                    }
                }
                # Gemini requires parallel tool responses for one model turn to be grouped
                # inside a single user turn rather than consecutive user turns.
                if (
                    contents
                    and contents[-1]["role"] == "user"
                    and contents[-1]["parts"]
                    and all("functionResponse" in p for p in contents[-1]["parts"])
                ):
                    contents[-1]["parts"].append(fr_part)
                else:
                    contents.append({"role": "user", "parts": [fr_part]})

        declarations = [
            {
                "name": t["name"],
                "description": t.get("description") or "",
                "parameters": _sanitize_schema_for_gemini(t.get("input_schema") or {}),
            }
            for t in tools
        ]

        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": self.max_output_tokens,
            },
        }
        if declarations:
            body["tools"] = [{"functionDeclarations": declarations}]

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        data = await _post_with_retry(
            url,
            headers={"x-goog-api-key": self.api_key},
            json_body=body,
            provider_name=self.provider_name,
            model=self.model,
            max_retries=1,
            max_wait_sec=SHORT_RETRY_WAIT_SEC,
            total_timeout_sec=14.0,
        )

        candidates = data.get("candidates") or []
        parts_out = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
        finish_reason = str(candidates[0].get("finishReason") or "") if candidates else ""

        text_chunks: list[str] = []
        tool_calls: list[LLMToolCall] = []
        for part in parts_out:
            if part.get("text"):
                text_chunks.append(part["text"])
            if "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append(
                    LLMToolCall(
                        id=f"call_{uuid.uuid4().hex[:10]}",
                        name=fc["name"],
                        arguments=dict(fc.get("args") or {}),
                    )
                )

        text_out = "".join(text_chunks).strip()
        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount") or 0)
        out_tok = int(usage.get("candidatesTokenCount") or 0)
        reason_tok = int(usage.get("thoughtsTokenCount") or 0)
        logger.info(
            "LLM usage provider=%s model=%s finish_reason=%s content_len=%d tool_calls=%d "
            "input_tokens=%d output_tokens=%d reasoning_tokens=%d total_tokens=%d",
            self.provider_name,
            self.model,
            finish_reason or "unknown",
            len(text_out),
            len(tool_calls),
            in_tok,
            out_tok,
            reason_tok,
            in_tok + out_tok,
        )
        return LLMResponse(
            text=text_out,
            tool_calls=tool_calls,
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=reason_tok,
            finish_reason=finish_reason,
            model=self.model,
            raw_assistant_parts=parts_out,
        )


class GroqProvider(LLMProvider):
    provider_name = "groq"

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-120b",
        max_output_tokens: int = 1024,
    ) -> None:
        if not api_key:
            raise ValueError("GROQ_API_KEY is required when using Groq")
        self.api_key = api_key
        self.model = model
        self.max_output_tokens = max_output_tokens

    async def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        openai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for msg in messages:
            role = msg["role"]
            if role == "user":
                openai_messages.append({"role": "user", "content": msg["content"]})
            elif role == "assistant":
                item: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
                if msg.get("tool_calls"):
                    item["tool_calls"] = [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc.get("arguments") or {}),
                            },
                        }
                        for tc in msg["tool_calls"]
                    ]
                openai_messages.append(item)
            elif role == "tool":
                openai_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.get("tool_call_id") or f"call_{msg['name']}",
                        "name": msg["name"],
                        "content": msg["content"]
                        if isinstance(msg["content"], str)
                        else json.dumps(msg["content"]),
                    }
                )

        openai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description") or "",
                    "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
                },
            }
            for t in tools
        ]

        body: dict[str, Any] = {
            "model": self.model,
            "messages": openai_messages,
            "temperature": 0.2,
            "max_tokens": self.max_output_tokens,
        }
        # Keep gpt-oss reasoning concise so reasoning_tokens do not exhaust max_tokens
        # before emitting tool_calls or the final user-facing reply.
        if "gpt-oss" in self.model.lower():
            body["reasoning_effort"] = "low"
        if openai_tools:
            body["tools"] = openai_tools
            body["tool_choice"] = "auto"

        data = await _post_with_retry(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json_body=body,
            provider_name=self.provider_name,
            model=self.model,
            max_retries=1,
            max_wait_sec=SHORT_RETRY_WAIT_SEC,
            total_timeout_sec=14.0,
        )

        choice = (data.get("choices") or [{}])[0]
        finish_reason = str(choice.get("finish_reason") or "")
        message = choice.get("message") or {}
        tool_calls: list[LLMToolCall] = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            tool_calls.append(
                LLMToolCall(
                    id=tc.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                    name=fn.get("name") or "",
                    arguments=parsed_args,
                )
            )

        text_out = (message.get("content") or "").strip()
        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        details = usage.get("completion_tokens_details") or {}
        reason_tok = int(details.get("reasoning_tokens") or 0)
        logger.info(
            "LLM usage provider=%s model=%s finish_reason=%s content_len=%d tool_calls=%d "
            "input_tokens=%d output_tokens=%d reasoning_tokens=%d total_tokens=%d",
            self.provider_name,
            self.model,
            finish_reason or "unknown",
            len(text_out),
            len(tool_calls),
            in_tok,
            out_tok,
            reason_tok,
            in_tok + out_tok,
        )
        return LLMResponse(
            text=text_out,
            tool_calls=tool_calls,
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=reason_tok,
            finish_reason=finish_reason,
            model=self.model,
        )


class FallbackLLMProvider(LLMProvider):
    """Tries an ordered chain of providers, falling back on any LLMProviderError."""

    def __init__(
        self,
        primary: LLMProvider | None = None,
        fallback: LLMProvider | None = None,
        *,
        providers: list[LLMProvider] | None = None,
    ) -> None:
        if providers is not None:
            if not providers:
                raise ValueError("FallbackLLMProvider requires at least one provider")
            self.providers = list(providers)
        else:
            if primary is None:
                raise ValueError("FallbackLLMProvider requires primary or providers")
            self.providers = [primary] + ([fallback] if fallback is not None else [])
        self.primary = self.providers[0]
        self.fallback = self.providers[1] if len(self.providers) > 1 else None

    async def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        last_err: LLMProviderError | None = None
        saw_busy = False
        for idx, prov in enumerate(self.providers):
            try:
                return await prov.complete(
                    system_prompt=system_prompt,
                    messages=messages,
                    tools=tools,
                )
            except LLMProviderError as exc:
                last_err = exc
                if isinstance(exc, LLMServiceBusyError):
                    saw_busy = True
                if idx + 1 >= len(self.providers):
                    if saw_busy and not isinstance(exc, LLMServiceBusyError):
                        raise LLMServiceBusyError(
                            str(exc),
                            provider=exc.provider,
                            model=exc.model,
                            status_code=exc.status_code,
                        ) from exc
                    raise
                nxt = self.providers[idx + 1]
                cur_name = getattr(prov, "provider_name", type(prov).__name__)
                cur_model = getattr(prov, "model", "unknown")
                nxt_name = getattr(nxt, "provider_name", type(nxt).__name__)
                nxt_model = getattr(nxt, "model", "unknown")
                logger.warning(
                    "LLM fallback from=%s(%s) status=%s -> to=%s(%s)",
                    cur_name,
                    cur_model,
                    exc.status_code or "error",
                    nxt_name,
                    nxt_model,
                )
        assert last_err is not None
        raise last_err


_provider_override: LLMProvider | None = None


def set_llm_provider_override(provider: LLMProvider | None) -> None:
    """Test hook allowing pytest to inject a deterministic mock LLM provider."""
    global _provider_override
    _provider_override = provider


def _build_groq_providers(cfg: Settings) -> list[LLMProvider]:
    if not cfg.groq_api_key:
        return []
    chain: list[LLMProvider] = [
        GroqProvider(
            api_key=cfg.groq_api_key,
            model=cfg.groq_model,
            max_output_tokens=cfg.llm_max_output_tokens,
        )
    ]
    fb_model = (cfg.groq_fallback_model or "").strip()
    if fb_model and fb_model != cfg.groq_model.strip():
        chain.append(
            GroqProvider(
                api_key=cfg.groq_api_key,
                model=fb_model,
                max_output_tokens=cfg.llm_max_output_tokens,
            )
        )
    return chain


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    if _provider_override is not None:
        return _provider_override
    cfg = settings or get_settings()
    provider_name = (cfg.llm_provider or "groq").strip().lower()
    groq_chain = _build_groq_providers(cfg)
    gemini_list: list[LLMProvider] = (
        [
            GeminiProvider(
                api_key=cfg.gemini_api_key,
                model=cfg.gemini_model,
                max_output_tokens=cfg.llm_max_output_tokens,
            )
        ]
        if cfg.gemini_api_key
        else []
    )

    if provider_name == "gemini":
        ordered = [*gemini_list, *groq_chain]
    else:
        # Default fallback order: main Groq model -> second free Groq model -> Gemini free tier.
        ordered = [*groq_chain, *gemini_list]

    if not ordered:
        raise LLMProviderError(
            "No LLM API key configured.",
            provider=provider_name,
            model=cfg.groq_model if provider_name != "gemini" else cfg.gemini_model,
        )
    if len(ordered) == 1:
        return ordered[0]
    return FallbackLLMProvider(providers=ordered)
