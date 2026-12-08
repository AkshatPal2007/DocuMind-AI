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
CONTINUATION = re.compile(r"\b(?:except|when|unless|if|including|and|or|of|for|the|to|with|that|because)$", re.I)


def evidence_windows(rows, limit=12_000):
    """Keep ranked centers first. Spend spare context on their adjacent chunks."""
    pieces = {}
    for row in rows:
        for part in row["pieces"]:
            key = row["source"], part["position"]
            priority = (part["position"] != row["center_pos"], row["seed_rank"])
            if key not in pieces or priority < pieces[key][0]:
                pieces[key] = priority, row["score"], part

    selected = []
    for (name, pos), (priority, score, part) in sorted(pieces.items(), key=lambda item: item[1][0]):
        size = len(part["content"]) + 1
        if size <= limit:
            selected.append((name, pos, priority, score, part))
            limit -= size

    groups = []
    previous = None
    for name, pos, priority, score, part in sorted(selected):
        text, page = part["content"], part["page"]
        offset = part["offset"]
        adjacent = previous and previous[0] == name and previous[1] + 1 == pos
        splice = None
        sep = ""
        if adjacent:
            prior = previous[2]
            if page == prior["page"] and offset is not None and prior["offset"] is not None:
                overlap = prior["offset"] + len(prior["content"]) - offset
                if 0 <= overlap <= len(text) and prior["content"].endswith(text[:overlap]):
                    splice = overlap
            elif (page is not None and prior["page"] == page - 1
                  and CONTINUATION.search(prior["content"].rstrip())
                  and re.match(r"[a-z]", text)
                  and not re.search(r"\|| {2,}", text.splitlines()[0])
                  and not re.search(r"\|| {2,}", prior["content"].splitlines()[-1])):
                splice, sep = 0, " "
        if splice is None:
            source = SourceChunk(content=text, source=name, score=score, page=page, page_end=page)
            if page is not None:
                source.page_spans.append((0, len(text), page))
            groups.append([priority, source])
        else:
            group = groups[-1]
            group[0] = min(group[0], priority)
            source = group[1]
            start = len(source.content) + len(sep)
            source.content += sep + text[splice:]
            source.score = max(source.score, score)
            source.page_end = page
            if page is not None and len(source.content) > start:
                source.page_spans.append((start, len(source.content), page))
        previous = name, pos, part
    return [source for _, source in sorted(groups, key=lambda group: group[0])]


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
        first, last = passage.parts[start - 1][0], passage.parts[end - 1][1]
        pages = [page for a, b, page in passage.source.page_spans if a < last and b > first]
        excerpt = passage.source.model_copy(update={"content": passage.excerpt(start, end)})
        if pages:
            excerpt.page, excerpt.page_end = pages[0], pages[-1]
        excerpts.append(excerpt)
        used.add(source_id)
    return excerpts
