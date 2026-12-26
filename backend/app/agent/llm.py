from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import Settings, get_settings


class LLMServiceBusyError(RuntimeError):
    """Raised when the LLM provider is rate-limited (429), overloaded, or timed out."""


def _parse_retry_delay_seconds(resp: httpx.Response) -> float | None:
    """Extract server-requested retry delay from Retry-After header or Gemini JSON body."""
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
                m = re.search(r"retry\s+in\s+(\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
                if m:
                    return max(0.0, float(m.group(1)))
    return None


async def _post_with_retry(
    url: str,
    *,
    json_body: dict[str, Any],
    headers: dict[str, str] | None = None,
    max_retries: int = 2,
    total_timeout_sec: float = 20.0,
) -> dict[str, Any]:
    """POST with at most `max_retries` retries, respecting server retry delay & total time limit."""
    deadline = time.monotonic() + total_timeout_sec
    total_attempts = 1 + max(0, max_retries)

    for attempt in range(total_attempts):
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            raise LLMServiceBusyError("LLM request exceeded total retry time limit.")

        per_req_timeout = min(15.0, remaining)
        try:
            async with httpx.AsyncClient(timeout=per_req_timeout) as client:
                resp = await client.post(url, headers=headers, json=json_body)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            if attempt < max_retries:
                wait_sec = min(1.5 * (attempt + 1), max(0.0, deadline - time.monotonic() - 1.0))
                if wait_sec > 0:
                    await asyncio.sleep(wait_sec)
                    continue
            raise LLMServiceBusyError(f"LLM transport busy/timeout: {exc}") from exc

        if resp.status_code in (429, 502, 503, 504):
            if attempt < max_retries:
                server_delay = _parse_retry_delay_seconds(resp)
                wait_sec = server_delay if server_delay is not None else 1.5 * (attempt + 1)
                remaining_after = deadline - time.monotonic()
                # Respect server retry delay ONLY if it fits within our total time budget.
                if wait_sec <= max(0.0, remaining_after - 1.0):
                    if wait_sec > 0:
                        await asyncio.sleep(wait_sec)
                    continue
            raise LLMServiceBusyError(f"LLM service returned HTTP {resp.status_code}.")

        resp.raise_for_status()
        return dict(resp.json())

    raise LLMServiceBusyError("LLM service is busy after retries.")

# Approximate USD per 1M tokens for cost reporting in evals/metrics.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "openai/gpt-oss-120b": (0.15, 0.60),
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
    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
        self.api_key = api_key
        self.model = model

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
                                }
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
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": msg["name"],
                                    "response": parsed,
                                }
                            }
                        ],
                    }
                )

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
            "generationConfig": {"temperature": 0.2},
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
        )

        candidates = data.get("candidates") or []
        parts_out = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []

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

        usage = data.get("usageMetadata") or {}
        return LLMResponse(
            text="".join(text_chunks).strip(),
            tool_calls=tool_calls,
            input_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
            model=self.model,
            raw_assistant_parts=parts_out,
        )


class GroqProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "llama-3.3-70b-versatile") -> None:
        if not api_key:
            raise ValueError("GROQ_API_KEY is required when LLM_PROVIDER=groq")
        self.api_key = api_key
        self.model = model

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
        }
        if openai_tools:
            body["tools"] = openai_tools
            body["tool_choice"] = "auto"

        data = await _post_with_retry(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json_body=body,
        )

        choice = (data.get("choices") or [{}])[0]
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

        usage = data.get("usage") or {}
        return LLMResponse(
            text=(message.get("content") or "").strip(),
            tool_calls=tool_calls,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            model=self.model,
        )


class FallbackLLMProvider(LLMProvider):
    """Calls primary provider; falls back to secondary provider when primary is busy/429."""

    def __init__(self, primary: LLMProvider, fallback: LLMProvider | None = None) -> None:
        self.primary = primary
        self.fallback = fallback

    async def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        try:
            return await self.primary.complete(
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
            )
        except LLMServiceBusyError:
            if self.fallback is None:
                raise
            return await self.fallback.complete(
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
            )


_provider_override: LLMProvider | None = None


def set_llm_provider_override(provider: LLMProvider | None) -> None:
    """Test hook allowing pytest to inject a deterministic mock LLM provider."""
    global _provider_override
    _provider_override = provider


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    if _provider_override is not None:
        return _provider_override
    cfg = settings or get_settings()
    provider_name = cfg.llm_provider.strip().lower()
    if provider_name == "groq":
        primary: LLMProvider = GroqProvider(api_key=cfg.groq_api_key, model=cfg.groq_model)
        fallback: LLMProvider | None = (
            GeminiProvider(api_key=cfg.gemini_api_key, model=cfg.gemini_model)
            if cfg.gemini_api_key
            else None
        )
        return FallbackLLMProvider(primary=primary, fallback=fallback) if fallback else primary

    # Default: Gemini primary, automatic fallback to Groq when GROQ_API_KEY is configured.
    if cfg.gemini_api_key:
        primary = GeminiProvider(api_key=cfg.gemini_api_key, model=cfg.gemini_model)
        fallback = (
            GroqProvider(api_key=cfg.groq_api_key, model=cfg.groq_model)
            if cfg.groq_api_key
            else None
        )
        return FallbackLLMProvider(primary=primary, fallback=fallback) if fallback else primary

    if cfg.groq_api_key:
        return GroqProvider(api_key=cfg.groq_api_key, model=cfg.groq_model)

    return GeminiProvider(api_key=cfg.gemini_api_key, model=cfg.gemini_model)
