"""Conservative heading detection for paginated books. No inferred or invented pages."""

from __future__ import annotations

import re

HEADER = re.compile(
    r"^(?:chapter\s+(\d{1,3})|第\s*(\d{1,3})\s*章)(?:\s*[:\uff1a\u2013\u2014-]\s*(.{1,90}))?$",
    re.IGNORECASE,
)
END = re.compile(r"^(?:appendix(?:\s+[a-z0-9])?|附录(?:\s*[A-Z0-9])?)$", re.IGNORECASE)


def sections(pages: list[str]) -> list[tuple[int, int, str]]:
    """Only split when a continuous sequence of distinct headings can be confirmed."""
    found: list[tuple[int, int, str]] = []
    last = len(pages)
    for page, text in enumerate(pages):
        lines = [s.strip() for s in text[:500].splitlines() if s.strip()]
        if lines and lines[0].isdigit():
            lines = lines[1:]
        if not lines:
            continue
        if found and END.fullmatch(lines[0]):
            last = page
            break
        match = HEADER.fullmatch(lines[0])
        if not match:
            continue
        number = int(match[1] or match[2])
        if found and number == found[-1][0]:
            continue
        if number != len(found) + 1:
            raise ValueError("章节编号不连续，请按讲上传")
        title = match[3] or next(iter(lines[1:]), lines[0])
        if not match[3] and len(lines) > 2 and lines[2][0].islower() and len(lines[2]) < 40:
            title += " " + lines[2]
        found.append((number, page, title[:70]))
    if len(found) < 2 or len(found) > 120:
        raise ValueError("无法确认连续的章节标题，请按讲上传")
    return [
        (p, found[i + 1][1] if i + 1 < len(found) else last, t) for i, (_, p, t) in enumerate(found)
    ]
