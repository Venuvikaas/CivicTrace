"""Portable passive report boundary (ADR 024).

Only a strict, escaped HTML subset is parsed; it is never given to an HTML or
resource loader. Native PDF work occurs in a bounded, secret-free child. There
is no WeasyPrint path and no title-only fallback. The supported body charset is
printable ASCII and Latin-1 U+00A1..U+00FF except soft hyphen (no shaping).
Whitespace, including NBSP, is normalized. Unsupported glyphs fail explicitly.
Head/title text is validation-only, never implicitly copied into the body or PDF
metadata. Metadata is constant, irrespective of caller title or source paths.
Inspection accepts only this writer's canonical PDF representation: all streams
must be referenced page text, bounded-inflated with stdlib zlib before decoding,
and match the fixed Courier grammar/visible layout. Comments, orphan streams,
unknown operators, compressed trailing data and noncanonical hidden payload fail.
This generated-artifact profile intentionally rejects rewrites by other producers
or incompatible PyMuPDF serialization versions rather than normalizing them.

Timeout, pipe, input, page, text and PDF limits are portable. Optional POSIX
rlimits add defense; this is NOT a strong Windows kernel/network/memory sandbox.
Deployment still needs container/kernel isolation against native parser exploits.
Fetching is denied by construction: no document-controlled file/network API or
HTML loader is used. No uploaded binary is rendered or embedded.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import unicodedata
from html.entities import html5
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, BinaryIO, TypedDict, cast

RENDERER = "pymupdf-passive-v2"
MAX_HTML_BYTES = 256 * 1024
MAX_TEXT_CHARS = 100_000
MAX_PAGES = 50
MAX_PDF_BYTES = 8 * 1024 * 1024
WORKER_TIMEOUT_SECONDS = 12
MAX_PROTOCOL_INPUT_BYTES = 12 * 1024 * 1024
MAX_PROTOCOL_OUTPUT_BYTES = 12 * 1024 * 1024
MAX_TITLE_CHARS = 1024
MAX_HTML_DEPTH = 32
MAX_HTML_ELEMENTS = 20_000
ERROR_CODES = frozenset(
    {
        "html_invalid",
        "html_too_large",
        "title_invalid",
        "report_empty",
        "report_text_limit",
        "report_page_limit",
        "pdf_too_large",
        "unsupported_glyph_use_printable_latin1",
        "font_unavailable",
        "renderer_unavailable",
        "renderer_failed",
        "renderer_timeout",
        "worker_output_limit",
        "worker_protocol_invalid",
        "pdf_invalid",
        "pdf_unsafe",
        "pdf_text_mismatch",
    }
)
PDF_METADATA = {
    "title": "CivicTrace evidence report",
    "author": "",
    "subject": "",
    "keywords": "",
    "creator": "CivicTrace",
    "producer": RENDERER,
    "creationDate": "",
    "modDate": "",
    "trapped": "",
}


class ReportRenderError(ValueError):
    """Safe stable code only; never include evidence or subprocess diagnostics."""

    def __init__(self, code: str) -> None:
        self.code = code if code in ERROR_CODES else "renderer_failed"
        super().__init__(self.code)


class ReportValidation(TypedDict):
    passive: bool
    metadata_sanitized: bool
    text_projection_sha256: str


class ReportInspection(TypedDict):
    text: str
    metadata: dict[str, str | None]
    pages: int
    attachments: int
    links: int
    images: int
    annotations: int
    validation: ReportValidation


def _controls(text: str) -> bool:
    return any(
        (unicodedata.category(ch) in {"Cc", "Cf", "Cs"} and ch not in "\n\r\t")
        or (ord(ch) & 0xFFFF) in {0xFFFE, 0xFFFF}
        or 0xFDD0 <= ord(ch) <= 0xFDEF
        for ch in text
    )


def _supported_text(text: str) -> None:
    if any(
        not (ch in "\n\r\t\u00a0" or 32 <= ord(ch) <= 126 or 161 <= ord(ch) <= 255)
        or ch == "\u00ad"
        for ch in text
    ):
        raise ReportRenderError("unsupported_glyph_use_printable_latin1")


def _projection(text: str) -> str:
    """Exact non-whitespace sequence: permits wrapping even inside long tokens."""
    return "".join(text.split())


def _projection_hash(text: str) -> str:
    return hashlib.sha256(_projection(text).encode("utf-8")).hexdigest()


_REFERENCE = re.compile(r"&(?:#[0-9]{1,7};|#[xX][0-9a-fA-F]{1,6};|[A-Za-z][A-Za-z0-9]{0,31};)")
_MARKUP = re.compile(
    r"<!doctype html>|</[A-Za-z][A-Za-z0-9]*\s*>|"
    r"<[A-Za-z][A-Za-z0-9]*(?:\s+[A-Za-z][A-Za-z0-9-]*\s*=\s*"
    r"(?:\"[^\"<>&]*\"|'[^'<>&]*'))*\s*/?>",
    re.IGNORECASE,
)
_INLINE = {"strong", "br"}
_BLOCK = {"h1", "h2", "h3", "p", "ul", "ol", "pre", "table"}
_FLOW = _INLINE | _BLOCK
_CHILDREN = {
    "html": {"head", "body"},
    "head": {"meta", "title"},
    "title": set(),
    "body": _FLOW,
    "h1": _INLINE,
    "h2": _INLINE,
    "h3": _INLINE,
    "p": _INLINE,
    "pre": _INLINE,
    "strong": _INLINE,
    "ul": {"li"},
    "ol": {"li"},
    "li": _FLOW,
    "table": {"thead", "tbody", "tr"},
    "thead": {"tr"},
    "tbody": {"tr"},
    "tr": {"th", "td"},
    "th": _FLOW,
    "td": _FLOW,
}
_LINE_TAGS = _BLOCK | {"li", "tr", "thead", "tbody"}


class _PassiveHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []
        self.seen: list[str] = []
        self.doctype = False
        self.elements = 0
        self.parts: list[str] = []
        self.text_chars = 0
        self.head_chars = 0

    def _invalid(self) -> None:
        raise ReportRenderError("html_invalid")

    def handle_decl(self, decl: str) -> None:
        if decl.lower() != "doctype html" or self.doctype or self.seen or self.stack:
            self._invalid()
        self.doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements += 1
        if self.elements > MAX_HTML_ELEMENTS or len(self.stack) >= MAX_HTML_DEPTH:
            self._invalid()
        if tag == "html":
            if self.stack or self.seen or not self.doctype:
                self._invalid()
        elif not self.stack or tag not in _CHILDREN.get(self.stack[-1], set()):
            self._invalid()
        if tag in {"html", "head", "body", "meta", "title"}:
            required_before = {
                "html": [],
                "head": ["html"],
                "meta": ["html", "head"],
                "title": ["html", "head", "meta"],
                "body": ["html", "head", "meta", "title"],
            }
            if self.seen != required_before[tag]:
                self._invalid()
            self.seen.append(tag)
        if tag == "html":
            if attrs and not (
                len(attrs) == 1
                and attrs[0][0] == "lang"
                and re.fullmatch(r"[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*", attrs[0][1] or "")
            ):
                self._invalid()
        elif tag == "meta":
            if len(attrs) != 1 or attrs[0][0] != "charset" or attrs[0][1] != "utf-8":
                self._invalid()
        elif attrs:
            self._invalid()
        if "body" in self.stack:
            if tag in _LINE_TAGS or tag == "br":
                self._append("\n")
            elif tag in {"td", "th"}:
                self._append(" ")
        if tag not in {"meta", "br"}:
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in {"meta", "br"}:
            self._invalid()
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            self._invalid()
        if "body" in self.stack:
            if tag in _LINE_TAGS:
                self._append("\n")
            elif tag in {"td", "th"}:
                self._append(" ")
        self.stack.pop()

    def _append(self, text: str) -> None:
        self.text_chars += len(text)
        if self.text_chars > MAX_TEXT_CHARS:
            raise ReportRenderError("report_text_limit")
        self.parts.append(text)

    def _text(self, text: str) -> None:
        if _controls(text):
            self._invalid()
        current = self.stack[-1] if self.stack else ""
        if current == "title":
            self.head_chars += len(text)
            if self.head_chars > MAX_TITLE_CHARS:
                raise ReportRenderError("title_invalid")
        elif current in {"body", "h1", "h2", "h3", "p", "pre", "strong", "li", "th", "td"}:
            self._append(text)
        elif text.strip():
            self._invalid()

    def handle_data(self, data: str) -> None:
        if "<" in data or ">" in data:
            self._invalid()
        self._text(data)

    def handle_entityref(self, name: str) -> None:
        value = html5.get(name + ";")
        if value is None:
            self._invalid()
        else:
            self._text(value)

    def handle_charref(self, name: str) -> None:
        try:
            value = int(name[1:], 16) if name[:1].lower() == "x" else int(name)
            if value == 0 or value > 0x10FFFF:
                self._invalid()
            self._text(chr(value))
        except (ValueError, OverflowError):
            self._invalid()

    def handle_comment(self, data: str) -> None:
        self._invalid()

    def handle_pi(self, data: str) -> None:
        self._invalid()

    def unknown_decl(self, data: str) -> None:
        self._invalid()


def _parse_html(html: str) -> str:
    if not isinstance(html, str):
        raise ReportRenderError("html_invalid")
    if len(html) > MAX_HTML_BYTES:
        raise ReportRenderError("html_too_large")
    if _controls(html):
        raise ReportRenderError("html_invalid")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ReportRenderError("html_too_large")
    # HTMLParser is intentionally forgiving about malformed tag/attribute syntax.
    # Validate the raw lexemes first, before its callbacks can repair them.
    for match in re.finditer("<", html):
        if _MARKUP.match(html, match.start()) is None:
            raise ReportRenderError("html_invalid")
    # Require complete, known references; HTMLParser otherwise accepts missing
    # semicolons and silently repairs some malformed numeric references.
    for match in re.finditer("&", html):
        reference = _REFERENCE.match(html, match.start())
        if reference is None:
            raise ReportRenderError("html_invalid")
        token = reference.group()[1:-1]
        if not token.startswith("#") and token + ";" not in html5:
            raise ReportRenderError("html_invalid")
    parser = _PassiveHTML()
    try:
        parser.feed(html)
        parser.close()
    except ReportRenderError:
        raise
    except (ValueError, AssertionError):
        raise ReportRenderError("html_invalid") from None
    if parser.stack or parser.seen != ["html", "head", "meta", "title", "body"]:
        raise ReportRenderError("html_invalid")
    text = "".join(parser.parts).strip()
    if not text:
        raise ReportRenderError("report_empty")
    _supported_text(text)
    return text


def html_text(html: str) -> str:
    """Validate passive HTML and return normalized intended body text (one decode)."""
    return " ".join(_parse_html(html).split())


def expected_report_text(html: str) -> str:
    """Exact writer line plan, preserving word boundaries across PDF wrapping."""
    import textwrap

    from civictrace.infrastructure.report_worker import COLUMNS, LINES_PER_PAGE

    lines: list[str] = []
    for paragraph in _parse_html(html).splitlines():
        paragraph = " ".join(paragraph.split())
        if paragraph:
            lines.extend(
                textwrap.wrap(paragraph, COLUMNS, break_long_words=True, break_on_hyphens=False)
            )
        if len(lines) > LINES_PER_PAGE * MAX_PAGES:
            raise ReportRenderError("report_page_limit")
    return "".join(line + "\n" for line in lines)


def _validate_title(title: str) -> None:
    if not isinstance(title, str) or len(title) > MAX_TITLE_CHARS or _controls(title):
        raise ReportRenderError("title_invalid")


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def _json_object(data: bytes) -> dict[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def invalid_constant(value: str) -> None:
        raise ValueError

    try:
        result = json.loads(data, object_pairs_hook=pairs, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ReportRenderError("worker_protocol_invalid") from None
    if not isinstance(result, dict):
        raise ReportRenderError("worker_protocol_invalid")
    return cast(dict[str, Any], result)


def _child_environment() -> dict[str, str]:
    # An allowlist, not a substring-based secret blacklist. No HOME, PATH,
    # proxies, Python config, app credentials, signing/private keys or tokens.
    env = {"LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    if os.name == "nt":
        for name in ("SystemRoot", "WINDIR"):
            if name in os.environ:
                env[name] = os.environ[name]
    return env


def _worker_request(request: dict[str, Any]) -> dict[str, Any]:
    data = _json_bytes(request)
    if len(data) > MAX_PROTOCOL_INPUT_BYTES:
        raise ReportRenderError("worker_protocol_invalid")
    worker = Path(__file__).resolve().with_name("report_worker.py")
    try:
        process = subprocess.Popen(  # noqa: S603 -- fixed executable/isolated absolute worker
            [sys.executable, "-I", str(worker)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=_child_environment(),
            cwd=str(worker.parent),
            shell=False,
            close_fds=True,
        )
    except OSError:
        raise ReportRenderError("renderer_unavailable") from None
    output = bytearray()
    overflow = threading.Event()
    io_failed = threading.Event()

    def kill() -> None:
        try:
            process.kill()
        except OSError:
            pass

    def write_input(pipe: BinaryIO) -> None:
        try:
            pipe.write(data)
            pipe.flush()
        except OSError:
            # A failing child may close stdin before consuming it. Its bounded
            # response/exit status remains authoritative, never the pipe error.
            pass
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    def read_output(pipe: BinaryIO) -> None:
        try:
            while chunk := pipe.read(64 * 1024):
                if len(output) + len(chunk) > MAX_PROTOCOL_OUTPUT_BYTES:
                    overflow.set()
                    kill()
                    return
                output.extend(chunk)
        except OSError:
            io_failed.set()
        finally:
            try:
                pipe.close()
            except OSError:
                io_failed.set()

    assert process.stdin is not None and process.stdout is not None  # noqa: S101
    threads = [
        threading.Thread(target=write_input, args=(process.stdin,), daemon=True),
        threading.Thread(target=read_output, args=(process.stdout,), daemon=True),
    ]
    try:
        for thread in threads:
            thread.start()
        try:
            process.wait(timeout=WORKER_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            kill()
            raise ReportRenderError("renderer_timeout") from None
    finally:
        if process.poll() is None:
            kill()
        process.wait()
        for thread in threads:
            thread.join(timeout=1)
    if overflow.is_set():
        raise ReportRenderError("worker_output_limit")
    if process.returncode or io_failed.is_set() or any(thread.is_alive() for thread in threads):
        raise ReportRenderError("renderer_failed")
    result = _json_object(bytes(output))
    if result.get("ok") is False:
        code = result.get("code")
        if set(result) != {"ok", "code"} or not isinstance(code, str) or code not in ERROR_CODES:
            raise ReportRenderError("worker_protocol_invalid")
        raise ReportRenderError(code)
    if result.get("ok") is not True:
        raise ReportRenderError("worker_protocol_invalid")
    return result


def _inspection(value: object) -> ReportInspection:
    if not isinstance(value, dict) or set(value) != set(ReportInspection.__annotations__):
        raise ReportRenderError("worker_protocol_invalid")
    text = value["text"]
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
        raise ReportRenderError("worker_protocol_invalid")
    _supported_text(text)
    if type(value["pages"]) is not int or not 1 <= value["pages"] <= MAX_PAGES:
        raise ReportRenderError("worker_protocol_invalid")
    for key in ("attachments", "links", "images", "annotations"):
        if type(value[key]) is not int or value[key] != 0:
            raise ReportRenderError("pdf_unsafe")
    metadata = value["metadata"]
    if metadata != {"format": "PDF 1.7", **PDF_METADATA, "encryption": None}:
        raise ReportRenderError("pdf_unsafe")
    if value["validation"] != {
        "passive": True,
        "metadata_sanitized": True,
        "text_projection_sha256": _projection_hash(text),
    }:
        raise ReportRenderError("worker_protocol_invalid")
    return cast(ReportInspection, value)


def _pdf_input(pdf: bytes) -> None:
    if not isinstance(pdf, bytes) or not pdf or not pdf.startswith(b"%PDF-"):
        raise ReportRenderError("pdf_invalid")
    if len(pdf) > MAX_PDF_BYTES:
        raise ReportRenderError("pdf_too_large")


def render_report_pdf(html: str, title: str) -> tuple[bytes, str]:
    """Render the complete passive body in a child; fail closed on any loss."""
    intended = html_text(html)
    _validate_title(title)
    result = _worker_request({"mode": "render", "html": html, "title": title})
    if set(result) != {"ok", "renderer", "pdf", "inspection"} or result["renderer"] != RENDERER:
        raise ReportRenderError("worker_protocol_invalid")
    inspection = _inspection(result["inspection"])
    encoded = result["pdf"]
    if not isinstance(encoded, str) or len(encoded) > ((MAX_PDF_BYTES + 2) // 3) * 4:
        raise ReportRenderError("pdf_too_large")
    try:
        pdf = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ReportRenderError("worker_protocol_invalid") from None
    _pdf_input(pdf)
    if _projection(inspection["text"]) != _projection(intended):
        raise ReportRenderError("pdf_text_mismatch")
    return pdf, RENDERER


def inspect_report_pdf(pdf: bytes) -> ReportInspection:
    """Inspect native PDF in a bounded child for final protected-value scans.

    Returns text, constant metadata, page count, four zero unsafe-extra counts,
    and validation facts/hash. Invalid/unsafe/unbounded PDFs raise safe codes;
    inspection alone cannot establish a match to an unknown intended HTML body.
    """
    _pdf_input(pdf)
    result = _worker_request({"mode": "inspect", "pdf": base64.b64encode(pdf).decode("ascii")})
    if set(result) != {"ok", "inspection"}:
        raise ReportRenderError("worker_protocol_invalid")
    return _inspection(result["inspection"])
