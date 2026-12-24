import re
from collections import Counter
from dataclasses import dataclass
from enum import Enum

NUMBERED_LINE = re.compile(
    r"^(?:(?P<number>\d+(?:\.\d+)+)[.)]?|(?P<section>\d+)[.)])\s+(?P<text>[\"“'(]?[^\W\d_].*)$"
)
NAMED_LINE = re.compile(r"^(?:Article|Section|Clause|Член)\s+(?P<section>\d+)(?:\s*[.:–-]?\s+(?P<text>[^\W\d_].*))?$", re.I)
PART_LINE = re.compile(
    r"^(?:(?:Schedule|Annex|Appendix|Exhibit|Attachment|Прилог)\s+(?:[A-Z]|\d+)(?:\s*[:–-].*)?|Signatures?|Потписи)$"
)
PAGE_NUMBER_LINE = re.compile(r"^(?:page\s+)?\d+(?:\s*(?:of|/)\s*\d+)?$", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?;])\s+(?=[^\W_a-z])")

# "4.3" can be followed by "4.4" or "5", but a number far from it is part of the text
MAX_NUMBER_GAP = 3
MAX_HEADING_LENGTH = 80
# With fewer numbered clauses the document is compared sentence by sentence
MIN_NUMBERED_CLAUSES = 3
# A first or last line is a running header or footer when most pages have it. Clauses that only look alike must stay.
MIN_HEADER_PAGES = 2
MIN_HEADER_SHARE = 0.6


class ClauseKind(str, Enum):
    INTRO = "intro"
    HEADING = "heading"
    CLAUSE = "clause"
    PART = "part"


@dataclass(frozen=True)
class Clause:
    kind: ClauseKind
    number: str
    text: str
    page: int
    section: str = ""


Line = tuple[int, str]


def _edge_key(line: str) -> str:
    return re.sub(r"\d+", "#", line)


def _running_lines(edges: list[str]) -> set[str]:
    counts = Counter(_edge_key(line) for line in edges if not NUMBERED_LINE.match(line))
    return {key for key, count in counts.items() if count >= max(MIN_HEADER_PAGES, MIN_HEADER_SHARE * len(edges))}


def _content_lines(pages: list[tuple[int, str]]) -> list[Line]:
    """Lines without page numbers and running headers, which move when text is added and would look like changes."""
    page_lines = [
        (page, [line.strip() for line in text.split("\n") if line.strip() and not PAGE_NUMBER_LINE.match(line.strip())])
        for page, text in pages
    ]
    headers = _running_lines([lines[0] for _, lines in page_lines if lines])
    footers = _running_lines([lines[-1] for _, lines in page_lines if lines])

    result = []
    for page, lines in page_lines:
        if lines and _edge_key(lines[0]) in headers:
            lines = lines[1:]
        if lines and _edge_key(lines[-1]) in footers:
            lines = lines[:-1]
        result += [(page, line) for line in lines]
    return result


def _join_lines(lines: list[str]) -> str:
    text = "\n".join(lines)
    # "MSA-" at the end of a line continues with "2025-014" on the next one
    return re.sub(r"(?<=\w-)\n(?=\w)", "", text).replace("\n", " ").strip()


def _follows(previous: tuple[int, ...], number: tuple[int, ...]) -> bool:
    """Tells the number of the next clause from a number that only starts a line, such as a wrapped "12.5"."""
    if number <= previous:
        return False
    padded = previous + (0,) * (len(number) - len(previous))
    level = next(i for i, (a, b) in enumerate(zip(padded, number)) if a != b)
    return number[level] - padded[level] <= MAX_NUMBER_GAP and all(n <= MAX_NUMBER_GAP for n in number[level + 1:])


def _parse_number(line: str) -> tuple[tuple[int, ...], str] | None:
    match = NUMBERED_LINE.match(line) or NAMED_LINE.match(line)
    if not match:
        return None
    number = match.groupdict().get("number") or match["section"]
    return tuple(int(n) for n in number.split(".")), match["text"] or ""


def _split_numbered(lines: list[Line]) -> list[Clause]:
    clauses: list[Clause] = []
    kind, number, page, texts = ClauseKind.INTRO, (), 1, []
    part = ""

    def close() -> None:
        text = _join_lines(texts)
        if text or number:
            label = ".".join(map(str, number))
            clauses.append(Clause(kind, label, text, page, part))

    for line_page, line in lines:
        if PART_LINE.match(line):
            close()
            # Numbering starts again inside a schedule
            kind, number, page, texts, part = ClauseKind.PART, (), line_page, [line], line
            continue
        parsed = _parse_number(line)
        if parsed and _follows(number or (0,), parsed[0]):
            close()
            kind, number, page, texts = ClauseKind.CLAUSE, parsed[0], line_page, [parsed[1]]
            continue
        if not texts:
            page = line_page
        texts.append(line)
    close()
    return clauses


def _mark_headings(clauses: list[Clause]) -> list[Clause]:
    """A short line followed by its own sub-clauses is a heading, and names the section of those clauses."""
    result = []
    section, section_number = "", None
    for index, clause in enumerate(clauses):
        following = clauses[index + 1] if index + 1 < len(clauses) else None
        is_heading = (
            clause.kind is ClauseKind.CLAUSE
            and len(clause.text) <= MAX_HEADING_LENGTH
            and following is not None
            and following.number.startswith(f"{clause.number}.")
        )
        if is_heading:
            section, section_number = clause.text, clause.number
            result.append(Clause(ClauseKind.HEADING, clause.number, clause.text, clause.page, clause.section))
        elif section_number and clause.number.startswith(f"{section_number}."):
            result.append(Clause(clause.kind, clause.number, clause.text, clause.page, section))
        else:
            result.append(clause)
    return result


def _split_sentences(lines: list[Line]) -> list[Clause]:
    text, starts = "", []
    for page, line in lines:
        starts.append((len(text), page))
        text += line + "\n"

    clauses = []
    position = 0
    for sentence in SENTENCE_END.split(text):
        position = text.index(sentence, position)
        page = [page for start, page in starts if start <= position][-1]
        if sentence.strip():
            clauses.append(Clause(ClauseKind.CLAUSE, "", _join_lines([sentence.strip()]), page))
        position += len(sentence)
    return clauses


def split_clauses(pages: list[tuple[int, str]]) -> list[Clause]:
    lines = _content_lines(pages)
    if not lines:
        return []
    clauses = _split_numbered(lines)
    if sum(clause.kind is ClauseKind.CLAUSE for clause in clauses) < MIN_NUMBERED_CLAUSES:
        return _split_sentences(lines)
    return _mark_headings(clauses)
