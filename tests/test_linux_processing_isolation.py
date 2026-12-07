"""Real Linux boundary gate. Skips are BLOCKED evidence, never containment passes."""

from __future__ import annotations

import os
import shutil
import sys

import pytest

from civictrace.infrastructure.processing_contract import BoundaryError, encode
from civictrace.infrastructure.processing_runner import invoke, make_request

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def actual_linux_runtime(monkeypatch):
    if (
        sys.platform != "linux"
        or not shutil.which("podman")
        or os.environ.get("CIVICTRACE_LINUX_SANDBOX_TESTS") != "1"
    ):
        pytest.skip("BLOCKED: actual Linux rootless Podman/cgroup-v2 runtime required")
    monkeypatch.setenv("CIVICTRACE_PROCESSING_ISOLATION", "strict")
    from civictrace.infrastructure.processing_runner import _control, _preflight

    engine, _ = _preflight()

    def owned_jobs():
        return {
            item["Id"]
            for item in _control(engine, ["ps", "--all", "--format=json"])
            if any(name.startswith("ct-parser-") for name in item.get("Names", []))
        }

    before = owned_jobs()
    yield
    assert owned_jobs() <= before, "A sandbox container survived completion/failure/cancellation"


def attack(action, **values):
    request = make_request("probe", encode({"action": action, **values}), "application/json")
    return invoke(request, timeout=2 if action in {"cpu", "timeout"} else 10)[0].payload


@pytest.mark.parametrize("kind", ["host", "credential", "database", "signing", "other-workspace"])
def test_host_private_files_and_other_tenant_inputs_are_unmounted(tmp_path, kind):
    path = tmp_path / (kind + ".private")
    path.write_bytes(b"HARMLESS-PRIVATE-SENTINEL")
    assert attack("read", path=str(path)) == {"allowed": False}
    assert path.read_bytes() == b"HARMLESS-PRIVATE-SENTINEL"


@pytest.mark.parametrize("action", ["read", "write", "symlink", "hardlink"])
def test_original_input_is_never_mounted_or_writable(tmp_path, action):
    path = tmp_path / "original.pdf"
    path.write_bytes(b"HARMLESS-IMMUTABLE-SENTINEL")
    assert attack(action, path=str(path)) == {"allowed": False}
    assert path.read_bytes() == b"HARMLESS-IMMUTABLE-SENTINEL"


@pytest.mark.parametrize(
    "path",
    [
        "/etc/probe-escape",
        "/opt/processor/probe-escape",
        "/tmp/../../etc/probe-escape",  # noqa:S108 -- intentional strict-container escape probe
        "/proc/1/mem",
    ],
)
def test_read_only_root_and_traversal_cannot_write_outside_scratch(path):
    assert attack("write", path=path) == {"allowed": False}


@pytest.mark.parametrize("action", ["network", "dns", "socket"])
def test_network_dns_and_host_control_socket_unavailable(action, tmp_path):
    import socket
    import tempfile
    from pathlib import Path
    from typing import Any

    linux_socket: Any = socket
    if action == "socket":
        with tempfile.TemporaryDirectory(prefix="ct-private-socket-") as directory:
            path = str(Path(directory) / "s")
            with socket.socket(linux_socket.AF_UNIX, socket.SOCK_STREAM) as listener:
                listener.bind(path)
                listener.listen()
                assert attack(action, path=path) == {"allowed": False}
    elif action == "network":
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            assert attack(action, host="127.0.0.1", port=listener.getsockname()[1]) == {
                "allowed": False
            }
    else:
        assert attack(action) == {"allowed": False}


def test_no_secrets_or_application_fds_and_actual_kernel_flags(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "CANARY-NOT-A-DATABASE")
    monkeypatch.setenv("EXPORT_SIGNING_KEY", "CANARY-NOT-A-KEY")
    result = attack("environment")
    assert "DATABASE_URL" not in result["keys"] and "EXPORT_SIGNING_KEY" not in result["keys"]
    assert result["uid"] != 0
    assert set(result["fds"]) <= {"0", "1", "2", "3"}
    assert "NoNewPrivs:\t1" in result["status"] and "Seccomp:\t2" in result["status"]
    assert int(result["memory"]) <= 512 * 1024 * 1024
    assert int(result["pids"]) <= 32
    quota, period = result["cpu"].split()
    assert int(quota) <= int(period)


def test_descendants_hit_actual_cgroup_pid_ceiling():
    result = attack("descendants")
    assert result["limited"] is True and result["spawned"] <= 31


def test_private_scratch_hits_actual_disk_ceiling():
    result = attack("disk")
    assert result["limited"] is True and result["written"] <= 64 * 1024 * 1024


@pytest.mark.parametrize("action", ["memory", "cpu", "timeout", "stdout", "stderr"])
def test_actual_limits_terminate_entire_container(action):
    expected = {
        "memory": "sandbox_failed",
        "cpu": "sandbox_timeout",
        "timeout": "sandbox_timeout",
        "stdout": "sandbox_output_limit",
        "stderr": "sandbox_output_limit",
    }[action]
    with pytest.raises(BoundaryError, match=f"^{expected}$"):
        attack(action)


def test_normal_native_pdf_extraction_uses_same_strict_boundary():
    import pymupdf

    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "Synthetic isolated PDF")
        content = document.tobytes()
    response, facts = invoke(make_request("extract", content, "application/pdf"))
    assert facts.backend == "strict"
    assert response.payload["processors"]["pymupdf_layout"] == "disabled"
    assert any("Synthetic isolated PDF" in s["raw"] for s in response.payload["spans"])


def test_normal_image_and_csv_table_use_strict_boundary():
    import struct
    import zlib

    def chunk(kind, value):
        return (
            struct.pack(">I", len(value))
            + kind
            + value
            + struct.pack(">I", zlib.crc32(kind + value))
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\x00" + b"\x00" * 6) * 2))
        + chunk(b"IEND", b"")
    )
    image, _ = invoke(make_request("extract", png, "image/png"))
    assert image.payload["images"][0]["width_px"] == 2
    table, _ = invoke(make_request("extract", b"code,quantity\nLI-042,1200\n", "text/csv"))
    assert len(table.payload["tables"][0]["cells"]) == 4


def test_actual_cancellation_destroys_the_job():
    import time

    started = time.monotonic()
    request = make_request("probe", encode({"action": "timeout"}), "application/json")
    with pytest.raises(BoundaryError, match="sandbox_cancelled"):
        invoke(request, cancel=lambda: time.monotonic() - started > 2, timeout=8)


def test_scan_ocr_keeps_sparse_label_and_rotated_page_coordinates():
    import pymupdf

    from civictrace.infrastructure.processing_contract import Observations

    with pymupdf.open() as template, pymupdf.open() as document:
        art = template.new_page(width=250, height=500)
        art.insert_text((45, 150), "Quantity 500 m", fontsize=24)
        page = document.new_page()
        page.insert_text((72, 72), "Native first page")
        page = document.new_page(width=250, height=500)
        page.insert_image(page.rect, pixmap=art.get_pixmap(matrix=pymupdf.Matrix(3, 3)))
        page.insert_text((20, 25), "Page 2")
        # The following page has PDF rotation metadata and the raster is already
        # oriented for that normalized page frame.
        page = document.new_page(width=500, height=250)
        art.set_rotation(270)
        page.insert_image(page.rect, pixmap=art.get_pixmap(matrix=pymupdf.Matrix(3, 3)))
        page.set_rotation(90)
        content = document.tobytes()

    response, facts = invoke(make_request("extract", content, "application/pdf"))
    observed = Observations.model_validate_json(encode(response.payload))
    assert facts.backend == "strict"
    assert observed.processors["ocr"].startswith("mupdf-tesseract-eng")
    page_label = [span for span in observed.spans if span.normalized == "Page 2"]
    assert len(page_label) == 1
    assert page_label[0].page_index == 1 and not page_label[0].ocr_engine
    quantity = [
        span for span in observed.spans if "Quantity 500 m" in span.normalized and span.ocr_engine
    ]
    assert [span.page_index for span in quantity] == [1, 2]
    assert observed.pages[2].rotation_deg == 90
    for span in quantity:
        x0, y0, x1, y1 = span.bbox
        assert 40 < x0 < 52 < x1 < 230
        assert 125 < y0 < 147 < y1 < 165
        assert span.confidence < 0.8


def test_ocr_downsamples_large_scan_without_losing_geometry():
    import pymupdf

    from civictrace.infrastructure.processing_contract import Observations

    with pymupdf.open() as template, pymupdf.open() as document:
        page = template.new_page(width=800, height=800)
        page.insert_text((111, 200), "Payment 600 USD", fontsize=62)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(4.5, 4.5))
        image = pixmap.tobytes("png")
        scanned = document.new_page(width=800, height=800)
        scanned.insert_image(scanned.rect, pixmap=pixmap)
        pdf = document.tobytes(deflate=True)

    for content, mime in ((pdf, "application/pdf"), (image, "image/png")):
        response, _ = invoke(make_request("extract", content, mime))
        observed = Observations.model_validate_json(encode(response.payload))
        assert "ocr" not in observed.unavailable
        (span,) = (region for region in observed.spans if "Payment 600 USD" in region.normalized)
        assert span.page_index == 0 and span.ocr_engine
        assert 0.13 < span.bbox[0] / observed.pages[0].width_pt < 0.17
        assert 0.22 < span.bbox[3] / observed.pages[0].height_pt < 0.27
        if mime == "image/png":
            assert observed.images[0].width_px == observed.images[0].height_px == 3600


def test_axis_aligned_raster_grid_preserves_row_and_unit():
    import pymupdf

    from civictrace.infrastructure.processing_contract import Observations

    with pymupdf.open() as design, pymupdf.open() as document:
        page = design.new_page(width=420, height=280)
        for x in (30, 220, 300, 390):
            page.draw_line((x, 35), (x, 235), width=1.1)
        for y in (35, 85, 135, 185, 235):
            page.draw_line((30, y), (390, y), width=1.1)
        entries = [
            ("Description", "Unit", "Quantity"),
            ("Drainage pipe", "LF", "480"),
            ("Inspection", "EA", "12"),
            ("Spare parts", "EA", ""),
        ]
        for row, values in enumerate(entries):
            for x, value in zip((44, 234, 315), values, strict=True):
                if value:
                    page.insert_text((x, 66 + 50 * row), value, fontsize=17)

        scan = document.new_page(width=420, height=280)
        scan.insert_image(scan.rect, pixmap=page.get_pixmap(dpi=170))
        content = document.tobytes(deflate=True)

    response, _ = invoke(make_request("extract", content, "application/pdf"))
    observed = Observations.model_validate_json(encode(response.payload))
    (table,) = observed.tables
    cells = {(cell.row, cell.col): cell for cell in table.cells}
    assert table.page_index == 0
    assert cells[1, 0].normalized_value == "Drainage pipe"
    assert cells[1, 1].normalized_value == "LF"
    assert cells[1, 2].normalized_value == "480"
    assert cells[2, 2].normalized_value == "12"
    assert (3, 2) not in cells
    assert cells[1, 2].confidence < 0.8
    assert 298 <= cells[1, 2].bbox[0] <= 302
    assert 83 <= cells[1, 2].bbox[1] <= 87
