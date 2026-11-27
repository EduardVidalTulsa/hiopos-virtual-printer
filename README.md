# hiopos-virtual-printer

A small virtual receipt printer for **HioPOS** scales and terminals (Android). The POS prints to
this program over the network (RAW TCP, port 9100) and it forwards every job to the real ESC/POS
receipt printer, except the card terminal (PinPad) receipts:

| Job | What happens |
|---|---|
| Merchant copy of an accepted card payment (`Ejemplar para el comercio`) | **not printed**: saved as PDF, added to a CSV register and to daily, monthly and yearly Excel summaries |
| Any **declined** card receipt | saved as PDF; instead of it the printer **beeps 3 times** and prints a big inverted banner `TARJETA DENEGADA A <NAME>!` with the reason, the last 4 card digits, the amount and the time |
| Customer copy (printed below the sales ticket) | printed unchanged |
| Anything else (sales tickets, closings…) | printed unchanged |

It was written because a HioPOS installation printed the merchant copy of every card payment,
which nobody wanted on paper.

## How it works

- HioPOS asks the printer for its paper status (`DLE EOT n`) before printing and waits for the
  answer. Those queries are forwarded to the real printer immediately and the answer goes back,
  so the POS sees a normal, working printer.
- The job itself is held until the POS closes the connection (or 3 s of silence), then it is
  printed, filtered or split: when the card receipt comes glued below the sales ticket without a
  cut, it is split at the receipt date line.
- A raw copy of every job is kept in `DATA/tiquets/YYYYMMDD/HHMMSS_ip.bin`, handy to study new
  receipt layouts.
- The shop assistant's name for the declined banner is taken from the sales ticket, or from
  `DATA/estat/<host>.venedor`, written by
  [hiopos-cashkeeper-bridge](https://github.com/EduardVidalTulsa/hiopos-cashkeeper-bridge) when it
  sees the payment screen. If neither is available the terminal host name is used.
- With `--usb DEV` a second, **USB thermal printer** shares the work: a job that is a cash sale (it
  has a line `Efectiu 12,34`) goes to the USB printer first, a card job (receipt, declined notice)
  to the network printer first, and if one fails the other is tried. The USB node is only used if
  its USB id is `--usb-id` (default `0fe6:811e`), so a label printer on the same hub is never
  opened. If the network printer is down the status queries are answered here as an online
  printer and everything goes to USB. Anything that is neither cash nor card (a notice from
  [hiopos-cashkeeper-bridge](https://github.com/EduardVidalTulsa/hiopos-cashkeeper-bridge), a test)
  goes to the network printer first.
- Receipt PDFs go to `RECEIPTS/YYYY/MM/DD/YYYYMMDD_HHMMSS_<host>_<amount>EUR.pdf` (with
  `_DENEGADA` when declined). `RECEIPTS/registre.csv` is the register; the Excel files are rebuilt
  from it every time a receipt arrives. Reprints of the same ticket are not registered twice.

The receipt parsing matches the Spanish texts printed by the card terminals we have seen
(`Ejemplar para el comercio`, `Id apl:`, `Aut:`, `Resp: 00`, `DENEGADA`…). Other terminals may need
small changes in `impressora.py` and `rebuts_resum.py`. Code comments are in English; variable
names and the Excel captions are in Catalan.

## Install

Python 3.10+, `fontconfig` and a monospaced TTF font (Liberation Mono or DejaVu Sans Mono).

```sh
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python impressora.py --printer 192.0.2.73 --data /var/lib/hiopos-printer
```

Then, in HioPOS, set the receipt printer to the IP of this machine, port 9100.
`deploy/hiopos-virtual-printer.service` is an example systemd unit.

Options:

```
--printer HOST[:PORT]   real printer (port 9100 by default)
--listen [ADDR:]PORT    where to listen (default 0.0.0.0:9100)
--data DIR              raw job copies (tiquets/) and shared state (estat/)
--receipts DIR          receipt PDFs and summaries (default DATA/rebuts)
--no-filter             plain pass-through, only keep the copies
--usb DEV               USB thermal printer node for cash tickets (e.g. a udev symlink to /dev/usb/lpN)
--usb-id VID:PID        USB id that node must have (default 0fe6:811e)
```

A udev rule gives the USB printer a stable name and access for the service user, for example
`SUBSYSTEM=="usbmisc", KERNEL=="lp[0-9]*", ATTRS{idVendor}=="0fe6", ATTRS{idProduct}=="811e",
OWNER="posuser", MODE="0660", SYMLINK+="receipt-usb"`.

Other tools:

- `escpos_pdf.py job.bin out.pdf` converts a saved job to PDF.
- `rebuts_resum.py RECEIPTS_DIR` rebuilds every Excel summary from the register.

If this machine is down the POS cannot print: point HioPOS back to the real printer. A test job from the shell shows the routing: `printf '\x1b@Test\n\n\n\x1dVB\x00' | nc -q2 127.0.0.1 9100` goes to the network printer; add a line `Efectiu 0,00` to try the USB printer.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
