"""
Measures how many known edits the contract comparison finds, and how many changes it reports that were not made.

    docker compose cp eval backend:/tmp/eval
    docker compose exec backend python /tmp/eval/diff_eval.py

Every round edits random clauses of a contract, lays both versions out differently (line width, page length, running
header) and sends them through the same chunking as an uploaded PDF. No LLM calls: the changes are found by code.
"""
import argparse
import json
import random
import re
import textwrap
from collections import Counter
from pathlib import Path

from app.services.chunk_text import pages_from_chunks
from app.services.contract_clauses import split_clauses
from app.services.contract_diff import compare_contracts
from app.services.embeddings import generate_embeddings
from app.services.pdf_parser import chunk_pages

CONTRACT = Path(__file__).parent / "contracts" / "software_agreement.txt"
STYLES = ["1.1", "Article 1", "none"]
EDITS = ["number", "word", "reword", "remove", "add"]
WORD_SWAPS = [
    ("may not", "may"), ("only", "mainly"), ("written", "prior"), ("Customer", "Vendor"), ("Vendor", "Customer"),
    ("Each party", "The Customer"), ("each party", "the Vendor"), ("Neither party", "The Vendor"),
    ("is", "is not"), ("are", "are not"),
]
REWORDED = {
    "The Customer may not resell the Service or let a third party use it.":
        "It is forbidden for the Customer to sell access to the Service or share it with outsiders.",
    "Critical errors receive a first response within 2 hours.":
        "The Vendor reacts to critical errors no later than 2 hours after they are reported.",
    "The Vendor reports a security incident to the Customer within 48 hours of discovering it.":
        "Once a security incident is discovered, the Customer must be informed by the Vendor inside 48 hours.",
    "Disputes are decided by the courts of New York County.":
        "The courts of New York County have jurisdiction over any dispute.",
    "The Vendor encrypts Customer Data in transit and at rest.":
        "All Customer Data is encrypted by the Vendor, both when stored and when sent over a network.",
    "Changes to this Agreement are valid only in writing and signed by both parties.":
        "This Agreement can be amended only by a written document that carries the signatures of both parties.",
    "Neither party is liable for lost profits or for indirect damage.":
        "Lost profits and indirect damage are excluded from the liability of both parties.",
}
NEW_CLAUSES = [
    "The Customer may publish its logo next to that of the Vendor on joint event pages.",
    "The Vendor trains up to 15 employees of the Customer free of charge.",
    "Subcontractors in other countries need the approval of the Customer.",
    "Paper copies of reports cost $25.00 each.",
    "The parties meet every six months to review the roadmap.",
]


def read_contract() -> tuple[str, list[tuple[str, list[str]]]]:
    title, sections = [], []
    for line in CONTRACT.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            sections.append((line[2:], []))
        elif sections:
            sections[-1][1].append(line)
        else:
            title.append(line)
    return "\n".join(title), sections


def change_number(clause: str, rng: random.Random) -> str | None:
    numbers = list(re.finditer(r"\d+", clause))
    if not numbers:
        return None
    match = rng.choice(numbers)
    return clause[:match.start()] + str(int(match.group()) + rng.randint(1, 9)) + clause[match.end():]


def change_word(clause: str, rng: random.Random) -> str | None:
    swaps = [(a, b) for a, b in WORD_SWAPS if re.search(rf"\b{a}\b", clause)]
    if not swaps:
        return None
    old, new = rng.choice(swaps)
    return re.sub(rf"\b{old}\b", new, clause, count=1)


def edit_contract(sections, edit_count: int, rng: random.Random):
    """Returns the edited sections and the expected changes as (edit, old text, new text)."""
    edited = [(title, list(clauses)) for title, clauses in sections]
    positions = [(s, c) for s, (_, clauses) in enumerate(sections) for c in range(len(clauses))]
    rng.shuffle(positions)
    new_clauses = rng.sample(NEW_CLAUSES, len(NEW_CLAUSES))
    expected, insertions = [], []
    for s, c in positions:
        if len(expected) == edit_count:
            break
        edit, old = rng.choice(EDITS), sections[s][1][c]
        if edit == "add":
            if not new_clauses:
                continue
            insertions.append((s, c, new_clauses.pop()))
            expected.append((edit, None, insertions[-1][2]))
            continue
        if edit == "remove":
            # A section keeps at least one clause
            if sum(text is not None for text in edited[s][1]) == 1:
                continue
            new = None
        else:
            new = {"number": change_number, "word": change_word}[edit](old, rng) if edit != "reword" else REWORDED.get(old)
            if new is None:
                continue
        edited[s][1][c] = new
        expected.append((edit, old, new))
    for s, c, text in sorted(insertions, reverse=True):
        edited[s][1].insert(c, text)
    return [(title, [c for c in clauses if c is not None]) for title, clauses in edited], expected


def lay_out(title: str, sections, style: str, rng: random.Random) -> list[str]:
    paragraphs = title.split("\n")
    for s, (heading, clauses) in enumerate(sections, start=1):
        if style == "1.1":
            paragraphs += [f"{s}. {heading}"] + [f"{s}.{c} {text}" for c, text in enumerate(clauses, start=1)]
        elif style == "Article 1":
            paragraphs += [f"Article {s} - {heading}"] + [f"{s}.{c} {text}" for c, text in enumerate(clauses, start=1)]
        else:
            paragraphs += clauses
    width, height, has_header = rng.randint(60, 110), rng.randint(25, 50), rng.random() < 0.5
    lines = [line for paragraph in paragraphs for line in textwrap.wrap(paragraph, width)]
    pages = [lines[i:i + height] for i in range(0, len(lines), height)]
    if has_header:
        pages = [["Harbor Analytics - Confidential", *page, f"Page {n} of {len(pages)}"] for n, page in enumerate(pages, 1)]
    return ["\n".join(page) for page in pages]


def clauses_after_upload(pages: list[str]):
    chunks, page_numbers = chunk_pages(pages)
    payloads = [
        {"chunk_index": i, "page_number": page, "text": text}
        for i, (text, page) in enumerate(zip(chunks, page_numbers))
    ]
    return split_clauses(pages_from_chunks(payloads))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rounds", type=int, default=60, help="rounds per numbering style")
    parser.add_argument("--edits", type=int, default=8, help="edits per round")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    title, sections = read_contract()
    results = {}
    for style in STYLES:
        made, seen, paired = Counter(), Counter(), Counter()
        false_alarms = 0
        for round_number in range(args.rounds):
            rng = random.Random(f"{style}-{round_number}")
            edited, expected = edit_contract(sections, args.edits, rng)
            comparison = compare_contracts(
                clauses_after_upload(lay_out(title, sections, style, rng)),
                clauses_after_upload(lay_out(title, edited, style, rng)),
                generate_embeddings,
            )
            reported = [
                (change.old and change.old.text, change.new and change.new.text)
                for change in comparison.changes
            ]
            for edit, old, new in expected:
                made[edit] += 1
                # Seen: both texts are shown to the user. Paired: they are shown as one change.
                is_seen = (old is None or any(old == o for o, _ in reported)) and (new is None or any(new == n for _, n in reported))
                seen[edit] += is_seen
                paired[edit] += (old, new) in reported
                if args.verbose and not is_seen:
                    print("MISSED", style, round_number, edit, old, "->", new)
            touched = {text for _, old, new in expected for text in (old, new)}
            for change in reported:
                if not touched.issuperset(change):
                    false_alarms += 1
                    if args.verbose:
                        print("FALSE ALARM", style, round_number, change)
        results[style] = {
            "edits": sum(made.values()), "seen": sum(seen.values()), "paired": sum(paired.values()),
            "false_alarms": false_alarms, "paired_by_edit": {e: f"{paired[e]}/{made[e]}" for e in EDITS},
        }

    print("| Numbering | Edits | Found | Shown as one change | False alarms |\n|---|---|---|---|---|")
    for style, r in results.items():
        print(f"| {style} | {r['edits']} | {r['seen']} | {r['paired']} | {r['false_alarms']} |")
    print("\nJSON:", json.dumps(results))


if __name__ == "__main__":
    main()
