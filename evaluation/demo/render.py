"""Draws one demo invoice as a page, then as a digital PDF, a scan or a phone photo."""
import html
import io
import subprocess
import tempfile
from datetime import date
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from evaluation.demo.catalogue import SUPPLIERS, DemoInvoice

MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
DPI = 200


def amount(value: int, style: str) -> str:
    """The same amount as different suppliers print it: 2 380,000 | 2.380,000 | 2380,000."""
    group = {"blue": "\u00a0", "plain": ".", "modern": "\u00a0", "ledger": ""}[style]
    return f"{value // 1000:,}".replace(",", group) + f",{value % 1000:03}"


def day(d: date, style: str) -> str:
    if style == "modern":
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    return d.strftime("%d-%m-%Y" if style == "plain" else "%d/%m/%Y")


def tax_id(raw: str, style: str) -> str:
    return raw if style == "ledger" else f"{raw[:7]}/{raw[7]}/{raw[8]}/{raw[9]}/{raw[10:]}" if style == "blue" else f"{raw[:8]}/{raw[8]}/{raw[9]}/{raw[10:]}"


UNITS = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize "
         "dix-sept dix-huit dix-neuf").split()
TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante", 8: "quatre-vingt"}


def words(n: int, before_mille: bool = False) -> str:
    """A whole number below one million, in French."""
    if n < 20:
        return UNITS[n]
    if n < 100:
        tens, rest = divmod(n, 10)
        if tens in (7, 9):
            tens, rest = tens - 1, rest + 10
        if not rest:
            return TENS[tens] + ("s" if tens == 8 and not before_mille else "")
        return TENS[tens] + (" et " if rest in (1, 11) and tens != 8 else "-") + UNITS[rest]
    if n < 1000:
        h, rest = divmod(n, 100)
        head = "cent" if h == 1 else f"{UNITS[h]} cent" + ("s" if not rest and not before_mille else "")
        return head + (f" {words(rest, before_mille)}" if rest else "")
    th, rest = divmod(n, 1000)
    return ("mille" if th == 1 else f"{words(th, True)} mille") + (f" {words(rest)}" if rest else "")


CSS = """
@page { size: A4; margin: 0 } * { box-sizing: border-box }
body { margin: 0; width: 210mm; height: 296mm; padding: 16mm 15mm; position: relative; color: #1b1b1b; font: 10.5pt/1.45 'Liberation Sans', Arial, sans-serif }
h1 { margin: 0; font-size: 17pt } .top { display: flex; justify-content: space-between; gap: 10mm } .doc { text-align: right }
.buyer { margin: 9mm 0 8mm auto; width: 88mm; padding: 3.5mm 4mm; border: .3mm solid #999 }
table { width: 100%; border-collapse: collapse } th, td { padding: 2.2mm 2.5mm; text-align: right; vertical-align: top }
th { white-space: nowrap } th:first-child, td:first-child { text-align: left } .sums { width: 88mm; margin: 7mm 0 0 auto } .sums td { padding: 1.5mm 2.5mm }
.sums tr:last-child td { font-weight: bold; font-size: 12pt } .words { margin-top: 9mm } .ar { font-family: 'DejaVu Sans'; direction: rtl; text-align: left }
.stamped { display: inline-block; margin-top: 9mm; padding: 2mm 5mm; border: .6mm solid; font-weight: bold }
footer { position: absolute; bottom: 9mm; left: 15mm; right: 15mm; text-align: center; font-size: 8pt; color: #666 }
.blue h1, .blue .title { color: #17508a } .blue th { background: #17508a; color: #fff } .blue td { border-bottom: .2mm solid #c9d6e4 }
.blue .sums tr:last-child td { background: #e6eef7 }
.plain { font-family: 'Liberation Serif', 'Times New Roman', serif; font-size: 11.5pt } .plain th, .plain td { border: .3mm solid #333 }
.modern h1 { font-weight: normal; letter-spacing: .3mm } .modern .buyer { margin-left: 0; border: 0; border-left: 1.2mm solid #2b7a62; background: #f2f6f4 }
.modern th { border-bottom: .5mm solid #2b7a62; color: #2b7a62 } .modern td { border-bottom: .2mm solid #ddd }
.ledger { font-family: 'Liberation Mono', 'Courier New', monospace; font-size: 9.5pt } .ledger .top { border: .4mm solid #333; padding: 4mm }
.ledger th { border-top: .4mm solid #333; border-bottom: .4mm solid #333 } .ledger .items { border-bottom: .4mm solid #333 }
"""

LABELS = {     # suppliers name the same field differently, which the readers must cope with
    "blue": dict(title="FACTURE", number="Facture N°", date="Date", buyer="Client", mf="MF", net="Total HT", vat="TVA {r}%", stamp="Timbre fiscal", total="Total TTC"),
    "plain": dict(title="Facture", number="N°", date="Le", buyer="Doit", mf="Matricule fiscal", net="Montant H.T.", vat="T.V.A. {r} %", stamp="Droit de timbre", total="Net à payer"),
    "modern": dict(title="Facture", number="Numéro", date="Date de facture", buyer="Facturé à", mf="Matricule fiscal", net="Total hors taxes", vat="TVA ({r} %)", stamp="Timbre fiscal", total="Montant TTC"),
    "ledger": dict(title="FACTURE", number="FACTURE No", date="DATE", buyer="CLIENT", mf="M.F.", net="TOTAL H.T.V.A", vat="TVA {r}%", stamp="TIMBRE", total="TOTAL A PAYER"),
}


def page(inv: DemoInvoice) -> str:
    s, e = SUPPLIERS[inv.supplier], html.escape
    st, lab = s.layout, LABELS[s.layout]
    money = lambda v: amount(v, st)
    rows = "".join(f"<tr><td>{e(i.text)}</td><td>{i.quantity}</td><td>{money(i.unit)}</td><td>{i.rate}%</td><td>{money(i.quantity * i.unit)}</td></tr>"
                   for i in inv.items)
    sums = [(lab["net"], inv.net)] + ([("FODEC 1%", inv.fodec)] if inv.fodec else [])
    sums += [(lab["vat"].format(r=r), v) for r, v in inv.vat.items()] + [(lab["stamp"], inv.stamp), (f"{lab['total']} (TND)", inv.total)]
    dinars, millimes = divmod(inv.total, 1000)
    in_words = (f"<p class=words>Arrêtée la présente facture à la somme de : {words(dinars)} dinars"
                f"{f' et {words(millimes)} millimes' if millimes else ''}.</p>" if st in ("blue", "ledger") else "")
    return f"""<!doctype html><html lang=fr><meta charset=utf-8><style>{CSS}</style><body class={st}>
<div class=top><div><h1>{e(s.name)}</h1>{f'<div class=ar>{s.arabic}</div>' if s.arabic else ''}<div>{e(s.trade)}</div>
<div>{int(s.tax_id[4:7])} rue Fictive, 0000 Ville-Démo</div><div>Tél. 00 000 000</div><div>{lab['mf']} : {tax_id(s.tax_id, st)}</div></div>
<div class=doc><h1 class=title>{lab['title']}</h1><div>{lab['number']} : {e(inv.number)}</div><div>{lab['date']} : {day(inv.issued, st)}</div></div></div>
<div class=buyer><b>{lab['buyer']} :</b><br>{e(inv.buyer.name)}<br>{e(inv.buyer.address)}<br>{lab['mf']} : {tax_id(inv.buyer.tax_id, st)}</div>
<table class=items><tr><th>Désignation</th><th>Qté</th><th>P.U. HT</th><th>TVA</th><th>Montant HT</th></tr>{rows}</table>
<table class=sums>{''.join(f'<tr><td>{a}</td><td>{money(v)}</td></tr>' for a, v in sums)}</table>
{in_words}{'<div class=stamped>PAYÉ EN ESPÈCES</div>' if inv.cash else ''}
<footer>Document fictif, créé pour une démonstration. Sans valeur comptable ni fiscale.</footer></body></html>"""


def digital(inv: DemoInvoice, chromium: str) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "page.html").write_text(page(inv), encoding="utf-8")
        subprocess.run([chromium, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={d}/profile",
                        f"--print-to-pdf={d}/page.pdf", f"file://{d}/page.html"], check=True, capture_output=True, timeout=120)
        return (Path(d) / "page.pdf").read_bytes()


def text_inside(pdf: bytes) -> str:
    doc = pdfium.PdfDocument(pdf)
    return "\n".join(p.get_textpage().get_text_bounded() for p in doc)


def picture(pdf: bytes) -> Image.Image:
    doc = pdfium.PdfDocument(pdf)
    if len(doc) != 1:
        raise ValueError("a demo invoice must fit on one page")
    return doc[0].render(scale=DPI / 72).to_pil().convert("RGB")


def smudge(img: Image.Image, pdf: bytes, total: str) -> Image.Image:
    """Ink over the tens digit of the total, so it can be read as another digit."""
    p = pdfium.PdfDocument(pdf)[0]
    text = p.get_textpage()
    whole = text.get_text_range()
    at = whole.rindex(total) + len(total.split(",")[0]) - 2      # the tens digit
    left, bottom, right, top = text.get_charbox(at)
    k = DPI / 72
    x0, x1, y0, y1 = left * k, right * k, (p.get_height() - top) * k, (p.get_height() - bottom) * k
    w, h = x1 - x0, y1 - y0
    patch = (int(x0 - w), int(y0 - h * .6), int(x1 + w), int(y1 + h * .6))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((x0 - w * .35, y0 - h * .4, x1 + w * .35, y1 + h * .4), fill=235)
    mask = mask.filter(ImageFilter.GaussianBlur(w * .12))
    rubbed = img.copy()
    rubbed.paste(img.crop(patch).filter(ImageFilter.GaussianBlur(w * .2)), patch[:2])
    ink = Image.new("RGB", img.size, (92, 92, 104))
    rubbed = Image.blend(rubbed, ink, .38)
    return Image.composite(rubbed, img, mask)


def grain(img: Image.Image, strength: float) -> Image.Image:
    noise = Image.effect_noise(img.size, strength).convert(img.mode)
    return ImageChops.add(img, noise, scale=1, offset=-128)


def scan(img: Image.Image, n: int) -> bytes:
    tilted = img.convert("L").rotate((-1) ** n * (.3 + n % 4 * .15), Image.Resampling.BICUBIC, fillcolor=255)
    out = io.BytesIO()
    grain(tilted.point(lambda v: min(250, 12 + v * 0.94)), 9).filter(ImageFilter.GaussianBlur(.5)).save(out, "PDF", resolution=DPI, quality=72)
    return out.getvalue()


def photo(img: Image.Image, n: int, blurred: bool) -> bytes:
    """A sheet on a desk, seen slightly from the side, in uneven light."""
    w, h = img.size
    mx, my = w // 14, h // 16
    desk = Image.new("RGB", (w + 2 * mx, h + 2 * my), (112, 88, 66))
    shadow = Image.new("L", desk.size, 0)
    ImageDraw.Draw(shadow).rectangle((mx + 12, my + 14, mx + w + 16, my + h + 20), fill=150)
    desk.paste((40, 30, 22), mask=shadow.filter(ImageFilter.GaussianBlur(14)))
    desk.paste(img, (mx, my))
    W, H = desk.size
    s = -1 if n % 2 else 1
    a, b = W * .022, H * .016       # corners of the source area: a mild lean, different for odd and even invoices
    quad = (a + s * a, b, a - s * a, H - b - s * b, W - a - s * a, H - b + s * b * .5, W - a + s * a * .4, b + s * b * .6)
    desk = desk.transform((W, H), Image.Transform.QUAD, quad, Image.Resampling.BICUBIC)
    light = Image.linear_gradient("L").rotate(90 * (n % 4)).resize((W, H)).point(lambda v: 176 + v * 70 // 255)
    desk = grain(ImageChops.multiply(desk, Image.merge("RGB", (light, light, light.point(lambda v: int(v * .95))))), 10)
    desk = desk.filter(ImageFilter.GaussianBlur(9 if blurred else .8))
    out = io.BytesIO()
    desk.save(out, "JPEG", quality=60 if blurred else 80)
    return out.getvalue()


def finish(inv: DemoInvoice, pdf: bytes) -> bytes:
    """The PDF as it is, or turned into the scan or photo that the catalogue asks for."""
    if inv.file == "pdf":
        picture(pdf)            # refuses a second page
        return pdf
    img = picture(pdf)
    if inv.damage == "smudge":
        img = smudge(img, pdf, amount(inv.total, SUPPLIERS[inv.supplier].layout))
    return scan(img, inv.n) if inv.file == "scan" else photo(img, inv.n, inv.damage == "blur")
