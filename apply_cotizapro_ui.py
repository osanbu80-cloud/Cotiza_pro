import pathlib

BASE = pathlib.Path(".")

db_path = BASE / "db.py"
db_txt = db_path.read_text(encoding="utf-8")
if "payment_accounts" not in db_txt:
    db_txt = db_txt.replace(
        '"ALTER TABLE workspaces ADD COLUMN city TEXT DEFAULT \'\'",',
        '"ALTER TABLE workspaces ADD COLUMN city TEXT DEFAULT \'\'",\n        "ALTER TABLE workspaces ADD COLUMN payment_accounts TEXT DEFAULT \'\'",\n        "ALTER TABLE workspaces ADD COLUMN warranty_note TEXT DEFAULT \'Garantía de 180 días sobre mano de obra.\'",'
    )
    db_path.write_text(db_txt, encoding="utf-8")

pdf_path = BASE / "pdf_gen.py"
pdf_txt = pdf_path.read_text(encoding="utf-8")
if "payment_accounts" not in pdf_txt:
    pdf_txt = pdf_txt.replace(
        'if quote.get("notes"):',
        'if ws.get("payment_accounts"):\n        pdf.ln(3)\n        pdf.set_font("Helvetica", "B", 9)\n        pdf.cell(0, 5, f"Cuentas de pago: {ws[\'payment_accounts\']}", ln=True)\n    if ws.get("warranty_note"):\n        pdf.set_font("Helvetica", "", 9)\n        pdf.multi_cell(0, 5, f"Garantia: {ws[\'warranty_note\']}")\n    if quote.get("notes"):'
    )
    pdf_path.write_text(pdf_txt, encoding="utf-8")

app_code = r'''import hashlib, io, os, secrets, urllib.parse
from datetime import datetime
from functools import wraps
from flask import Flask, request, redirect, url_for, render_template_string, session, send_file, flash
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_conn, q, init_db, IS_PG
from pdf_gen import build_quote_pdf, fmt_money

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
APP_NAME = os.environ.get("APP_NAME", "Cotiza Global")

init_db()

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("ws_id"):
            return redirect(url_for("auth"))
        return fn(*args, **kwargs)
    return wrapper

def fetch_one(cur, sql, params=()):
    cur.execute(q(sql), params)
    row = cur.fetchone()
    return dict(row) if row else None

def fetch_all(cur, sql, params=()):
    cur.execute(q(sql), params)
    return [dict(r) for r in cur.fetchall()]

def fmt_cop_or_cur(minor, currency):
    val = (minor or 0) / 100.0
    if currency == "COP":
        return "$" + f"{int(round(val)):,}".replace(",", ".")
    return fmt_money(minor, currency)

LAYOUT = """<!doctype html><html lang="es"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="manifest" href="/static/manifest.json"><meta name="theme-color" content="#2563eb">
<title>{{ app_name }}</title>
<style>
  :root{--bg:#f1f5f9;--card:#ffffff;--line:#e2e8f0;--blue:#2563eb;--blue-d:#1d4ed8;--green:#16a34a;--amber:#d97706;--red:#dc2626;--text:#0f172a;--muted:#64748b}
  *{box-sizing:border-box}
  body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);margin:0;padding:12px 12px 86px;min-height:100vh}
  .wrap{max-width:560px;margin:0 auto}
  .kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px}
  .kpi{background:var(--card);border-radius:16px;padding:12px;box-shadow:0 2px 10px rgba(15,23,42,.05)}
  .kpi .lbl{font-size:12px;color:var(--muted);font-weight:600}
  .kpi .val{font-size:17px;font-weight:800;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .kpi.g .val{color:var(--green)} .kpi.a .val{color:var(--amber)} .kpi.b .val{color:var(--blue)}
  .card{background:var(--card);border-radius:18px;padding:16px;margin-bottom:12px;box-shadow:0 2px 12px rgba(15,23,42,.06)}
  h2,h3{margin:0 0 12px;font-size:19px;color:var(--text)}
  label{display:block;font-size:13px;font-weight:700;color:#334155;margin-top:12px}
  input,select,textarea{width:100%;padding:12px 14px;border-radius:12px;border:1px solid #cbd5e1;background:#fff;color:var(--text);font-size:15px;margin-top:6px}
  input:focus,select:focus,textarea:focus{outline:none;border-color:var(--blue);box-shadow:0 0 0 3px rgba(37,99,235,.14)}
  .btn{width:100%;padding:13px 16px;border-radius:12px;border:none;font-size:15px;font-weight:700;cursor:pointer;margin-top:12px;text-decoration:none;display:inline-flex;align-items:center;justify-content:center;gap:6px}
  .btn-primary{background:var(--blue);color:#fff} .btn-primary:hover{background:var(--blue-d)}
  .btn-yellow{background:#fde047;color:#1e293b}
  .btn-soft-b{background:#dbeafe;color:#1d4ed8;width:auto;padding:9px 14px;font-size:13px;margin:0}
  .btn-soft-g{background:#dcfce7;color:#15803d;width:auto;padding:9px 14px;font-size:13px;margin:0}
  .btn-soft-r{background:#fee2e2;color:#b91c1c;width:auto;padding:9px 14px;font-size:13px;margin:0}
  .btn-soft-n{background:#f1f5f9;color:#334155;width:auto;padding:9px 14px;font-size:13px;margin:0}
  .row-flex{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:10px}
  .item-row{display:grid;grid-template-columns:1.6fr .55fr .9fr auto;gap:6px;align-items:center;margin-top:8px}
  .item-row input{margin-top:0;padding:10px;font-size:14px}
  .item-del{background:#fee2e2;color:#dc2626;border:none;border-radius:10px;width:38px;height:40px;font-weight:800;cursor:pointer}
  .summary{background:#f8fafc;border:1px solid var(--line);border-radius:14px;padding:14px;margin-top:14px}
  .sum-line{display:flex;justify-content:space-between;align-items:center;padding:6px 0;font-size:15px}
  .sum-line input{width:140px;margin:0;text-align:right;font-weight:700}
  .badge{display:inline-block;padding:3px 9px;border-radius:8px;font-size:12px;font-weight:700;margin-left:6px}
  .st-pending,.st-sent,.st-approved{background:#fef3c7;color:#b45309}
  .st-paid{background:#dcfce7;color:#15803d}
  .st-cancelled{background:#fee2e2;color:#b91c1c}
  .actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
  .flash{background:#dcfce7;color:#166534;padding:12px 14px;border-radius:12px;font-weight:700;margin-bottom:12px;font-size:14px}
  .bottom-nav{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid var(--line);display:grid;grid-template-columns:repeat(3,1fr);z-index:50}
  .bottom-nav a{text-decoration:none;color:var(--muted);padding:10px 6px;text-align:center;font-size:13px;font-weight:700;border-bottom:3px solid transparent}
  .bottom-nav a.active{color:var(--blue);border-bottom-color:var(--blue)}
</style></head><body><div class="wrap">
  {% if session.get("ws_id") and kpis is defined %}
  <div class="kpis">
    <div class="kpi g"><div class="lbl">Cobrado Mes</div><div class="val">{{ kpis.paid }}</div></div>
    <div class="kpi a"><div class="lbl">Por Cobrar</div><div class="val">{{ kpis.pending }}</div></div>
    <div class="kpi b"><div class="lbl">Órdenes</div><div class="val">{{ kpis.count }}</div></div>
  </div>
  {% endif %}
  {% for m in get_flashed_messages() %}<div class="flash">{{ m }}</div>{% endfor %}
  {{ body|safe }}
</div>
{% if session.get("ws_id") %}
<nav class="bottom-nav">
  <a href="/" class="{{ 'active' if active_tab=='quote' else '' }}">+ Cotizar</a>
  <a href="/orders" class="{{ 'active' if active_tab=='orders' else '' }}">Órdenes</a>
  <a href="/profile" class="{{ 'active' if active_tab=='profile' else '' }}">Mi Negocio</a>
</nav>
{% endif %}
</body></html>"""

def get_kpis(cur, ws_id, currency):
    rows = fetch_all(cur, "SELECT status, total_minor, balance_minor FROM quotes WHERE workspace_id=?", (ws_id,))
    paid = sum(r["total_minor"] for r in rows if r["status"] == "paid")
    pending = sum(r.get("balance_minor", r["total_minor"]) for r in rows if r["status"] not in ("paid", "cancelled"))
    return {"paid": fmt_cop_or_cur(paid, currency), "pending": fmt_cop_or_cur(pending, currency), "count": len(rows)}

def render_page(body, active_tab="", kpis=None, **ctx):
    return render_template_string(LAYOUT, app_name=APP_NAME, active_tab=active_tab, kpis=kpis,
                                  body=render_template_string(body, **ctx))

@app.route("/health")
def health():
    return {"ok": True, "db": "postgres" if IS_PG else "sqlite"}

@app.route("/auth", methods=["GET", "POST"])
def auth():
    if request.method == "POST":
        mode = request.form.get("mode", "login")
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        conn = get_conn()
        cur = conn.cursor()
        if mode == "register":
            name = request.form.get("name", "Mi Negocio").strip()
            currency = request.form.get("currency", "COP").strip().upper()[:3]
            if fetch_one(cur, "SELECT id FROM workspaces WHERE email=?", (email,)):
                flash("Ese correo ya está registrado.")
            else:
                cur.execute(q("INSERT INTO workspaces (name,email,password_hash,default_currency) VALUES (?,?,?,?)"),
                            (name, email, generate_password_hash(pw), currency))
                conn.commit()
                ws = fetch_one(cur, "SELECT * FROM workspaces WHERE email=?", (email,))
                session["ws_id"] = ws["id"]
                conn.close()
                flash("Bienvenido.")
                return redirect(url_for("dashboard"))
        else:
            ws = fetch_one(cur, "SELECT * FROM workspaces WHERE email=?", (email,))
            if ws and check_password_hash(ws["password_hash"], pw):
                session["ws_id"] = ws["id"]
                conn.close()
                flash("Bienvenido de nuevo.")
                return redirect(url_for("dashboard"))
            flash("Credenciales inválidas.")
        conn.close()
    body = """
    <div class="card">
      <h2>Iniciar sesión</h2>
      <form method="post">
        <input type="hidden" name="mode" value="login">
        <label>Correo</label><input name="email" type="email" required placeholder="correo@negocio.com">
        <label>Contraseña</label><input name="password" type="password" required placeholder="••••••••">
        <button class="btn btn-primary" type="submit">Entrar</button>
      </form>
    </div>
    <div class="card">
      <h2>Registrar mi negocio</h2>
      <form method="post">
        <input type="hidden" name="mode" value="register">
        <label>Nombre comercial o tuyo</label><input name="name" required placeholder="Ej: Reparaciones Pro">
        <label>Correo</label><input name="email" type="email" required placeholder="correo@negocio.com">
        <label>Contraseña</label><input name="password" type="password" required placeholder="Mínimo 4 caracteres">
        <label>Moneda</label>
        <select name="currency">
          <option value="COP">COP ($)</option><option value="USD">USD</option><option value="MXN">MXN</option><option value="EUR">EUR</option>
        </select>
        <button class="btn btn-yellow" type="submit">Registrar mi negocio</button>
      </form>
    </div>"""
    return render_page(body)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth"))

@app.route("/", methods=["GET", "POST"])
@login_required
def dashboard():
    conn = get_conn()
    cur = conn.cursor()
    ws = fetch_one(cur, "SELECT * FROM workspaces WHERE id=?", (session["ws_id"],))

    if request.method == "POST":
        client_name = request.form.get("client_name", "").strip()
        client_phone = request.form.get("client_phone", "").strip()
        job_title = request.form.get("job_title", "").strip()
        descs = request.form.getlist("item_desc")
        qtys = request.form.getlist("item_qty")
        prices = request.form.getlist("item_price")
        advance_val = float(request.form.get("advance_amount", "0") or 0)

        items_parsed = []
        subtotal_minor = 0
        for d, qv, pv in zip(descs, qtys, prices):
            desc = (d or "").strip() or (job_title or "Servicio")
            qty = max(1, int(float(qv or 1)))
            unit_minor = int(round(float(pv or 0) * 100))
            if unit_minor > 0 or len(descs) == 1:
                items_parsed.append((desc, qty, unit_minor))
                subtotal_minor += qty * unit_minor

        tax_minor = int(round(subtotal_minor * ((ws.get("tax_rate_bps") or 0) / 10000.0)))
        total_minor = subtotal_minor + tax_minor
        advance_minor = max(0, min(total_minor, int(round(advance_val * 100))))
        balance_minor = total_minor - advance_minor
        adv_pct = int(round((advance_minor / total_minor) * 100)) if total_minor else 0

        slug = "ORD-" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(1).upper()
        cur.execute(q("""
            INSERT INTO quotes (workspace_id,slug,client_name,client_phone,currency,status,subtotal_minor,tax_minor,total_minor,advance_pct,advance_minor,balance_minor,notes)
            VALUES (?,?,?,?,?,'pending',?,?,?,?,?,?,?)
        """), (ws["id"], slug, client_name, client_phone, ws["default_currency"],
                subtotal_minor, tax_minor, total_minor, adv_pct, advance_minor, balance_minor, job_title))
        conn.commit()
        q_row = fetch_one(cur, "SELECT id FROM quotes WHERE slug=?", (slug,))
        for desc, qty, unit_minor in items_parsed:
            cur.execute(q("INSERT INTO quote_items (quote_id,description,qty,unit_price_minor) VALUES (?,?,?,?)"),
                        (q_row["id"], desc, qty, unit_minor))
        conn.commit()
        flash(f"Orden {slug} guardada.")
        conn.close()
        return redirect(url_for("orders"))

    kpis = get_kpis(cur, ws["id"], ws["default_currency"])
    conn.close()

    body = """
    <div class="card">
      <h2>Nueva Cotización / Orden</h2>
      <form method="post" id="quoteForm">
        <input name="client_name" required placeholder="Nombre del cliente (Ej: Carlos Pérez)">
        <input name="client_phone" placeholder="WhatsApp del cliente (Ej: 3151234567)">
        <input name="job_title" placeholder="Trabajo a realizar (Ej: Mantenimiento Aire Acondicionado)">

        <div class="row-flex">
          <span style="font-size:12px;font-weight:800;color:#64748b;letter-spacing:.4px">MANO DE OBRA Y REPUESTOS</span>
          <button type="button" class="btn btn-soft-b" onclick="addItem()">+ Agregar ítem</button>
        </div>

        <div id="itemsBox">
          <div class="item-row">
            <input name="item_desc" value="Mano de obra" placeholder="Descripción" required>
            <input name="item_qty" type="number" min="1" value="1" oninput="calc()">
            <input name="item_price" type="number" step="0.01" value="80000" oninput="calc()">
            <button type="button" class="item-del" onclick="delItem(this)">×</button>
          </div>
        </div>

        <div class="summary">
          <div class="sum-line"><span>Total Cotización:</span><strong id="sumTotal" style="font-size:20px">$80.000</strong></div>
          <div class="sum-line">
            <span>Anticipo / Abono ($):</span>
            <input name="advance_amount" id="advInput" type="number" step="0.01" min="0" value="0" oninput="calc()">
          </div>
          <div class="actions">
            <button type="button" class="btn btn-soft-n" onclick="setAdvPct(0)">0%</button>
            <button type="button" class="btn btn-soft-n" onclick="setAdvPct(30)">30%</button>
            <button type="button" class="btn btn-soft-n" onclick="setAdvPct(50)">50%</button>
            <button type="button" class="btn btn-soft-n" onclick="setAdvPct(100)">100%</button>
          </div>
          <div class="sum-line" style="margin-top:6px"><span>Saldo pendiente:</span><strong id="sumBal" style="color:#d97706;font-size:18px">$80.000</strong></div>
        </div>

        <button class="btn btn-primary" type="submit">Guardar y Generar PDF</button>
      </form>
    </div>

    <script>
      const CUR = "{{ ws['default_currency'] }}";
      function fmt(n){
        if(CUR === "COP") return "$" + Math.round(n).toLocaleString("es-CO");
        return CUR + " " + n.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
      }
      function getTotal(){
        let tot = 0;
        document.querySelectorAll("#itemsBox .item-row").forEach(row=>{
          const q = parseFloat(row.querySelector('[name="item_qty"]').value) || 0;
          const p = parseFloat(row.querySelector('[name="item_price"]').value) || 0;
          tot += q * p;
        });
        return tot;
      }
      function calc(){
        const tot = getTotal();
        const adv = Math.min(tot, Math.max(0, parseFloat(document.getElementById("advInput").value) || 0));
        const bal = tot - adv;
        document.getElementById("sumTotal").textContent = fmt(tot);
        document.getElementById("sumBal").textContent = fmt(bal);
      }
      function setAdvPct(pct){
        const tot = getTotal();
        document.getElementById("advInput").value = Math.round(tot * pct / 100);
        calc();
      }
      function addItem(){
        const div = document.createElement("div");
        div.className = "item-row";
        div.innerHTML = `<input name="item_desc" placeholder="Repuesto o servicio" required>
          <input name="item_qty" type="number" min="1" value="1" oninput="calc()">
          <input name="item_price" type="number" step="0.01" value="0" oninput="calc()">
          <button type="button" class="item-del" onclick="delItem(this)">×</button>`;
        document.getElementById("itemsBox").appendChild(div);
        calc();
      }
      function delItem(btn){
        const rows = document.querySelectorAll("#itemsBox .item-row");
        if(rows.length > 1){ btn.parentElement.remove(); calc(); }
      }
      calc();
    </script>"""
    return render_page(body, active_tab="quote", kpis=kpis, ws=ws)

@app.route("/orders", methods=["GET", "POST"])
@login_required
def orders():
    conn = get_conn()
    cur = conn.cursor()
    ws = fetch_one(cur, "SELECT * FROM workspaces WHERE id=?", (session["ws_id"],))

    if request.method == "POST":
        oid = int(request.form.get("id", "0"))
        action = request.form.get("action")
        if action == "paid":
            cur.execute(q("UPDATE quotes SET status='paid', balance_minor=0 WHERE id=? AND workspace_id=?"), (oid, ws["id"]))
            flash("Orden marcada como pagada.")
        elif action == "cancelled":
            cur.execute(q("UPDATE quotes SET status='cancelled' WHERE id=? AND workspace_id=?"), (oid, ws["id"]))
            flash("Cotización cancelada.")
        elif action == "delete":
            cur.execute(q("DELETE FROM quote_items WHERE quote_id=?"), (oid,))
            cur.execute(q("DELETE FROM quotes WHERE id=? AND workspace_id=?"), (oid, ws["id"]))
            flash("Cotización eliminada.")
        conn.commit()

    items = fetch_all(cur, "SELECT * FROM quotes WHERE workspace_id=? ORDER BY id DESC LIMIT 100", (ws["id"],))
    kpis = get_kpis(cur, ws["id"], ws["default_currency"])
    conn.close()

    base_url = request.host_url.rstrip("/")
    enriched = []
    for o in items:
        phone = "".join(ch for ch in (o.get("client_phone") or "") if ch.isdigit())
        if len(phone) == 10 and ws["default_currency"] == "COP":
            phone = "57" + phone
        pdf_url = f"{base_url}/q/{o['slug']}/pdf"
        msg = urllib.parse.quote(f"Hola {o['client_name']}, aquí tienes tu cotización {o['slug']} ({fmt_cop_or_cur(o['total_minor'], o['currency'])}): {pdf_url}")
        o["wa_url"] = f"https://wa.me/{phone}?text={msg}" if phone else f"https://wa.me/?text={msg}"
        enriched.append(o)

    body = """
    <div class="card">
      <h2>Órdenes y Cotizaciones</h2>
      {% for o in items %}
        <div style="border:1px solid var(--line);border-radius:16px;padding:14px;margin-bottom:12px">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
            <div>
              <strong style="font-size:15px">{{ o['slug'] }} — {{ o['client_name'] }}</strong>
              <span class="badge st-{{ o['status'] }}">{{ 'Pagada' if o['status']=='paid' else ('Cancelada' if o['status']=='cancelled' else 'Pendiente') }}</span>
            </div>
            <strong style="font-size:17px;white-space:nowrap">{{ fmt(o['total_minor'], o['currency']) }}</strong>
          </div>
          <div style="font-size:13px;color:var(--muted);margin-top:6px">
            {{ o['notes'] or 'Servicio' }} | Anticipo: {{ fmt(o.get('advance_minor',0), o['currency']) }} | Saldo: {{ fmt(o.get('balance_minor',0), o['currency']) }}
          </div>
          <a class="btn btn-yellow" href="{{ o['wa_url'] }}" target="_blank" onclick="fetch('/q/{{ o['slug'] }}/pdf').then(r=>r.blob()).then(b=>{const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='{{ o['slug'] }}.pdf';a.click();})">
            Descargar PDF y enviar por WhatsApp
          </a>
          <div class="actions">
            <a class="btn btn-soft-b" href="/q/{{ o['slug'] }}/pdf" download="{{ o['slug'] }}.pdf">PDF</a>
            <form method="post" style="display:inline"><input type="hidden" name="id" value="{{ o['id'] }}"><button class="btn btn-soft-g" name="action" value="paid">Marcar como pagada</button></form>
            <form method="post" style="display:inline"><input type="hidden" name="id" value="{{ o['id'] }}"><button class="btn btn-soft-r" name="action" value="cancelled">Cancelar cotización</button></form>
            <form method="post" style="display:inline"><input type="hidden" name="id" value="{{ o['id'] }}"><button class="btn btn-soft-n" name="action" value="delete">Eliminar cotización</button></form>
          </div>
        </div>
      {% else %}<p style="color:var(--muted)">Aún no tienes órdenes.</p>{% endfor %}
    </div>"""
    return render_page(body, active_tab="orders", kpis=kpis, items=enriched, fmt=fmt_cop_or_cur)

@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    conn = get_conn()
    cur = conn.cursor()
    if request.method == "POST":
        cur.execute(q("""
            UPDATE workspaces SET name=?, phone=?, city=?, payment_accounts=?, warranty_note=?, default_currency=? WHERE id=?
        """), (
            request.form.get("name", "").strip(),
            request.form.get("phone", "").strip(),
            request.form.get("city", "").strip(),
            request.form.get("payment_accounts", "").strip(),
            request.form.get("warranty_note", "").strip(),
            request.form.get("default_currency", "COP").strip().upper()[:3],
            session["ws_id"],
        ))
        conn.commit()
        flash("Datos del negocio guardados.")
    ws = fetch_one(cur, "SELECT * FROM workspaces WHERE id=?", (session["ws_id"],))
    kpis = get_kpis(cur, ws["id"], ws["default_currency"])
    conn.close()
    body = """
    <div class="card">
      <h2>Datos de tu Negocio (Salen en el PDF)</h2>
      <form method="post">
        <label>Nombre comercial o tuyo</label><input name="name" value="{{ ws['name'] }}" required>
        <label>Teléfono / WhatsApp</label><input name="phone" value="{{ ws.get('phone','') }}">
        <label>Ciudad</label><input name="city" value="{{ ws.get('city','') }}">
        <label>Cuentas para recibir pagos (Nequi / Bancolombia)</label><input name="payment_accounts" value="{{ ws.get('payment_accounts','') }}">
        <label>Nota de garantía o condiciones</label><textarea name="warranty_note" rows="3">{{ ws.get('warranty_note','') }}</textarea>
        <label>Moneda</label>
        <select name="default_currency">
          <option value="{{ ws['default_currency'] }}">{{ ws['default_currency'] }}</option>
          <option value="COP">COP</option><option value="USD">USD</option><option value="MXN">MXN</option><option value="EUR">EUR</option>
        </select>
        <button class="btn btn-primary" type="submit">Guardar Datos del Negocio</button>
      </form>
      <a class="btn btn-soft-r" style="width:100%;margin-top:12px" href="/logout">Cerrar sesión</a>
    </div>"""
    return render_page(body, active_tab="profile", kpis=kpis, ws=ws)

@app.route("/q/<slug>")
def public_quote(slug):
    return redirect(url_for("quote_pdf", slug=slug))

@app.route("/q/<slug>/pdf")
def quote_pdf(slug):
    conn = get_conn()
    cur = conn.cursor()
    quote = fetch_one(cur, "SELECT * FROM quotes WHERE slug=?", (slug,))
    if not quote:
        conn.close()
        return "No encontrado", 404
    ws = fetch_one(cur, "SELECT * FROM workspaces WHERE id=?", (quote["workspace_id"],))
    items = fetch_all(cur, "SELECT * FROM quote_items WHERE quote_id=?", (quote["id"],))
    conn.close()
    pdf_bytes = build_quote_pdf(ws, quote, items)
    return send_file(io.BytesIO(pdf_bytes), mimetype="application/pdf",
                     as_attachment=True, download_name=f"{slug}.pdf")
'''

(BASE / "app.py").write_text(app_code, encoding="utf-8")
print("Interfaz CotizaPro + 3 pestañas + sesión lista.")
