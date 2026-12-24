from app.core.config import settings

# Shorter matches between two chunks are coincidence, not the overlap added by the splitter
MIN_OVERLAP = 20


def _repeats_whole_lines(previous: str, text: str, size: int) -> bool:
    starts_a_line = size == len(previous) or previous[-size - 1] == "\n"
    ends_a_line = size == len(text) or text[size] == "\n"
    return starts_a_line and ends_a_line


def overlap_length(previous: str, text: str) -> int:
    """Length of the start of text that repeats the end of the previous chunk."""
    for size in range(min(len(previous), len(text), settings.CHUNK_OVERLAP), 0, -1):
        if previous.endswith(text[:size]) and (size >= MIN_OVERLAP or _repeats_whole_lines(previous, text, size)):
            return size
    return 0


def pages_from_chunks(payloads: list[dict]) -> list[tuple[int, str]]:
    """Puts the stored chunks of a document back together as (page number, text)."""
    pages: dict[int, str] = {}
    previous = ""
    for payload in sorted(payloads, key=lambda p: p["chunk_index"]):
        page, text = payload.get("page_number") or 1, payload["text"]
        # Pages are chunked separately, so only chunks of the same page overlap
        if page in pages:
            pages[page] += "\n" + text[overlap_length(previous, text):].strip("\n")
        else:
            pages[page] = text
        previous = text
    return list(pages.items())
