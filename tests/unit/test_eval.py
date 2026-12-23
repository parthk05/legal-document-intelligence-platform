import json
import math
from pathlib import Path

import pytest
from typer.testing import CliRunner

from legal_document_intelligence_platform.cli import app
from legal_document_intelligence_platform.core.text import normalize_for_match, quote_in_text
from legal_document_intelligence_platform.eval import metrics
from legal_document_intelligence_platform.eval.dataset import StubSystem, load_suite
from legal_document_intelligence_platform.eval.runner import Report, run_suite, save_report

SUITES = Path(__file__).parents[1] / "fixtures" / "eval"


# --- metrics, checked against numbers worked out by hand ------------------------------------


def test_precision_recall_f1() -> None:
    assert metrics.precision_recall_f1(tp=8, fp=2, fn=8) == pytest.approx(
        (0.8, 0.5, 0.6154), abs=1e-3
    )
    assert metrics.precision_recall_f1(0, 0, 0) == (0.0, 0.0, 0.0)  # nothing to divide by


def test_rate_is_none_not_a_fake_hundred_percent_when_there_is_nothing_to_measure() -> None:
    assert metrics.rate(3, 4) == 0.75
    assert metrics.rate(0, 0) is None


def test_top_k_hit_rate() -> None:
    ranked = [["a", "b", "c"], ["x", "y", "z"], ["p", "q", "r"]]
    assert metrics.top_k_hit_rate(ranked, ["a", "z", "none"], k=3) == pytest.approx(2 / 3)
    assert metrics.top_k_hit_rate(ranked, ["c", "z", "r"], k=2) == 0.0


def test_percentile_uses_nearest_rank() -> None:
    values = [300, 320, 800, 900, 950, 1000, 1100, 1200, 1500, 2500]
    assert metrics.percentile(values, 95) == 2500
    assert metrics.percentile(values, 50) == 950
    assert metrics.percentile([], 95) is None


def test_ece_is_zero_when_confidence_matches_accuracy_and_large_when_overconfident() -> None:
    # Ten predictions at 0.9 confidence, nine right: perfectly calibrated.
    assert metrics.expected_calibration_error([0.9] * 10, [True] * 9 + [False]) == pytest.approx(0)
    # Ten at 0.9, all wrong: it claimed 90% and delivered 0%.
    assert metrics.expected_calibration_error([0.9] * 10, [False] * 10) == pytest.approx(0.9)
    assert metrics.expected_calibration_error([1.0], [True]) == 0.0  # the top bin includes 1.0
    assert metrics.expected_calibration_error([], []) is None


# --- quote matching: the core of "no evidence, no output" -----------------------------------

PAGE = (
    "3. Termination. Either party may terminate this Lease by giving\n"
    "thirty (30) days prior written notice."
)


@pytest.mark.parametrize(
    "quote",
    [
        "terminate this Lease by giving thirty (30) days prior written notice",  # line break
        "Either   party\tmay terminate",  # odd spacing
        "thirty (30) days",
    ],
)
def test_a_real_quote_matches(quote: str) -> None:
    assert quote_in_text(quote, PAGE)


@pytest.mark.parametrize(
    "quote",
    [
        "terminate this Lease by giving sixty (60) days notice",  # changed number
        "either party may terminate",  # case matters: it must be the document's own letters
        "the tenant may leave at any time",  # invented
        "",
        "   ",
    ],
)
def test_a_changed_or_invented_quote_does_not_match(quote: str) -> None:
    assert not quote_in_text(quote, PAGE)


def test_matching_copes_with_pdf_and_ocr_habits() -> None:
    assert quote_in_text("terminate", "the right to termi-\nnate at will")  # word split at line end
    assert quote_in_text('"Confidential Information"', "the “Confidential Information” means")
    assert quote_in_text("Rs. 5,00,000", "payable: Rs. 5,00,000 only")  # Indian digit grouping
    assert quote_in_text("well-known", "a well-\nknown fact")
    assert quote_in_text("ﬁnal notice", "the final notice")  # ligature, via NFKC
    hindi_page = "कोई भी पक्ष तीस दिन का लिखित नोटिस देकर समझौते को समाप्त कर सकता है।"
    assert quote_in_text("तीस दिन का लिखित नोटिस", hindi_page)
    assert not quote_in_text("साठ दिन का लिखित नोटिस", hindi_page)


def test_normalisation_is_stable() -> None:
    once = normalize_for_match("  “A”  –  b\n c ")
    assert once == '"A" - b c'
    assert normalize_for_match(once) == once


# --- the toy suite end to end -------------------------------------------------------------


def toy_report() -> Report:
    return run_suite(load_suite(SUITES, "toy"), StubSystem(SUITES))


def test_toy_suite_scores_match_the_hand_calculation() -> None:
    values = {m.name: m.value for m in toy_report().metrics}
    assert values["answer_correct"] == 1.0
    assert values["gold_page_in_top_10"] == pytest.approx(6 / 7)  # q6 retrieved the wrong pages
    assert values["citation_exactness"] == pytest.approx(6 / 7)  # q4 paraphrased its quote
    assert values["not_found_accuracy"] == pytest.approx(2 / 3)  # q10 invented a guarantor
    assert values["latency_p95_ms"] == 2500
    assert values["label_precision"] == pytest.approx(0.8)
    assert values["label_recall"] == pytest.approx(0.8)
    assert values["high_severity_recall"] == pytest.approx(0.5)  # the critical indemnity was missed
    assert values["value_accuracy_when_found"] == pytest.approx(0.75)
    assert math.isclose(values["calibration_error_ece"] or 0, 0.26625, abs_tol=1e-9)


def test_toy_suite_names_the_items_behind_each_miss() -> None:
    assert toy_report().failures == {
        "retrieval_miss": ["q6"],
        "quote_not_verbatim": ["q4"],
        "should_have_said_not_found": ["q10"],
        "missed_present": ["nda_toy/uncapped_indemnity"],
        "false_alarm": ["lease_toy/auto_renewal"],
        "wrong_value": ["nda_toy/confidentiality_term"],
    }


def test_status_column_reflects_the_targets() -> None:
    status = {m.name: m.status for m in toy_report().metrics}
    assert status["answer_correct"] == "ok"
    assert status["citation_exactness"] == "FAIL"
    assert status["label_f1"] == "-"  # no target set


def test_a_system_that_skips_a_question_is_an_error_not_a_silent_pass(tmp_path: Path) -> None:
    for name in ("questions", "labels", "pages", "stub_labels"):
        (tmp_path / "t").mkdir(exist_ok=True)
        (tmp_path / "t" / f"{name}.jsonl").write_text(
            (SUITES / "toy" / f"{name}.jsonl").read_text(encoding="utf-8"), encoding="utf-8"
        )
    first_line = (SUITES / "toy" / "stub_answers.jsonl").read_text(encoding="utf-8").splitlines()[0]
    (tmp_path / "t" / "stub_answers.jsonl").write_text(first_line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no answer for: q2"):
        run_suite(load_suite(tmp_path, "t"), StubSystem(tmp_path))


def test_unknown_gold_fields_are_rejected(tmp_path: Path) -> None:
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "questions.jsonl").write_text('{"id": "q", "question": "?", "expectd_answer": "x"}\n')
    for name in ("labels", "pages"):
        (folder / f"{name}.jsonl").write_text("")
    with pytest.raises(ValueError, match="Extra inputs|expected_answer"):
        load_suite(tmp_path, "bad")


def test_report_is_saved_as_json(tmp_path: Path) -> None:
    path = save_report(toy_report(), tmp_path / "runs")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["suite"] == "toy" and data["metrics"]["citation_exactness"] == pytest.approx(6 / 7)
    assert path.name.endswith("_toy.json")


def test_eval_command_prints_the_table(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["eval", "--suites-dir", str(SUITES), "--out-dir", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "citation_exactness" in result.output and "quote_not_verbatim: q4" in result.output


def test_eval_command_fails_clearly_for_a_missing_suite(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["eval", "--suite", "nope", "--suites-dir", str(tmp_path)])
    assert result.exit_code == 1 and "no evaluation suite 'nope'" in result.output
