import pytest

from legal_document_intelligence_platform import main


def test_cli_entry_point_runs(capsys: pytest.CaptureFixture[str]) -> None:
    main()
    assert "legal-document-intelligence-platform" in capsys.readouterr().out
