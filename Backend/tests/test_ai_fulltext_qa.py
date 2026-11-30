"""AI deep-dive over cached full text + per-paper Q&A (2026-11-30).

Covers POST /ai/interpret reading FullTextCache automatically and
POST /ai/ask answering from one paper only:

- interpret with a cached full text: basis is "full_text", the method /
  validation fields keep their content, and the cached text actually
  reaches the model (the fake transport inspects the prompt);
- interpret without a cached full text: method / validation are
  "未核实" even when the model (or a stub client bypassing the parse)
  returned concrete content — the router re-checks;
- quotes that do not appear verbatim in the supplied source text are
  dropped, in interpret and in ask;
- ask answers only from this paper: the prompt sent to the model
  contains only this paper's text (never another paper's), a foreign
  quote is dropped, and an unanswerable question returns exactly
  "这篇论文里没提到";
- explicit inline full_text wins over the cache;
- empty question -> 400, unknown paper -> 404, AI not configured -> 503.

No real network call is made anywhere here: every HTTP hop goes
through ``httpx.MockTransport`` (client level) or a dependency-overridden
stub client (router level). The cache rows are seeded through the real
``models.FullTextCache`` ORM model (table ``full_text_cache``, keyed by
integer db id — see ingestion/fulltext.py).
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
from api.routers import ai as ai_router
from api.routers.ai import get_ai_client
from intelligence.ai_client import AIClient, AIError, NOT_MENTIONED, parse_qa_answer
from models import Base, FullTextCache, Paper, User

FAKE_KEY = "sk-test-fake-key-for-tests-only"
FAKE_BASE = "https://ai.example.test/v1"
FAKE_MODEL = "test-model-1"

ABSTRACT = ("We recorded EEG from 24 participants during a Necker cube task. "
            "We found that alpha power increased with ambiguity. "
            "The sample was small and limited to young adults.")
TITLE = "Alpha power tracks perceptual ambiguity"
FULL_TEXT = (ABSTRACT + " We used 64-channel EEG and time-frequency analysis."
             " The validation used leave-one-subject-out cross-validation.")

# A sentence from a *different* paper. It must never reach the model in
# an ask/interpret prompt for this paper, and a quote of it must be
# dropped even if the model returns it.
OTHER_PAPER_SENTENCE = ("In a separate sleep study, spindle density "
                        "predicted overnight memory consolidation.")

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
        "quotes": ["We used 64-channel EEG and time-frequency analysis."],
    },
    "validation_methods": {
        "text": "留一被试交叉验证。",
        "quotes": ["The validation used leave-one-subject-out cross-validation."],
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

_QA_JSON = {
    "answer": "alpha 功率随模糊度上升。",
    "quotes": ["We found that alpha power increased with ambiguity."],
}


def _chat_response(content: str) -> httpx.Response:
    body = json.dumps({"choices": [{"message": {"role": "assistant",
                                                "content": content}}]}).encode()
    return httpx.Response(200, content=body, headers={"Content-Type": "application/json"})


def _fake_client(monkeypatch, content=None, handler=None):
    """AIClient wired to a MockTransport; ``handler`` overrides the default."""
    if handler is None:
        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(content if content is not None
                                  else json.dumps(_MODEL_JSON))
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    transport = httpx.MockTransport(handler)
    return AIClient(config=AIConfig(), transport=transport,
                    retries=2, backoff_seconds=0)


def _user_content(request: httpx.Request) -> str:
    """The user message of the chat-completions call the client made."""
    body = json.loads(request.content.decode())
    return body["messages"][1]["content"]


class _StubClient:
    """A dependency-overridden client that returns dicts directly,
    bypassing AIClient.parse_interpretation / parse_qa_answer — this is
    how the router-level second check is exercised."""

    def __init__(self, interpret=None, ask=None):
        self._interpret = interpret
        self._ask = ask

    def interpret_paper(self, **kwargs):
        return self._interpret

    def ask_question(self, **kwargs):
        return self._ask


@pytest.fixture(autouse=True)
def _clear_ai_cache():
    # The interpret/ask response cache is process-global: different
    # tests reuse the same paper ids / inputs with different stub
    # clients, so each test starts with an empty cache.
    ai_router.clear_ai_cache()
    yield
    ai_router.clear_ai_cache()


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)  # includes full_text_cache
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


def _add_paper(db, doi=None):
    paper = Paper(title=TITLE, abstract=ABSTRACT, doi=doi,
                  published_date=dt.datetime.now(dt.timezone.utc))
    db.add(paper)
    db.commit()
    return paper


def _seed_cache(db, paper_db_id, full_text=FULL_TEXT, source="europe_pmc"):
    """Seed one fresh cache row, keyed by integer db id (the real
    FullTextCache convention: paper_id is an int FK, never a DOI)."""
    db.add(FullTextCache(paper_id=paper_db_id, source=source, text=full_text,
                         fetched_at=dt.datetime.now(dt.timezone.utc)))
    db.commit()


# --- 1. AIClient.ask_question ---------------------------------------------

def test_ask_question_returns_answer_with_verified_quotes_only(monkeypatch):
    client = _fake_client(monkeypatch, content=json.dumps({
        "answer": "alpha 功率随模糊度上升。",
        "quotes": ["We found that alpha power increased with ambiguity.",
                   "This sentence was never in the paper."],
    }))
    result = client.ask_question(title=TITLE, question="alpha 功率怎么变？",
                                 abstract=ABSTRACT)
    assert result["answer"] == "alpha 功率随模糊度上升。"
    assert result["quotes"] == ["We found that alpha power increased with ambiguity."]
    assert result["basis"] == "abstract"
    assert result["model"] == FAKE_MODEL


@pytest.mark.parametrize("model_answer", [
    "",
    "不知道",
    "这篇论文里没有提到这一点。",
    "文中未提及样本量以外的信息。",
])
def test_ask_question_unanswerable_normalised_to_not_mentioned(monkeypatch, model_answer):
    client = _fake_client(monkeypatch, content=json.dumps(
        {"answer": model_answer, "quotes": []}))
    result = client.ask_question(title=TITLE, question="被试的年龄是多少？",
                                 abstract=ABSTRACT)
    assert result["answer"] == NOT_MENTIONED
    assert result["answer"] == "这篇论文里没提到"
    assert result["quotes"] == []


def test_ask_question_prompt_contains_only_this_paper(monkeypatch):
    """The prompt sent to the model must carry this paper's text and
    nothing from any other paper — that is what 'no cross-paper'
    means at the client level: the model is never shown other text."""
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["prompt"] = _user_content(request)
        return _chat_response(json.dumps(_QA_JSON))

    client = _fake_client(monkeypatch, handler=handler)
    client.ask_question(title=TITLE, question="alpha 功率怎么变？",
                        abstract=ABSTRACT)
    assert "We recorded EEG from 24 participants" in seen["prompt"]
    assert OTHER_PAPER_SENTENCE not in seen["prompt"]
    assert "sleep study" not in seen["prompt"]


def test_parse_qa_answer_bad_json_raises_bad_response():
    with pytest.raises(AIError) as excinfo:
        parse_qa_answer("not json at all {{{", TITLE, ABSTRACT, None)
    assert excinfo.value.kind == "bad_response"
    assert "未编造" in excinfo.value.message


# --- 2. interpret reads the cached full text ------------------------------

def test_interpret_with_cached_full_text_basis_full_text(client, db, monkeypatch):
    paper = _add_paper(db)
    _seed_cache(db, paper.id)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["prompt"] = _user_content(request)
        return _chat_response(json.dumps(_MODEL_JSON))

    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch, handler=handler)
    r = client.post("/api/v1/ai/interpret", json={"paper_id": str(paper.id)})
    assert r.status_code == 200
    body = r.json()
    # The cached full text actually reached the model.
    assert "We used 64-channel EEG and time-frequency analysis." in seen["prompt"]
    assert body["basis"] == "full_text"
    assert body["model"] == FAKE_MODEL
    # With full text, method / validation keep their content and quotes.
    assert body["method_deep_dive"]["text"] == "用了 64 导 EEG 与时频分析。"
    assert body["method_deep_dive"]["quotes"] == [
        "We used 64-channel EEG and time-frequency analysis."]
    assert body["validation_methods"]["text"] == "留一被试交叉验证。"
    assert body["validation_methods"]["quotes"] == [
        "The validation used leave-one-subject-out cross-validation."]
    # Invented quote still dropped even with full text.
    assert "This sentence was never in the paper." not in r.text


def test_interpret_with_cached_full_text_resolved_by_doi(client, db, monkeypatch):
    """Request by DOI: the paper still resolves, and the cache is found
    by integer db id (FullTextCache.paper_id is an int FK, never a DOI)."""
    paper = _add_paper(db, doi="10.1234/alpha.1")
    _seed_cache(db, paper.id)
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch)
    r = client.post("/api/v1/ai/interpret", json={"paper_id": "10.1234/alpha.1"})
    assert r.status_code == 200
    assert r.json()["basis"] == "full_text"


def test_interpret_stale_cached_full_text_read_as_miss(client, db, monkeypatch):
    """A cache row older than the full-text lane's TTL (7 days) reads as
    a miss: basis falls back to abstract, method fields stay 未核实."""
    paper = _add_paper(db)
    db.add(FullTextCache(
        paper_id=paper.id, source="europe_pmc", text=FULL_TEXT,
        fetched_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)))
    db.commit()
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch)
    r = client.post("/api/v1/ai/interpret", json={"paper_id": str(paper.id)})
    assert r.status_code == 200
    body = r.json()
    assert body["basis"] == "abstract"
    assert body["method_deep_dive"]["text"] == "未核实"


def test_interpret_without_cached_full_text_methods_unverified(client, db, monkeypatch):
    paper = _add_paper(db)
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch)
    r = client.post("/api/v1/ai/interpret", json={"paper_id": str(paper.id)})
    assert r.status_code == 200
    body = r.json()
    assert body["basis"] == "abstract"
    assert body["method_deep_dive"]["text"] == "未核实"
    assert body["method_deep_dive"]["quotes"] == []
    assert body["validation_methods"]["text"] == "未核实"
    assert body["validation_methods"]["quotes"] == []
    assert "64 导" not in str(body["method_deep_dive"])
    assert "交叉验证" not in str(body["validation_methods"])


def test_interpret_router_drops_invented_method_fields_from_stub_client(client, db):
    """A stub client bypasses AIClient.parse_interpretation entirely, so
    the router itself must discard invented method content when there
    is no full text — the guarantee cannot depend on the client."""
    paper = _add_paper(db)
    stub = _StubClient(interpret={
        "basis": "abstract", "model": FAKE_MODEL,
        "research_question": {"text": "q", "quotes": []},
        "logic_chain": {"text": "l", "quotes": []},
        "method_deep_dive": {"text": "编造的方法细节", "quotes": []},
        "validation_methods": {"text": "编造的验证方法", "quotes": []},
        "limitations": {"text": "lim", "quotes": []},
        "reusable_points": {"text": "reuse", "quotes": []},
    })
    app.dependency_overrides[get_ai_client] = lambda: stub
    r = client.post("/api/v1/ai/interpret", json={"paper_id": str(paper.id)})
    assert r.status_code == 200
    body = r.json()
    assert body["method_deep_dive"]["text"] == "未核实"
    assert body["method_deep_dive"]["quotes"] == []
    assert body["validation_methods"]["text"] == "未核实"
    assert "编造" not in r.text


def test_interpret_explicit_full_text_wins_over_cache(client, db, monkeypatch):
    paper = _add_paper(db)
    _seed_cache(db, paper.id)  # cached sentence A
    inline = ABSTRACT + " Inline full text supplied by the caller."
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["prompt"] = _user_content(request)
        return _chat_response(json.dumps(_MODEL_JSON))

    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch, handler=handler)
    r = client.post("/api/v1/ai/interpret",
                    json={"paper_id": str(paper.id), "full_text": inline})
    assert r.status_code == 200
    assert r.json()["basis"] == "full_text"
    assert "Inline full text supplied by the caller." in seen["prompt"]
    assert "We used 64-channel EEG" not in seen["prompt"]


# --- 3. ask: one paper only ------------------------------------------------

def test_ask_answers_from_this_paper_only(client, db, monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["prompt"] = _user_content(request)
        return _chat_response(json.dumps(_QA_JSON))

    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch, handler=handler)
    r = client.post("/api/v1/ai/ask",
                    json={"title": TITLE, "abstract": ABSTRACT,
                          "question": "alpha 功率怎么变？"})
    assert r.status_code == 200
    body = r.json()
    assert "We recorded EEG from 24 participants" in seen["prompt"]
    assert OTHER_PAPER_SENTENCE not in seen["prompt"]
    assert body["answer"] == "alpha 功率随模糊度上升。"
    assert body["quotes"] == ["We found that alpha power increased with ambiguity."]
    assert body["basis"] == "abstract"
    assert body["model"] == FAKE_MODEL


def test_ask_with_cached_full_text_basis_full_text(client, db, monkeypatch):
    paper = _add_paper(db)
    _seed_cache(db, paper.id)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["prompt"] = _user_content(request)
        return _chat_response(json.dumps(_QA_JSON))

    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch, handler=handler)
    r = client.post("/api/v1/ai/ask",
                    json={"paper_id": str(paper.id), "question": "用了什么方法？"})
    assert r.status_code == 200
    body = r.json()
    assert "We used 64-channel EEG and time-frequency analysis." in seen["prompt"]
    assert body["basis"] == "full_text"
    assert body["model"] == FAKE_MODEL


def test_ask_unanswerable_returns_not_mentioned(client, db, monkeypatch):
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(
        monkeypatch, content=json.dumps({"answer": "不知道", "quotes": []}))
    r = client.post("/api/v1/ai/ask",
                    json={"title": TITLE, "abstract": ABSTRACT,
                          "question": "被试的年龄是多少？"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "这篇论文里没提到"
    assert body["quotes"] == []
    assert body["basis"] == "abstract"


def test_ask_foreign_quote_dropped(client, monkeypatch):
    """The model returns a quote from another paper; it is not verbatim
    in this paper, so it must not appear in the response."""
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(
        monkeypatch, content=json.dumps({
            "answer": "alpha 功率随模糊度上升。",
            "quotes": ["We found that alpha power increased with ambiguity.",
                       OTHER_PAPER_SENTENCE],
        }))
    r = client.post("/api/v1/ai/ask",
                    json={"title": TITLE, "abstract": ABSTRACT,
                          "question": "alpha 功率怎么变？"})
    assert r.status_code == 200
    body = r.json()
    assert body["quotes"] == ["We found that alpha power increased with ambiguity."]
    assert OTHER_PAPER_SENTENCE not in r.text
    assert "sleep study" not in r.text


def test_ask_router_drops_foreign_quote_from_stub_client(client):
    stub = _StubClient(ask={
        "answer": "alpha 功率随模糊度上升。",
        "quotes": [OTHER_PAPER_SENTENCE],
        "basis": "abstract", "model": FAKE_MODEL,
    })
    app.dependency_overrides[get_ai_client] = lambda: stub
    r = client.post("/api/v1/ai/ask",
                    json={"title": TITLE, "abstract": ABSTRACT,
                          "question": "alpha 功率怎么变？"})
    assert r.status_code == 200
    assert r.json()["quotes"] == []
    assert OTHER_PAPER_SENTENCE not in r.text


# --- 4. ask errors ----------------------------------------------------------

def test_ask_empty_question_400(client, monkeypatch):
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch)
    for bad in ("", "   "):
        r = client.post("/api/v1/ai/ask",
                        json={"title": TITLE, "abstract": ABSTRACT,
                              "question": bad})
        assert r.status_code == 400
        assert "问题不能为空" in r.json()["detail"]


def test_ask_unknown_paper_404(client, monkeypatch):
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch)
    r = client.post("/api/v1/ai/ask",
                    json={"paper_id": "999999", "question": "这篇讲了什么？"})
    assert r.status_code == 404


def test_ask_no_input_400(client, monkeypatch):
    app.dependency_overrides[get_ai_client] = lambda: _fake_client(monkeypatch)
    r = client.post("/api/v1/ai/ask", json={"question": "这篇讲了什么？"})
    assert r.status_code == 400


def test_ask_without_key_returns_503_chinese(client, db, monkeypatch):
    paper = _add_paper(db)
    monkeypatch.setenv("SCHOLARFEED_AI_BASE_URL", FAKE_BASE)
    monkeypatch.setenv("SCHOLARFEED_AI_API_KEY", "")
    monkeypatch.setenv("SCHOLARFEED_AI_MODEL", FAKE_MODEL)
    r = client.post("/api/v1/ai/ask",
                    json={"paper_id": str(paper.id), "question": "这篇讲了什么？"})
    assert r.status_code == 503
    assert "未配置" in r.json()["detail"]
    assert FAKE_KEY not in r.text
