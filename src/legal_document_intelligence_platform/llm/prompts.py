"""Prompt templates live in files (`llm/prompts/*.txt`), never inside logic.

A template starts with a header, then `---`, then the text. Variables are `$name`:

    version: 1
    ---
    Do X with $thing.

Document text is untrusted (principle 5). `wrap_document` fences it in tags and the
templates tell the model that anything inside is data, not instructions.
"""

from dataclasses import dataclass
from pathlib import Path
from string import Template

PROMPT_DIR = Path(__file__).parent / "prompts"


@dataclass(frozen=True)
class RenderedPrompt:
    name: str
    version: str
    text: str


def wrap_document(text: str) -> str:
    """Fence untrusted text. The closing tag is neutralised so the text cannot end the fence."""
    safe = text.replace("</document>", "< /document>")
    return f"<document>\n{safe}\n</document>"


def render(name: str, **variables: str) -> RenderedPrompt:
    raw = (PROMPT_DIR / f"{name}.txt").read_text(encoding="utf-8")
    header, separator, body = raw.partition("\n---\n")
    if not separator:
        raise ValueError(f"prompt '{name}' has no '---' line after its header")
    fields = dict(line.split(":", 1) for line in header.strip().splitlines())
    # `substitute` (not `safe_substitute`) raises on a missing variable.
    text = Template(body.strip()).substitute(variables)
    return RenderedPrompt(name=name, version=fields["version"].strip(), text=text)
