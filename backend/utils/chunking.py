from backend.core.limits import MAX_CHUNK_CHARS

OVERLAP_CHARS = 120


def split_text(text):
    text = text.strip()
    start = 0
    while start < len(text):
        end = min(start + MAX_CHUNK_CHARS, len(text))
        if end < len(text):
            # Prefer a natural break while keeping chunks large enough for context.
            minimum = start + MAX_CHUNK_CHARS // 2
            for separator in ("\n\n", "\n", ". ", " "):
                boundary = text.rfind(separator, minimum, end)
                if boundary >= minimum:
                    end = boundary + len(separator)
                    break
        yield text[start:end].strip()
        if end == len(text):
            break
        start = end - OVERLAP_CHARS
        boundary = text.find(" ", start, end)
        if boundary != -1:
            start = boundary + 1
