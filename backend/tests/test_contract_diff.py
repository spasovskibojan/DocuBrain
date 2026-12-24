import uuid
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from app.api import workflows as workflows_api
from app.core.database import AsyncSessionLocal
from app.models.document import Document
from app.services import change_explanations
from app.services.chunk_text import pages_from_chunks
from app.services.contract_clauses import split_clauses
from app.services.contract_diff import DifferentDocumentsError, compare_contracts
from app.services.pdf_parser import chunk_pages

PASSWORD = "Str0ngPassw0rd"

OLD = """Service Agreement
This agreement is made between Alpha Ltd. (the "Provider") and Beta Ltd. (the "Client").
1. Fees
1.1 The Client pays a monthly fee of $3,200.00 for the services.
1.2 Invoices are due within thirty (30) days of the invoice date.
2. Liability
2.1 The total liability of each party is limited to the fees of twelve
(12) months before the claim.
2.2 Neither party is liable for lost profits.
3. General
3.1 This agreement is governed by the laws of Colorado."""

# A new section 2 moves the liability clauses to section 3
NEW = """Service Agreement
This agreement is made between Alpha Ltd. (the "Provider") and Beta Ltd. (the "Client").
1. Fees
1.1 The Client pays a monthly fee of $3,450.00 for the services.
1.2 Invoices are due within thirty (30) days of the invoice date.
2. Data Protection
2.1 The Provider keeps personal records of the Client in the United States.
3. Liability
3.1 The total liability of each party is limited to the fees of six
(6) months before the claim.
3.2 Neither party is liable for lost profits.
4. General
4.1 This agreement is governed by the laws of Colorado."""


def _embed_words(texts):
    """Stands in for the model: texts that share words get similar vectors."""
    vectors = []
    for text in texts:
        vector = [0.0] * 512
        for word in text.lower().split():
            vector[sum(word.encode()) % 512] += 1
        vectors.append(vector)
    return vectors


def _compare(old, new):
    return compare_contracts(split_clauses([(1, old)]), split_clauses([(1, new)]), _embed_words)


def _numbers(comparison):
    return [(c.old and c.old.number, c.new and c.new.number) for c in comparison.changes]


def test_changes_are_found_after_the_clause_numbers_moved():
    comparison = _compare(OLD, NEW)

    assert _numbers(comparison) == [("1.1", "1.1"), (None, "2.1"), ("2.1", "3.1")]
    assert comparison.renumbered_count == 4
    fee, added, liability = comparison.changes
    assert [s.text for s in fee.old_segments if s.changed] == ["$3,200.00"]
    assert [s.text for s in fee.new_segments if s.changed] == ["$3,450.00"]
    assert added.new.section == "Data Protection"
    assert [s.text for s in liability.new_segments if s.changed] == ["six (6)"]


def test_same_contract_has_no_changes():
    assert _compare(OLD, OLD).changes == []


def test_line_breaks_and_quotes_are_not_changes():
    rewrapped = OLD.replace("twelve\n(12)", "twelve (12)").replace("fee of $3,200.00", "fee\nof $3,200.00").replace('"', "”")
    assert _compare(OLD, rewrapped).changes == []


def test_removed_clause_is_reported():
    without_clause = OLD.replace("2.2 Neither party is liable for lost profits.\n", "")
    assert _numbers(_compare(OLD, without_clause)) == [("2.2", None)]


def test_renamed_heading_is_reported():
    comparison = _compare(OLD, OLD.replace("2. Liability", "2. Limits of Liability"))
    assert {c.new.text for c in comparison.changes if c.new} == {"Limits of Liability"}


def test_text_without_numbers_is_compared_by_sentence():
    old = "The fee is $100. The first term of this agreement is one year. Payment is due in May. The law of Ohio applies."
    [change] = _compare(old, old.replace("one year", "two years")).changes
    assert (change.old.text, change.new.text) == ("The first term of this agreement is one year.", "The first term of this agreement is two years.")


def test_unrelated_documents_are_refused():
    invoice = "Invoice 17 from Northwind. Cloud hosting for June. Total due $554.30. Thank you for your order."
    with pytest.raises(DifferentDocumentsError):
        _compare(OLD, invoice)


def test_page_numbers_and_running_headers_are_not_part_of_a_clause():
    pages = [(1, "Alpha Ltd. draft 1\n1.1 The fee is due\nPage 1 of 2"), (2, "Alpha Ltd. draft 1\nin May.\n1.2 End.\n1.3 Law.\n2/2")]
    assert [(c.number, c.text, c.page) for c in split_clauses(pages)] == [
        ("1.1", "The fee is due in May.", 1), ("1.2", "End.", 2), ("1.3", "Law.", 2),
    ]


def test_lines_repeated_on_a_few_pages_are_kept():
    pages = [(p, f"{p}. Part {p} rules\n{p}.1 Clause {p} ends on\n{'the event.' if p in (2, 4) else f'day {p}.'}") for p in range(1, 7)]
    text = " ".join(c.text for c in split_clauses(pages))
    assert text.count("the event.") == 2
    assert text.count("rules") == 6


def test_wrapped_number_does_not_start_a_clause():
    text = "1.1 The Provider works at most\n2.5 hours a day in week\n30. The rest is billed.\n1.2 Second.\n1.3 Third."
    clauses = split_clauses([(1, text)])
    assert [c.number for c in clauses] == ["1.1", "1.2", "1.3"]


def test_stored_chunks_give_back_the_whole_text():
    pages = ["\n".join(f"{p}.{i} Clause {i} of page {p}\nends here." for i in range(1, 60)) for p in (1, 2)]
    chunks, page_numbers = chunk_pages(pages)
    payloads = [
        {"chunk_index": i, "page_number": page, "text": text} for i, (text, page) in enumerate(zip(chunks, page_numbers))
    ]
    assert len(chunks) > 4
    assert pages_from_chunks(payloads[::-1]) == [(1, pages[0]), (2, pages[1])]


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompt = ""

    def bind(self, **kwargs):
        return self

    async def ainvoke(self, messages, config=None):
        self.prompt = messages[-1][1]
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return AIMessage(content=reply)


def _answer(change_id, explanation):
    return f'{{"id": {change_id}, "explanation": "{explanation}", "favors": "Provider", "impact": "high"}}'


@pytest.mark.asyncio
async def test_explanation_with_an_invented_figure_is_dropped():
    changes = _compare(OLD, NEW).changes
    llm = FakeLLM("not json", f'{{"changes": [{_answer(1, "The fee is now $3,450.")}, {_answer(3, "Up to 24 months.")}]}}')

    explanations = await change_explanations.explain_changes(llm, changes, {})

    assert list(explanations) == [0]
    assert "OLD: The Client pays a monthly fee of $3,200.00" in llm.prompt


def test_prompt_stays_within_the_token_limit():
    changes = _compare(OLD, NEW).changes * 100
    prompt, included = change_explanations.build_prompt(changes)
    assert 0 < included < len(changes)
    assert len(prompt) <= change_explanations.MAX_PROMPT_CHARS + 2 * included


async def _login(client):
    email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    login = (await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})).json()
    return {"Authorization": f"Bearer {login['access_token']}"}, uuid.UUID(login["user"]["id"])


@pytest.fixture
def compare_api(client, monkeypatch):
    async def compare(llm, *texts):
        headers, user_id = await _login(client)
        stored = {}
        async with AsyncSessionLocal() as db:
            for text in texts:
                document = Document(id=uuid.uuid4(), user_id=user_id, filename="contract.pdf", qdrant_collection="c", is_processed=True)
                db.add(document)
                stored[str(document.id)] = text
            await db.commit()

        async def fake_scroll(collection_name, scroll_filter, **kwargs):
            text = stored[scroll_filter.must[0].match.value]
            return [SimpleNamespace(payload={"chunk_index": 0, "page_number": 1, "text": text})], None

        monkeypatch.setattr(workflows_api.qdrant_client, "scroll", fake_scroll)
        monkeypatch.setattr(workflows_api, "generate_embeddings", _embed_words)
        monkeypatch.setattr(workflows_api, "llm", llm)
        first, second = stored
        return await client.post(f"/api/workflows/contract-diff?doc1_id={first}&doc2_id={second}", headers=headers)

    return compare


@pytest.mark.asyncio
async def test_api_returns_changes_with_explanations(compare_api):
    answers = ", ".join(_answer(i, "This changed.") for i in (1, 2, 3))
    response = await compare_api(FakeLLM(f'{{"changes": [{answers}]}}'), OLD, NEW)

    assert response.status_code == 200
    result = response.json()
    assert result["notice"] is None
    assert [change["impact"] for change in result["changes"]] == ["high"] * 3
    assert result["changes"][1]["old"] is None


@pytest.mark.asyncio
async def test_changes_are_shown_when_the_ai_fails(compare_api):
    response = await compare_api(FakeLLM(RuntimeError("secret detail")), OLD, NEW)

    assert response.status_code == 200
    result = response.json()
    assert len(result["changes"]) == 3
    assert "without explanations" in result["notice"] and "secret detail" not in result["notice"]


@pytest.mark.asyncio
async def test_api_refuses_unrelated_documents(compare_api):
    invoice = "Invoice 17 from Northwind. Cloud hosting for June. Total due $554.30. Thank you for your order."
    assert (await compare_api(FakeLLM(), OLD, invoice)).status_code == 422
