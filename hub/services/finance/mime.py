"""Turn a Gmail API payload into one normalized line of plain text."""

from __future__ import annotations

import base64
import html
from html.parser import HTMLParser

_BLOCK_TAGS = {"br", "p", "div", "tr", "td", "th", "li", "table", "h1", "h2", "h3", "h4"}
_SKIP_TAGS = {"script", "style", "head", "title"}


def decode_b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    return "".join(parser.parts)


def normalize(text: str) -> str:
    """Collapse all whitespace (incl. NBSP) to single spaces."""
    return " ".join(html.unescape(text).replace("\xa0", " ").split())


def _part_text(part: dict) -> str:
    data = (part.get("body") or {}).get("data")
    if not data:
        return ""
    return decode_b64url(data).decode("utf-8", errors="replace")


def _walk(part: dict):
    yield part
    for child in part.get("parts") or ():
        yield from _walk(child)


def extract_text(payload: dict) -> str:
    """Prefer text/plain; fall back to text/html converted to text. Attachments ignored."""
    plain: list[str] = []
    markup: list[str] = []
    for part in _walk(payload):
        if part.get("filename"):
            continue
        mime = (part.get("mimeType") or "").lower()
        if mime == "text/plain":
            plain.append(_part_text(part))
        elif mime == "text/html":
            markup.append(_part_text(part))
    text = " ".join(plain).strip()
    if not text and markup:
        text = " ".join(html_to_text(m) for m in markup)
    return normalize(text)
