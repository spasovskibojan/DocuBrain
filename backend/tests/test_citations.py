import uuid

import pytest

from app.api import query
from app.core.database import AsyncSessionLocal
from app.models.query_history import QueryHistory
from app.services.citations import correct_citations, labels_to_numbers

FEES = "3.1 The Client will pay a fixed monthly fee of $3,200.00 for the services."
TERMINATION = "7.1 Either party may terminate this Agreement for convenience with sixty (60) days' notice."
FEES_2026 = "3.1 The Client will pay a fixed monthly fee of $3,450.00 for the services."
PASSAGES = [FEES, TERMINATION, FEES_2026]
DOCUMENTS = ["2025", "2025", "2026"]


@pytest.mark.parametrize("answer, expected", [
    ("Total is $5 [#A][#C].", "Total is $5 [1][3]."),
    ("Total is $5【#B†source】.", "Total is $5[2]."),
    ("Total is $5 [#A, #B].", "Total is $5 [1][2]."),
    ("Total is $5 [#Z].", "Total is $5 ."),
    ("See clause [7.1].", "See clause [7.1]."),
])
def test_labels_become_source_numbers(answer, expected):
    assert labels_to_numbers(answer, passage_count=3) == expected


def _correct(answer, question="What does it say?"):
    return correct_citations(answer, question, PASSAGES, DOCUMENTS)


def test_wrong_passage_is_replaced_by_the_one_with_the_fact():
    assert _correct("The monthly fee was $3,200.00[2].") == "The monthly fee was $3,200.00[1]."


def test_word_forms_still_match():
    assert _correct("Termination needs 60 days[1].") == "Termination needs 60 days[2]."


def test_right_citation_stays():
    assert _correct("The monthly fee was $3,200[1] and notice is 60 days[2].") == (
        "The monthly fee was $3,200[1] and notice is 60 days[2]."
    )


def test_citation_never_moves_to_another_document():
    assert _correct("The monthly fee is $3,450.00[2].") != "The monthly fee is $3,450.00[3]."


def test_number_without_a_passage_is_removed():
    assert _correct("The monthly fee was $3,200.00[1][9].") == "The monthly fee was $3,200.00[1]."


def test_table_cells_are_checked_with_their_row_label():
    answer = "| Item | 2025 |\n|---|---|\n| Termination for convenience | 60 days[1] |"
    assert _correct(answer).endswith("| 60 days[2] |")


@pytest.mark.asyncio
async def test_reformatted_answer_is_checked_against_the_previous_sources(client, monkeypatch):
    credentials = {"email": f"user_{uuid.uuid4().hex[:8]}@example.com", "password": "Str0ngPassw0rd"}
    user_id = (await client.post("/api/auth/register", json=credentials)).json()["id"]
    token = (await client.post("/api/auth/login", json=credentials)).json()["access_token"]
    sources = [
        {"document_id": document, "document_name": "msa.pdf", "page_number": 1, "chunk_text": text, "relevance_score": 1.0}
        for document, text in zip(DOCUMENTS, PASSAGES)
    ]
    async with AsyncSessionLocal() as db:
        db.add(QueryHistory(
            user_id=uuid.UUID(user_id), question="What is the fee?", answer="The fee was $3,200.00[1].", source_chunks=sources
        ))
        await db.commit()

    async def is_reformat(question, history, config):
        return question, True

    async def reply(previous_answer, request, config):
        return "Fee: $3,200.00 [2][12]."

    monkeypatch.setattr(query, "condense_question", is_reformat)
    monkeypatch.setattr(query, "reformat_answer", reply)
    headers = {"Authorization": f"Bearer {token}"}
    response = await client.post("/api/query/ask", json={"question": "Make it shorter"}, headers=headers)

    assert response.status_code == 200
    assert response.json()["answer"] == "Fee: $3,200.00[1]."
    history = (await client.get("/api/query/history", headers=headers)).json()
    assert history[-1]["answer"] == "Fee: $3,200.00[1]."


@pytest.mark.parametrize("answer, expected", [
    ("Notice is sixty days.[#C][#8.1]", "Notice is sixty days.[3]"),
    ("Notice is sixty days [#c].", "Notice is sixty days."),
])
def test_labels_without_a_passage_are_removed(answer, expected):
    assert labels_to_numbers(answer, 3) == expected


def test_year_in_brackets_is_not_a_citation():
    assert _correct("See the [2024] budget [1].") == "See the [2024] budget[1]."
