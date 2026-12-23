import zlib

import pytest

from app.services import pdf_sandbox
from app.services.pdf_sandbox import UnreadablePdfError, read_pdf
from tests.test_documents import _make_pdf


def _pdf_with_stream(compressed: bytes) -> bytes:
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>"
    stream = b"<< /Filter /FlateDecode /Length %d >>\nstream\n" % len(compressed) + compressed + b"\nendstream"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", page, stream]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 5\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return pdf + b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % xref


def test_pages_are_read_in_the_child_process():
    assert read_pdf(_make_pdf("First page", "Second page")) == ["First page", "Second page"]


def test_pdf_that_expands_beyond_the_memory_limit_is_rejected():
    bomb = _pdf_with_stream(zlib.compress(b" " * (300 * 1024 * 1024), 9))
    assert len(bomb) < 400 * 1024
    with pytest.raises(UnreadablePdfError):
        read_pdf(bomb)


def test_slow_pdf_is_stopped(monkeypatch):
    monkeypatch.setattr(pdf_sandbox, "TIMEOUT_SECONDS", 0)
    with pytest.raises(UnreadablePdfError):
        read_pdf(_make_pdf("text"))
