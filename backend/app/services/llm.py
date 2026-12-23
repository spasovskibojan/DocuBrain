import groq
from fastapi import HTTPException, status
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq

from app.core.config import settings
from app.core.tracing import model_metadata
from app.core.waiting import format_wait

TIMEOUT_SECONDS = 40
# One retry waits out the per-minute token limit; the daily limit does not clear by retrying
MAX_RETRIES = 1
DEFAULT_RETRY_AFTER_SECONDS = 60
# The models sometimes return an empty message
ANSWER_ATTEMPTS = 2

HTTP_TOO_LARGE = 413

# NotFoundError: Groq retired the model
LLM_UNAVAILABLE_ERRORS = (groq.RateLimitError, groq.APIConnectionError, groq.InternalServerError, groq.NotFoundError)


def _chat_model(model: str) -> Runnable:
    return ChatGroq(
        model=model,
        groq_api_key=settings.GROQ_API_KEY,
        temperature=0.0,
        timeout=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
        model_kwargs={"reasoning_effort": "low"},
    ).with_config(**model_metadata(model))


def fast_llm() -> Runnable:
    """Small model for the helper steps around an answer."""
    return _chat_model(settings.GROQ_MODEL)


def answer_llm() -> Runnable:
    """Model that writes what the user reads. Each Groq model has its own quota, so the small one takes over."""
    main_model = _chat_model(settings.GROQ_ANSWER_MODEL)
    if not settings.GROQ_ANSWER_FALLBACK:
        return main_model
    return main_model.with_fallbacks([fast_llm()], exceptions_to_handle=LLM_UNAVAILABLE_ERRORS)


async def invoke_until_answered(chain: Runnable, inputs, config: dict | None = None) -> str:
    """Asks again after an empty message, so the user never gets a blank answer."""
    for _ in range(ANSWER_ATTEMPTS):
        response = await chain.ainvoke(inputs, config=config)
        if response.content.strip():
            return response.content
    raise ValueError("The model returned an empty answer")


def is_too_large(error: Exception) -> bool:
    """The text needs more tokens than the plan allows in one request, so sending it again does not help."""
    return isinstance(error, groq.APIStatusError) and error.status_code == HTTP_TOO_LARGE


def _retry_after(error: groq.RateLimitError) -> int:
    try:
        return max(1, int(float(error.response.headers["retry-after"])))
    except (KeyError, ValueError):
        return DEFAULT_RETRY_AFTER_SECONDS


def llm_http_error(error: Exception, fallback_detail: str) -> HTTPException:
    """Tells the user when the AI provider is the reason, so a used-up quota does not look like a bug."""
    if isinstance(error, groq.RateLimitError):
        wait = _retry_after(error)
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"The free AI quota is used up for now. Please try again in {format_wait(wait)}.",
            headers={"Retry-After": str(wait)},
        )
    if isinstance(error, LLM_UNAVAILABLE_ERRORS):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The AI service is not responding. Please try again in a minute.",
        )
    if is_too_large(error):
        return HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="This text is too long for the free AI plan. Please try a shorter document.",
        )
    if isinstance(error, groq.AuthenticationError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The AI service rejected the API key of this server. Check GROQ_API_KEY.",
        )
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=fallback_detail)
