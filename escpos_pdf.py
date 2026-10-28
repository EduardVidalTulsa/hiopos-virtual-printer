#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Eduard Vidal i Tulsà
#
# Converts an ESC/POS job (what HioPOS sends to the receipt printer) to PDF. It only understands
# the commands HioPOS and its card terminal use: downloaded logo GS * / GS /, ESC a, ESC !, ESC t,
# ESC @, GS V and DLE EOT; anything else is ignored.
# usage: escpos_pdf.py input.bin output.pdf
import os, subprocess, sys
from fpdf import FPDF
from PIL import Image

AMPLE_MM = 80          # 80 mm paper
COLS = 48              # characters per line with font A
CODEPAGES = {0: "cp437", 2: "cp850", 16: "cp1252", 19: "cp858"}


def llegeix(d):
    """Returns a list of items: ('text', line, alignment, big) or ('imatge', PIL.Image)."""
    out, linia, alinea, gran, cp, logo = [], bytearray(), 0, False, "cp858", None
    i = 0

    def tanca():
        out.append(("text", linia.decode(cp, "replace").rstrip("\r"), alinea, gran))
        linia.clear()

    while i < len(d):
        b = d[i]
        if b == 0x1B and i + 1 < len(d):                     # ESC
            c = d[i + 1]
            if c == 0x40:                                    # ESC @ initialize
                alinea, gran = 0, False; i += 2
            elif c == 0x61:                                  # ESC a n alignment
                alinea = d[i + 2] % 48 if d[i + 2] >= 48 else d[i + 2]; i += 3
            elif c == 0x21:                                  # ESC ! n mode
                gran = bool(d[i + 2] & 0x30); i += 3
            elif c == 0x74:                                  # ESC t n code page
                cp = CODEPAGES.get(d[i + 2], "cp858"); i += 3
            elif c in (0x64, 0x4A, 0x45, 0x2D, 0x4D, 0x47, 0x20, 0x33, 0x52):  # 1-parameter commands
                i += 3
            else:
                i += 2
        elif b == 0x1D and i + 1 < len(d):                   # GS
            c = d[i + 1]
            if c == 0x2A:                                    # GS * x y data: downloaded image
                x, y = d[i + 2], d[i + 3]
                n = x * y * 8
                logo = imatge_columnes(d[i + 4:i + 4 + n], x * 8, y * 8)
                i += 4 + n
            elif c == 0x2F:                                  # GS / m print the downloaded image
                if logo:
                    out.append(("imatge", logo, alinea))
                i += 3
            elif c == 0x56:                                  # GS V m [n] cut
                i += 4 if d[i + 2] in (65, 66) else 3
            elif c == 0x21:                                  # GS ! n size
                gran = bool(d[i + 2] & 0x77); i += 3
            else:
                i += 3
        elif b == 0x10 and i + 2 < len(d) and d[i + 1] == 0x04:   # DLE EOT n
            i += 3
        elif b == 0x0A:
            tanca(); i += 1
        elif b == 0x0D:
            i += 1
        elif b >= 0x20:
            linia.append(b); i += 1
        else:
            i += 1
    if linia.strip():
        tanca()
    return out


def imatge_columnes(dades, ample, alt):
    # GS *: column by column, height/8 bytes top to bottom, MSB on top
    im = Image.new("1", (ample, alt), 1)
    px = im.load()
    bpc = alt // 8
    for x in range(ample):
        for by in range(bpc):
            v = dades[x * bpc + by] if x * bpc + by < len(dades) else 0
            for bit in range(8):
                if v & (0x80 >> bit):
                    px[x, by * 8 + bit] = 0
    return im


def font_mono():
    """A monospaced TTF font: $ESCPOS_PDF_FONT, or whatever fontconfig suggests."""
    if os.environ.get("ESCPOS_PDF_FONT"):
        return os.environ["ESCPOS_PDF_FONT"]
    for nom in ("Liberation Mono", "DejaVu Sans Mono", "monospace"):
        f = subprocess.run(["fc-match", "-f", "%{file}", nom], capture_output=True, text=True).stdout
        if f.endswith(".ttf"):
            return f
    sys.exit("no monospaced TTF font found: install fonts-liberation or set ESCPOS_PDF_FONT")


def a_pdf(d, sortida):
    elems = llegeix(d)
    pas = 3.6                                   # mm per line
    alt = 10 + sum(pas * (2 if e[0] == "text" and e[3] else 1) if e[0] == "text" else e[1].height * 0.125 + 2 for e in elems)
    pdf = FPDF(unit="mm", format=(AMPLE_MM, max(alt, 40)))
    pdf.set_auto_page_break(False)
    pdf.set_margins(4, 4)
    pdf.add_page()
    pdf.add_font("mono", fname=font_mono())
    y = 5
    for e in elems:
        if e[0] == "imatge":
            w = e[1].width * 0.125                 # about 203 dpi
            x = {0: 4, 1: (AMPLE_MM - w) / 2, 2: AMPLE_MM - 4 - w}.get(e[2], 4)
            pdf.image(e[1].convert("L"), x=x, y=y, w=w)
            y += e[1].height * 0.125 + 2
            continue
        _, text, alinea, gran = e
        mida = 7.6 if gran else 7.2
        pdf.set_font("mono", size=mida)
        # lines already come padded with spaces to center them on 48 columns: keep them
        pdf.set_xy(4, y)
        pdf.cell(AMPLE_MM - 8, pas, text[:COLS] if not gran else text, align={1: "C", 2: "R"}.get(alinea, "L") if not text.startswith(" ") else "L")
        y += pas
    pdf.output(sortida)
    return elems


def text_pla(d):
    return "\n".join(e[1] for e in llegeix(d) if e[0] == "text")


if __name__ == "__main__":
    a_pdf(open(sys.argv[1], "rb").read(), sys.argv[2])
