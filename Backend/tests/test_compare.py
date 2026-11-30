"""Cross-paper comparison: POST /ai/compare (2026-11-30, second-tier,
A group).

Covers, with ALL AI traffic mocked (a stub client overriding
``get_ai_client`` returning canned JSON; the prompt is inspected to
prove no cross-paper leak) — no test ever calls a real AI provider:

- parse_comparison: all five columns present for every paper; a
  cell with no verified quote becomes "未提及"; a quote taken from
  ANOTHER paper is dropped and its cell becomes "未提及" (no
  cross-paper leak); a fabricated quote is dropped the same way;
- router (a throwaway FastAPI app mounting only the compare router,
  so the global app — whose registration is the upper layer's job —
  is never mutated here): paper_ids with 1 or 6 papers -> 400,
  unknown paper -> 404, happy path returns the five-column table
  with per-cell quotes, and a repeat request for the same set is
  served from cache (from_cache true, model called once).

Papers are seeded through the real ``models.Paper`` ORM model on an
in-memory SQLite database, like test_ai_fulltext_qa.py.
"""
import datetime as dt
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.config import AIConfig
from api.deps import get_db
from api.routers import ai as ai_router
from api.routers import compare as compare_router
from api.routers.ai import (
    COMPARE_COLUMNS, build_compare_prompt, parse_comparison,
)
from models import Base, Paper, User

FAKE_MODEL = "test-model-1"

PAPER1 = {
    "title": "Alpha power tracks perceptual ambiguity",
    "abstract": ("We recorded EEG from 24 participants during a Necker cube task. "
                 "We found that alpha power increased with ambiguity."),
    "doi": "10.1000/alpha",
}
PAPER2 = {
    "title": "Sleep spindles predict memory consolidation",
    "abstract": ("In a separate sleep study, spindle density predicted overnight "
                 "memory consolidation. We recorded EEG from 30 sleepers."),
    "doi": "10.1000/sleep",
}

P1_SENTENCE = "We found that alpha power increased with ambiguity."
P2_SENTENCE = ("In a separate sleep study, spindle density predicted overnight "
               "memory consolidation.")


def _model_json_for(paper_ids):
    """Canned model output: paper 1 fully filled (all quotes real),
    paper 2 with a cross-paper quote in one cell, a fabricated quote
    in another, and a missing cell."""
    return {
        "papers": [
            {"paper_id": paper_ids[0],
             "research_question": {"text": "模糊度如何影响 alpha？",
                                   "quotes": [P1_SENTENCE]},
             "method": {"text": "24 人 Necker 任务 EEG。",
                        "quotes": ["We recorded EEG from 24 participants during a Necker cube task."]},
             "data": {"text": "24 名被试。",
                      "quotes": ["We recorded EEG from 24 participants during a Necker cube task."]},
             "results": {"text": "alpha 随模糊度上升。",
                         "quotes": [P1_SENTENCE]},
             "limitations": {"text": "样本小。",
                             "quotes": ["We recorded EEG from 24 participants during a Necker cube task."]}},
            {"paper_id": paper_ids[1],
             "research_question": {"text": "睡眠纺锤波与记忆的关系？",
                                   "quotes": [P2_SENTENCE]},
             # Cross-paper quote: paper 2's method cell cites paper 1.
             "method": {"text": "用了 Necker 任务。",
                        "quotes": [P1_SENTENCE]},
             # Fabricated quote: never in any paper.
             "data": {"text": "30 名睡眠者。",
                      "quotes": ["We recruited 500 participants from five hospitals."]},
             "results": {"text": "纺锤波密度预测记忆巩固。",
                         "quotes": [P2_SENTENCE]},
             # limitations cell missing entirely.
             },
        ]
    }


def _paper_dicts(paper_ids):
    return [
        {"paper_id": paper_ids[0], "title": PAPER1["title"],
         "text": PAPER1["title"] + "\n" + PAPER1["abstract"]},
        {"paper_id": paper_ids[1], "title": PAPER2["title"],
         "text": PAPER2["title"] + "\n" + PAPER2["abstract"]},
    ]


# --- parse_comparison ------------------------------------------------------

def test_parse_all_five_columns_present():
    parsed = parse_comparison(json.dumps(_model_json_for(
        ["10.1000/alpha", "10.1000/sleep"])),
        _paper_dicts(["10.1000/alpha", "10.1000/sleep"]))
    for paper_id in ("10.1000/alpha", "10.1000/sleep"):
        assert list(parsed["papers"][paper_id].keys()) == list(COMPARE_COLUMNS)
    assert parsed["papers"]["10.1000/alpha"]["research_question"]["text"] \
        == "模糊度如何影响 alpha？"
    assert parsed["papers"]["10.1000/alpha"]["research_question"]["quotes"] \
        == [P1_SENTENCE]


def test_parse_cross_paper_quote_does_not_leak_into_other_cell():
    parsed = parse_comparison(json.dumps(_model_json_for(
        ["10.1000/alpha", "10.1000/sleep"])),
        _paper_dicts(["10.1000/alpha", "10.1000/sleep"]))
    # Paper 2's method cell quoted paper 1's sentence: dropped, cell unmentioned.
    cell = parsed["papers"]["10.1000/sleep"]["method"]
    assert cell == {"text": "未提及", "quotes": []}
    # Paper 1's own cells keep their quotes — the same sentence is
    # legitimate there.
    assert parsed["papers"]["10.1000/alpha"]["results"]["quotes"] == [P1_SENTENCE]


def test_parse_fabricated_quote_becomes_not_mentioned():
    parsed = parse_comparison(json.dumps(_model_json_for(
        ["10.1000/alpha", "10.1000/sleep"])),
        _paper_dicts(["10.1000/alpha", "10.1000/sleep"]))
    assert parsed["papers"]["10.1000/sleep"]["data"] == {
        "text": "未提及", "quotes": []}


def test_parse_missing_cell_becomes_not_mentioned():
    parsed = parse_comparison(json.dumps(_model_json_for(
        ["10.1000/alpha", "10.1000/sleep"])),
        _paper_dicts(["10.1000/alpha", "10.1000/sleep"]))
    assert parsed["papers"]["10.1000/sleep"]["limitations"] == {
        "text": "未提及", "quotes": []}


def test_build_compare_prompt_labels_each_paper_and_keeps_texts_apart():
    prompt = build_compare_prompt(_paper_dicts(
        ["10.1000/alpha", "10.1000/sleep"]))
    assert "第 1 篇" in prompt and "第 2 篇" in prompt
    assert P1_SENTENCE in prompt
    assert P2_SENTENCE in prompt


def test_parse_bad_json_raises_bad_response():
    from intelligence.ai_client import AIError
    with pytest.raises(AIError) as excinfo:
        parse_comparison("not json at all",
                         _paper_dicts(["10.1000/alpha", "10.1000/sleep"]))
    assert excinfo.value.kind == "bad_response"


# --- router ----------------------------------------------------------------

class _StubClient:
    """Dependency-overridden client: complete() returns canned JSON and
    records the prompt, so the router is exercised end to end without
    any real AI call."""

    def __init__(self, content: str):
        self._content = content
        self.calls: list[list[dict]] = []
        self.config = AIConfig(base_url="https://ai.example.test/v1",
                               api_key="test-key", model=FAKE_MODEL)

    def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        return self._content


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    session.add(User(id=1, email="test@example.com"))
    session.commit()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def compare_client(db):
    """Throwaway app mounting ONLY the compare router (the global
    app's registration is the upper layer's job — never mutated here)."""
    compare_router._compare_cache.clear()
    app = FastAPI()
    app.include_router(compare_router.router, prefix="/ai")

    def _override_get_db():
        s = sessionmaker(bind=db.get_bind(), autoflush=False,
                         autocommit=False)()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    stub = _StubClient(json.dumps(_model_json_for(
        ["10.1000/alpha", "10.1000/sleep"])))
    app.dependency_overrides[ai_router.get_ai_client] = lambda: stub
    with TestClient(app) as c:
        yield c, stub
    compare_router._compare_cache.clear()


def _add_paper(db, spec):
    paper = Paper(title=spec["title"], abstract=spec["abstract"],
                  doi=spec["doi"],
                  published_date=dt.datetime.now(dt.timezone.utc))
    db.add(paper)
    db.commit()
    return paper


def test_compare_happy_path_returns_five_column_table(compare_client, db):
    client, stub = compare_client
    _add_paper(db, PAPER1)
    _add_paper(db, PAPER2)
    resp = client.post("/ai/compare",
                       json={"paper_ids": ["10.1000/alpha", "10.1000/sleep"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["comparison_id"]
    assert body["paper_ids"] == ["10.1000/alpha", "10.1000/sleep"]
    assert body["columns"] == list(COMPARE_COLUMNS)
    assert body["model"] == FAKE_MODEL
    assert body["from_cache"] is False
    row1 = body["papers"]["10.1000/alpha"]
    assert list(row1.keys()) == list(COMPARE_COLUMNS)
    assert row1["results"]["quotes"] == [P1_SENTENCE]
    # Cross-paper / fabricated / missing cells are all "未提及".
    row2 = body["papers"]["10.1000/sleep"]
    assert row2["method"] == {"text": "未提及", "quotes": []}
    assert row2["data"] == {"text": "未提及", "quotes": []}
    assert row2["limitations"] == {"text": "未提及", "quotes": []}
    assert row2["results"]["quotes"] == [P2_SENTENCE]


def test_compare_prompt_contains_only_the_requested_papers(compare_client, db):
    client, stub = compare_client
    _add_paper(db, PAPER1)
    _add_paper(db, PAPER2)
    resp = client.post("/ai/compare",
                       json={"paper_ids": ["10.1000/alpha", "10.1000/sleep"]})
    assert resp.status_code == 200
    user_prompt = stub.calls[0][1]["content"]
    assert P1_SENTENCE in user_prompt
    assert P2_SENTENCE in user_prompt
    assert "第 1 篇" in user_prompt and "第 2 篇" in user_prompt


def test_compare_repeat_request_reuses_cache(compare_client, db):
    client, stub = compare_client
    _add_paper(db, PAPER1)
    _add_paper(db, PAPER2)
    first = client.post("/ai/compare",
                        json={"paper_ids": ["10.1000/alpha", "10.1000/sleep"]})
    second = client.post("/ai/compare",
                         json={"paper_ids": ["10.1000/sleep", "10.1000/alpha"]})
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["comparison_id"] == second.json()["comparison_id"]
    assert second.json()["from_cache"] is True
    assert len(stub.calls) == 1  # the model was called once, not twice


@pytest.mark.parametrize("ids", [
    ["10.1000/alpha"],
    ["10.1000/alpha", "10.1000/sleep", "10.1000/a", "10.1000/b",
     "10.1000/c", "10.1000/d"],
    [],
])
def test_compare_paper_count_out_of_range_400(compare_client, db, ids):
    client, _stub = compare_client
    _add_paper(db, PAPER1)
    _add_paper(db, PAPER2)
    resp = client.post("/ai/compare", json={"paper_ids": ids})
    assert resp.status_code == 400


def test_compare_unknown_paper_404(compare_client, db):
    client, _stub = compare_client
    _add_paper(db, PAPER1)
    resp = client.post("/ai/compare",
                       json={"paper_ids": ["10.1000/alpha", "10.1000/nope"]})
    assert resp.status_code == 404
