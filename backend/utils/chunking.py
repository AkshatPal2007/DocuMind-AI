import re

from backend.core.limits import MAX_CHUNK_CHARS

OVERLAP_CHARS = 120
BREAKS = (re.compile(r"\n\s*\n"), re.compile(r"(?<=[.!?])\s+"), re.compile(r"\n"), re.compile(r"\s+"))


def chunk_ranges(text, overlap=OVERLAP_CHARS):
    if not 0 <= overlap < MAX_CHUNK_CHARS // 2:
        raise ValueError("Overlap must be smaller than half a passage.")
    start = 0
    while start < len(text):
        end = min(start + MAX_CHUNK_CHARS, len(text))
        if end < len(text):
            minimum = start + MAX_CHUNK_CHARS // 2
            # Preserve complete rows/lines in tabular extracts.
            tabular = " | " in text[start:end] or "  " in text[start:end]
            patterns = (BREAKS[0], BREAKS[2], BREAKS[1], BREAKS[3]) if tabular else BREAKS
            for pattern in patterns:
                last = next(reversed(list(pattern.finditer(text, minimum, end))), None)
                if last:
                    end = last.end()
                    break
            # Keep a short, clearly marked heading with the paragraph that follows it.
            tail = text[start:end].rstrip()
            heading_at = tail.rfind("\n") + 1
            heading = tail[heading_at:]
            if (heading_at > MAX_CHUNK_CHARS // 2 and len(heading) <= 80
                    and (heading.endswith(":") or heading.isupper())):
                end = start + heading_at
        yield start, end
        if end == len(text):
            return
        start = end - overlap
        if overlap:
            # Start the overlap at a whole word whenever possible.
            boundary = re.search(r"\n" if tabular else r"\s+", text[start:end])
            if boundary:
                start += boundary.end()
            elif tabular:
                start = end
