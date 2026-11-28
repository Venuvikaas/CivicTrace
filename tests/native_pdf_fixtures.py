"""Generated valid PDFs for actual native extraction; no real evidence or corpus edits."""

from __future__ import annotations

import pymupdf


def table_pdf(
    quantity: str = "1260 m",
    amount: str = "INR 3150000",
    *,
    title: str = "Fixture invoice LI-042",
    merged: bool = False,
) -> bytes:
    pymupdf.use_layout(False)
    with pymupdf.open() as document:
        page = document.new_page(width=612, height=792)
        page.insert_text((50, 72), title, fontsize=11)
        for x in (50, 310, 500):
            page.draw_line((x, 140), (x, 220))
        page.draw_line((180, 180 if merged else 140), (180, 220))
        for y in (140, 180, 220):
            page.draw_line((50, y), (500, y))
        headers = ("Item and quantity", "", "Amount") if merged else ("Item", "Quantity", "Amount")
        for row, values in enumerate((headers, ("LI-042", quantity, amount))):
            for column, value in enumerate(values):
                if value:
                    page.insert_text((60 + column * 130, 165 + row * 40), value, fontsize=11)
        return document.tobytes()
