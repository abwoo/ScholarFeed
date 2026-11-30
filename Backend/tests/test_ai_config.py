"""AI interface tests (A group, 2026-11-30).

Covers: AIConfig reads base_url / api_key / model (+ temperature /
max_tokens) from the SCHOLARFEED_AI_* environment variables; missing key
is reported, never invented; the client speaks OpenAI-compatible
chat completions with distinct Chinese errors for no key / 401 / 429 /
timeout; the structured interpretation always has all six fields, keeps
only verbatim quotes, and marks full-text-only fields 未核实 when no
full text was supplied.

No real network call is made anywhere here: every HTTP hop goes through
``httpx.MockTransport`` (client level) or a dependency-overridden fake
client (router level).
"""
import datetime as dt
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.config import AIConfig
from api.deps import get_db
from api.main import app
from api.routers.ai import get_ai_client
from intelligence.ai_client import AIClient, AIError, parse_interpretation
from models import Base, Paper, User

FAKE_KEY = "sk-test-fake-key-for-tests-only"
FAKE_BASE = "https://ai.example.test/v1"
FAKE_MODEL = "test-model-1"

ABSTRACT = ("We recorded EEG from 24 participants during a Necker cube task. "
            "We found that alpha power increased with ambiguity. "
            "The sample was small and limited to young adults.")
TITLE = "Alpha power tracks perceptual ambiguity"

# Model output with one verbatim quote and one invented quote per field.
_MODEL_JSON = {
    "research_question": {
        "text": "模糊度如何影响 alpha 功率？",
        "quotes": ["We recorded EEG from 24 participants during a Necker cube task.",
                   "This sentence was never in the paper."],
    },
    "logic_chain": {
        "text": "记录 EEG → 比较不同模糊度 → alpha 随模糊度上升。",
        "quotes": ["We found that alpha power increased with ambiguity."],
    },
    "method_deep_dive": {
        "text": "用了 64 导 EEG 与时频分析。",
        "quotes": ["We recorded EEG from 24 participants during a Necker cube task."],
    },
    "validation_methods": {
        "text": "留一被试交叉验证。",
        "quotes": [],
    },
    "limitations": {
        "text": "样本小且仅限年轻人。",
        "quotes": ["The sample was small and limited to young adults."],
    },
    "reusable_points": {
        "text": "模糊度可作为 alpha 调制的实验操纵。",
        "quotes": ["We found that alpha power increased with ambiguity."],
    },
}


def _chat_response(content: str) -> httpx.Response:
    body = json.dumps({"choices": [{"message": {"role": "assistant",
                                                "content": content}}]}).encode()
    return httpx.Response(200, content=body, headers={"Content-Type": "application/json"})


def _fake_client(monkeypatch, status=200, content=None, handler=None):
    """AIClient wired to a MockTransport; ``handler`` overrides the default."""
    if handler is None:
        def handler(request: httpx.Request) -> httpx.Response:
            if status != 200:
                return httpx.Response(status, content=b"{}")
            return _chat_response(content if content is not None
                                  else json.dumps(_MODEL_JSON))
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    transport = httpx.MockTransport(handler)
    return AIClient(config=AIConfig(), transport=transport,
                    retries=2, backoff_seconds=0)


# --- 1. AIConfig ---------------------------------------------------------

def test_ai_config_reads_all_three_from_env(monkeypatch):
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    monkeypatch.setenv("SCHOLARFEED_AI_TEMPERATURE", "0.7")
    monkeypatch.setenv("SCHOLARFEED_AI_MAX_TOKENS", "500")
    cfg = AIConfig()
    assert cfg.base_url == FAKE_BASE
    assert cfg.api_key == FAKE_KEY
    assert cfg.model == FAKE_MODEL
    assert cfg.temperature == 0.7
    assert cfg.max_tokens == 500
    assert cfg.is_configured is True
    assert cfg.missing == []


def test_ai_config_default_base_url_is_openai_example(monkeypatch):
    monkeypatch.delenv("SCHOLARFEED_AI_BASE_URL", raising=False)
    monkeypatch.delenv("SCHOLARFEED_AI_API_KEY", raising=False)
    monkeypatch.delenv("SCHOLARFEED_AI_MODEL", raising=False)
    cfg = AIConfig()
    assert cfg.base_url == "https://api.openai.com/v1"
    # No default model and no default key are ever invented.
    assert cfg.model == ""
    assert cfg.api_key == ""
    assert cfg.is_configured is False


def test_ai_config_missing_key_reports_not_configured(monkeypatch):
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", "")
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    cfg = AIConfig()
    assert cfg.is_configured is False
    assert "api_key" in cfg.missing
    with pytest.raises(ValueError, match="AI 未配置"):
        cfg.require_configured()


# --- 2. AIClient.complete via fake transport ------------------------------

def test_complete_posts_openai_compatible_payload(monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content.decode())
        return _chat_response("hello")

    client = _fake_client(monkeypatch, handler=handler)
    assert client.complete([{"role": "user", "content": "hi"}]) == "hello"
    assert seen["url"] == FAKE_BASE + "/chat/completions"
    assert seen["auth"] == f"Bearer {FAKE_KEY}"
    assert seen["body"]["model"] == FAKE_MODEL
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]


def test_complete_missing_key_raises_chinese_not_configured(monkeypatch):
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", "")
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    client = AIClient(config=AIConfig(),
                      transport=httpx.MockTransport(lambda r: _chat_response("x")))
    with pytest.raises(AIError) as excinfo:
        client.complete([{"role": "user", "content": "hi"}])
    assert excinfo.value.kind == "not_configured"
    assert "未配置" in excinfo.value.message
    assert FAKE_KEY not in excinfo.value.message


def test_complete_401_raises_chinese_unauthorized(monkeypatch):
    client = _fake_client(monkeypatch, status=401)
    with pytest.raises(AIError) as excinfo:
        client.complete([{"role": "user", "content": "hi"}])
    assert excinfo.value.kind == "unauthorized"
    assert "401" in excinfo.value.message
    assert "Key" in excinfo.value.message


def test_complete_429_raises_chinese_rate_limited_after_retries(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, content=b"{}")

    client = _fake_client(monkeypatch, handler=handler)
    with pytest.raises(AIError) as excinfo:
        client.complete([{"role": "user", "content": "hi"}])
    assert excinfo.value.kind == "rate_limited"
    assert "429" in excinfo.value.message
    assert "频繁" in excinfo.value.message
    assert calls["n"] == 3  # initial attempt + 2 retries


def test_complete_timeout_raises_chinese_timeout(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("connect timed out", request=request)

    client = _fake_client(monkeypatch, handler=handler)
    with pytest.raises(AIError) as excinfo:
        client.complete([{"role": "user", "content": "hi"}])
    assert excinfo.value.kind == "timeout"
    assert "超时" in excinfo.value.message


# --- 3. Structured interpretation -----------------------------------------

def test_interpret_returns_all_six_fields_with_verified_quotes_only(monkeypatch):
    client = _fake_client(monkeypatch)
    result = client.interpret_paper(title=TITLE, abstract=ABSTRACT)
    for field in ("research_question", "logic_chain", "method_deep_dive",
                  "validation_methods", "limitations", "reusable_points"):
        assert field in result
        assert isinstance(result[field]["text"], str)
        assert isinstance(result[field]["quotes"], list)
    # Invented quote dropped; verbatim quote kept.
    assert result["research_question"]["quotes"] == [
        "We recorded EEG from 24 participants during a Necker cube task."]
    assert "This sentence was never in the paper." not in str(result)
    assert result["basis"] == "abstract"
    assert result["model"] == FAKE_MODEL


def test_interpret_without_full_text_marks_method_fields_unverified(monkeypatch):
    # The model *did* return method/validation content; without full text
    # it must still come back as 未核实, never as model invention.
    client = _fake_client(monkeypatch)
    result = client.interpret_paper(title=TITLE, abstract=ABSTRACT)
    assert result["method_deep_dive"]["text"] == "未核实"
    assert result["method_deep_dive"]["quotes"] == []
    assert result["validation_methods"]["text"] == "未核实"
    assert result["validation_methods"]["quotes"] == []
    assert "64 导" not in str(result["method_deep_dive"])
    assert "交叉验证" not in str(result["validation_methods"])


def test_interpret_with_full_text_keeps_method_fields(monkeypatch):
    full = ABSTRACT + " We used 64-channel EEG and time-frequency analysis."
    client = _fake_client(monkeypatch)
    result = client.interpret_paper(title=TITLE, abstract=ABSTRACT, full_text=full)
    assert result["basis"] == "full_text"
    assert result["method_deep_dive"]["text"] != "未核实"
    assert result["validation_methods"]["text"] != "未核实"


def test_interpret_bad_json_raises_bad_response(monkeypatch):
    client = _fake_client(monkeypatch, content="not json at all {{{")
    with pytest.raises(AIError) as excinfo:
        client.interpret_paper(title=TITLE, abstract=ABSTRACT)
    assert excinfo.value.kind == "bad_response"
    assert "未编造" in excinfo.value.message


def test_parse_interpretation_empty_fields_become_unverified():
    result = parse_interpretation("{}", TITLE, ABSTRACT, None)
    for field in ("research_question", "logic_chain", "method_deep_dive",
                  "validation_methods", "limitations", "reusable_points"):
        assert result[field]["text"] == "未核实"
        assert result[field]["quotes"] == []


# --- 4. Router ------------------------------------------------------------

@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    session.add(User(id=1, email="test@example.com"))
    session.commit()

    def _override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_ai_client, None)
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def test_get_ai_config_returns_booleans_only_and_never_the_key(client, monkeypatch):
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    r = client.get("/api/v1/ai/config")
    assert r.status_code == 200
    body = r.json()
    assert body == {"configured": True, "base_url_configured": True,
                    "model_configured": True, "api_key_configured": True}
    assert FAKE_KEY not in r.text
    assert FAKE_BASE not in r.text
    assert FAKE_MODEL not in r.text


def test_get_ai_config_unconfigured_when_no_key(client, monkeypatch):
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", "")
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", "")
    body = client.get("/api/v1/ai/config").json()
    assert body["configured"] is False
    assert body["api_key_configured"] is False
    assert body["model_configured"] is False


def test_post_interpret_without_key_returns_503_chinese(client, monkeypatch):
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", "")
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    r = client.post("/api/v1/ai/interpret",
                    json={"title": TITLE, "abstract": ABSTRACT})
    assert r.status_code == 503
    assert "未配置" in r.json()["detail"]
    assert FAKE_KEY not in r.text


def test_post_interpret_with_fake_client_returns_structured(client, db, monkeypatch):
    paper = Paper(title=TITLE, abstract=ABSTRACT,
                  published_date=dt.datetime.now(dt.timezone.utc))
    db.add(paper)
    db.commit()
    fake = _fake_client(monkeypatch)
    app.dependency_overrides[get_ai_client] = lambda: fake
    r = client.post("/api/v1/ai/interpret", json={"paper_id": str(paper.id)})
    assert r.status_code == 200
    body = r.json()
    assert body["basis"] == "abstract"
    assert body["model"] == FAKE_MODEL
    assert body["method_deep_dive"]["text"] == "未核实"
    assert body["research_question"]["quotes"] == [
        "We recorded EEG from 24 participants during a Necker cube task."]
    # Bare route serves the same endpoint.
    r2 = client.post("/ai/interpret", json={"title": TITLE, "abstract": ABSTRACT})
    assert r2.status_code == 200


def test_post_interpret_unknown_paper_404(client, monkeypatch):
    fake = _fake_client(monkeypatch)
    app.dependency_overrides[get_ai_client] = lambda: fake
    r = client.post("/api/v1/ai/interpret", json={"paper_id": "999999"})
    assert r.status_code == 404


def test_post_interpret_no_input_400(client, monkeypatch):
    fake = _fake_client(monkeypatch)
    app.dependency_overrides[get_ai_client] = lambda: fake
    r = client.post("/api/v1/ai/interpret", json={})
    assert r.status_code == 400
