"""File formats for an evaluation suite (a folder of JSON-lines files), and the system's answers.

    questions.jsonl  what we ask, and the expected answer (null = unanswerable)
    labels.jsonl     what a lawyer says each document contains (clause present? value? severity)
    pages.jsonl      the text of each page, so quotes can be checked
Gold files are written by people; the system's own output uses the models below.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from legal_document_intelligence_platform.core.config import Severity


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(Strict):
    id: str
    question: str
    expected_answer: str | None  # None: the documents do not contain the answer
    doc: str | None = None
    page: int | None = None  # the page that holds the answer, for retrieval scoring


class Label(Strict):
    doc: str
    item: str  # a playbook item id, such as "termination_notice"
    present: bool
    value: str | None = None
    severity: Severity


class PageText(Strict):
    doc: str
    page: int
    text: str


class Citation(Strict):
    doc: str
    page: int
    quote: str


class PageRef(Strict):
    doc: str
    page: int


class SystemAnswer(Strict):
    question_id: str
    answer: str | None
    not_found: bool = False
    citations: list[Citation] = Field(default_factory=list)
    retrieved: list[PageRef] = Field(default_factory=list)  # best first
    latency_ms: int = 0


class SystemLabel(Strict):
    doc: str
    item: str
    present: bool
    value: str | None = None
    confidence: float = Field(ge=0, le=1)


class Suite(Strict):
    name: str
    questions: list[Question]
    labels: list[Label]
    pages: list[PageText]


class System:
    """What a suite needs from the thing being tested. The real pipeline implements this in
    Phase 1/2; `StubSystem` replays recorded answers so the harness itself can be tested."""

    def answer(self, suite: Suite) -> list[SystemAnswer]:
        raise NotImplementedError

    def label(self, suite: Suite) -> list[SystemLabel]:
        raise NotImplementedError


def read_jsonl[ModelT: BaseModel](path: Path, model: type[ModelT]) -> list[ModelT]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [model.model_validate_json(line) for line in lines if line.strip()]


def load_suite(suites_dir: Path, name: str) -> Suite:
    folder = suites_dir / name
    if not folder.is_dir():
        raise FileNotFoundError(f"no evaluation suite '{name}' in {suites_dir}")
    return Suite(
        name=name,
        questions=read_jsonl(folder / "questions.jsonl", Question),
        labels=read_jsonl(folder / "labels.jsonl", Label),
        pages=read_jsonl(folder / "pages.jsonl", PageText),
    )


class StubSystem(System):
    """Replays `stub_answers.jsonl` and `stub_labels.jsonl` from the suite folder."""

    def __init__(self, suites_dir: Path) -> None:
        self._dir = suites_dir

    def answer(self, suite: Suite) -> list[SystemAnswer]:
        return read_jsonl(self._dir / suite.name / "stub_answers.jsonl", SystemAnswer)

    def label(self, suite: Suite) -> list[SystemLabel]:
        return read_jsonl(self._dir / suite.name / "stub_labels.jsonl", SystemLabel)
