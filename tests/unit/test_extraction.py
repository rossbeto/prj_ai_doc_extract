"""Extraction: rules, the extractor on a recorded response (real SDK), the job end to end, review, batches."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from prj_ai_doc_extract.extraction import batches, clients, extractor, rules, services
from prj_ai_doc_extract.extraction.models import Extraction
from prj_ai_doc_extract.extraction.schema import Invoice, Line
from prj_ai_doc_extract.llm.client import LlmConfig, LocalProviderError, make_client
from tests.conftest import OnCommit

RECORDED = LlmConfig(
    mode="recorded",
    cassette_dir=Path(__file__).resolve().parents[1] / "cassettes",
    cassette="extract",
)
INVOICE = Invoice(
    vendor="Acme Oy",
    invoice_number="1",
    issue_date=date(2026, 1, 1),
    currency="EUR",
    total=Decimal("150"),
    lines=[Line(description="Widgets", quantity=Decimal(3), unit_price=Decimal(50))],
    confidence=0.95,
)


def test_rules() -> None:
    assert rules.issues(INVOICE, today=date(2026, 6, 1)) == []
    wrong = INVOICE.model_copy(update={"total": Decimal("10")})
    assert "add up" in rules.issues(wrong, today=date(2026, 6, 1))[0]
    assert rules.issues(INVOICE, today=date(2025, 1, 1)) == ["the issue date is in the future"]
    assert rules.needs_review(INVOICE, [], min_confidence=0.99)
    assert not rules.needs_review(INVOICE, [], min_confidence=0.9)
    assert rules.needs_review(None, [], min_confidence=0.1)


def test_extract_on_a_recorded_response() -> None:
    result = extractor.extract(
        make_client(RECORDED), RECORDED, "invoice.txt", b"ACME OY ... total 150 EUR"
    )
    assert result.invoice is not None
    assert result.invoice.invoice_number == "INV-1042"
    assert result.cost_usd > 0


def test_pdf_and_text_documents() -> None:
    assert extractor.content_for("a.pdf", b"%PDF")[0]["source"]["media_type"] == "application/pdf"
    assert extractor.content_for("a.txt", b"x")[0]["source"]["type"] == "text"
    assert extractor.parse_text("not json").invoice is None


@pytest.mark.django_db
def test_the_job_extracts_and_decides(
    run_on_commit: OnCommit, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(clients, "client", lambda: make_client(RECORDED))
    monkeypatch.setattr(
        clients, "config", lambda: RECORDED
    )  # whatever provider config/local.env selects
    upload = services.upload("invoice.txt", b"ACME OY ... total 150 EUR")
    with run_on_commit():
        job = services.start_extraction([upload.pk])
    job.refresh_from_db()
    assert job.status == "succeeded"
    extraction = Extraction.objects.get(upload=upload)
    assert extraction.status == Extraction.Status.AUTO_APPROVED
    assert extraction.data is not None
    assert extraction.data["vendor"] == "Acme Oy"


@pytest.mark.django_db
def test_review_and_failed_results() -> None:
    upload = services.upload("x.txt", b"x")
    failed = services.store(upload.pk, extractor.Result(None, "unreadable"), model="m")
    assert (failed.status, failed.issues) == (Extraction.Status.FAILED, ["unreadable"])
    low = services.store(
        upload.pk, extractor.Result(INVOICE.model_copy(update={"confidence": 0.2})), model="m"
    )
    assert low.status == Extraction.Status.NEEDS_REVIEW
    assert (
        services.review(low.pk, approve=True, reviewer="ann").status == Extraction.Status.APPROVED
    )


@pytest.mark.django_db
def test_batches_submit_and_collect() -> None:
    upload = services.upload("invoice.txt", b"text")
    sent: dict[str, Any] = {}
    text_block = SimpleNamespace(type="text", text=INVOICE.model_dump_json())
    fake = SimpleNamespace(
        messages=SimpleNamespace(
            batches=SimpleNamespace(
                create=lambda requests: (
                    sent.update(requests=requests),
                    SimpleNamespace(id="msgbatch_1"),
                )[1],
                retrieve=lambda batch_id: SimpleNamespace(processing_status="ended"),
                results=lambda batch_id: [
                    SimpleNamespace(
                        custom_id=str(upload.pk),
                        result=SimpleNamespace(
                            type="succeeded", message=SimpleNamespace(content=[text_block])
                        ),
                    )
                ],
            )
        )
    )
    assert batches.submit(fake, RECORDED, [upload]) == "msgbatch_1"  # type: ignore[arg-type]
    assert sent["requests"][0]["params"]["output_config"]["format"]["type"] == "json_schema"
    assert batches.collect(fake, RECORDED, "msgbatch_1") == 1  # type: ignore[arg-type]
    assert Extraction.objects.get(upload=upload).batch_id == "msgbatch_1"


def test_a_local_model_extracts_from_the_text() -> None:
    """LLM_PROVIDER=local (D-90): text in (no PDF block), Ollama's schema format out, validated here."""
    config = LlmConfig(
        provider="local",
        mode="recorded",
        cassette_dir=RECORDED.cassette_dir,
        cassette="local-extract",
    )
    result = extractor.extract(
        make_client(config), config, "invoice.txt", b"ACME OY Invoice INV-1042 total 150 EUR"
    )
    assert result.invoice is not None
    assert result.invoice.invoice_number == "INV-1042"
    assert result.cost_usd == 0


def test_the_local_path_reads_pdf_text() -> None:
    import io  # noqa: PLC0415

    from pypdf import PdfWriter  # noqa: PLC0415

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    assert extractor.text_of("a.pdf", buffer.getvalue()).startswith("--- page 1 ---")
    assert extractor.text_of("a.txt", b"plain") == "plain"


def test_batches_need_the_anthropic_api() -> None:
    with pytest.raises(LocalProviderError, match="not available"):
        batches.submit(make_client(RECORDED), LlmConfig(provider="local"), [])
