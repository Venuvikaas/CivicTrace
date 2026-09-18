"""Safety adapters: malware scan, archive inspection, PDF checks.

Production: ClamAV daemon + qpdf. Where unavailable (dev/CI), deterministic
fallbacks run instead and the provenance records exactly which checker ran —
a fallback never claims a production scan happened.
"""

from __future__ import annotations

import io
import shutil
import socket
import zipfile
from dataclasses import dataclass

# EICAR standard test signature: the "known malware" fixture for tests.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@dataclass(frozen=True)
class ScanVerdict:
    clean: bool
    checker: str  # clamav | embedded-eicar-stub
    detail: str = ""


def scan_bytes(content: bytes, host: str | None = None, port: int = 3310) -> ScanVerdict:
    """ClamAV INSTREAM when reachable; else embedded EICAR stub (provenance kept)."""
    if host:
        try:
            return _clamav_instream(content, host, port)
        except OSError:
            pass  # daemon unreachable: fall through to stub, provenance shows it
    if EICAR in content:
        return ScanVerdict(False, "embedded-eicar-stub", "EICAR test signature matched")
    return ScanVerdict(True, "embedded-eicar-stub", "no signature match (stub; ClamAV in prod)")


def _clamav_instream(content: bytes, host: str, port: int) -> ScanVerdict:
    s = socket.create_connection((host, port), timeout=10)
    with s:
        s.sendall(b"zINSTREAM\x00")
        for i in range(0, len(content), 65536):
            chunk = content[i : i + 65536]
            s.sendall(len(chunk).to_bytes(4, "big") + chunk)
        s.sendall((0).to_bytes(4, "big") + b"z")
        resp = s.recv(4096).decode(errors="replace")
    if "OK" in resp and "FOUND" not in resp:
        return ScanVerdict(True, "clamav", resp.strip())
    return ScanVerdict(False, "clamav", resp.strip())


@dataclass(frozen=True)
class ArchiveReport:
    safe: bool
    code: str = ""  # archive_unsafe | unsupported_type
    detail: str = ""
    is_xlsx: bool = False
    entries: int = 0


def inspect_zip(
    content: bytes, max_entries: int, max_uncompressed: int, max_ratio: float
) -> ArchiveReport:
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        return ArchiveReport(False, "archive_unsafe", "not a readable zip")
    names = zf.namelist()
    if len(names) > max_entries:
        return ArchiveReport(
            False, "archive_unsafe", f"too many entries: {len(names)}", entries=len(names)
        )
    total = sum(i.file_size for i in zf.infolist())
    compressed = sum(i.compress_size for i in zf.infolist())
    if total > max_uncompressed:
        return ArchiveReport(False, "archive_unsafe", f"uncompressed too large: {total}")
    if compressed > 0 and total / max(compressed, 1) > max_ratio and total > 1024 * 1024:
        return ArchiveReport(
            False,
            "archive_unsafe",
            f"compression ratio {total / compressed:.0f}x exceeds {max_ratio:.0f}x",
        )
    for n in names:
        if n.startswith(("/", "\\")) or ".." in n.split("/"):
            return ArchiveReport(False, "archive_unsafe", f"unsafe entry path: {n}")
    is_xlsx = "xl/workbook.xml" in names
    if not is_xlsx:
        return ArchiveReport(
            False,
            "unsupported_type",
            f"zip is not a spreadsheet ({len(names)} entries inspected)",
            entries=len(names),
        )
    return ArchiveReport(True, entries=len(names), is_xlsx=True)


@dataclass(frozen=True)
class PdfReport:
    ok: bool
    code: str = ""  # pdf_unsafe | truncated
    detail: str = ""
    checker: str = ""


def check_pdf(content: bytes) -> PdfReport:
    qpdf = shutil.which("qpdf")
    if qpdf:
        import subprocess
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as f:
            f.write(content)
            f.flush()
            r = subprocess.run(  # noqa: S603 -- fixed argv; resolved qpdf path, no user input
                [qpdf, "--check", f.name], capture_output=True, text=True, timeout=60
            )
        if r.returncode == 0:
            return PdfReport(True, checker="qpdf")
        return PdfReport(False, "pdf_unsafe", (r.stderr or r.stdout)[-2000:], checker="qpdf")
    # Structural fallback: header + trailer presence; missing %%EOF => truncated.
    if not content.startswith(b"%PDF-"):
        return PdfReport(False, "pdf_unsafe", "missing %PDF header", checker="structural-fallback")
    if b"%%EOF" not in content[-1024:]:
        tail = content[-64:]
        return PdfReport(
            False,
            "truncated",
            f"missing %%EOF trailer (tail: {tail!r})",
            checker="structural-fallback",
        )
    return PdfReport(True, checker="structural-fallback")
