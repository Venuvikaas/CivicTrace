"""ADR 024 passive rendering, native artifact and bounded-process regressions.

All evidence is synthetic/in-memory. URI tests never make network requests.
"""

from __future__ import annotations

import base64
import builtins
import html
import json
import subprocess
import sys
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pymupdf
import pytest

from civictrace.infrastructure import report_renderer as renderer
from civictrace.infrastructure import report_worker as worker
from civictrace.infrastructure.report_renderer import (
    ReportRenderError,
    html_text,
    inspect_report_pdf,
    render_report_pdf,
)

native: Any = pymupdf  # The installed native library exposes partially typed constructors.


def document(body: str, title: str = "Head-only title") -> str:
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title></head><body>{body}</body></html>"
    )


def compact(text: str) -> str:
    return "".join(text.split())


@pytest.fixture(scope="module")
def complete_report() -> tuple[str, bytes]:
    paragraphs = [
        f"<p>Record {number:04d}: evidence [REDACTED]; amount (1200) and C:\\literal\\record.</p>"
        for number in range(360)
    ]
    source = document("<h1>Complete evidence report</h1>" + "".join(paragraphs))
    pdf, name = render_report_pdf(source, "Head-only title")
    assert name == "pymupdf-passive-v2"
    return source, pdf


def test_complete_multipage_native_text_and_redaction(complete_report: tuple[str, bytes]) -> None:
    source, pdf = complete_report
    inspection = inspect_report_pdf(pdf)
    assert 1 < inspection["pages"] <= 50
    assert compact(inspection["text"]) == compact(html_text(source))
    assert inspection["text"].count("[REDACTED]") == 360
    assert "Record 0000:" in inspection["text"] and "Record 0359:" in inspection["text"]
    assert "C:\\literal\\record" in inspection["text"]
    assert "Head-only title" not in inspection["text"]
    assert inspection["metadata"] == {
        "format": "PDF 1.7",
        **renderer.PDF_METADATA,
        "encryption": None,
    }
    assert all(inspection[key] == 0 for key in ("attachments", "links", "images", "annotations"))
    assert inspection["validation"]["passive"] is True
    with native.open(stream=pdf, filetype="pdf") as opened:
        assert opened.embfile_count() == 0
        assert all(page.get_fonts() and not page.get_images() for page in opened)
        assert all(not page.get_links() and page.first_annot is None for page in opened)
        assert opened.get_xml_metadata() == ""
        assert set(opened.xref_get_keys(opened.pdf_catalog())) == {"Type", "Pages"}


def test_render_and_final_inspection_agree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = renderer._worker_request
    returned: list[renderer.ReportInspection] = []

    def capture(request: dict[str, Any]) -> dict[str, Any]:
        response = original(request)
        returned.append(response["inspection"])
        return response

    monkeypatch.setattr(renderer, "_worker_request", capture)
    source = document("<h1>Title in body</h1><p>Only body becomes native text.</p>")
    pdf, _ = render_report_pdf(source, "Private path C:\\not-pdf-metadata")
    assert inspect_report_pdf(pdf) == returned[0]
    assert "Private path" not in json.dumps(returned[0])


def test_passive_structure_and_one_decode_only() -> None:
    payload = '<script>alert("x")</script> &lt;img src=file:///private&gt;'
    source = document(
        "<h1>Evidence</h1><h2>Coverage</h2><h3>Scope</h3>"
        f"<p>{html.escape(payload)}</p><p>ab<strong>cd</strong>ef<br>next</p>"
        "<ul><li>First</li><li><p>Second</p><ol><li>Nested</li></ol></li></ul>"
        "<pre>one\n  two\tthree</pre>"
        "<table><thead><tr><th>Field</th><th>Value</th></tr></thead>"
        "<tbody><tr><td>Amount</td><td>1200</td></tr></tbody></table>"
    )
    intended = html_text(source)
    assert payload in intended
    assert "abcdef next" in intended
    assert "Field Value Amount 1200" in intended
    pdf, _ = render_report_pdf(source, "Unused title")
    assert compact(inspect_report_pdf(pdf)["text"]) == compact(intended)


@pytest.mark.parametrize(
    "literal",
    [
        "file:///C:/private/signing-key.pem",
        "http://example.invalid/private?token=not-real",
        "https://127.0.0.1:9/no-request",
        "javascript:alert(1)",
        "\\\\host.invalid\\share\\private",
        "data:text/html,<script>not-markup</script>",
    ],
)
def test_literal_uris_remain_native_text_without_fetching(literal: str) -> None:
    source = document(f"<p>{html.escape(literal)}</p>")
    pdf, _ = render_report_pdf(source, "Report")
    result = inspect_report_pdf(pdf)
    assert compact(result["text"]) == compact(literal)
    assert result["links"] == result["attachments"] == 0


@pytest.mark.parametrize(
    "body",
    [
        "<script>alert(1)</script>",
        "<style>p{color:red}</style>",
        '<img src="file:///private">',
        '<iframe src="https://example.invalid"></iframe>',
        "<svg><script>bad</script></svg>",
        "<math>bad</math>",
        "<object></object>",
        "<div>unknown</div>",
        '<a href="http://example.invalid">link</a>',
        '<p onclick="alert(1)">event</p>',
        '<p ONLOAD="bad">event</p>',
        '<p style="background:url(file:///private)">css</p>',
        '<table background="http://example.invalid"><tr><td>x</td></tr></table>',
        '<p href="file:///private">resource</p>',
        '<p src="https://example.invalid">x</p>',
        '<p xmlns="http://example.invalid">namespace</p>',
        '<p class="x">attribute</p>',
        '<p title="http://example.invalid">attribute</p>',
        '<p data-x="private">attribute</p>',
        '<p id="x" id="y">duplicates</p>',
        "<p><h1>bad nesting</h1></p>",
        "<ul><p>bad list</p></ul>",
        "<table><td>bad cell</td></table>",
        "<p><strong>crossed</p></strong>",
        "<p>unclosed",
        "<p>extra</p></p>",
        "<p>forgiving end</p nonsense>",
        "<p / >bad",
        "<p a=unquoted>bad</p>",
        "<p>raw < incomplete</p>",
        "<p>raw > angle</p>",
        "<p/>self closing",
        "<!-- hidden private text --><p>x</p>",
        "<?instruction secret?><p>x</p>",
        "<![CDATA[secret]]><p>x</p>",
        "<!ENTITY external SYSTEM 'file:///private'><p>x</p>",
        "<p>&unknown;</p>",
        "<p>&amp missing-semicolon</p>",
        "<p>&#60</p>",
        "<p>&#x110000;</p>",
        "<p>&#0;</p>",
        "<p>&#xD800;</p>",
        "<p>&#x202E;</p>",
        "<p>&#x7f;</p>",
        "<p>&#x85;</p>",
        "<p>&#x1b;</p>",
        "<p>\x00</p>",
        "<p>\x0b</p>",
        "<p>\u200b</p>",
        "<p>\u00ad</p>",
        "<p>\ud800</p>",
    ],
)
def test_reject_active_malformed_references_and_controls(body: str) -> None:
    with pytest.raises(ReportRenderError, match="^html_invalid$"):
        html_text(document(body))


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.replace("<!DOCTYPE html>", "<!DOCTYPE svg>"),
        lambda s: s.replace("<!DOCTYPE html>", '<!DOCTYPE html SYSTEM "file:///private">'),
        lambda s: s.replace("<!DOCTYPE html>", '<!DOCTYPE html [<!ENTITY x "secret">]>'),
        lambda s: s.replace("<!DOCTYPE html>", "<!DOCTYPE html><!DOCTYPE html>"),
        lambda s: s.replace("<!DOCTYPE html>", ""),
        lambda s: s.replace('<meta charset="utf-8">', '<meta http-equiv="refresh" content="0">'),
        lambda s: s.replace('<meta charset="utf-8">', '<meta charset="utf-8" src="file:///x">'),
        lambda s: s.replace('<meta charset="utf-8">', '<meta charset="latin-1">'),
        lambda s: s.replace('<html lang="en">', '<html lang="en" style="bad">'),
        lambda s: s.replace("</head>", "<base href='file:///private'></head>"),
        lambda s: s + "outside-body",
        lambda s: s.replace("</title>", "<strong>bad</strong></title>"),
    ],
)
def test_reject_document_and_head_mutations(change: Callable[[str], str]) -> None:
    with pytest.raises(ReportRenderError):
        html_text(change(document("<p>report</p>")))


def test_long_tokens_pdf_delimiters_and_supported_charset() -> None:
    supported = "".join(chr(n) for n in range(32, 256) if n <= 126 or (n >= 161 and n != 173))
    literal = supported + " " + "prefix(" + "X" * 1700 + ")\\suffix [REDACTED]"
    source = document("<p>" + html.escape(literal) + "</p>")
    pdf, _ = render_report_pdf(source, "Title")
    assert compact(inspect_report_pdf(pdf)["text"]) == compact(literal)


@pytest.mark.parametrize("glyph", ["\u20ac", "\u2014", "\u0301", "\u0ba4", "\u0627", "\U0001f600"])
def test_unsupported_glyph_or_shaping_fails_actionably(glyph: str) -> None:
    with pytest.raises(ReportRenderError, match="^unsupported_glyph_use_printable_latin1$"):
        render_report_pdf(document("<p>" + glyph + "</p>"), "Title")


def test_nbsp_entities_and_head_title_are_not_reparsed() -> None:
    source = document(
        "<p>&#60;script&#62; &amp;lt;script&amp;gt; A&nbsp;B &#233;</p>", "\u2014 head"
    )
    assert html_text(source) == "<script> &lt;script&gt; A B \u00e9"
    pdf, _ = render_report_pdf(source, "\u2014 metadata never copied")
    assert compact(inspect_report_pdf(pdf)["text"]) == compact(html_text(source))


def test_bounds_before_child(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(request: dict[str, Any]) -> dict[str, Any]:
        pytest.fail("invalid input launched a child")

    monkeypatch.setattr(renderer, "_worker_request", forbidden)
    checks: list[tuple[Callable[[], object], str]] = [
        (lambda: render_report_pdf("x" * (256 * 1024 + 1), "T"), "html_too_large"),
        (lambda: html_text(document("<p>" + "x" * 100_001 + "</p>")), "report_text_limit"),
        (lambda: html_text(document("<p>\u00e9</p>" * 30_000)), "html_too_large"),
        (lambda: render_report_pdf(document("<p>x</p>"), "x" * 1025), "title_invalid"),
        (lambda: render_report_pdf(document("<p>x</p>"), "private\x00"), "title_invalid"),
        (lambda: html_text(document("<p></p>")), "report_empty"),
        (lambda: inspect_report_pdf(b"%PDF-" + b"x" * (8 * 1024 * 1024)), "pdf_too_large"),
        (lambda: inspect_report_pdf(b"not a pdf"), "pdf_invalid"),
    ]
    for call, code in checks:
        with pytest.raises(ReportRenderError, match=f"^{code}$"):
            call()


def test_page_limit_is_not_truncation() -> None:
    source = document("<p>x</p>" * (worker.LINES_PER_PAGE * renderer.MAX_PAGES + 1))
    with pytest.raises(ReportRenderError, match="^report_page_limit$"):
        render_report_pdf(source, "T")


def test_deep_html_is_rejected() -> None:
    with pytest.raises(ReportRenderError, match="^html_invalid$"):
        html_text(document("<strong>" * 40 + "text" + "</strong>" * 40))


def substitute_child(monkeypatch: pytest.MonkeyPatch, code: str) -> list[subprocess.Popen[bytes]]:
    original = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []

    def launch(args: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        entry = Path(worker.__file__).resolve().with_name("processor_worker.py")
        assert args == [sys.executable, "-I", "-B", str(entry), "--unsafe-synthetic"]
        assert kwargs["shell"] is False and kwargs["stderr"] == subprocess.PIPE
        assert kwargs["close_fds"] is True
        assert set(kwargs["env"]) <= {"LANG", "LC_ALL", "SystemRoot", "WINDIR"}
        program = code.replace(repr(str(Path(worker.__file__).resolve())), repr(str(entry)))
        program = f"import sys; sys.argv=[{str(entry)!r}, '--unsafe-synthetic']; " + program
        process = original([sys.executable, "-I", "-c", program], **kwargs)  # noqa: S603
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    return processes


def test_fixed_child_and_scrubbed_private_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "CIVICTRACE_EXPORT_PRIVATE_KEY",
        "DB_PASSWORD",
        "HTTP_PROXY",
        "PYTHONPATH",
        "HOME",
    ):
        monkeypatch.setenv(name, "private-evidence-not-in-worker")
    processes = substitute_child(
        monkeypatch,
        "import os,sys,json; request=json.loads(sys.stdin.buffer.read()); "
        "assert not any('private-evidence' in v for v in os.environ.values()); "
        "print(json.dumps({'protocol':request['protocol'],'operation':request['operation'],"
        "'binding':request['binding'],'status':'ok','code':'',"
        "'payload':{'ok':False,'code':'renderer_unavailable'}}))",
    )
    with pytest.raises(ReportRenderError, match="^renderer_unavailable$") as caught:
        render_report_pdf(document("<p>synthetic</p>"), "T")
    assert str(caught.value) == caught.value.code
    assert len(processes) == 1 and processes[0].poll() is not None


@pytest.mark.parametrize("mode", ["render", "inspect"])
@pytest.mark.parametrize("failure", ["crash", "timeout", "output", "protocol", "private_error"])
def test_child_failures_are_bounded_safe_and_reaped(
    monkeypatch: pytest.MonkeyPatch, mode: str, failure: str, complete_report: tuple[str, bytes]
) -> None:
    code, expected = {
        "crash": ("import os; os._exit(37)", "renderer_failed"),
        "timeout": ("import time; time.sleep(60)", "renderer_timeout"),
        "output": (
            "import sys; sys.stdout.buffer.write(b'private-evidence'*100000); sys.stdout.flush()",
            "worker_output_limit",
        ),
        "protocol": ("print('private evidence is not JSON')", "worker_protocol_invalid"),
        "private_error": (
            'print(\'{"ok":false,"code":"private-evidence"}\')',
            "worker_protocol_invalid",
        ),
    }[failure]
    processes = substitute_child(monkeypatch, code)
    monkeypatch.setattr(renderer, "WORKER_TIMEOUT_SECONDS", 0.25 if failure == "timeout" else 3)
    monkeypatch.setattr(renderer, "MAX_PROTOCOL_OUTPUT_BYTES", 1024)
    started = time.monotonic()
    with pytest.raises(ReportRenderError) as caught:
        if mode == "render":
            render_report_pdf(document("<p>private evidence</p>"), "T")
        else:
            inspect_report_pdf(complete_report[1])
    assert caught.value.code == expected and str(caught.value) == expected
    assert time.monotonic() - started < 5
    assert all(process.poll() is not None for process in processes)


def test_unavailable_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise OSError("private paths or signing keys must not appear")

    monkeypatch.setattr(subprocess, "Popen", unavailable)
    with pytest.raises(ReportRenderError, match="^renderer_unavailable$"):
        render_report_pdf(document("<p>report</p>"), "T")


def test_missing_native_library_in_actual_child(monkeypatch: pytest.MonkeyPatch) -> None:
    path = str(Path(worker.__file__).resolve())
    code = (
        "import builtins,runpy; original=builtins.__import__; "
        'exec("def blocked(name,*a,**kw):\\n'
        " if name == 'pymupdf': raise ImportError('private path')\\n"
        ' return original(name,*a,**kw)"); '
        f"builtins.__import__=blocked; runpy.run_path({path!r},run_name='__main__')"
    )
    substitute_child(monkeypatch, code)
    with pytest.raises(ReportRenderError, match="^renderer_unavailable$"):
        render_report_pdf(document("<p>report</p>"), "T")


def test_font_unavailable_in_actual_child(monkeypatch: pytest.MonkeyPatch) -> None:
    path = str(Path(worker.__file__).resolve())
    code = (
        "import pymupdf,runpy; "
        "exec(\"def broken(*a,**kw): raise RuntimeError('private evidence')\"); "
        f"pymupdf.Font=broken; runpy.run_path({path!r},run_name='__main__')"
    )
    substitute_child(monkeypatch, code)
    with pytest.raises(ReportRenderError, match="^font_unavailable$"):
        render_report_pdf(document("<p>report</p>"), "T")


def test_worker_text_loss_blocks_artifact(monkeypatch: pytest.MonkeyPatch) -> None:
    path = str(Path(worker.__file__).resolve())
    code = (
        "import pymupdf,runpy; pymupdf.Page.get_text=lambda *a,**kw: 'title-only fallback'; "
        f"runpy.run_path({path!r},run_name='__main__')"
    )
    substitute_child(monkeypatch, code)
    with pytest.raises(ReportRenderError, match="^pdf_text_mismatch$"):
        render_report_pdf(document("<p>This must never disappear.</p>"), "T")


@pytest.mark.parametrize(
    "extra",
    ["attachment", "link", "annotation", "image", "script", "metadata", "xml", "unknown", "inline"],
)
def test_hostile_pdf_extras_fail_in_child(extra: str, complete_report: tuple[str, bytes]) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        page = pdf[0]
        if extra == "attachment":
            pdf.embfile_add("private.txt", b"private evidence")
        elif extra == "link":
            page.insert_link(
                {
                    "kind": native.LINK_URI,
                    "from": native.Rect(1, 1, 20, 20),
                    "uri": "file:///private",
                }
            )
        elif extra == "annotation":
            page.add_text_annot((20, 20), "private evidence")
        elif extra == "image":
            pixmap = native.Pixmap(native.csRGB, native.IRect(0, 0, 2, 2), False)
            page.insert_image(native.Rect(1, 1, 20, 20), pixmap=pixmap)
        elif extra == "script":
            xref = pdf.get_new_xref()
            pdf.update_object(xref, "<< /S /JavaScript /JS (private evidence) >>")
            pdf.xref_set_key(pdf.pdf_catalog(), "OpenAction", f"{xref} 0 R")
        elif extra == "metadata":
            pdf.set_metadata({**renderer.PDF_METADATA, "author": "private path"})
        elif extra == "xml":
            pdf.set_xml_metadata("<private>evidence</private>")
        elif extra == "unknown":
            info = int(pdf.xref_get_key(-1, "Info")[1].split()[0])
            pdf.xref_set_key(info, "PrivatePath", "(private evidence)")
        else:
            xref = pdf.get_new_xref()
            pdf.update_object(xref, "<<>>")
            pdf.update_stream(
                xref, b"q 2 0 0 2 1 1 cm BI /W 1 /H 1 /CS /RGB /BPC 8 ID \x00\x00\x00 EI Q"
            )
            contents = " ".join(f"{ref} 0 R" for ref in [*page.get_contents(), xref])
            pdf.xref_set_key(page.xref, "Contents", f"[ {contents} ]")
        hostile = pdf.tobytes()
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        inspect_report_pdf(hostile)


def test_hostile_inspection_limits_and_corruption(complete_report: tuple[str, bytes]) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        while pdf.page_count <= renderer.MAX_PAGES:
            pdf.new_page()
        too_many = pdf.tobytes()
    with pytest.raises(ReportRenderError, match="^report_page_limit$"):
        inspect_report_pdf(too_many)
    with pytest.raises(ReportRenderError, match="^pdf_invalid$"):
        inspect_report_pdf(b"%PDF-1.7\nprivate garbage\n%%EOF")


def test_extracted_pdf_text_limit(complete_report: tuple[str, bytes]) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        pdf.select([0])
        page = pdf[0]
        text = "\n".join(["Z" * 80] * worker.LINES_PER_PAGE)
        for _ in range(25):
            page.insert_text((48, 60), text, fontname="cour", fontsize=10)
        oversized = pdf.tobytes()
    with pytest.raises(ReportRenderError, match="^report_text_limit$"):
        inspect_report_pdf(oversized)


def test_deterministic_complete_bytes() -> None:
    source = document("<h1>Repeated build</h1><p>Same complete native report [REDACTED].</p>")
    first, _ = render_report_pdf(source, "First ignored metadata title")
    second, _ = render_report_pdf(source, "Second ignored metadata title")
    assert first == second


def test_worker_pdf_output_byte_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    path = str(Path(worker.__file__).resolve())
    code = (
        "import pymupdf,runpy; "
        "pymupdf.Document.tobytes=lambda *a,**kw: b'%PDF-'+b'x'*(8*1024*1024); "
        f"runpy.run_path({path!r},run_name='__main__')"
    )
    substitute_child(monkeypatch, code)
    with pytest.raises(ReportRenderError, match="^pdf_too_large$"):
        render_report_pdf(document("<p>Bound complete PDF bytes.</p>"), "T")


def test_native_pdf_code_is_not_loaded_in_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    original = builtins.__import__

    def guard(name: str, *args: Any, **kwargs: Any) -> Any:
        assert name not in {"pymupdf", "fitz", "weasyprint"}
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    pdf, _ = render_report_pdf(document("<p>child only native processing</p>"), "T")
    assert "child only" in inspect_report_pdf(pdf)["text"]


def test_parent_rejects_forged_inspection(
    complete_report: tuple[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    inspection = inspect_report_pdf(complete_report[1])

    def forged(request: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "renderer": renderer.RENDERER,
            "pdf": base64.b64encode(complete_report[1]).decode(),
            "inspection": inspection,
        }

    monkeypatch.setattr(renderer, "_worker_request", forged)
    with pytest.raises(ReportRenderError, match="^pdf_text_mismatch$"):
        render_report_pdf(document("<p>A different report must not be accepted.</p>"), "T")


@pytest.mark.parametrize("placement", ["page-comment", "orphan-stream"])
@pytest.mark.parametrize("compressed", [True, False])
def test_protected_payload_in_stream_is_rejected(
    placement: str, compressed: bool, complete_report: tuple[str, bytes]
) -> None:
    protected = b"engineer@example.com"
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        if placement == "page-comment":
            xref = pdf[0].get_contents()[0]
            public = worker._bounded_stream(
                pdf, xref, worker.MAX_DECOMPRESSED_STREAM_BYTES, renderer
            )
            payload = public + b"\n% " + protected + b"\n"
        else:
            xref = pdf.get_new_xref()
            pdf.update_object(xref, "<<>>")
            payload = protected * 16
        pdf.update_stream(xref, payload, compress=compressed)
        hostile = pdf.tobytes(garbage=0, deflate=compressed, no_new_id=True)
    if compressed:
        assert protected not in hostile  # Byte-only package scans cannot see it.
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$") as caught:
        inspect_report_pdf(hostile)
    assert protected.decode() not in str(caught.value)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda stream: stream + b"\n(engineer@example.com)\n",
        lambda stream: stream + b"\n<656e67696e656572406578616d706c652e636f6d>\n",
        lambda stream: stream + b"\n[] TJ\n",
        lambda stream: stream.replace(b"BT\n", b"BT\n3 Tr\n"),
        lambda stream: stream.replace(b"BT\n", b"BT\n0 0 1 1 re W n\n"),
        lambda stream: stream.replace(b"/cour 10 Tf", b"/cour 0 Tf"),
        lambda stream: stream.replace(b"1 0 0 1 48 ", b"1 0 0 1 -999 "),
        lambda stream: stream.replace(b"1 0 0 1 48 782", b"1 0 0 1 48 768"),
        lambda stream: stream.replace(b"[<", b"[0 <"),
    ],
)
def test_only_writer_text_operators_and_visible_grid_are_allowed(
    mutation: Callable[[bytes], bytes], complete_report: tuple[str, bytes]
) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        xref = pdf[0].get_contents()[0]
        original = worker._bounded_stream(pdf, xref, worker.MAX_DECOMPRESSED_STREAM_BYTES, renderer)
        changed = mutation(original)
        assert changed != original
        pdf.update_stream(xref, changed, compress=True)
        hostile = pdf.tobytes(garbage=0, deflate=True, no_new_id=True)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        inspect_report_pdf(hostile)


@pytest.mark.parametrize("key,value", [("Rotate", "90"), ("MediaBox", "[0 0 10 10]")])
def test_page_geometry_cannot_hide_report_text(
    key: str, value: str, complete_report: tuple[str, bytes]
) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        pdf.xref_set_key(pdf[0].xref, key, value)
        hostile = pdf.tobytes(garbage=0, deflate=True, no_new_id=True)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        inspect_report_pdf(hostile)


def test_unused_dictionary_cannot_hide_narrative(complete_report: tuple[str, bytes]) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        xref = pdf.get_new_xref()
        pdf.update_object(xref, "<< /Type /Pages /Count (engineer@example.com) /Kids [] >>")
        hostile = pdf.tobytes(garbage=0, deflate=True, no_new_id=True)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        inspect_report_pdf(hostile)


def test_valid_deduplicated_streams_across_pages() -> None:
    source = document("<pre>" + "Repeated visible row [REDACTED].\n" * 104 + "</pre>")
    pdf, _ = render_report_pdf(source, "Title")
    with native.open(stream=pdf, filetype="pdf") as opened:
        references = [xref for page in opened for xref in page.get_contents()]
        assert len(set(references)) < len(references)
    result = inspect_report_pdf(pdf)
    assert result["pages"] == 2
    assert compact(result["text"]) == compact(html_text(source))


class _StreamSource:
    """Native-free stand-in: exposes only bounded raw-stream access."""

    def __init__(self, payload: bytes, declared_length: str | None = None) -> None:
        self.payload = payload
        self.declared_length = declared_length or str(len(payload))
        self.raw_reads = 0

    def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
        if key == "Length":
            return "int", self.declared_length
        assert key == "Filter"
        return "name", "/FlateDecode"

    def xref_stream_raw(self, xref: int) -> bytes:
        self.raw_reads += 1
        return self.payload

    def get_contents(self) -> list[int]:
        return [1, 2]

    def __iter__(self) -> Iterator[_StreamSource]:
        yield self


def _small_expansion_bomb() -> bytes:
    # 2 MiB declared expansion, built from a 4 KiB block; never allocate a
    # multi-megabyte uncompressed test fixture just to test the allocation bound.
    compressor = zlib.compressobj()
    parts = [compressor.compress(b"Z" * 4096) for _ in range(512)]
    return b"".join(parts) + compressor.flush()


def test_inflater_has_a_hard_output_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    compressed = _small_expansion_bomb()
    assert len(compressed) < 4096
    factory = zlib.decompressobj
    requested: list[int] = []
    produced: list[int] = []

    class CheckedInflater:
        def __init__(self) -> None:
            self.inner = factory()

        def decompress(self, data: bytes, max_length: int = 0) -> bytes:
            assert 0 < max_length <= worker.MAX_DECOMPRESSED_STREAM_BYTES + 1
            requested.append(max_length)
            output = self.inner.decompress(data, max_length)
            produced.append(len(output))
            return output

        def __getattr__(self, name: str) -> Any:
            assert name != "flush"  # No unbounded flush after a capped read.
            return getattr(self.inner, name)

    monkeypatch.setattr(zlib, "decompressobj", CheckedInflater)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        worker._bounded_stream(_StreamSource(compressed), 1, 512 * 1024, renderer)
    assert requested == [worker.MAX_DECOMPRESSED_STREAM_BYTES + 1]
    assert produced == requested


def test_small_compressed_bomb_is_rejected_in_child(complete_report: tuple[str, bytes]) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        xref = pdf[0].get_contents()[0]
        pdf.update_stream(xref, _small_expansion_bomb(), compress=False)
        pdf.xref_set_key(xref, "Filter", "/FlateDecode")
        hostile = pdf.tobytes(garbage=0, no_new_id=True)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        inspect_report_pdf(hostile)


@pytest.mark.parametrize("declared", ["2147483647", str(worker.MAX_COMPRESSED_STREAM_BYTES + 1)])
def test_declared_length_rejected_before_raw_stream_allocation(declared: str) -> None:
    source = _StreamSource(zlib.compress(b"small"), declared)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        worker._bounded_stream(source, 1, 512 * 1024, renderer)
    assert source.raw_reads == 0


@pytest.mark.parametrize(
    "suffix", [b"engineer@example.com", zlib.compress(b"hidden second member")]
)
def test_unused_compressed_tail_is_rejected(suffix: bytes) -> None:
    source = _StreamSource(zlib.compress(b"small") + suffix)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        worker._bounded_stream(source, 1, 512 * 1024, renderer)


def test_aggregate_inflated_limit_applies_before_text_decoding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"\nq\nBT\n1 0 0 1 48 782 Tm\n/cour 10 Tf [<78>]TJ\nET\nQ\n"
    source = _StreamSource(zlib.compress(payload))
    monkeypatch.setattr(worker, "MAX_AGGREGATE_DECOMPRESSED_BYTES", len(payload) * 2 - 1)
    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        worker._page_streams(source, {1, 2}, renderer)
    assert source.raw_reads == 2


def test_native_inspection_receives_only_validated_uncompressed_streams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = str(Path(worker.__file__).resolve())
    code = (
        "import pymupdf,runpy; original=pymupdf.Page.get_text; "
        "exec(\"def forbidden(*a,**kw): raise AssertionError('native full inflation')\\n"
        "def checked(self,*a,**kw):\\n"
        " for ref in self.get_contents():\\n"
        "  assert self.parent.xref_get_key(ref,'Filter') == ('null','null')\\n"
        ' return original(self,*a,**kw)"); '
        "pymupdf.Document.xref_stream=forbidden; pymupdf.Page.get_text=checked; "
        f"runpy.run_path({path!r},run_name='__main__')"
    )
    substitute_child(monkeypatch, code)
    pdf, _ = render_report_pdf(document("<p>Only validated native text [REDACTED].</p>"), "T")
    assert "Only validated" in inspect_report_pdf(pdf)["text"]


@pytest.mark.parametrize("stream_type", ["ObjStm", "#4fbjStm", "XRef"])
def test_object_streams_rejected_before_native_open(
    stream_type: str, complete_report: tuple[str, bytes]
) -> None:
    with native.open(stream=complete_report[1], filetype="pdf") as pdf:
        xref = pdf.get_new_xref()
        pdf.update_object(xref, "<<>>")
        pdf.update_stream(xref, zlib.compress(b"small protected payload"), compress=False)
        pdf.xref_set_key(xref, "Filter", "/FlateDecode")
        # update_object preserves literal name escapes for the preflight test.
        length = len(pdf.xref_stream_raw(xref))
        pdf.update_object(xref, f"<< /Type /{stream_type} /Length {length} /Filter /FlateDecode >>")
        hostile = pdf.tobytes(garbage=0, no_new_id=True)

    class MustNotOpen:
        def open(self, *args: Any, **kwargs: Any) -> Any:
            pytest.fail("compressed object stream reached native open")

    with pytest.raises(ReportRenderError, match="^pdf_unsafe$"):
        worker._inspect(hostile, renderer, MustNotOpen())
