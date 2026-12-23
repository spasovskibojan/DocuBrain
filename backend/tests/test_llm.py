import groq
import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.core.config import settings
from app.services import llm


def _rate_limit_error(headers=None):
    response = httpx.Response(429, headers=headers, request=httpx.Request("POST", "http://groq"))
    return groq.RateLimitError("limit", response=response, body=None)


def _use_models(monkeypatch, main_error):
    def main_model(_):
        raise main_error

    models = {
        settings.GROQ_ANSWER_MODEL: RunnableLambda(main_model),
        settings.GROQ_MODEL: RunnableLambda(lambda _: AIMessage(content="from the small model")),
    }
    monkeypatch.setattr(llm, "_chat_model", models.__getitem__)


def test_small_model_answers_when_the_main_quota_is_used_up(monkeypatch):
    _use_models(monkeypatch, _rate_limit_error())
    assert llm.answer_llm().invoke("question").content == "from the small model"


def test_fallback_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_ANSWER_FALLBACK", False)
    _use_models(monkeypatch, _rate_limit_error())
    with pytest.raises(groq.RateLimitError):
        llm.answer_llm().invoke("question")


def test_used_up_quota_is_not_reported_as_a_crash():
    error = llm.llm_http_error(_rate_limit_error({"retry-after": "840"}), "failed")
    assert error.status_code == 429
    assert error.headers["Retry-After"] == "840"
    assert "14 minutes" in error.detail


def test_unknown_errors_stay_generic():
    error = llm.llm_http_error(RuntimeError("secret detail"), "failed")
    assert (error.status_code, error.detail) == (500, "failed")


@pytest.mark.parametrize("error_type, groq_status, expected_status", [
    (groq.APIStatusError, 413, 413),
    (groq.AuthenticationError, 401, 503),
])
def test_groq_errors_name_the_reason(error_type, groq_status, expected_status):
    response = httpx.Response(groq_status, request=httpx.Request("POST", "http://groq"))
    error = llm.llm_http_error(error_type("secret detail", response=response, body=None), "failed")
    assert error.status_code == expected_status
    assert error.detail not in ("failed", "secret detail")
