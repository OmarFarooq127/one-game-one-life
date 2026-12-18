import io
from pathlib import Path

import segno
from fpdf import FPDF

from store import ROOT, contextmanager_db, generate, setup, transaction


def pdf_bytes(codes):
    pdf = FPDF(format="A4")
    pdf.set_title("One Game, One Life — Player Cards")
    pdf.set_auto_page_break(False)
    for index, code in enumerate(codes):
        cell = index % 30
        if cell == 0:
            pdf.add_page()
        x, y = 9 + cell % 5 * 38.4, 10 + cell // 5 * 46
        pdf.set_draw_color(115)
        pdf.rect(x, y, 38.4, 46)
        qr = io.BytesIO()
        segno.make(code, micro=False, error="M").save(qr, kind="png", scale=6, border=4)
        pdf.image(qr, x=x+5.2, y=y+6, w=28)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_xy(x, y+3)
        pdf.cell(38.4, 4, "ONE GAME, ONE LIFE", align="C")
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_xy(x, y+34)
        pdf.cell(38.4, 8, code, align="C")
    return bytes(pdf.output())


def initial_batch():
    setup()
    target = ROOT / "output/cards.pdf"
    target.parent.mkdir(exist_ok=True)
    with contextmanager_db() as db, transaction(db):
        if db.execute("SELECT 1 FROM cards LIMIT 1").fetchone() or target.exists():
            raise SystemExit("Initial cards already exist. Use Admin for extra cards.")
        _, codes = generate(db, 150)
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(pdf_bytes(codes))
    temporary.replace(target)


if __name__ == "__main__":
    initial_batch()
