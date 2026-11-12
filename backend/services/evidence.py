import json
import re
from dataclasses import dataclass

from backend.schemas.response import SourceChunk

DASHES = str.maketrans("‐‑‒–—−", "------")
IDENTIFIER = re.compile(r"(?<![\w-])([a-zA-Z]{2,8})-([0-9]{2,8}[a-zA-Z]?[0-9]{0,3})(?![\w-])")
YEAR = re.compile(r"(?:19|20)[0-9]{2}")
SENTENCE_BREAK = re.compile(r"\n(?:[ \t]*\n)+|(?<=[.!?])\s+(?=[A-Z0-9])")
ABBREVIATION = re.compile(r"(?:\b(?:Dr|Mr|Mrs|Ms|Prof|St|No|Fig|vs)|\b[a-zA-Z])\.$")
MAX_EXCERPTS = 4
MAX_UNITS_PER_PASSAGE = 12


def identifiers(text, *, in_question=False):
    return {
        f"{prefix.lower()}-{number.lower()}"
        for prefix, number in IDENTIFIER.findall(text.translate(DASHES))
        if not in_question or not YEAR.fullmatch(number) or prefix.isupper()
    }


def covers_identifiers(sources, required):
    missing = set(required)
    for source in sources:
        if not missing:
            break
        content_ids = identifiers(source.content)
        file_ids = identifiers(source.source)
        missing -= content_ids
        if len(file_ids) == 1 and not content_ids:
            missing -= file_ids
    return not missing


@dataclass(frozen=True)
class Passage:
    source: SourceChunk
    parts: tuple[tuple[int, int], ...]

    def excerpt(self, first, last):
        return self.source.content[self.parts[first - 1][0]:self.parts[last - 1][1]]


def passage_parts(source):
    text = source.content
    lines = text.splitlines()
    is_table = len(lines) > 1 and all(" | " in line for line in lines)
    separators = re.finditer(r"\n+", text) if is_table else SENTENCE_BREAK.finditer(text)
    parts = []
    start = 0
    for separator in separators:
        end = separator.start()
        if not is_table and separator.group().count("\n") < 2 and ABBREVIATION.search(text[max(start, end - 8):end]):
            continue
        if end > start:
            parts.append((start, end))
        start = separator.end()
        if len(parts) == MAX_UNITS_PER_PASSAGE - 1:
            break
    if start < len(text):
        parts.append((start, len(text)))
    return Passage(source, tuple(parts))


def selected_excerpts(raw, passages):
    try:
        data = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) != {"excerpts"}:
        return None
    picks = data["excerpts"]
    if not isinstance(picks, list) or len(picks) > MAX_EXCERPTS:
        return None

    excerpts = []
    used = set()
    for pick in picks:
        if not isinstance(pick, dict) or set(pick) != {"source_id", "start", "end"}:
            return None
        source_id, start, end = pick["source_id"], pick["start"], pick["end"]
        if any(type(value) is not int for value in (source_id, start, end)):
            return None
        if not 1 <= source_id <= len(passages) or source_id in used:
            return None
        passage = passages[source_id - 1]
        if not 1 <= start <= end <= len(passage.parts):
            return None
        excerpts.append(passage.source.model_copy(update={"content": passage.excerpt(start, end)}))
        used.add(source_id)
    return excerpts
