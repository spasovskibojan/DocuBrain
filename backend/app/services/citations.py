import math
import re
import string
import unicodedata

# Passages are labelled [#A], [#B]... for the model. With numbers it mixed up passages and clauses, and cited the
# passage labelled 6 for a fact stated in clause 6.2.
PASSAGE_LABELS = string.ascii_uppercase
LABEL_GROUP = re.compile(r"[\[【][^\[\]【】#]*((?:#[A-Z]\b[^\[\]【】#]*)+)[\]】]")

# Labels that match no passage, such as [#8.1] for a clause
UNKNOWN_LABEL = re.compile(r"\s*[\[【]\s*#[\w.]{1,6}\s*[\]】]")

# At most two digits, so a year in brackets is not read as a citation
NUMBER_GROUP = re.compile(r"(?:\s*\[\d{1,2}\])+")
TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?|[a-z]{4,}")
NUMBER_WEIGHT = 2
# Enough of a word to match "terminate" with "termination"
STEM_LENGTH = 6
# Words repeated from the question say little about which passage holds the answer
QUESTION_WORD_WEIGHT = 0.25
# A citation moves only when the other passage supports the claim clearly better
MIN_GAIN = 1.25


def labels_to_numbers(answer: str, passage_count: int) -> str:
    """Turns the model's passage labels ([#A], [#A, #C], 【#A†source】) into the [1] markers the client links."""
    def numbers(match: re.Match) -> str:
        cited = [PASSAGE_LABELS.index(label) + 1 for label in re.findall(r"#([A-Z])", match.group(1))]
        return "".join(f"[{number}]" for number in cited if number <= passage_count)

    return UNKNOWN_LABEL.sub("", LABEL_GROUP.sub(numbers, answer))


def _tokens(text: str) -> set[str]:
    text = unicodedata.normalize("NFKC", text).lower()
    return {
        token.replace(",", "").removesuffix(".00") if token[0].isdigit() else token[:STEM_LENGTH]
        for token in TOKEN.findall(text)
    }


def _claim(answer: str, start: int, end: int) -> str:
    """The text a citation stands for: since the previous one, within the same line or table cell."""
    claim = re.split(r"[\n|]", answer[start:end])[-1]
    line = answer[answer.rfind("\n", 0, end) + 1:end].strip()
    if not line.startswith("|"):
        return claim
    row_label = line.split("|")[1]
    return f"{row_label} {claim}"


def correct_citations(answer: str, question: str, passages: list[str], document_ids: list[str]) -> str:
    """
    Moves a citation to the passage of the same document that supports the claim best. The model usually picks the
    right document but sometimes the wrong passage of it.
    """
    passage_tokens = [_tokens(passage) for passage in passages]
    question_tokens = _tokens(question)

    def weight(token: str) -> float:
        found_in = sum(token in tokens for tokens in passage_tokens)
        rarity = math.log(1 + len(passages) / found_in) if found_in else 0
        if token in question_tokens:
            return rarity * QUESTION_WORD_WEIGHT
        return rarity * (NUMBER_WEIGHT if token[0].isdigit() else 1)

    def best_passage(cited: int, claim: set[str]) -> int:
        def support(index: int) -> float:
            return sum(weight(token) for token in claim & passage_tokens[index])

        same_document = [i for i, d in enumerate(document_ids) if d == document_ids[cited - 1]]
        best = max(same_document, key=support)
        return best + 1 if support(best) > support(cited - 1) * MIN_GAIN else cited

    parts = []
    position = 0
    for match in NUMBER_GROUP.finditer(answer):
        claim = _tokens(_claim(answer, position, match.start()))
        cited = [int(n) for n in re.findall(r"\d+", match.group())]
        corrected = dict.fromkeys(best_passage(n, claim) for n in cited if 1 <= n <= len(passages))
        parts += [answer[position:match.start()], "".join(f"[{n}]" for n in corrected)]
        position = match.end()
    return "".join(parts) + answer[position:]
