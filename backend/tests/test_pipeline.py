from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from qdrant_client.http import models

from app.core.config import settings
from app.services import rag_pipeline
from app.services.pdf_parser import with_document_title
from app.services.rag_pipeline import generate_node, retrieve_node, route_after_rerank


def _chunk(document_id: str, index: int, text: str, score: float = 0.0) -> dict:
    return {
        "payload": {"document_id": document_id, "chunk_index": index, "text": text},
        "relevance_score": score,
    }


def test_route_generates_when_score_passes_threshold():
    state = {"reranked_docs": [_chunk("a", 0, "x", settings.RELEVANCE_THRESHOLD + 1)], "rewrite_attempts": 0}
    assert route_after_rerank(state) == "generate"


def test_route_rewrites_low_score_once():
    state = {"reranked_docs": [_chunk("a", 0, "x", settings.RELEVANCE_THRESHOLD - 5)], "rewrite_attempts": 0}
    assert route_after_rerank(state) == "rewrite_query"


def test_route_falls_back_to_generate_after_rewrites():
    state = {
        "reranked_docs": [_chunk("a", 0, "x", settings.RELEVANCE_THRESHOLD - 5)],
        "rewrite_attempts": settings.MAX_QUERY_REWRITES,
    }
    assert route_after_rerank(state) == "generate"


def test_route_returns_no_answer_without_chunks():
    state = {"reranked_docs": [], "rewrite_attempts": 0}
    assert route_after_rerank(state) == "no_answer"


@pytest.mark.asyncio
async def test_generate_keeps_document_chunks_together_and_in_order(monkeypatch):
    captured = {}

    def fake_llm(prompt_value):
        captured["prompt"] = prompt_value.to_string()
        return AIMessage(content="ok")

    monkeypatch.setattr(rag_pipeline, "answer_llm", lambda: RunnableLambda(fake_llm))

    docs = [
        _chunk("inv-1", 1, "INV1-TOTAL 80.181,00"),
        _chunk("inv-2", 1, "INV2-TOTAL 48.616,00"),
        _chunk("inv-1", 0, "INV1-HEADER KP-118"),
        _chunk("inv-2", 0, "INV2-HEADER OS-0147"),
    ]
    result = await generate_node({"question": "Totals?", "reranked_docs": docs})

    assert result["answer"] == "ok"
    context = captured["prompt"].split("Context:", 1)[1].split("Question:", 1)[0]
    sections = context.split("===== NEXT DOCUMENT =====")
    assert len(sections) == 2
    first, second = sections
    assert first.index("INV1-HEADER") < first.index("INV1-TOTAL")
    assert "INV2" not in first
    assert second.index("INV2-HEADER") < second.index("INV2-TOTAL")
    # Labels follow the reading order, which is also the order of the returned sources
    assert "[#A] INV1-HEADER" in first and "[#B] INV1-TOTAL" in first
    assert "[#C] INV2-HEADER" in second and "[#D] INV2-TOTAL" in second
    assert [d["payload"]["text"][:6] for d in result["reranked_docs"]] == ["INV1-H", "INV1-T", "INV2-H", "INV2-T"]


@pytest.mark.asyncio
async def test_generate_retries_an_empty_answer(monkeypatch):
    replies = iter(["", "The fee is $100 [#A]."])
    monkeypatch.setattr(
        rag_pipeline, "answer_llm", lambda: RunnableLambda(lambda _: AIMessage(content=next(replies)))
    )

    result = await generate_node({"question": "Fee?", "reranked_docs": [_chunk("a", 0, "Fee $100")]})

    assert result["answer"] == "The fee is $100[1]."


@pytest.mark.asyncio
async def test_reformat_asks_again_after_an_empty_message(monkeypatch):
    replies = iter(["", "Short answer [1]."])
    monkeypatch.setattr(rag_pipeline, "fast_llm", lambda: RunnableLambda(lambda _: AIMessage(content=next(replies))))

    assert await rag_pipeline.reformat_answer("Long answer [1].", "shorter") == "Short answer [1]."


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", ["[1, 2]", "null", "not json", '{"type": "question", "question": ["fee"]}'])
async def test_unusable_follow_up_reply_keeps_the_question(monkeypatch, reply):
    monkeypatch.setattr(rag_pipeline, "fast_llm", lambda: RunnableLambda(lambda _: AIMessage(content=reply)))

    result = await rag_pipeline.condense_question("And the total?", [{"question": "Vendor?", "answer": "Acme"}])

    assert result == ("And the total?", False)


@pytest.mark.asyncio
async def test_failed_rewrite_searches_with_the_original_question(monkeypatch):
    def unavailable(_):
        raise RuntimeError("no quota")

    monkeypatch.setattr(rag_pipeline, "fast_llm", lambda: RunnableLambda(unavailable))

    result = await rag_pipeline.rewrite_query_node({"question": "Total?"})

    assert result == {"search_query": "Total?", "rewrite_attempts": 1}


@pytest.mark.asyncio
async def test_retrieve_fuses_dense_and_bm25_search(monkeypatch):
    captured = {}

    class FakeQdrant:
        async def collection_exists(self, name):
            return True

        async def query_points(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(points=[SimpleNamespace(payload={"text": "x"}, score=0.5)])

    monkeypatch.setattr(rag_pipeline, "qdrant_client", FakeQdrant())
    monkeypatch.setattr(rag_pipeline, "generate_embeddings", lambda texts: [[0.1, 0.2]])

    result = await retrieve_node({"question": "INV-0042 total", "collection_name": "c", "document_id": "doc-1"})

    assert result["retrieved_docs"] == [{"payload": {"text": "x"}, "score": 0.5}]
    dense, sparse = captured["prefetch"]
    assert (dense.using, sparse.using) == ("dense", "bm25")
    assert sparse.query.text == "INV-0042 total"
    assert dense.filter.must[0].match.value == "doc-1" and sparse.filter == dense.filter
    assert captured["query"].fusion == models.Fusion.RRF


@pytest.mark.asyncio
async def test_retrieve_returns_nothing_when_user_has_no_collection(monkeypatch):
    class NoCollection:
        async def collection_exists(self, name):
            return False

    def embeddings_must_not_run(texts):
        raise AssertionError("nothing to search, the question should not be embedded")

    monkeypatch.setattr(rag_pipeline, "qdrant_client", NoCollection())
    monkeypatch.setattr(rag_pipeline, "generate_embeddings", embeddings_must_not_run)

    result = await retrieve_node({"question": "Total?", "collection_name": "user_x_docs", "document_id": None})

    assert result == {"retrieved_docs": []}


def test_chunks_are_searched_with_their_document_title():
    assert with_document_title("Uptime 99.5%", "msa_summit_2025.pdf") == "msa summit 2025\nUptime 99.5%"
    assert with_document_title("Uptime 99.5%", None) == "Uptime 99.5%"
