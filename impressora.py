#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Eduard Vidal i Tulsà
#
# Virtual receipt printer (RAW TCP 9100) for HioPOS scales/terminals.
#
# The POS prints to this program instead of the real printer. Every job is forwarded to the real
# ESC/POS printer, except the card terminal (PinPad) receipts:
#   - merchant copy of an accepted card payment ("Ejemplar para el comercio"): not printed, saved
#     as PDF and added to the CSV register and the daily/monthly/yearly Excel summaries
#   - any declined card receipt: saved as PDF, and instead of it a big "CARD DECLINED" notice is
#     printed (3 beeps, inverted banner with the shop assistant's name, reason, last 4 digits)
#   - customer copy (printed below the sales ticket): printed unchanged
# Status queries (DLE EOT n: HioPOS asks for paper status before printing and waits for the
# answer) are forwarded immediately and the answer goes back to the POS; the job itself is held
# until the POS closes the connection, then printed or filtered.
# A raw copy of every job is kept in <data>/tiquets/YYYYMMDD/HHMMSS_ip.bin.
#
# With --usb DEV a second, USB thermal printer shares the work: jobs that are a cash sale (a line
# "Efectiu 12,34") go to the USB printer first, card jobs (receipts, declined notice) to the network
# printer first, and if one fails the other is tried. The USB node is only accepted if its USB id
# is --usb-id, so a label printer on the same hub is never opened. The network printer may be
# down: HioPOS's status queries are then answered here and everything goes to USB.
#
# usage: impressora.py --printer HOST[:PORT] [--listen [ADDR:]PORT] [--data DIR] [--receipts DIR]
#                      [--no-filter] [--usb DEV [--usb-id VID:PID]]
import argparse, asyncio, os, re, socket, logging, time
from datetime import datetime
import escpos_pdf, rebuts_resum

ap = argparse.ArgumentParser(description="Virtual ESC/POS receipt printer for HioPOS")
ap.add_argument("--printer", required=True, help="real printer, HOST[:PORT] (port 9100 by default)")
ap.add_argument("--listen", default="9100", help="[ADDR:]PORT to listen on (default 0.0.0.0:9100)")
ap.add_argument("--data", default=os.path.dirname(os.path.abspath(__file__)),
                help="directory for raw job copies (tiquets/) and shared state (estat/)")
ap.add_argument("--receipts", help="directory for card receipt PDFs and summaries (default DATA/rebuts)")
ap.add_argument("--no-filter", action="store_true", help="plain pass-through, keep copies only")
ap.add_argument("--usb", metavar="DEV", help="USB thermal printer node (e.g. a udev symlink to /dev/usb/lpN) for cash tickets")
ap.add_argument("--usb-id", default="0fe6:811e", metavar="VID:PID",
                help="USB id the --usb node must have (default 0fe6:811e, a common ESC/POS printer)")
args = ap.parse_args()

IMPRESSORA, _, PORT_IMPRESSORA = args.printer.partition(":")
PORT_IMPRESSORA = int(PORT_IMPRESSORA or 9100)
ADRECA, _, PORT = args.listen.rpartition(":")
ADRECA, PORT = ADRECA or "0.0.0.0", int(PORT)
FILTRE = not args.no_filter
USB = args.usb
USB_VID, _, USB_PID = args.usb_id.lower().partition(":")
BASE = args.data
REBUTS = args.receipts or os.path.join(BASE, "rebuts")
# only the merchant copy; the customer copy comes below the sales ticket and is printed as is
REBUT = (b"Ejemplar para el comercio",)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.info
logging.getLogger("fontTools").setLevel(logging.WARNING)


def talla_rebut(d, pos):
    """Split the card receipt from the sales ticket above it (if any): the receipt starts at the
    date line (dd/mm/yy hh:mm) before pos. Returns (ticket or None, receipt)."""
    dates = list(re.finditer(rb"\d\d/\d\d/\d\d \d\d:\d\d", d[:pos]))
    if dates:
        inici = d.rfind(b"\n", 0, dates[-1].start()) + 1
        abans = d[:inici]
        if b"TOTAL" in abans or b"FACTURA" in abans:
            # paper feed and partial cut (ESC i), as the POS does at the end of a job
            return abans + b"\n\r" * 5 + b"\x1bi", b"\x1b@\x1bt\x13" + d[inici:]
    return None, d


def separa(d):
    """Returns (part to print, card receipt for the PDF, declined). The POS sends the receipt
    alone, or glued below the sales ticket without a cut.
    - accepted merchant copy: PDF, not printed
    - any declined receipt: PDF, and the notice (avis_denegat) is printed instead
    - accepted customer copy (below the ticket): printed as is"""
    d = bytes(d)
    if not FILTRE:
        return d, None, False
    marques = [d.find(t) for t in REBUT + (b"Id apl:",) if t in d]
    if marques and rebuts_resum.denegat(escpos_pdf.text_pla(d)):
        tiquet, rebut = talla_rebut(d, min(marques))
        return tiquet, rebut, True
    pos = [d.find(t) for t in REBUT if t in d]
    if not pos:
        return d, None, False
    tiquet, rebut = talla_rebut(d, min(pos))
    return tiquet, rebut, False


def venedor(bascula, feina):
    """Shop assistant's name: from the sales ticket (line "27 d'oct. 2026 13:28   Anna") if the job
    has one, otherwise the name hiopos-cashkeeper-bridge read on the payment screen recently
    (file <data>/estat/<host>.venedor)."""
    m = re.search(r"\d{4}\s+\d\d:\d\d\s+(\S[^\n]*?)\s*$", escpos_pdf.text_pla(feina), re.M)
    if m:
        return m.group(1)
    f = os.path.join(BASE, "estat", f"{bascula}.venedor")
    try:
        if time.time() - os.path.getmtime(f) < 900:
            return open(f).read().strip()
    except OSError:
        pass
    return None


def avis_denegat(bascula, text, qui=None):
    """3 beeps, big inverted banner "TARJETA DENEGADA A <NAME>!" (or the terminal number),
    reason, amount, card, time and cut. Printed instead of the declined receipt."""
    m = re.search(r"(\d+)\D*$", bascula)
    num = qui.upper()[:18] if qui else "TPV " + (m.group(1) if m else bascula)
    c = rebuts_resum.camps_rebut(text)
    linies = [rebuts_resum.motiu_denegat(text)]
    det = []
    if c["targeta"]:
        det.append("Targeta ****" + c["targeta"])
    imp = re.search(r"(\d+[.,]\d{2}) EUR", text)
    if imp:
        det.append(imp.group(1).replace(".", ",") + " EUR")
    det.append(datetime.now().strftime("%H:%M"))
    linies.append(" - ".join(det))
    return (b"\x1b@\x1bt\x13"
            + b"\x1bB\x03\x02"                       # buzzer: 3 beeps
            + b"\x1ba\x01"                           # centered
            + b"\x1d!\x11\x1dB\x01"                  # double height and width, white on black
            + b" TARJETA DENEGADA \n" + f" A {num}! \n".encode("cp858", "replace")
            + b"\x1dB\x00\x1d!\x00\n"
            + b"".join(l.encode("cp858", "replace") + b"\n" for l in linies if l)
            + b"\n" * 4 + b"\x1dVB\x00")             # feed and cut


def nom_bascula(ip):
    try:
        return socket.gethostbyaddr(ip)[0].split(".")[0]
    except OSError:
        return ip


def _read(f):
    try:
        return open(f).read().strip()
    except OSError:
        return None


def usb_device(path):
    """Returns the node (/dev/usb/lpN) if it is the thermal printer with the expected USB id, else
    None. The lpN number changes with the connection order, so the id is checked in sysfs and no
    other printer is ever accepted (a label printer may share the bus and hub)."""
    if not path or not os.path.exists(path):
        return None
    real = os.path.realpath(path)
    d = os.path.realpath(f"/sys/class/usbmisc/{os.path.basename(real)}")
    while d not in ("/", "/sys", ""):
        vid = _read(os.path.join(d, "idVendor"))
        if vid is not None:
            pid = _read(os.path.join(d, "idProduct"))
            return real if (vid, pid) == (USB_VID, USB_PID) else None
        d = os.path.dirname(d)
    return None


def _write_usb(data):
    dev = usb_device(USB)
    if dev is None:
        raise OSError(f"USB thermal printer not found at {USB}")
    with open(dev, "wb", buffering=0) as f:
        mv = memoryview(data)
        while mv:
            mv = mv[f.write(mv):]


async def print_usb(data):
    try:
        await asyncio.wait_for(asyncio.to_thread(_write_usb, bytes(data)), 15)
        return True
    except Exception as e:
        log(f"USB: print error: {e!r}")
        return False


async def print_ip(data):
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(IMPRESSORA, PORT_IMPRESSORA), 5)
        w.write(data)
        await asyncio.wait_for(w.drain(), 10)
        w.close()
        return True
    except Exception as e:
        log(f"IP {IMPRESSORA}: print error: {e!r}")
        return False


CARD = re.compile(r"Tarjeta de cr|Id apl:|Ejemplar para el comercio")
CASH = re.compile(r"^\s*(Efectiu|Efectivo)\s+\d+[.,]\d{2}\b", re.M)


def printer_order(text, is_card):
    """Which printer to try first. Card -> network (then USB). Cash -> USB (then network). Anything
    else (a notice, a test) -> network. Without --usb, network only."""
    if USB is None:
        return ["ip"]
    if is_card or CARD.search(text):
        return ["ip", "usb"]
    if CASH.search(text):
        return ["usb", "ip"]
    return ["ip", "usb"]


async def send_job(data, order):
    for i, dest in enumerate(order):
        ok = await (print_ip(data) if dest == "ip" else print_usb(data))
        if ok:
            log(f"job printed on {dest.upper()}" + (f" ({order[0].upper()} failed)" if i else ""))
            return True
    log(f"!! job NOT printed on any printer ({', '.join(order)}): the raw copy stays in tiquets/")
    return False


async def resposta(r_imp, w_cli, rebut):
    try:
        while data := await r_imp.read(4096):
            rebut.extend(data)
            w_cli.write(data)
            await w_cli.drain()
    except (ConnectionError, OSError):
        pass


async def client(r_cli, w_cli):
    ip = w_cli.get_extra_info("peername")[0]
    r_imp = w_imp = torna = None
    try:
        r_imp, w_imp = await asyncio.wait_for(asyncio.open_connection(IMPRESSORA, PORT_IMPRESSORA), 5)
    except Exception as e:
        if USB is None:
            log(f"{ip}: cannot connect to the printer {IMPRESSORA}: {e!r}")
            w_cli.close()
            return
        # network printer down: answer the status queries ourselves (as an online printer) and
        # the job goes to USB
        log(f"{ip}: cannot connect to the printer {IMPRESSORA} ({e!r}), printing on USB")
        r_imp = w_imp = None
    enviat, rebut = bytearray(), bytearray()
    if w_imp:
        torna = asyncio.create_task(resposta(r_imp, w_cli, rebut))
    vist = 0
    try:
        while True:
            try:
                data = await asyncio.wait_for(r_cli.read(65536), 3)
            except asyncio.TimeoutError:
                break
            if not data:
                break
            enviat.extend(data)
            if not FILTRE:
                if w_imp:
                    w_imp.write(data)
                continue
            # forward new status queries right away (DLE EOT n)
            for m in re.finditer(rb"\x10\x04[\x01-\x04]", bytes(enviat[max(0, vist - 2):])):
                if w_imp:
                    w_imp.write(m.group(0))
                else:
                    w_cli.write(b"\x12")   # "online" answer to the status query
            vist = len(enviat)
            if w_imp:
                await w_imp.drain()
            else:
                await w_cli.drain()
    except (ConnectionError, OSError):
        pass

    imprimir, rebut_dades, es_denegat = separa(enviat)
    if FILTRE and enviat:
        dades = imprimir or b""
        if es_denegat:
            b = nom_bascula(ip)
            dades += avis_denegat(b, escpos_pdf.text_pla(rebut_dades), venedor(b, enviat))
        if dades:
            text = escpos_pdf.text_pla(imprimir) if imprimir else ""
            await send_job(dades, printer_order(text, rebut_dades is not None or es_denegat))
    if w_imp:
        try:
            if w_imp.can_write_eof():
                w_imp.write_eof()
            await asyncio.wait_for(torna, 5)
        except Exception:
            pass
        w_imp.close()
    w_cli.close()

    if not enviat:
        return
    ara = datetime.now()
    d = os.path.join(BASE, "tiquets", ara.strftime("%Y%m%d"))
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, f"{ara.strftime('%H%M%S')}_{ip}.bin")
    open(f, "wb").write(enviat)
    if rebut_dades:
        text = escpos_pdf.text_pla(rebut_dades)
        m = re.search(r"(\d+[.,]\d{2}) EUR", text)
        imp = m.group(1).replace(",", ".") + "EUR" if m else "rebut"
        if es_denegat:
            imp += "_DENEGADA"
        dp = os.path.join(REBUTS, ara.strftime("%Y"), ara.strftime("%m"), ara.strftime("%d"))
        os.makedirs(dp, exist_ok=True)
        bascula = nom_bascula(ip)
        pdf = os.path.join(dp, f"{ara.strftime('%Y%m%d_%H%M%S')}_{bascula}_{imp}.pdf")
        try:
            escpos_pdf.a_pdf(rebut_dades, pdf)
            log(f"{ip}: card receipt {imp} → {pdf} ({'DECLINED notice printed' if es_denegat else 'not printed'}{', sales ticket printed' if imprimir else ''})")
            try:
                rebuts_resum.afegeix(ara, bascula, text, pdf)
            except Exception as e:
                log(f"{ip}: error updating the summary: {e!r}")
        except Exception as e:
            # if the PDF fails, better print the receipt than lose it
            log(f"{ip}: error creating the PDF ({e!r}), printing it")
            await send_job(rebut_dades, ["ip", "usb"] if USB else ["ip"])
    else:
        log(f"{ip}: {len(enviat)} bytes printed, {len(rebut)} bytes of answer")


async def main():
    srv = await asyncio.start_server(client, ADRECA, PORT)
    log(f"listening on {ADRECA}:{PORT}, forwarding to {IMPRESSORA}:{PORT_IMPRESSORA}, USB {USB or '-'} "
        f"({'with' if FILTRE else 'without'} card receipt filter)")
    async with srv:
        await srv.serve_forever()

asyncio.run(main())
