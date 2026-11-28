"""Bounded byte screens and isolated archive inspection (ADR027).

No privileged qpdf/ZIP interpretation or unrestricted external scanner fallback.
The literal EICAR check is a labelled signature stub, not antivirus certification.
"""

from __future__ import annotations

import io
import socket
import stat
import sys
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
    """Literal signature screen; external scanner requires its own reviewed isolation."""
    if host:
        from civictrace.infrastructure.processing_contract import BoundaryError

        # A configured external daemon has no proven confinement contract here.
        # Never silently send hostile bytes to an unrestricted scanner/fall back.
        raise BoundaryError("external_scanner_requires_isolation")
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


def _inspect_zip_engine(
    content: bytes, max_entries: int, max_uncompressed: int, max_ratio: float
) -> ArchiveReport:
    if not getattr(sys, "_civictrace_processor", False):
        raise RuntimeError("in_process_parser_forbidden")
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
    for item in zf.infolist():
        n = item.filename.replace("\\", "/")
        parts = n.split("/")
        if (
            n.startswith("/")
            or ":" in n
            or "\x00" in n
            or ".." in parts
            or any(
                p.rstrip(" .").upper().split(".")[0]
                in {
                    "CON",
                    "PRN",
                    "AUX",
                    "NUL",
                    *[f"COM{i}" for i in range(1, 10)],
                    *[f"LPT{i}" for i in range(1, 10)],
                }
                for p in parts
            )
            or stat.S_IFMT(item.external_attr >> 16) == stat.S_IFLNK
            or item.flag_bits & 1
            or item.compress_type not in (0, 8)
        ):
            return ArchiveReport(False, "archive_unsafe", "unsafe archive entry")
    is_xlsx = "xl/workbook.xml" in names
    if not is_xlsx:
        return ArchiveReport(
            False,
            "unsupported_type",
            f"zip is not a spreadsheet ({len(names)} entries inspected)",
            entries=len(names),
        )
    return ArchiveReport(True, entries=len(names), is_xlsx=True)


def inspect_zip(
    content: bytes,
    max_entries: int,
    max_uncompressed: int,
    max_ratio: float,
    *,
    job_id: str = "",
    workspace_id: str = "",
    case_id: str = "",
) -> ArchiveReport:
    from typing import Literal

    from pydantic import Field

    from civictrace.infrastructure.processing_contract import Closed
    from civictrace.infrastructure.processing_runner import invoke, make_request

    class Verdict(Closed):
        safe: bool
        code: Literal["", "archive_unsafe", "unsupported_type"]
        is_xlsx: bool
        entries: int = Field(ge=0, le=1000)

    response, _ = invoke(
        make_request(
            "archive",
            content,
            "application/zip",
            job_id=job_id,
            workspace_id=workspace_id,
            case_id=case_id,
        )
    )
    report = Verdict.model_validate(response.payload)
    if (report.safe and (report.code or not report.is_xlsx)) or (
        not report.safe and not report.code
    ):
        from civictrace.infrastructure.processing_contract import BoundaryError

        raise BoundaryError("sandbox_output_invalid")
    if report.entries > max_entries:
        return ArchiveReport(False, "archive_unsafe", "archive entry limit")
    return ArchiveReport(report.safe, report.code, "", report.is_xlsx, report.entries)


@dataclass(frozen=True)
class PdfReport:
    ok: bool
    code: str = ""  # pdf_unsafe | truncated
    detail: str = ""
    checker: str = ""


def check_pdf(content: bytes) -> PdfReport:
    # Class A envelope check only. Native PDF validation happens inside the runner.
    if not content.startswith(b"%PDF-"):
        return PdfReport(False, "pdf_unsafe", "missing %PDF header", checker="structural-fallback")
    if b"%%EOF" not in content[-1024:]:
        return PdfReport(
            False,
            "truncated",
            "missing %%EOF trailer",
            checker="structural-fallback",
        )
    return PdfReport(True, checker="structural-fallback")
