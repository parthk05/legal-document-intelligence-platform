import json

import pytest

from legal_document_intelligence_platform.core.logging import (
    bind_context,
    clear_context,
    configure_logging,
    get_logger,
)


def test_logs_are_json_and_carry_bound_ids(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")
    bind_context(tenant_id="t1")
    get_logger().info("first")
    clear_context()
    get_logger().info("second")

    first, second = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert (first["event"], first["tenant_id"]) == ("first", "t1")
    assert "tenant_id" not in second
