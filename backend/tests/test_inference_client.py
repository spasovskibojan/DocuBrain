import httpx
import pytest

from app.core.config import settings
from app.services import inference_client, reranker

DOCS = [{"payload": {"text": "first"}}, {"payload": {"text": "second"}}]


class FakeLocalReranker:
    def rerank(self, query, texts, batch_size):
        return [2.0, 1.0]


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(inference_client, "_unavailable_until", 0.0)

    def use(handler):
        real_client = httpx.Client
        monkeypatch.setattr(settings, "INFERENCE_URL", "http://inference")
        monkeypatch.setattr(
            inference_client.httpx, "Client",
            lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
        )
        monkeypatch.setattr(reranker, "get_reranker_model", FakeLocalReranker)
    return use


def _ranked_texts():
    ranked = reranker.rerank_documents("question", [{**d} for d in DOCS])
    return [d["payload"]["text"] for d in ranked]


def test_scores_come_from_the_service(service):
    service(lambda request: httpx.Response(200, json={"scores": [1.0, 5.0]}))
    assert _ranked_texts() == ["second", "first"]


@pytest.mark.parametrize("response", [
    httpx.Response(500),
    httpx.Response(200, text="not json"),
    httpx.Response(200, json={"scores": [1.0]}),
])
def test_local_model_is_used_when_the_service_fails(service, response):
    service(lambda request: response)
    assert _ranked_texts() == ["first", "second"]


def test_service_is_not_asked_again_right_after_a_failure(service):
    calls = []

    def failing(request):
        calls.append(request)
        return httpx.Response(500)

    service(failing)
    _ranked_texts()
    _ranked_texts()
    assert len(calls) == 1


def test_long_inputs_are_split_and_keep_their_order(service):
    def echo(request):
        texts = httpx.Response(200, content=request.content).json()["texts"]
        assert len(texts) <= inference_client.TEXTS_PER_REQUEST
        return httpx.Response(200, json={"embeddings": [[float(t)] for t in texts]})

    service(echo)
    assert inference_client.remote_embeddings([str(i) for i in range(150)]) == [[float(i)] for i in range(150)]
