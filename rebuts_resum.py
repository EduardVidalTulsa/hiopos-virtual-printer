#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Eduard Vidal i Tulsà
#
# Register of card terminal receipts (<receipts>/registre.csv) and Excel summaries: daily in
# <receipts>/YYYY/MM/DD/, monthly in <receipts>/YYYY/MM/ and yearly in <receipts>/YYYY/.
# Declined receipts are listed with amount 0 so they do not count in the totals.
# usage: rebuts_resum.py DIR      → rebuild every Excel file from DIR/registre.csv
import csv, os, re, sys
from collections import defaultdict
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

CAMPS = ["data", "hora", "bascula", "operacio", "import", "targeta", "aplicacio", "autoritzacio", "operacio_num", "transaccio", "pdf"]
CAPS = ["Data", "Hora", "Bàscula", "Operació", "Import (€)", "Targeta", "Aplicació", "Autorització", "Núm. op.", "Transacció", "PDF"]


def denegat(text):
    # accepted receipts say "Resp: 00"; declined ones another code and/or "DENEGADA"
    if re.search(r"DENEGAD|NO AUTORIZAD|RECHAZAD|ERROR", text, re.I):
        return True
    m = re.search(r"Resp:\s*(\S+)", text)
    return bool(m) and m.group(1) not in ("00", "000")


def motiu_denegat(text):
    """The receipt line explaining why it was declined, or the response code."""
    for l in text.splitlines():
        if re.search(r"DENEGAD|NO AUTORIZAD|RECHAZAD|ERROR", l, re.I):
            return " ".join(l.split())
    m = re.search(r"Resp:\s*(\S+)", text)
    return f"Codi de resposta {m.group(1)}" if m else ""


def camps_rebut(text):
    """Fields of a card terminal receipt (plain text)."""
    def busca(pat):
        m = re.search(pat, text)
        return m.group(1).strip() if m else ""
    imp = busca(r"(\d+[.,]\d{2}) EUR").replace(",", ".")
    op = ""
    for l in text.splitlines():
        l = l.strip()
        if re.fullmatch(r"[A-ZÁÉÍÓÚÑ ]{4,}", l) and l not in ("FIRMA NO NECESARIA",):
            op = l
            break
    imp = float(imp) if imp else 0.0
    if re.search(r"DEVOLUCI|ANULACI", op):
        imp = -imp
    if denegat(text):
        # not counted in the totals: the amount stays in the operation text
        op = f"DENEGADA {imp:.2f}€ ({motiu_denegat(text)})"
        imp = 0.0
    return {
        "operacio": op or "VENTA",
        "import": f"{imp:.2f}",
        "targeta": busca(r"\*{4,}(\d{4})"),
        "aplicacio": busca(r"Aplicaci.n:\s*(\S+)"),
        "autoritzacio": busca(r"Aut:\s*(\S+)"),
        "operacio_num": busca(r"OP:\s*(\S+)"),
        "transaccio": busca(r"Tran:\s*(\S+)"),
    }


def afegeix(ara, bascula, text, pdf):
    BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(pdf))))   # .../YYYY/MM/DD/x.pdf
    REGISTRE = os.path.join(BASE, "registre.csv")
    fila = {"data": ara.strftime("%Y-%m-%d"), "hora": ara.strftime("%H:%M:%S"), "bascula": bascula,
            "pdf": os.path.relpath(pdf, BASE), **camps_rebut(text)}
    # a reprinted ticket carries the same receipt again: do not duplicate it
    clau = lambda r: (r["autoritzacio"], r["operacio_num"], r["transaccio"], r["import"])
    if fila["autoritzacio"] and any(clau(r) == clau(fila) for r in llegeix(BASE)):
        return False
    nou = not os.path.exists(REGISTRE)
    with open(REGISTRE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, CAMPS)
        if nou:
            w.writeheader()
        w.writerow(fila)
    resums(ara.strftime("%Y"), ara.strftime("%m"), ara.strftime("%d"), BASE)
    return True


def llegeix(BASE):
    REGISTRE = os.path.join(BASE, "registre.csv")
    if not os.path.exists(REGISTRE):
        return []
    with open(REGISTRE, encoding="utf-8") as f:
        return list(csv.DictReader(f))


NEGRE = Font(bold=True)
FONS = PatternFill("solid", fgColor="DDEBF7")


def full_detall(ws, files):
    ws.append(CAPS)
    for c in ws[1]:
        c.font, c.fill = NEGRE, FONS
    for r in files:
        ws.append([datetime.strptime(r["data"], "%Y-%m-%d").date(), r["hora"], r["bascula"], r["operacio"],
                   float(r["import"]), r["targeta"] and "****" + r["targeta"], r["aplicacio"], r["autoritzacio"],
                   r["operacio_num"], r["transaccio"], r["pdf"]])
    n = len(files) + 1
    ws.append([])
    ws.append(["Total", f"{len(files)} rebuts", "", "", f"=SUM(E2:E{n})"])
    for c in ws[ws.max_row]:
        c.font = NEGRE
    for row in ws.iter_rows(min_row=2, min_col=1, max_col=1):
        row[0].number_format = "DD/MM/YYYY"
    for row in ws.iter_rows(min_row=2, min_col=5, max_col=5):
        row[0].number_format = '#,##0.00'
    amples = [12, 10, 18, 14, 12, 12, 12, 13, 10, 12, 50]
    for i, a in enumerate(amples, 1):
        ws.column_dimensions[get_column_letter(i)].width = a
    ws.freeze_panes = "A2"


def full_totals(ws, files, clau, cap):
    tot = defaultdict(lambda: [0, 0.0])
    per_bascula = defaultdict(float)
    bascules = sorted({r["bascula"] for r in files})
    for r in files:
        k = clau(r)
        tot[k][0] += 1
        tot[k][1] += float(r["import"])
        per_bascula[(k, r["bascula"])] += float(r["import"])
    ws.append([cap, "Rebuts", "Total (€)"] + bascules)
    for c in ws[1]:
        c.font, c.fill = NEGRE, FONS
    for k in sorted(tot):
        ws.append([k, tot[k][0], round(tot[k][1], 2)] + [round(per_bascula[(k, b)], 2) for b in bascules])
    n = len(tot) + 1
    ws.append(["Total", f"=SUM(B2:B{n})", f"=SUM(C2:C{n})"] +
              [f"=SUM({get_column_letter(4 + i)}2:{get_column_letter(4 + i)}{n})" for i in range(len(bascules))])
    for c in ws[ws.max_row]:
        c.font = NEGRE
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3 + len(bascules)):
        for c in row:
            c.number_format = '#,##0.00'
    for i in range(1, 4 + len(bascules)):
        ws.column_dimensions[get_column_letter(i)].width = 16
    ws.freeze_panes = "A2"


def desa(wb, ruta):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    wb.save(tmp)
    os.replace(tmp, ruta)


def resums(any_, mes, dia, BASE):
    tots = llegeix(BASE)
    # daily
    f = [r for r in tots if r["data"] == f"{any_}-{mes}-{dia}"]
    wb = Workbook(); ws = wb.active; ws.title = "Rebuts"
    full_detall(ws, f)
    desa(wb, os.path.join(BASE, any_, mes, dia, f"resum_{any_}-{mes}-{dia}.xlsx"))
    # monthly
    f = [r for r in tots if r["data"].startswith(f"{any_}-{mes}-")]
    wb = Workbook(); ws = wb.active; ws.title = "Per dia"
    full_totals(ws, f, lambda r: r["data"], "Dia")
    full_detall(wb.create_sheet("Rebuts"), f)
    desa(wb, os.path.join(BASE, any_, mes, f"resum_{any_}-{mes}.xlsx"))
    # yearly
    f = [r for r in tots if r["data"].startswith(f"{any_}-")]
    wb = Workbook(); ws = wb.active; ws.title = "Per mes"
    full_totals(ws, f, lambda r: r["data"][:7], "Mes")
    full_detall(wb.create_sheet("Rebuts"), f)
    desa(wb, os.path.join(BASE, any_, f"resum_{any_}.xlsx"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: rebuts_resum.py RECEIPTS_DIR")
    for d in sorted({r["data"] for r in llegeix(sys.argv[1])}):
        resums(*d.split("-"), sys.argv[1])
