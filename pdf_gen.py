from datetime import datetime
from fpdf import FPDF

def _clean(val):
    if val is None:
        return ""
    s = str(val)
    repl = {
        "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"', "\u2022": "-", "\u20ac": "EUR ",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")

def fmt_money(minor, currency):
    val = (minor or 0) / 100.0
    cur = (currency or "COP").upper()
    if cur == "COP":
        return "$" + f"{int(round(val)):,}".replace(",", ".")
    return f"{cur} {val:,.2f}"

def build_quote_pdf(ws, quote, items):
    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    cur = quote.get("currency") or ws.get("default_currency") or "COP"
    status_map = {
        "pending": "PENDIENTE",
        "sent": "ENVIADA",
        "approved": "APROBADA",
        "in_progress": "EN PROCESO",
        "paid": "PAGADA",
        "cancelled": "CANCELADA",
    }
    status_lbl = status_map.get((quote.get("status") or "pending").lower(), str(quote.get("status", "")).upper())
    fecha_txt = datetime.now().strftime("%Y-%m-%d")

    # Encabezado metalizado (titanio/acero + franja cian)
    pdf.set_fill_color(28, 35, 48)
    pdf.rect(0, 0, 210, 38, "F")
    pdf.set_fill_color(71, 85, 105)
    pdf.rect(0, 34, 210, 4, "F")
    pdf.set_fill_color(34, 211, 238)
    pdf.rect(0, 38, 210, 1.4, "F")

    pdf.set_text_color(241, 245, 249)
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_xy(12, 9)
    pdf.cell(125, 8, _clean(ws.get("name") or "Cotiza Global")[:44])

    pdf.set_text_color(103, 232, 249)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(135, 10)
    pdf.cell(63, 6, "COTIZACION / ORDEN", align="R")

    pdf.set_text_color(226, 232, 240)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(135, 17)
    pdf.cell(63, 5, _clean(quote.get("slug") or "")[:28], align="R")
    pdf.set_xy(135, 23)
    pdf.cell(63, 5, f"Estado: {status_lbl}", align="R")

    pdf.set_text_color(203, 213, 225)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(12, 20)
    contacto = []
    if ws.get("phone"):
        contacto.append(f"Tel/WA: {ws['phone']}")
    if ws.get("city"):
        contacto.append(str(ws["city"]))
    pdf.cell(122, 5, _clean("  |  ".join(contacto))[:65])
    pdf.set_xy(12, 26)
    pdf.cell(122, 5, f"Fecha de emision: {fecha_txt}   |   Validez: 15 dias")

    # Tarjetas de datos (Cliente / Condiciones)
    y_box = 47
    pdf.set_fill_color(248, 250, 252)
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(12, y_box, 186, 24, "DF")
    pdf.set_text_color(71, 85, 105)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_xy(16, y_box + 3)
    pdf.cell(90, 4, "DATOS DEL CLIENTE")
    pdf.set_xy(110, y_box + 3)
    pdf.cell(84, 4, "RESUMEN DE PAGO")

    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(16, y_box + 9)
    pdf.cell(90, 5, _clean(quote.get("client_name") or "Cliente")[:42])
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(16, y_box + 15)
    pdf.cell(90, 5, _clean(f"WhatsApp: {quote.get('client_phone') or '-'}")[:42])

    adv_pct = quote.get("advance_pct", 0)
    adv_min = quote.get("advance_minor", 0)
    bal_min = quote.get("balance_minor", max(0, (quote.get("total_minor") or 0) - adv_min))
    pdf.set_xy(110, y_box + 9)
    pdf.cell(84, 5, _clean(f"Anticipo ({adv_pct}%): {fmt_money(adv_min, cur)}"))
    pdf.set_xy(110, y_box + 15)
    pdf.cell(84, 5, _clean(f"Saldo pendiente: {fmt_money(bal_min, cur)}"))

    # Tabla de conceptos
    pdf.set_xy(12, 78)
    pdf.set_fill_color(51, 65, 85)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(98, 9, "  Descripcion / Concepto", border=0, fill=True)
    pdf.cell(18, 9, "Cant.", border=0, align="C", fill=True)
    pdf.cell(35, 9, "V. Unitario", border=0, align="R", fill=True)
    pdf.cell(35, 9, "Total  ", border=0, align="R", fill=True, ln=True)

    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "", 9.5)
    fill = False
    for it in items:
        line_total = (it.get("qty") or 1) * (it.get("unit_price_minor") or 0)
        pdf.set_fill_color(241, 245, 249) if fill else pdf.set_fill_color(255, 255, 255)
        pdf.cell(98, 8.5, "  " + _clean(it.get("description") or "")[:46], border="B", fill=True)
        pdf.cell(18, 8.5, str(it.get("qty") or 1), border="B", align="C", fill=True)
        pdf.cell(35, 8.5, _clean(fmt_money(it.get("unit_price_minor") or 0, cur)), border="B", align="R", fill=True)
        pdf.cell(35, 8.5, _clean(fmt_money(line_total, cur)) + "  ", border="B", align="R", fill=True, ln=True)
        fill = not fill

    # Totales
    pdf.ln(5)
    tax_lbl = _clean(ws.get("tax_label") or "IVA")
    rows_tot = [
        ("Subtotal", fmt_money(quote.get("subtotal_minor") or 0, cur)),
        (tax_lbl, fmt_money(quote.get("tax_minor") or 0, cur)),
    ]
    for lbl, val in rows_tot:
        pdf.set_x(114)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.set_text_color(71, 85, 105)
        pdf.cell(44, 6.5, _clean(lbl), align="R")
        pdf.set_text_color(15, 23, 42)
        pdf.cell(40, 6.5, _clean(val), align="R", ln=True)

    pdf.set_x(114)
    pdf.set_fill_color(28, 35, 48)
    pdf.set_text_color(103, 232, 249)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(44, 9, "  TOTAL", fill=True)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(40, 9, _clean(fmt_money(quote.get("total_minor") or 0, cur)) + "  ", align="R", fill=True, ln=True)

    # Notas, pagos y garantia
    pdf.ln(6)
    if quote.get("notes"):
        pdf.set_text_color(30, 41, 59)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(0, 6, "Trabajo / Alcance:", ln=True)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.multi_cell(0, 5.5, _clean(quote["notes"]))
        pdf.ln(2)

    if ws.get("payment_accounts"):
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(148, 163, 184)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(28, 35, 48)
        pdf.cell(0, 6.5, "  Cuentas autorizadas para pago", border="LT", fill=True, ln=True)
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(51, 65, 85)
        pdf.multi_cell(0, 5.5, "  " + _clean(ws["payment_accounts"]), border="LBR", fill=True)
        pdf.ln(3)

    if ws.get("warranty_note"):
        pdf.set_text_color(100, 116, 139)
        pdf.set_font("Helvetica", "I", 8.5)
        pdf.multi_cell(0, 5, _clean(f"Condiciones y garantia: {ws['warranty_note']}"))

    out = pdf.output(dest="S")
    return bytes(out) if isinstance(out, (bytearray, bytes)) else out.encode("latin1")
