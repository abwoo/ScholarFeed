"""Generic OpenAI-compatible AI client (2026-11-30, A group).

No vendor or model is hardcoded: any endpoint speaking the OpenAI
``/chat/completions`` shape works — OpenAI itself, a self-hosted gateway,
or any compatible provider. The caller supplies base_url / api_key /
model through :class:`api.config.AIConfig` (environment variables only);
this module never holds a real key and never invents one.

Honesty rules (same as the extractive summary):
- The structured interpretation always carries its evidence basis
  (``abstract`` vs ``full_text``) and a verbatim ``quote`` per field.
- A quote that does not appear verbatim in the supplied source text is
  dropped, never kept.
- Fields that need the full text (method deep-dive, validation methods)
  are ``未核实`` when no full text was supplied — the model is never
  allowed to fill them from the abstract alone.
- All failures are explicit Chinese errors: no key, 401, 429, timeout
  and transport failures each get their own message; nothing is
  silently retried forever (at most 2 retries, only on 429 / 5xx).

No real network call is made at import time or in the tests: pass an
``httpx.MockTransport`` (or any httpx transport) to the constructor.
"""
from __future__ import annotations

import json
import time

import httpx

from api.config import AIConfig, get_ai_config

# Fields that need the full text. Without it they are "未核实", not guessed.
FULL_TEXT_FIELDS = ("method_deep_dive", "validation_methods")

INTERPRETATION_FIELDS = (
    "research_question",   # 研究问题
    "logic_chain",         # 逻辑链
    "method_deep_dive",    # 方法深讲
    "validation_methods",  # 验证方法
    "limitations",         # 局限
    "reusable_points",     # 可借鉴点
)

NOT_VERIFIED = "未核实"

# Answer returned when the paper itself does not say it. Exact string:
# the /ai/ask endpoint and its tests rely on this wording, never a
# paraphrase ("不知道" / "未提及" from the model are normalised to it).
NOT_MENTIONED = "这篇论文里没提到"

ASK_SYSTEM_PROMPT = (
    "你是一名学术论文问答助手。只根据用户提供的这一篇论文的内容回答问题，"
    "不要用训练知识补充，不要串到别的论文，不要编造未提供的事实。"
    "输出必须是严格的 JSON 对象（不要用代码块包裹），"
    "只含两个字段：{\"answer\": \"...\", \"quotes\": [\"...\"]}。"
    "每个 quotes 里的引用必须是所给原文中逐字出现的句子，不得改写、不得编造。"
    "如果这篇论文里没有提到问题的答案，answer 只写“这篇论文里没提到”，quotes 为空数组。"
    "不知道就说不知道，不要猜测。"
)

SYSTEM_PROMPT = (
    "你是一名学术论文解读助手。只根据用户提供的论文内容作答，"
    "不编造未提供的事实。输出必须是严格的 JSON 对象（不要用代码块包裹），"
    "包含以下 6 个字段，每个字段都是 {\"text\": \"...\", \"quotes\": [\"...\"]}："
    "research_question（研究问题）、logic_chain（逻辑链）、"
    "method_deep_dive（方法深讲）、validation_methods（验证方法）、"
    "limitations（局限）、reusable_points（可借鉴点）。"
    "每个 quotes 里的引用必须是所给原文中逐字出现的句子，不得改写、不得编造。"
    "没有全文时，method_deep_dive 与 validation_methods 的 text 写“未核实”，"
    "quotes 为空数组。全文细节无法确认时同样写“未核实”，不要猜测。"
)


class AIError(Exception):
    """An AI call failure with a user-facing Chinese reason.

    ``kind``: not_configured | unauthorized | rate_limited | timeout |
    transport | bad_response | bad_request. ``message`` is always Chinese
    and never contains the API key.
    """

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def _user_prompt(title: str, abstract: str | None, full_text: str | None) -> str:
    parts = [f"标题：{title or ''}"]
    parts.append(f"摘要：{abstract or '（无摘要）'}")
    if full_text and full_text.strip():
        parts.append(f"全文（开放获取来源，仅供参考）：\n{full_text[:20000]}")
    else:
        parts.append("全文：未提供（仅按标题与摘要解读；方法与验证细节写“未核实”）。")
    return "\n".join(parts)


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


def _verify_quote_list(quotes: list, source_text: str) -> list[str]:
    """Keep only quotes that appear verbatim in the source text.

    A dropped quote is gone, not replaced — an unverifiable quote is
    worse than none. Shared by interpretation and Q&A so both surfaces
    enforce the same rule.
    """
    return [q for q in (quotes or [])
            if isinstance(q, str) and q.strip() and q.strip() in source_text]


def _verify_quotes(field: dict, source_text: str) -> dict:
    """Keep only quotes that appear verbatim in the source text.

    ``field`` is {"text": str, "quotes": [str, ...]}. A dropped quote is
    gone, not replaced — an unverifiable quote is worse than none.
    """
    text = field.get("text") or ""
    kept = _verify_quote_list(field.get("quotes"), source_text)
    return {"text": text if isinstance(text, str) else "", "quotes": kept}


def _qa_user_prompt(title: str, abstract: str | None, full_text: str | None,
                    question: str) -> str:
    parts = [f"标题：{title or ''}"]
    parts.append(f"摘要：{abstract or '（无摘要）'}")
    if full_text and full_text.strip():
        parts.append(f"全文（开放获取来源，仅供参考）：\n{full_text[:20000]}")
    else:
        parts.append("全文：未提供（仅按标题与摘要回答；文中没提到的就说没提到）。")
    parts.append(f"问题：{question}")
    return "\n".join(parts)


def parse_qa_answer(raw_text: str, title: str, abstract: str | None,
                    full_text: str | None) -> dict:
    """Parse the model's Q&A JSON into {"answer", "quotes", "basis"}.

    Guarantees, whatever the model returned:
    - quotes are verbatim substrings of title+abstract(+full text);
    - an empty answer, or any refusal phrasing ("不知道" / "没提到" /
      "未提及" / "没有提到"), is normalised to the exact string
      "这篇论文里没提到" with no quotes — the caller never has to guess
      which refusal wording the model chose;
    - ``basis`` is "abstract" or "full_text", never anything else.
    Raises AIError("bad_response") when the output is not parseable JSON.
    """
    try:
        data = json.loads(_strip_code_fence(raw_text))
    except (json.JSONDecodeError, IndexError):
        raise AIError("bad_response", "模型返回的内容不是合法的 JSON，已丢弃，未编造回答。")
    if not isinstance(data, dict):
        raise AIError("bad_response", "模型返回的内容不是合法的 JSON 对象，已丢弃，未编造回答。")

    source_text = "\n".join(t for t in (title or "", abstract or "",
                                        full_text or "") if t)
    answer = data.get("answer")
    if not isinstance(answer, str):
        answer = ""
    answer = answer.strip()
    quotes = _verify_quote_list(data.get("quotes"), source_text)
    refusal_markers = ("不知道", "没提到", "未提及", "没有提到", "文中没有",
                       "没有提及", "无法回答", "not mentioned")
    if not answer or any(m in answer for m in refusal_markers):
        return {"answer": NOT_MENTIONED, "quotes": [],
                "basis": "full_text" if full_text and full_text.strip() else "abstract"}
    return {"answer": answer, "quotes": quotes,
            "basis": "full_text" if full_text and full_text.strip() else "abstract"}


def parse_interpretation(raw_text: str, title: str, abstract: str | None,
                         full_text: str | None) -> dict:
    """Parse the model's JSON into the structured interpretation.

    Guarantees, whatever the model returned:
    - all six fields exist, each {"text": str, "quotes": [str, ...]};
    - quotes are verbatim substrings of title+abstract(+full text);
    - without full text, method_deep_dive / validation_methods are 未核实;
    - ``basis`` is "abstract" or "full_text", never anything else.
    Raises AIError("bad_response") when the output is not parseable JSON.
    """
    try:
        data = json.loads(_strip_code_fence(raw_text))
    except (json.JSONDecodeError, IndexError):
        raise AIError("bad_response", "模型返回的内容不是合法的 JSON，已丢弃，未编造解读。")
    if not isinstance(data, dict):
        raise AIError("bad_response", "模型返回的内容不是合法的 JSON 对象，已丢弃，未编造解读。")

    source_text = "\n".join(t for t in (title or "", abstract or "",
                                        full_text or "") if t)
    has_full_text = bool(full_text and full_text.strip())
    out: dict[str, dict] = {}
    for name in INTERPRETATION_FIELDS:
        raw_field = data.get(name)
        if not isinstance(raw_field, dict):
            raw_field = {"text": "", "quotes": []}
        field = _verify_quotes(raw_field, source_text)
        if name in FULL_TEXT_FIELDS and not has_full_text:
            field = {"text": NOT_VERIFIED, "quotes": []}
        elif not field["text"].strip():
            field = {"text": NOT_VERIFIED, "quotes": field["quotes"]}
        out[name] = field
    out["basis"] = "full_text" if has_full_text else "abstract"
    return out


class AIClient:
    """OpenAI-compatible chat completions client.

    ``transport`` is an httpx transport (``httpx.MockTransport`` in tests);
    ``retries`` caps retries on 429 / 5xx; ``backoff_seconds`` is the base
    sleep between retries (0 in tests so they stay fast).
    """

    def __init__(self, config: AIConfig | None = None,
                 transport: httpx.BaseTransport | None = None,
                 timeout_seconds: float = 60.0,
                 retries: int = 2, backoff_seconds: float = 1.0):
        self.config = config or get_ai_config()
        self._transport = transport
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.backoff_seconds = backoff_seconds

    # -- low level ------------------------------------------------------

    def complete(self, messages: list[dict]) -> str:
        """One chat-completions call; returns the assistant's text content.

        Raises AIError with a Chinese reason for: no key (not_configured),
        401 (unauthorized), 429 (rate_limited), timeout, other transport
        failures, and unparseable provider responses (bad_response).
        """
        try:
            self.config.require_configured()
        except ValueError as exc:
            raise AIError("not_configured", str(exc))
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.config.api_key}",
                   "Content-Type": "application/json"}
        last_error: AIError | None = None
        for attempt in range(self.retries + 1):
            try:
                with httpx.Client(transport=self._transport,
                                  timeout=self.timeout_seconds) as client:
                    resp = client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException:
                raise AIError("timeout",
                              "AI 请求超时（超过 %.0f 秒），请检查网络或稍后重试。"
                              % self.timeout_seconds)
            except httpx.HTTPError as exc:
                raise AIError("transport", f"AI 请求网络失败：{exc}，请检查网络与 base_url。")
            if resp.status_code == 401:
                raise AIError("unauthorized",
                              "AI Key 无效或已过期（401）。请在配置中检查 Key 是否正确、是否已过期。")
            if resp.status_code == 429:
                last_error = AIError(
                    "rate_limited",
                    "AI 请求过于频繁（429，触发限流）。请稍等片刻再试，或降低调用频率。")
            elif resp.status_code >= 500:
                last_error = AIError(
                    "bad_response", f"AI 服务端出错（HTTP {resp.status_code}），请稍后重试。")
            elif resp.status_code >= 400:
                # The provider's response body is never echoed: it can
                # carry request echoes / headers. Fixed reason only.
                raise AIError("bad_request",
                              f"AI 请求被拒绝（HTTP {resp.status_code}），请检查请求参数。")
            else:
                try:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                except (ValueError, KeyError, IndexError, TypeError):
                    raise AIError("bad_response",
                                  "AI 服务返回了无法解析的内容，已丢弃，未编造解读。")
                if not isinstance(content, str) or not content.strip():
                    raise AIError("bad_response",
                                  "AI 服务返回了空内容，已丢弃，未编造解读。")
                return content
            # Retryable (429 / 5xx) and attempts remain: back off and retry.
            if attempt < self.retries:
                time.sleep(self.backoff_seconds * (2 ** attempt))
        assert last_error is not None
        raise last_error

    # -- structured interpretation --------------------------------------

    def interpret_paper(self, title: str, abstract: str | None = None,
                        full_text: str | None = None) -> dict:
        """Structured interpretation of one paper.

        Returns the six fields (each {"text", "quotes"}) plus ``basis``.
        Fields needing the full text are ``未核实`` when it is absent.
        """
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _user_prompt(title, abstract, full_text)},
        ]
        raw = self.complete(messages)
        result = parse_interpretation(raw, title, abstract, full_text)
        result["model"] = self.config.model
        return result

    # -- per-paper Q&A ---------------------------------------------------

    def ask_question(self, title: str, question: str,
                     abstract: str | None = None,
                     full_text: str | None = None) -> dict:
        """Answer one question about one paper, from that paper only.

        Returns {"answer", "quotes", "basis", "model"}. When the paper
        does not mention the answer, ``answer`` is exactly
        "这篇论文里没提到" and ``quotes`` is empty — never a guess, never
        content borrowed from another paper. Manual trigger only: nothing
        in the backend calls this automatically.
        """
        messages = [
            {"role": "system", "content": ASK_SYSTEM_PROMPT},
            {"role": "user", "content": _qa_user_prompt(title, abstract,
                                                        full_text, question)},
        ]
        raw = self.complete(messages)
        result = parse_qa_answer(raw, title, abstract, full_text)
        result["model"] = self.config.model
        return result
