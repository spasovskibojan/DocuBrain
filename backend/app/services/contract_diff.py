"""
Finds the differences between two versions of a contract. This is plain code on purpose: a language model asked to
compare two texts can miss a changed number. The model only explains the changes found here.
"""
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import numpy as np

from app.services.contract_clauses import Clause, ClauseKind

Embed = Callable[[list[str]], list[list[float]]]

# Share of the meaning (embeddings) in the similarity of two clauses; the rest is the words they have in common
MEANING_WEIGHT = 0.8
MIN_SIMILARITY = 0.63
# Decides between two equally similar clauses, such as two payment terms
SAME_NUMBER_BONUS = 0.05
# Keeps the calls to the embedding service few; two versions of one contract rarely differ in so many clauses
MAX_CLAUSES_TO_MATCH = 192
# Below this share of matched clauses the documents are not two versions of the same contract
MIN_MATCHED_SHARE = 0.2

TYPOGRAPHY = str.maketrans({"“": '"', "”": '"', "„": '"', "’": "'", "‘": "'", "–": "-", "—": "-", "\u00a0": " "})


class DifferentDocumentsError(Exception):
    pass


@dataclass(frozen=True)
class Segment:
    text: str
    changed: bool


@dataclass(frozen=True)
class Change:
    old: Clause | None
    new: Clause | None
    old_segments: list[Segment] = field(default_factory=list)
    new_segments: list[Segment] = field(default_factory=list)


@dataclass(frozen=True)
class Comparison:
    changes: list[Change]
    unchanged_count: int
    renumbered_count: int


def _normalized(text: str) -> str:
    return " ".join(text.translate(TYPOGRAPHY).split())


def _match_equal(old: list[Clause], new: list[Clause]) -> dict[int, int]:
    available = defaultdict(list)
    for index, clause in enumerate(new):
        available[clause.kind, _normalized(clause.text)].append(index)

    matches = {}
    for index, clause in enumerate(old):
        candidates = available[clause.kind, _normalized(clause.text)]
        if candidates:
            same_number = next((c for c in candidates if new[c].number == clause.number), candidates[0])
            candidates.remove(same_number)
            matches[index] = same_number
    return matches


def _shared_words(old: list[str], new: list[str]) -> np.ndarray:
    """Dice coefficient of the word sets of every pair."""
    word_sets = [set(re.findall(r"\w+", text.lower())) for text in old + new]
    columns = {word: i for i, word in enumerate(set().union(*word_sets))}
    table = np.zeros((len(word_sets), len(columns)), dtype=np.float32)
    for row, words in enumerate(word_sets):
        table[row, [columns[word] for word in words]] = 1
    sizes = np.maximum(table.sum(axis=1), 1)
    first, second = table[:len(old)], table[len(old):]
    return 2 * (first @ second.T) / (sizes[:len(old), None] + sizes[None, len(old):])


def _match_similar(old: list[Clause], new: list[Clause], embed: Embed) -> dict[int, int]:
    if not old or not new:
        return {}
    old_texts, new_texts = [c.text for c in old], [c.text for c in new]
    vectors = np.array(embed(old_texts + new_texts), dtype=np.float32)
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
    meaning = vectors[:len(old)] @ vectors[len(old):].T
    similarity = MEANING_WEIGHT * meaning + (1 - MEANING_WEIGHT) * _shared_words(old_texts, new_texts)

    pairs = []
    for i, old_clause in enumerate(old):
        for j, new_clause in enumerate(new):
            if old_clause.kind is new_clause.kind and similarity[i, j] >= MIN_SIMILARITY:
                bonus = SAME_NUMBER_BONUS if old_clause.number == new_clause.number else 0
                pairs.append((similarity[i, j] + bonus, i, j))

    matches: dict[int, int] = {}
    taken = set()
    for _, i, j in sorted(pairs, key=lambda pair: -pair[0]):
        if i not in matches and j not in taken:
            matches[i] = j
            taken.add(j)
    return matches


def _match_clauses(old: list[Clause], new: list[Clause], embed: Embed) -> dict[int, int]:
    matches = _match_equal(old, new)
    old_left = [i for i in range(len(old)) if i not in matches]
    new_left = sorted(set(range(len(new))) - set(matches.values()))
    if max(len(old_left), len(new_left)) > MAX_CLAUSES_TO_MATCH:
        raise DifferentDocumentsError
    similar = _match_similar([old[i] for i in old_left], [new[j] for j in new_left], embed)
    return matches | {old_left[i]: new_left[j] for i, j in similar.items()}


def _segments(old_text: str, new_text: str) -> tuple[list[Segment], list[Segment]]:
    """Both texts, cut where the words start or stop being different."""
    old_words, new_words = _normalized(old_text).split(), _normalized(new_text).split()
    old_segments, new_segments = [], []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old_words, new_words, autojunk=False).get_opcodes():
        changed = tag != "equal"
        if i2 > i1:
            old_segments.append(Segment(" ".join(old_words[i1:i2]), changed))
        if j2 > j1:
            new_segments.append(Segment(" ".join(new_words[j1:j2]), changed))
    return old_segments, new_segments


def _without_covered_headings(clauses: list[Clause]) -> list[Clause]:
    """An added section is already visible from its clauses, so its heading is not a separate change."""
    numbers = [c.number for c in clauses if c.kind is not ClauseKind.HEADING]
    return [
        c for c in clauses
        if c.kind is not ClauseKind.HEADING or not any(n.startswith(f"{c.number}.") for n in numbers)
    ]


def compare_contracts(old: list[Clause], new: list[Clause], embed: Embed) -> Comparison:
    """embed returns one vector per text; clauses are matched by meaning because added clauses shift the numbers."""
    matches = _match_clauses(old, new, embed)
    if len(matches) < MIN_MATCHED_SHARE * min(len(old), len(new)):
        raise DifferentDocumentsError

    old_of = {j: i for i, j in matches.items()}
    removed = _without_covered_headings([c for i, c in enumerate(old) if i not in matches])
    added = _without_covered_headings([c for j, c in enumerate(new) if j not in old_of])

    positioned = [(old.index(clause), 0, Change(old=clause, new=None)) for clause in removed]
    last_old_position = -1
    unchanged = renumbered = 0
    for j, new_clause in enumerate(new):
        if j not in old_of:
            if new_clause in added:
                positioned.append((last_old_position, 1 + j, Change(old=None, new=new_clause)))
            continue
        last_old_position = old_of[j]
        old_clause = old[last_old_position]
        if _normalized(old_clause.text) == _normalized(new_clause.text):
            unchanged += 1
            renumbered += old_clause.number != new_clause.number
            continue
        segments = _segments(old_clause.text, new_clause.text)
        positioned.append((last_old_position, 0, Change(old_clause, new_clause, *segments)))

    changes = [change for _, _, change in sorted(positioned, key=lambda item: item[:2])]
    return Comparison(changes, unchanged, renumbered)
