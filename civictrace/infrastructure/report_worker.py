"""Fixed isolated worker for report_renderer; native PDF operations stay here.

See report_renderer's docstring for the portable OS isolation limitations.
Only parsed text insertion is used: no HTML loader, fetching, fallback or files.
"""

from __future__ import annotations

import base64
import importlib.util
import os
import re
import sys
import textwrap
import zlib
from pathlib import Path
from typing import Any

MAX_XREFS = 4096
MAX_OBJECT_CHARS = 512 * 1024
MAX_COMPRESSED_STREAM_BYTES = 16 * 1024
MAX_DECOMPRESSED_STREAM_BYTES = 16 * 1024
MAX_AGGREGATE_DECOMPRESSED_BYTES = 512 * 1024
COLUMNS = 80
LINES_PER_PAGE = 52
_TEXT_STREAM = re.compile(
    rb"\nq\nBT\n1 0 0 1 48 ([0-9]{1,3}) Tm\n/cour 10 Tf "
    rb"\[<([0-9a-f]{2,160})>\]TJ\nET\nQ\n"
)
_PASSIVE_NAMES = frozenset(
    {
        "Type",
        "Catalog",
        "Pages",
        "Page",
        "Kids",
        "Count",
        "MediaBox",
        "Rotate",
        "Resources",
        "Parent",
        "Contents",
        "Font",
        "cour",
        "Subtype",
        "Type1",
        "BaseFont",
        "Courier",
        "Encoding",
        "WinAnsiEncoding",
        "Length",
        "Filter",
        "FlateDecode",
        "Title",
        "Author",
        "Subject",
        "Keywords",
        "Creator",
        "Producer",
        "CreationDate",
        "ModDate",
        "Trapped",
    }
)
_PASSIVE_NAME_BYTES = frozenset(name.encode("ascii") for name in _PASSIVE_NAMES)
_INFO_KEYS = {
    "Title",
    "Author",
    "Subject",
    "Keywords",
    "Creator",
    "Producer",
    "CreationDate",
    "ModDate",
    "Trapped",
}
_TYPED_KEYS = {
    "/Catalog": {"Type", "Pages"},
    "/Pages": {"Type", "Count", "Kids", "Parent"},
    "/Page": {"Type", "MediaBox", "Rotate", "Resources", "Parent", "Contents"},
    "/Font": {"Type", "Subtype", "BaseFont", "Encoding"},
}


def _object_shape(document: Any, xref: int, info_xref: int, contract: Any) -> None:
    """Fail closed on unknown metadata/resources, even under otherwise safe names."""
    keys = set(document.xref_get_keys(xref))
    if xref == info_xref:
        valid = bool(keys) and keys <= _INFO_KEYS and not document.xref_is_stream(xref)
    elif document.xref_is_stream(xref):
        valid = bool(keys) and keys <= {"Length", "Filter"}
        if "Filter" in keys:
            valid = valid and document.xref_get_key(xref, "Filter") == ("name", "/FlateDecode")
    else:
        kind, name = document.xref_get_key(xref, "Type")
        if kind == "name":
            valid = name in _TYPED_KEYS and keys <= _TYPED_KEYS[name]
            if name == "/Font":
                valid = valid and all(
                    document.xref_get_key(xref, key) == ("name", value)
                    for key, value in (
                        ("Subtype", "/Type1"),
                        ("BaseFont", "/Courier"),
                        ("Encoding", "/WinAnsiEncoding"),
                    )
                )
        else:
            font_kind, font_ref = document.xref_get_key(xref, "Font")
            valid = (
                keys == {"Font"}
                and font_kind == "dict"
                and re.fullmatch(r"<<\s*/cour\s+[0-9]+ 0 R\s*>>", font_ref) is not None
            )
    if not valid:
        raise contract.ReportRenderError("pdf_unsafe")


def _resource_limits() -> None:
    if os.name != "posix":
        return
    try:
        import resource
    except ImportError:
        return

    limits: Any = resource  # resource's stubs omit POSIX-only members on Windows.
    for name, value in (
        ("RLIMIT_CPU", 8),
        ("RLIMIT_AS", 768 * 1024 * 1024),
        ("RLIMIT_FSIZE", 8 * 1024 * 1024),
        ("RLIMIT_NOFILE", 64),
        ("RLIMIT_CORE", 0),
    ):
        limit = getattr(limits, name, None)
        if limit is not None:
            try:
                _, hard = limits.getrlimit(limit)
                bound = value if hard == limits.RLIM_INFINITY else min(value, hard)
                limits.setrlimit(limit, (bound, bound))
            except (OSError, ValueError):
                pass  # Optional extra defense; portable parent limits still apply.


def _contract() -> Any:
    # -I deliberately excludes the repository/script directory from sys.path.
    # Load only the trusted sibling stdlib-only contract, not application startup.
    path = Path(__file__).resolve().with_name("report_renderer.py")
    spec = importlib.util.spec_from_file_location("_civictrace_report_contract", path)
    if spec is None or spec.loader is None:
        raise RuntimeError
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _native() -> Any:
    if not getattr(sys, "_civictrace_processor", False):
        raise RuntimeError("in_process_parser_forbidden")
    import pymupdf

    return pymupdf


def _classic_xref(pdf: bytes, contract: Any) -> None:
    """Reject compressed/object-stream xrefs and revisions before native open.

    This writer emits one classic table with direct generation-zero objects.
    Native opening must not inflate an attacker-supplied xref/object stream just
    to discover the pages. Later canonical reconstruction also authenticates all
    framing, object bytes, comments and trailer fields against the writer.
    """
    ending = re.search(rb"\nstartxref\n([0-9]{1,9})\n%%EOF\n\Z", pdf)
    if ending is None:
        raise contract.ReportRenderError("pdf_invalid")
    offset = int(ending[1])
    table = re.compile(rb"xref\n0 ([0-9]{1,4})\n").match(pdf, offset)
    if table is None:
        raise contract.ReportRenderError("pdf_unsafe")
    count = int(table[1])
    if not 2 <= count <= MAX_XREFS:
        raise contract.ReportRenderError("pdf_unsafe")
    position = table.end()
    if pdf[position : position + 20] != b"0000000000 65535 f \n":
        raise contract.ReportRenderError("pdf_unsafe")
    previous = 0
    objects: list[tuple[int, int]] = []
    for number in range(1, count):
        entry = pdf[position + number * 20 : position + (number + 1) * 20]
        if re.fullmatch(rb"[0-9]{10} 00000 n \n", entry) is None:
            raise contract.ReportRenderError("pdf_unsafe")
        start = int(entry[:10])
        header = f"{number} 0 obj\n".encode("ascii")
        if not previous < start < offset or not pdf.startswith(header, start):
            raise contract.ReportRenderError("pdf_unsafe")
        objects.append((start, len(header)))
        previous = start
    object_bytes = 0
    for index, (start, header_length) in enumerate(objects):
        end = objects[index + 1][0] if index + 1 < len(objects) else offset
        body = pdf[start + header_length : end]
        if b"\nstream\n" in body:
            dictionary, payload = body.split(b"\nstream\n", 1)
            stream = re.fullmatch(rb"<</Length ([0-9]{1,5})(?:/Filter/FlateDecode)?>>", dictionary)
            if stream is None or not 0 < int(stream[1]) <= MAX_COMPRESSED_STREAM_BYTES:
                raise contract.ReportRenderError("pdf_unsafe")
            if payload[int(stream[1]) :] != b"\nendstream\nendobj\n\n":
                raise contract.ReportRenderError("pdf_unsafe")
        else:
            if not body.endswith(b"\nendobj\n\n"):
                raise contract.ReportRenderError("pdf_unsafe")
            dictionary = body[: -len(b"\nendobj\n\n")]
            if not dictionary.startswith(b"<<") or not dictionary.endswith(b">>"):
                raise contract.ReportRenderError("pdf_unsafe")
        object_bytes += len(dictionary)
        if object_bytes > MAX_OBJECT_CHARS:
            raise contract.ReportRenderError("pdf_unsafe")
        # No /ObjStm, /XRef or escaped equivalents can reach native open,
        # including during repair. Compressed payloads are never name-scanned.
        for name in re.findall(rb"/([^\s/<>\[\](){}%]+)", dictionary):
            decoded = re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), name)
            if decoded not in _PASSIVE_NAME_BYTES:
                raise contract.ReportRenderError("pdf_unsafe")
    trailer = pdf[position + count * 20 : ending.start()]
    # No /Prev, /XRefStm, /Encrypt, indirect trailer values or stream xrefs.
    trailer_match = re.fullmatch(
        rb"\ntrailer\n<</Size ([0-9]{1,4})/Info ([0-9]{1,4}) 0 R/Root ([0-9]{1,4}) 0 R"
        rb"(?:/ID\[<[0-9A-Fa-f]+><[0-9A-Fa-f]+>\])?>>",
        trailer,
    )
    if (
        trailer_match is None
        or int(trailer_match[1]) != count
        or not 0 < int(trailer_match[2]) < count
        or not 0 < int(trailer_match[3]) < count
    ):
        raise contract.ReportRenderError("pdf_unsafe")


def _bounded_stream(document: Any, xref: int, remaining: int, contract: Any) -> bytes:
    """Never use xref_stream/read_contents or an unbounded inflater on input."""
    kind, value = document.xref_get_key(xref, "Length")
    if (
        kind != "int"
        or re.fullmatch(r"[0-9]{1,5}", value) is None
        or not 0 < int(value) <= MAX_COMPRESSED_STREAM_BYTES
    ):
        raise contract.ReportRenderError("pdf_unsafe")
    raw = document.xref_stream_raw(xref)
    if not isinstance(raw, bytes) or len(raw) != int(value):
        raise contract.ReportRenderError("pdf_unsafe")
    limit = min(MAX_DECOMPRESSED_STREAM_BYTES, remaining)
    if limit <= 0:
        raise contract.ReportRenderError("pdf_unsafe")
    if document.xref_get_key(xref, "Filter") == ("null", "null"):
        if len(raw) > limit:
            raise contract.ReportRenderError("pdf_unsafe")
        return raw
    if document.xref_get_key(xref, "Filter") != ("name", "/FlateDecode"):
        raise contract.ReportRenderError("pdf_unsafe")
    try:
        inflater = zlib.decompressobj()
        # One sentinel byte detects overflow without allocating the expanded
        # payload. No unbounded flush(), including on truncated/concatenated data.
        decoded = inflater.decompress(raw, limit + 1)
        if (
            len(decoded) > limit
            or not inflater.eof
            or inflater.unconsumed_tail
            or inflater.unused_data
        ):
            raise contract.ReportRenderError("pdf_unsafe")
    except zlib.error:
        raise contract.ReportRenderError("pdf_unsafe") from None
    return decoded


def _page_streams(
    document: Any, streams: set[int], contract: Any
) -> tuple[list[str], dict[int, bytes]]:
    """Bound raw payloads first; only then decode the complete writer grammar."""
    references = [page.get_contents() for page in document]
    referenced = {xref for contents in references for xref in contents}
    if not referenced or not referenced <= streams:
        raise contract.ReportRenderError("pdf_unsafe")
    decoded: dict[int, bytes] = {}
    total = 0
    for xref in sorted(referenced):
        data = _bounded_stream(document, xref, MAX_AGGREGATE_DECOMPRESSED_BYTES - total, contract)
        total += len(data)
        decoded[xref] = data
    # Bound text before grammar validation, retaining the text-limit failure for
    # oversized reports. Count referenced occurrences, not just deduplicated data.
    glyphs = {
        xref: sum(len(match[1]) // 2 for match in re.finditer(rb"<([0-9a-fA-F]+)>", data))
        for xref, data in decoded.items()
    }
    if sum(glyphs[xref] for contents in references for xref in contents) > contract.MAX_TEXT_CHARS:
        raise contract.ReportRenderError("report_text_limit")
    if referenced != streams:
        raise contract.ReportRenderError("pdf_unsafe")
    lines: list[str] = []
    for index, contents in enumerate(references):
        if not 1 <= len(contents) <= LINES_PER_PAGE or (
            index < len(references) - 1 and len(contents) != LINES_PER_PAGE
        ):
            raise contract.ReportRenderError("pdf_unsafe")
        for number, xref in enumerate(contents):
            match = _TEXT_STREAM.fullmatch(decoded[xref])
            if match is None or int(match[1]) != 782 - number * 14 or len(match[2]) % 2:
                raise contract.ReportRenderError("pdf_unsafe")
            line = bytes.fromhex(match[2].decode("ascii")).decode("latin-1")
            if (
                line != " ".join(line.split())
                or not line
                or any(not (32 <= ord(ch) <= 126 or 161 <= ord(ch) <= 255) for ch in line)
                or "\u00ad" in line
            ):
                raise contract.ReportRenderError("pdf_unsafe")
            lines.append(line)
    return lines, decoded


def _document(lines: list[str], contract: Any, native: Any) -> Any:
    """The single writer used for rendering and canonical inspection replay."""
    document = native.open()
    try:
        for start in range(0, len(lines), LINES_PER_PAGE):
            page = document.new_page(width=595, height=842)
            for number, line in enumerate(lines[start : start + LINES_PER_PAGE]):
                page.insert_text((48, 60 + number * 14), line, fontname="cour", fontsize=10)
        document.set_metadata(contract.PDF_METADATA)
        # Some revisions add a nonstandard catalog /Info dictionary. Setting
        # Info=null can retain the unwanted key, so rebuild the fresh catalog.
        kind, pages_ref = document.xref_get_key(document.pdf_catalog(), "Pages")
        if kind != "xref" or re.fullmatch(r"[0-9]+ 0 R", pages_ref) is None:
            raise contract.ReportRenderError("renderer_failed")
        document.update_object(document.pdf_catalog(), f"<< /Type /Catalog /Pages {pages_ref} >>")
    except BaseException:
        document.close()
        raise
    return document


def _inspect(pdf: bytes, contract: Any, native: Any) -> dict[str, Any]:
    contract._pdf_input(pdf)
    _classic_xref(pdf, contract)
    try:
        document = native.open(stream=pdf, filetype="pdf")
    except Exception:
        raise contract.ReportRenderError("pdf_invalid") from None
    with document:
        if not document.is_pdf or document.is_repaired or document.is_encrypted:
            raise contract.ReportRenderError("pdf_invalid")
        if not 1 <= document.page_count <= contract.MAX_PAGES:
            raise contract.ReportRenderError("report_page_limit")
        if document.xref_length() > MAX_XREFS:
            raise contract.ReportRenderError("pdf_unsafe")
        if set(document.xref_get_keys(document.pdf_catalog())) != {"Type", "Pages"}:
            raise contract.ReportRenderError("pdf_unsafe")
        if set(document.xref_get_keys(-1)) - {"Size", "Root", "Info", "ID"}:
            raise contract.ReportRenderError("pdf_unsafe")
        info_type, info_ref = document.xref_get_key(-1, "Info")
        if info_type != "xref":
            raise contract.ReportRenderError("pdf_unsafe")
        info_xref = int(info_ref.split()[0])
        # Inspect even unreferenced objects. PDF names can use #xx escapes;
        # decoded forbidden action/resource names must not bypass this check.
        object_chars = 0
        streams: set[int] = set()
        for xref in range(1, document.xref_length()):
            obj = document.xref_object(xref, compressed=False)
            object_chars += len(obj)
            if object_chars > MAX_OBJECT_CHARS or not obj.lstrip().startswith("<<"):
                raise contract.ReportRenderError("pdf_unsafe")
            _object_shape(document, xref, info_xref, contract)
            if document.xref_is_stream(xref):
                streams.add(xref)
            names = re.findall(r"/([^\s/<>\[\](){}%]+)", obj)
            for name in names:
                decoded_name = re.sub(r"#([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), name)
                if decoded_name not in _PASSIVE_NAMES:
                    raise contract.ReportRenderError("pdf_unsafe")
        metadata = document.metadata
        if metadata != {"format": "PDF 1.7", **contract.PDF_METADATA, "encryption": None}:
            raise contract.ReportRenderError("pdf_unsafe")
        lines, decoded = _page_streams(document, streams, contract)
        # Byte equality to the replayed writer closes hidden payload channels in
        # unused dictionaries, duplicate keys, raw comments, metadata, framing,
        # page geometry, font/resources, alternate compression and trailer IDs.
        with _document(lines, contract, native) as replay:
            canonical = replay.tobytes(garbage=4, deflate=True, no_new_id=True)
        if pdf != canonical:
            raise contract.ReportRenderError("pdf_unsafe")
        # Native extraction sees only already bounded/validated UNCOMPRESSED
        # streams. It never receives hostile compressed payloads to inflate.
        for xref, data in decoded.items():
            document.update_stream(xref, data, compress=False)
            if document.xref_get_key(xref, "Filter") != ("null", "null"):
                raise contract.ReportRenderError("pdf_unsafe")
        attachments = document.embfile_count()
        links = images = annotations = 0
        parts: list[str] = []
        total = 0
        for page in document:
            links += len(page.get_links())
            images += len(page.get_image_info())  # Includes inline images, unlike get_images().
            annotations += int(page.first_annot is not None) + int(page.first_widget is not None)
            if attachments or links or images or annotations:
                raise contract.ReportRenderError("pdf_unsafe")
            text = page.get_text("text", sort=False)
            total += len(text)
            if total > contract.MAX_TEXT_CHARS:
                raise contract.ReportRenderError("report_text_limit")
            contract._supported_text(text)
            parts.append(text)
        text = "".join(parts)
        if not text.strip():
            raise contract.ReportRenderError("pdf_text_mismatch")
        if contract._projection(text) != contract._projection("\n".join(lines)):
            raise contract.ReportRenderError("pdf_text_mismatch")
        result = {
            "text": text,
            "metadata": metadata,
            "pages": document.page_count,
            "attachments": attachments,
            "links": links,
            "images": images,
            "annotations": annotations,
            "validation": {
                "passive": True,
                "metadata_sanitized": True,
                "text_projection_sha256": contract._projection_hash(text),
            },
        }
        contract._inspection(result)
        return result


def _render(html: str, title: str, contract: Any, native: Any) -> dict[str, Any]:
    text = contract._parse_html(html)
    contract._validate_title(title)
    lines: list[str] = []
    for paragraph in text.splitlines():
        # NBSP/tabs and runs of whitespace become visible word boundaries.
        paragraph = " ".join(paragraph.split())
        if paragraph:
            lines.extend(
                textwrap.wrap(paragraph, COLUMNS, break_long_words=True, break_on_hyphens=False)
            )
        if len(lines) > LINES_PER_PAGE * contract.MAX_PAGES:
            raise contract.ReportRenderError("report_page_limit")
    try:
        font = native.Font("cour")
        if any(not font.has_glyph(ord(ch)) for ch in set(text) if not ch.isspace()):
            raise contract.ReportRenderError("font_unavailable")
    except contract.ReportRenderError:
        raise
    except Exception:
        raise contract.ReportRenderError("font_unavailable") from None
    with _document(lines, contract, native) as document:
        pdf = document.tobytes(garbage=4, deflate=True, no_new_id=True)
    contract._pdf_input(pdf)
    inspection = _inspect(pdf, contract, native)
    if contract._projection(text) != contract._projection(inspection["text"]):
        raise contract.ReportRenderError("pdf_text_mismatch")
    return {
        "ok": True,
        "renderer": contract.RENDERER,
        "pdf": base64.b64encode(pdf).decode("ascii"),
        "inspection": inspection,
    }


def _dispatch(request: dict[str, Any], contract: Any, native: Any) -> dict[str, Any]:
    if request.get("mode") == "render" and set(request) == {"mode", "html", "title"}:
        return _render(request["html"], request["title"], contract, native)
    if request.get("mode") == "inspect" and set(request) == {"mode", "pdf"}:
        encoded = request["pdf"]
        if not isinstance(encoded, str) or len(encoded) > ((contract.MAX_PDF_BYTES + 2) // 3) * 4:
            raise contract.ReportRenderError("pdf_too_large")
        try:
            pdf = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise contract.ReportRenderError("worker_protocol_invalid") from None
        return {"ok": True, "inspection": _inspect(pdf, contract, native)}
    raise contract.ReportRenderError("worker_protocol_invalid")


def main() -> None:
    sys.dont_write_bytecode = True
    _resource_limits()
    contract = _contract()
    try:
        data = sys.stdin.buffer.read(contract.MAX_PROTOCOL_INPUT_BYTES + 1)
        if len(data) > contract.MAX_PROTOCOL_INPUT_BYTES:
            raise contract.ReportRenderError("worker_protocol_invalid")
        request = contract._json_object(data)
        try:
            native = _native()
        except (ImportError, OSError):
            raise contract.ReportRenderError("renderer_unavailable") from None
        # MuPDF diagnostics may contain private document data: never forward them.
        native.TOOLS.mupdf_display_errors(False)
        native.TOOLS.mupdf_display_warnings(False)
        result = _dispatch(request, contract, native)
        output = contract._json_bytes(result)
        if len(output) > contract.MAX_PROTOCOL_OUTPUT_BYTES:
            raise contract.ReportRenderError("worker_output_limit")
    except contract.ReportRenderError as error:
        output = contract._json_bytes({"ok": False, "code": error.code})
    except Exception:
        output = contract._json_bytes({"ok": False, "code": "renderer_failed"})
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
