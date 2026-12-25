import json
import os
import sqlite3
from datetime import datetime
from functools import wraps
from io import BytesIO
from urllib.parse import quote
from flask import Flask, request, redirect, url_for, session, send_file, render_template_string
from werkzeug.security import generate_password_hash, check_password_hash
from fpdf import FPDF

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH") or os.path.join(BASE_DIR, "Cotiza Pro.db")
app.secret_key = os.environ.get("SECRET_KEY") or "servuyec_clave_2026_cambia_en_produccion"

FREE_QUOTA = int(os.environ.get("FREE_QUOTA") or 5)
PRECIO_PRO_COP = os.environ.get("PRECIO_PRO_COP") or "29900"
COBRO_APP_METODO = os.environ.get("COBRO_APP_METODO") or "Nequi Bre-B"
COBRO_APP_CUENTA = os.environ.get("LLAVE_BREB") or "@NEQUIOSC90242"



DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()

class _PgCursorProxy:
    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None

    def execute(self, sql, params=()):
        q = sql.replace("?", "%s")
        q_up = q.strip().upper()
        is_insert = q_up.startswith("INSERT INTO") and "RETURNING" not in q_up
        if is_insert:
            q = q.rstrip().rstrip(";") + " RETURNING id;"
        self._cur.execute(q, params)
        if is_insert:
            row = self._cur.fetchone()
            if row:
                self.lastrowid = row["id"] if isinstance(row, dict) else row[0]
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

class _PgConnProxy:
    def __init__(self, raw_conn):
        self._raw = raw_conn

    def cursor(self):
        import psycopg2.extras
        return _PgCursorProxy(self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor))

    def execute(self, sql, params=()):
        cur = self.cursor()
        return cur.execute(sql, params)

    def commit(self):
        self._raw.commit()

    def close(self):
        self._raw.close()

def get_conn():
    if DATABASE_URL:
        import psycopg2
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
        raw = psycopg2.connect(url)
        return _PgConnProxy(raw)
    carpeta = os.path.dirname(DB_PATH)
    if carpeta:
        os.makedirs(carpeta, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    pk = "SERIAL PRIMARY KEY" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS usuarios (
            id {pk},
            acceso TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            nombre_comercial TEXT NOT NULL DEFAULT 'Mi Negocio',
            telefono TEXT NOT NULL DEFAULT '',
            ciudad TEXT NOT NULL DEFAULT 'Cali, Colombia',
            cuentas_pago TEXT NOT NULL DEFAULT '',
            nota_garantia TEXT NOT NULL DEFAULT 'Garantía de 30 días sobre mano de obra.',
            cotizaciones_restantes INTEGER NOT NULL DEFAULT 5,
            plan_pro INTEGER NOT NULL DEFAULT 0,
            pro_expires_at TEXT,
            activation_code TEXT,
            creado_en TEXT NOT NULL,
            actualizado_en TEXT NOT NULL
        );
    """)
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS ordenes (
            id {pk},
            usuario_id INTEGER NOT NULL,
            numero_orden TEXT NOT NULL UNIQUE,
            cliente_nombre TEXT NOT NULL DEFAULT '',
            cliente_whatsapp TEXT NOT NULL DEFAULT '',
            trabajo TEXT NOT NULL DEFAULT '',
            items_json TEXT NOT NULL DEFAULT '[]',
            total REAL NOT NULL DEFAULT 0,
            anticipo REAL NOT NULL DEFAULT 0,
            saldo REAL NOT NULL DEFAULT 0,
            estado TEXT NOT NULL DEFAULT 'Pendiente',
            pago_metodo_snapshot TEXT NOT NULL DEFAULT '',
            telefono_snapshot TEXT NOT NULL DEFAULT '',
            creado_en TEXT NOT NULL,
            FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
        );
    """)
    conn.commit()
    conn.close()
init_db()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "usuario_id" not in session:
            return redirect(url_for("auth"))
        return fn(*args, **kwargs)
    return wrapper


def get_usuario():
    uid = session.get("usuario_id")
    if not uid:
        return None
    conn = get_conn()
    row = conn.execute("SELECT * FROM usuarios WHERE id = ?;", (uid,)).fetchone()
    if not row:
        conn.close()
        return None
    u = dict(row)
    try:
        from pro_nequi import get_plan_status
        st = get_plan_status(conn, uid)
        u["plan_pro"] = 1 if st.get("pro_active") else 0
        u["pro_expires_at"] = st["expires_at"].strftime("%Y-%m-%d %H:%M UTC") if st.get("expires_at") else None
    except Exception:
        pass
    conn.close()
    return u


def safe_pdf(txt) -> str:
    if txt is None:
        return ""
    return str(txt).encode("latin-1", errors="replace").decode("latin-1")


def fmt_cop(val) -> str:
    try:
        n = float(val or 0)
    except (TypeError, ValueError):
        n = 0.0
    return f"${n:,.0f}".replace(",", ".")


AUTH_TEMPLATE = """
<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CotizaPro</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
           background: #f1f5f9; color: #0f172a; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 16px; }
    .box { width: 100%; max-width: 420px; background: #ffffff; border-radius: 18px; padding: 28px 22px;
           box-shadow: 0 10px 25px rgba(15, 23, 42, 0.08); }
    h1 { margin: 0 0 6px; text-align: center; color: #1d4ed8; font-size: 30px; }
    .sub { text-align: center; color: #475569; font-size: 14px; margin-bottom: 20px; line-height: 1.4; }
    .tabs { display: grid; grid-template-columns: 1fr 1fr; background: #f1f5f9; padding: 4px; border-radius: 12px; margin-bottom: 18px; }
    .tab-btn { border: none; background: transparent; padding: 10px; border-radius: 9px; font-weight: 700; font-size: 14px; color: #475569; cursor: pointer; }
    .tab-btn.active { background: #ffffff; color: #1d4ed8; box-shadow: 0 2px 6px rgba(0,0,0,0.06); }
    label { display: block; font-size: 14px; font-weight: 600; color: #1e293b; margin-top: 12px; margin-bottom: 5px; }
    input { width: 100%; padding: 12px 14px; border-radius: 10px; border: 1px solid #cbd5e1; font-size: 15px; color: #0f172a; background: #fff; }
    input:focus { outline: none; border-color: #2563eb; }
    .primary-btn { width: 100%; margin-top: 18px; padding: 13px; border: none; border-radius: 12px;
                   background: #2563eb; color: #fff; font-size: 16px; font-weight: 700; cursor: pointer; }
    .err { background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; padding: 10px 12px; border-radius: 10px; margin-bottom: 12px; font-size: 14px; }
    .hidden { display: none; }
  </style>
<link rel="manifest" href="/manifest.json"><link rel="icon" href="/static/icon-192.png"><style id="cotiza-pro-hook-style">
.brand-hook-wrap{display:inline-flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap;margin:0 auto 6px}
.brand-hook-title{font-size:clamp(2rem,7vw,2.75rem);font-weight:900;letter-spacing:-0.03em;line-height:1;background:linear-gradient(135deg,#0f172a 0%,#1d4ed8 48%,#0284c7 100%);-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 6px 18px rgba(29,78,216,.24))}
.brand-hook-badge{font-size:.72rem;font-weight:800;letter-spacing:.12em;text-transform:uppercase;padding:4px 9px;border-radius:999px;color:#fef08a;background:linear-gradient(135deg,#0f172a,#1e3a8a);border:1px solid rgba(250,204,21,.55);box-shadow:0 4px 12px rgba(15,23,42,.22)}
</style>
  <meta property="og:title" content="CotizaPro">
  <meta name="twitter:title" content="CotizaPro">
  <meta property="og:description" content="Cotizaciones PDF, control de saldos y cobros por WhatsApp">
  <meta name="twitter:description" content="Cotizaciones PDF, control de saldos y cobros por WhatsApp">
  <meta property="og:image" content="https://cotiza-pro-1-d6i7.onrender.com/static/icon-512.png?v=20261223b">
  <meta name="twitter:image" content="https://cotiza-pro-1-d6i7.onrender.com/static/icon-512.png?v=20261223b">
  <meta property="og:image:secure_url" content="https://cotiza-pro-1-d6i7.onrender.com/static/icon-512.png?v=20261223b">
  <meta property="og:site_name" content="CotizaPro">
</head>
<body>
  <div class="box">
    <h1><span class="brand-hook-wrap"><span class="brand-hook-title">Cotiza Pro</span><span class="brand-hook-badge">⚡ FLASH</span></span></h1>
    <div class="sub">Cotizaciones PDF, control de saldos y cobros por WhatsApp</div>

    {% if error %}<div class="err">{{ error }}</div>{% endif %}

    <div class="tabs">
      <button type="button" id="btnLogin" class="tab-btn {% if modo != 'registro' %}active{% endif %}" onclick="setModo('login')">Iniciar Sesión</button>
      <button type="button" id="btnReg" class="tab-btn {% if modo == 'registro' %}active{% endif %}" onclick="setModo('registro')">Crear Cuenta</button>
    </div>

    <form id="formLogin" method="POST" action="{{ url_for('login') }}" class="{% if modo == 'registro' %}hidden{% endif %}">
      <label>Correo o celular de acceso</label>
      <input type="text" name="acceso" placeholder="Ej: 3151234567 o correo@ejemplo.com" required>

      <label>Contraseña</label>
      <input type="password" name="password" placeholder="Mínimo 4 caracteres" required>

      <button type="submit" class="primary-btn">Entrar a mi cuenta</button>
    </form>

    <form id="formReg" method="POST" action="{{ url_for('registro') }}" class="{% if modo != 'registro' %}hidden{% endif %}">
      <label>Correo o celular de acceso</label>
      <input type="text" name="acceso" placeholder="Ej: 3151234567 o correo@ejemplo.com" required>

      <label>Contraseña</label>
      <input type="password" name="password" placeholder="Mínimo 4 caracteres" required>

      <label>Nombre comercial o tuyo</label>
      <input type="text" name="nombre_comercial" placeholder="Ej: Nora loiza" required>

      <label>Teléfono / WhatsApp (sale en el PDF)</label>
      <input type="text" name="telefono" placeholder="Ej: 3151234567">

      <label>Ciudad</label>
      <input type="text" name="ciudad" value="Cali, Colombia">

      <label>Cuentas para recibir pagos (Nequi / Bancolombia)</label>
      <input type="text" name="cuentas_pago" placeholder="Ej: Nequi 3151234567 / Bancolombia Ahorros ...">

      <button type="submit" class="primary-btn">Crear cuenta ({{ free_quota }} cotizaciones gratis)</button>
    </form>
  </div>

  <script>
    function setModo(m) {
      const esReg = m === 'registro';
      document.getElementById('formLogin').classList.toggle('hidden', esReg);
      document.getElementById('formReg').classList.toggle('hidden', !esReg);
      document.getElementById('btnLogin').classList.toggle('active', !esReg);
      document.getElementById('btnReg').classList.toggle('active', esReg);
    }
  
    async function compartirPdfWhatsapp(btn) {
      const pdfUrl = btn.getAttribute('data-pdf-url');
      const filename = btn.getAttribute('data-filename') || 'cotizacion.pdf';
      const wspText = btn.getAttribute('data-wsp-text') || '';
      const tel = btn.getAttribute('data-tel') || '';

      try {
        const resp = await fetch(pdfUrl, { credentials: 'same-origin' });
        if (!resp.ok) throw new Error('No se pudo obtener el PDF');
        const blob = await resp.blob();
        const file = new File([blob], filename, { type: 'application/pdf' });

        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          await navigator.share({
            files: [file],
            title: filename,
            text: wspText
          });
          return;
        }

        // Respaldo: descarga el PDF automáticamente y abre WhatsApp con el mensaje listo para adjuntar el archivo
        const tempUrl = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = tempUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(tempUrl), 4000);
      } catch (e) {
        const a = document.createElement('a');
        a.href = pdfUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
      }

      const waBase = tel ? `https://wa.me/${tel}` : 'https://wa.me/';
      window.open(`${waBase}?text=${encodeURIComponent(wspText)}`, '_blank');
    }

  </script>
<script>if("serviceWorker"in navigator){window.addEventListener("load",()=>navigator.serviceWorker.register("/sw.js",{scope:"/"}).catch(()=>{}));}</script></body>
</html>
"""

APP_TEMPLATE = """
<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Cotiza Pro — {{ usuario.nombre_comercial }}</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
           background: #f1f5f9; color: #0f172a; padding-bottom: 84px; }
    .header { background: linear-gradient(135deg, #2563eb, #1d4ed8); color: #ffffff; padding: 18px 16px 20px; }
    .header-inner { max-width: 680px; margin: 0 auto; display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
    .user-title { margin: 0; font-size: 22px; font-weight: 800; }
    .plan-sub { margin-top: 4px; font-size: 13px; color: #dbeafe; }
    .header-actions { display: flex; align-items: center; gap: 8px; }
    .pro-btn { border: none; background: #fbbf24; color: #0f172a; font-weight: 800; font-size: 13px;
               padding: 8px 12px; border-radius: 10px; cursor: pointer; }
    .logout-btn { text-decoration: none; background: rgba(255,255,255,0.18); color: #fff; font-weight: 700;
                  font-size: 13px; padding: 8px 12px; border-radius: 10px; }

    .container { max-width: 680px; margin: 0 auto; padding: 14px; }
    .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 14px; }
    .stat-card { background: #ffffff; border-radius: 14px; padding: 12px 10px; box-shadow: 0 2px 8px rgba(15,23,42,0.05); }
    .stat-label { font-size: 12px; color: #64748b; font-weight: 600; }
    .stat-val { font-size: 20px; font-weight: 800; margin-top: 4px; }
    .c-green { color: #16a34a; }
    .c-amber { color: #d97706; }
    .c-blue { color: #2563eb; }

    .card { background: #ffffff; border-radius: 16px; padding: 18px 16px; margin-bottom: 14px;
            box-shadow: 0 2px 10px rgba(15,23,42,0.05); }
    .card h2 { margin: 0 0 14px; font-size: 18px; color: #0f172a; }
    label { display: block; font-size: 13px; font-weight: 700; color: #334155; margin-top: 12px; margin-bottom: 5px; }
    input, textarea { width: 100%; padding: 11px 13px; border-radius: 10px; border: 1px solid #cbd5e1;
                      font-size: 15px; color: #0f172a; background: #ffffff; }
    input:focus, textarea:focus { outline: none; border-color: #2563eb; }

    .items-head { display: flex; justify-content: space-between; align-items: center; margin-top: 14px; margin-bottom: 8px; }
    .items-title { font-size: 12px; font-weight: 800; letter-spacing: 0.4px; color: #64748b; text-transform: uppercase; }
    .add-item-btn { border: none; background: #eff6ff; color: #2563eb; font-weight: 700; font-size: 13px;
                    padding: 7px 12px; border-radius: 9px; cursor: pointer; }
    .item-row { display: grid; grid-template-columns: 1fr 64px 96px 32px; gap: 6px; align-items: center; margin-bottom: 8px; }
    .item-row input { margin-top: 0; padding: 9px 10px; font-size: 14px; }
    .del-btn { border: none; background: #fee2e2; color: #dc2626; font-weight: 800; height: 38px; border-radius: 8px; cursor: pointer; }

    .summary-box { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 14px; padding: 14px; margin-top: 14px; }
    .sum-line { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; font-size: 15px; }
    .sum-total { font-size: 20px; font-weight: 800; color: #0f172a; }
    .saldo-val { font-size: 18px; font-weight: 800; color: #ea580c; }
    .abono-input { width: 130px !important; text-align: right; font-weight: 700; padding: 8px 10px !important; }

    .submit-main { width: 100%; margin-top: 14px; padding: 14px; border: none; border-radius: 12px;
                   background: #2563eb; color: #ffffff; font-size: 16px; font-weight: 800; cursor: pointer; }

    .msg-ok { background: #dcfce7; color: #166534; padding: 11px 14px; border-radius: 12px; margin-bottom: 12px; font-weight: 600; font-size: 14px; }
    .msg-warn { background: #fef3c7; color: #92400e; padding: 12px 14px; border-radius: 12px; margin-bottom: 12px; font-size: 14px; line-height: 1.45; }

    .orden-card { border: 1px solid #e2e8f0; border-radius: 12px; padding: 12px; margin-bottom: 10px; background: #f8fafc; }
    .orden-top { display: flex; justify-content: space-between; font-weight: 800; font-size: 15px; }
    .orden-meta { font-size: 13px; color: #475569; margin-top: 4px; }
    .orden-btns { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
    .mini-btn { text-decoration: none; border: none; padding: 8px 12px; border-radius: 9px; font-size: 13px; font-weight: 700; cursor: pointer; }
    .b-pdf { background: #fef08a; color: #0f172a; }
    .b-wsp { background: #16a34a; color: #ffffff; }
    .b-pay { background: #dbeafe; color: #1d4ed8; }
    .b-cancel { background: #fee2e2; color: #b91c1c; }
    .estado-pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 800; margin-left: 6px; }
    .st-pendiente { background: #fef3c7; color: #92400e; }
    .st-pagada { background: #dcfce7; color: #166534; }
    .st-cancelada { background: #fee2e2; color: #991b1b; }

    .bottom-nav { position: fixed; bottom: 0; left: 0; right: 0; background: #ffffff; border-top: 1px solid #e2e8f0;
                  display: grid; grid-template-columns: repeat(3, 1fr); z-index: 20; }
    .nav-item { border: none; background: transparent; padding: 10px 6px; font-size: 13px; font-weight: 700;
                color: #64748b; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 2px; }
    .nav-item.active { color: #2563eb; border-top: 3px solid #2563eb; }

    .modal-bg { position: fixed; inset: 0; background: rgba(15,23,42,0.55); display: none; align-items: center; justify-content: center; padding: 16px; z-index: 50; }
    .modal-bg.show { display: flex; }
    .modal-box { width: 100%; max-width: 430px; background: #fff; border-radius: 16px; padding: 20px; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="header">
    <div class="header-inner">
      <div>
        <div class="user-title">{{ usuario.nombre_comercial }}</div>
        <div class="plan-sub">
          {% if usuario.plan_pro %}
            Plan PRO Activo
          {% else %}
            Plan Gratis ({{ usuario.cotizaciones_restantes }}/{{ free_quota }} libres)
          {% endif %}
        </div>
      </div>
      <div class="header-actions">
        <button type="button" class="pro-btn" onclick="abrirPro()">&#9733; PRO</button>
        <a href="{{ url_for('logout') }}" class="logout-btn">Salir</a>
      </div>
    </div>
  </div>

  <div class="container">
    {% if msg %}<div class="msg-ok">{{ msg }}</div>{% endif %}
    {% if warn %}<div class="msg-warn">{{ warn }}</div>{% endif %}

    <div class="stats">
      <div class="stat-card">
        <div class="stat-label">Cobrado Mes</div>
        <div class="stat-val c-green">{{ fmt_cop(cobrado_mes) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Por Cobrar</div>
        <div class="stat-val c-amber">{{ fmt_cop(por_cobrar) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Órdenes</div>
        <div class="stat-val c-blue">{{ ordenes|length }}</div>
      </div>
    </div>

    <!-- PESTAÑA 1: COTIZAR -->
    <div id="sec-cotizar" class="card {% if tab != 'cotizar' %}hidden{% endif %}">
      <h2>Nueva Cotización / Orden</h2>
      <form method="POST" action="{{ url_for('crear_orden') }}" onsubmit="serializarItems()">
        <input type="text" name="cliente_nombre" placeholder="Nombre del cliente (Ej: Carlos Pérez)" required>
        <input type="text" name="cliente_whatsapp" placeholder="WhatsApp del cliente (Ej: 3151234567)" style="margin-top:10px;">
        <input type="text" name="trabajo" placeholder="Trabajo a realizar (Ej: Mantenimiento Aire Acondicionado)" style="margin-top:10px;" required>

        <div class="items-head">
          <span class="items-title">MANO DE OBRA Y REPUESTOS</span>
          <button type="button" class="add-item-btn" onclick="agregarFila()">+ Agregar ítem</button>
        </div>

        <div id="itemsContainer">
          <div class="item-row">
            <input type="text" class="it-desc" placeholder="Descripción del ítem" value="Mano de obra especializada" oninput="recalcular()">
            <input type="number" class="it-cant" placeholder="Cant" value="1" min="0.1" step="0.1" oninput="recalcular()">
            <input type="number" class="it-precio" placeholder="Valor" value="80000" min="0" step="100" oninput="recalcular()">
            <button type="button" class="del-btn" onclick="borrarFila(this)">&times;</button>
          </div>
        </div>

        <input type="hidden" name="items_json" id="itemsJsonInput">

        <div class="summary-box">
          <div class="sum-line">
            <span>Total Cotización:</span>
            <span id="totalDisplay" class="sum-total">$80.000</span>
          </div>
          <div class="sum-line">
            <span>Anticipo / Abono ($):</span>
            <input type="number" name="anticipo" id="anticipoInput" class="abono-input" value="0" min="0" step="100" oninput="recalcular()">
          </div>
          <div class="sum-line" style="margin-bottom:0;">
            <span>Saldo pendiente:</span>
            <span id="saldoDisplay" class="saldo-val">$80.000</span>
          </div>
        </div>

        <button type="submit" class="submit-main">Guardar y Generar PDF</button>
      </form>
    </div>

    <!-- PESTAÑA 2: ÓRDENES -->
    <div id="sec-ordenes" class="card {% if tab != 'ordenes' %}hidden{% endif %}">
      <h2>Órdenes y Cotizaciones</h2>
      {% for o in ordenes %}
        {% set st = (o.estado or 'Pendiente') %}
        <div class="orden-card">
          <div class="orden-top">
            <span>
              {{ o.numero_orden }} — {{ o.cliente_nombre }}
              <span class="estado-pill {% if st == 'Pagada' %}st-pagada{% elif st == 'Cancelada' %}st-cancelada{% else %}st-pendiente{% endif %}">{{ st }}</span>
            </span>
            <span>{{ fmt_cop(o.total) }}</span>
          </div>
          <div class="orden-meta">
            {{ o.trabajo }} | Anticipo: {{ fmt_cop(o.anticipo) }} | Saldo: <strong>{{ fmt_cop(o.saldo) }}</strong> | {{ o.creado_en }}
          </div>
          <div class="orden-btns">
            <a href="{{ url_for('descargar_pdf', orden_id=o.id) }}" class="mini-btn b-pdf">Descargar PDF y enviar por WhatsApp</a>
        <form method="POST" action="{{ url_for('marcar_pagada', orden_id=o.id) }}" style="display:inline;"><input type="hidden" name="factura_terminacion" value="1"><button type="submit" class="mini-btn b-pay">Pagada</button></form>
        <form method="POST" action="{{ url_for('eliminar_orden', orden_id=o.id) }}" style="display:inline;" onsubmit="return confirm('¿Eliminar esta cotización?');"><button type="submit" class="mini-btn b-del">Eliminar cotización</button></form>
            {% set wsp_msg = "Hola " ~ o.cliente_nombre ~ ", cotización " ~ o.numero_orden ~ " (" ~ o.trabajo ~ ") por " ~ fmt_cop(o.total) ~ ", saldo pendiente " ~ fmt_cop(o.saldo) ~ ". Consignar a: " ~ (usuario.cuentas_pago or usuario.telefono or "consultar") ~ "." %}
            {% set tel_clean = (o.cliente_whatsapp or '') | replace(' ', '') | replace('-', '') | replace('+', '') %}
            {% if st != 'Pagada' and st != 'Cancelada' %}
              <form method="POST" action="{{ url_for('marcar_pagada', orden_id=o.id) }}" style="display:inline; margin:0;">
                <button type="submit" class="mini-btn b-pay">Marcar como pagada</button>
              </form>
            {% endif %}
            {% if st != 'Cancelada' %}
              <form method="POST" action="{{ url_for('cancelar_orden', orden_id=o.id) }}" style="display:inline; margin:0;" onsubmit="return confirm('¿Cancelar esta cotización?');">
                <button type="submit" class="mini-btn b-cancel">Cancelar cotización</button>
              </form>
            {% endif %}
          </div>
        </div>
      {% else %}
        <p style="color:#64748b;">Aún no tienes órdenes registradas. Crea una en la pestaña Cotizar.</p>
      {% endfor %}
    </div>

    <!-- PESTAÑA 3: MI NEGOCIO -->
    <div id="sec-negocio" class="card {% if tab != 'negocio' %}hidden{% endif %}">
      <h2>Datos de tu Negocio (Salen en el PDF)</h2>
      <form method="POST" action="{{ url_for('guardar_negocio') }}">
        <label>Nombre comercial o tuyo</label>
        <input type="text" name="nombre_comercial" value="{{ usuario.nombre_comercial }}" required>

        <label>Teléfono / WhatsApp</label>
        <input type="text" name="telefono" value="{{ usuario.telefono }}" placeholder="Ej: 3151234567">

        <label>Ciudad</label>
        <input type="text" name="ciudad" value="{{ usuario.ciudad }}" placeholder="Ej: Cali, Colombia">

        <label>Cuentas para recibir pagos (Nequi / Bancolombia)</label>
        <input type="text" name="cuentas_pago" value="{{ usuario.cuentas_pago }}" placeholder="Ej: Nequi 3151234567 / Bancolombia ...">

        <label>Nota de garantía o condiciones</label>
        <textarea name="nota_garantia" rows="3" placeholder="Ej: Garantía de 30 días sobre mano de obra.">{{ usuario.nota_garantia }}</textarea>

        <button type="submit" class="submit-main">Guardar Datos del Negocio</button>
      </form>
    </div>
  </div>

  <!-- MODAL CONSIGNACIÓN PARA COTIZACIONES LIBRES / PRO -->
  <div id="proModal" class="modal-bg" onclick="if(event.target===this) cerrarPro()">
    <div class="modal-box">
      <h2 style="margin:0 0 8px;">Cotizaciones Libres / Plan PRO</h2>
      <p style="font-size:14px; color:#475569; line-height:1.45;">
        Para habilitar o recargar cotizaciones libres (plan de referencia <strong>{{ fmt_cop(precio_pro) }} COP</strong>), consigna a la cuenta de la aplicación:
      </p>
      <div style="background:#eff6ff; border:1px solid #bfdbfe; border-radius:10px; padding:12px; font-size:14px; color:#1e3a8a;">
        <strong>Medio:</strong> {{ cobro_app_metodo }}<br>
        <strong>Cuenta / Llave:</strong> {{ cobro_app_cuenta }}
      </div>
      <button type="button" class="submit-main" onclick="cerrarPro()">Entendido</button>
    </div>
  </div>

  <nav class="bottom-nav">
    <button type="button" id="nav-cotizar" class="nav-item {% if tab == 'cotizar' %}active{% endif %}" onclick="irTab('cotizar')">
      <span>+ Cotizar</span>
    </button>
    <button type="button" id="nav-ordenes" class="nav-item {% if tab == 'ordenes' %}active{% endif %}" onclick="irTab('ordenes')">
      <span>&#128203; Órdenes</span>
    </button>
    <button type="button" id="nav-negocio" class="nav-item {% if tab == 'negocio' %}active{% endif %}" onclick="irTab('negocio')">
      <span>&#9881; Mi Negocio</span>
    </button>
  </nav>

  <script>
    function irTab(t) {
      ['cotizar', 'ordenes', 'negocio'].forEach(k => {
        document.getElementById('sec-' + k).classList.toggle('hidden', k !== t);
        document.getElementById('nav-' + k).classList.toggle('active', k === t);
      });
    }
    function abrirPro() { document.getElementById('proModal').classList.add('show'); }
    function cerrarPro() { document.getElementById('proModal').classList.remove('show'); }

    function formatoPesos(num) {
      const n = Math.round(Number(num) || 0);
      return '$' + n.toString().replace(/\\B(?=(\\d{3})+(?!\\d))/g, '.');
    }

    function agregarFila() {
      const cont = document.getElementById('itemsContainer');
      const div = document.createElement('div');
      div.className = 'item-row';
      div.innerHTML = `
        <input type="text" class="it-desc" placeholder="Descripción del ítem" oninput="recalcular()">
        <input type="number" class="it-cant" placeholder="Cant" value="1" min="0.1" step="0.1" oninput="recalcular()">
        <input type="number" class="it-precio" placeholder="Valor" value="0" min="0" step="100" oninput="recalcular()">
        <button type="button" class="del-btn" onclick="borrarFila(this)">&times;</button>
      `;
      cont.appendChild(div);
      recalcular();
    }

    function borrarFila(btn) {
      const filas = document.querySelectorAll('#itemsContainer .item-row');
      if (filas.length > 1) {
        btn.parentElement.remove();
        recalcular();
      }
    }

    function recalcular() {
      let total = 0;
      document.querySelectorAll('#itemsContainer .item-row').forEach(row => {
        const cant = parseFloat(row.querySelector('.it-cant').value) || 0;
        const precio = parseFloat(row.querySelector('.it-precio').value) || 0;
        total += cant * precio;
      });
      const anticipo = parseFloat(document.getElementById('anticipoInput').value) || 0;
      const saldo = Math.max(0, total - anticipo);
      document.getElementById('totalDisplay').textContent = formatoPesos(total);
      document.getElementById('saldoDisplay').textContent = formatoPesos(saldo);
    }

    function serializarItems() {
      const lista = [];
      document.querySelectorAll('#itemsContainer .item-row').forEach(row => {
        const desc = (row.querySelector('.it-desc').value || '').trim();
        const cant = parseFloat(row.querySelector('.it-cant').value) || 0;
        const precio = parseFloat(row.querySelector('.it-precio').value) || 0;
        if (desc || precio > 0) {
          lista.push({ descripcion: desc || 'Ítem', cantidad: cant, precio: precio, subtotal: cant * precio });
        }
      });
      document.getElementById('itemsJsonInput').value = JSON.stringify(lista);
    }

    recalcular();
  </script>
</body>
</html>
"""


@app.route("/", methods=["GET"])
def index():
    if "usuario_id" not in session:
        return redirect(url_for("auth"))
    usuario = get_usuario()
    if not usuario:
        session.clear()
        return redirect(url_for("auth"))

    conn = get_conn()
    ordenes = [
        dict(r) for r in conn.execute(
            "SELECT * FROM ordenes WHERE usuario_id = ? ORDER BY id DESC;",
            (usuario["id"],)
        ).fetchall()
    ]
    conn.close()

    cobrado_mes = sum(
        float(o.get("total") or 0) if (o.get("estado") == "Pagada")
        else (0.0 if o.get("estado") == "Cancelada" else float(o.get("anticipo") or 0))
        for o in ordenes
    )
    por_cobrar = sum(
        0.0 if (o.get("estado") in ("Pagada", "Cancelada")) else float(o.get("saldo") or 0)
        for o in ordenes
    )

    msg = session.pop("msg", None)
    warn = session.pop("warn", None)
    tab = session.pop("tab", "cotizar")

    return render_template_string(
        APP_TEMPLATE,
        usuario=usuario,
        ordenes=ordenes,
        cobrado_mes=cobrado_mes,
        por_cobrar=por_cobrar,
        msg=msg,
        warn=warn,
        tab=tab,
        fmt_cop=fmt_cop,
        free_quota=FREE_QUOTA,
        precio_pro=PRECIO_PRO_COP,
        cobro_app_metodo=COBRO_APP_METODO,
        cobro_app_cuenta=COBRO_APP_CUENTA,
    )


@app.route("/auth", methods=["GET"])
def auth():
    if "usuario_id" in session and get_usuario():
        return redirect(url_for("index"))
    return render_template_string(AUTH_TEMPLATE, modo="login", error=None, free_quota=FREE_QUOTA)


@app.route("/registro", methods=["POST"])
def registro():
    acceso = (request.form.get("acceso") or "").strip().lower()
    password = request.form.get("password") or ""
    nombre_comercial = (request.form.get("nombre_comercial") or "Mi Negocio").strip()
    telefono = (request.form.get("telefono") or "").strip()
    ciudad = (request.form.get("ciudad") or "Cali, Colombia").strip()
    cuentas_pago = (request.form.get("cuentas_pago") or "").strip()

    if not acceso or len(password) < 4:
        return render_template_string(
            AUTH_TEMPLATE, modo="registro",
            error="Ingresa un correo o celular y una contraseña de mínimo 4 caracteres.",
            free_quota=FREE_QUOTA
        )

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO usuarios (
                acceso, password_hash, nombre_comercial, telefono, ciudad,
                cuentas_pago, cotizaciones_restantes, plan_pro, creado_en, actualizado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?);
        """, (
            acceso, generate_password_hash(password), nombre_comercial,
            telefono, ciudad, cuentas_pago, FREE_QUOTA, ahora, ahora
        ))
        conn.commit()
        session["usuario_id"] = cur.lastrowid
        session["msg"] = "Cuenta creada. Ya puedes configurar tu negocio y crear cotizaciones."
        session["tab"] = "negocio"
        conn.close()
        return redirect(url_for("index"))
    except (sqlite3.IntegrityError, Exception):
        conn.close()
        return render_template_string(
            AUTH_TEMPLATE, modo="registro",
            error="Ese correo o celular ya está registrado.",
            free_quota=FREE_QUOTA
        )


@app.route("/login", methods=["POST"])
def login():
    acceso = (request.form.get("acceso") or "").strip().lower()
    password = request.form.get("password") or ""

    conn = get_conn()
    user = conn.execute("SELECT * FROM usuarios WHERE acceso = ?;", (acceso,)).fetchone()
    conn.close()

    if user and check_password_hash(user["password_hash"], password):
        session["usuario_id"] = user["id"]
        session["msg"] = "Bienvenido de nuevo."
        session["tab"] = "cotizar"
        return redirect(url_for("index"))

    return render_template_string(
        AUTH_TEMPLATE, modo="login",
        error="Datos de acceso o contraseña incorrectos.",
        free_quota=FREE_QUOTA
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth"))


@app.route("/negocio", methods=["POST"])
@login_required
def guardar_negocio():
    uid = session["usuario_id"]
    nombre_comercial = (request.form.get("nombre_comercial") or "Mi Negocio").strip()
    telefono = (request.form.get("telefono") or "").strip()
    ciudad = (request.form.get("ciudad") or "").strip()
    cuentas_pago = (request.form.get("cuentas_pago") or "").strip()
    nota_garantia = (request.form.get("nota_garantia") or "").strip()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_conn()
    conn.execute("""
        UPDATE usuarios
        SET nombre_comercial = ?, telefono = ?, ciudad = ?, cuentas_pago = ?, nota_garantia = ?, actualizado_en = ?
        WHERE id = ?;
    """, (nombre_comercial, telefono, ciudad, cuentas_pago, nota_garantia, ahora, uid))
    conn.commit()
    conn.close()

    session["msg"] = "Datos del negocio guardados. Saldrán en tus próximos PDFs."
    session["tab"] = "negocio"
    return redirect(url_for("index"))


@app.route("/ordenes", methods=["POST"])
@login_required
def crear_orden():
    uid = session["usuario_id"]
    usuario = get_usuario()
    if not usuario:
        return redirect(url_for("logout"))

    if not usuario["plan_pro"] and usuario["cotizaciones_restantes"] <= 0:
        session["warn"] = (
            f"Agotaste tus {FREE_QUOTA} cotizaciones libres. Para habilitar más, consigna "
            f"{fmt_cop(PRECIO_PRO_COP)} COP a {COBRO_APP_METODO}: {COBRO_APP_CUENTA}."
        )
        session["tab"] = "cotizar"
        return redirect(url_for("index"))

    cliente_nombre = (request.form.get("cliente_nombre") or "").strip()
    cliente_whatsapp = (request.form.get("cliente_whatsapp") or "").strip()
    trabajo = (request.form.get("trabajo") or "").strip()
    anticipo = float(request.form.get("anticipo") or 0)

    raw_items = request.form.get("items_json") or "[]"
    try:
        items = json.loads(raw_items)
        if not isinstance(items, list):
            items = []
    except Exception:
        items = []

    total = sum((float(i.get("cantidad") or 0)) * (float(i.get("precio") or 0)) for i in items)
    saldo = max(0.0, total - anticipo)

    ahora = datetime.now()
    numero_orden = f"ORD-{ahora.strftime('%Y%m%d%H%M%S')}"

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO ordenes (
            usuario_id, numero_orden, cliente_nombre, cliente_whatsapp, trabajo,
            items_json, total, anticipo, saldo, estado,
            pago_metodo_snapshot, telefono_snapshot, creado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pendiente', ?, ?, ?);
    """, (
        uid, numero_orden, cliente_nombre, cliente_whatsapp, trabajo,
        json.dumps(items, ensure_ascii=False), total, anticipo, saldo,
        usuario["cuentas_pago"], usuario["telefono"],
        ahora.strftime("%Y-%m-%d %H:%M:%S")
    ))
    orden_id = cur.lastrowid

    if not usuario["plan_pro"] and usuario["cotizaciones_restantes"] > 0:
        cur.execute(
            "UPDATE usuarios SET cotizaciones_restantes = cotizaciones_restantes - 1 WHERE id = ?;",
            (uid,)
        )

    conn.commit()
    conn.close()

    session["msg"] = f"Orden {numero_orden} guardada. Ya puedes descargar su PDF o enviarla por WhatsApp."
    session["tab"] = "ordenes"
    return redirect(url_for("descargar_pdf", orden_id=orden_id))


@app.route("/orden/<int:orden_id>/pagar", methods=["POST"])
@login_required
def marcar_pagada(orden_id):
    uid = session["usuario_id"]
    conn = get_conn()
    orden = conn.execute(
        "SELECT * FROM ordenes WHERE id = ? AND usuario_id = ?;",
        (orden_id, uid)
    ).fetchone()
    if orden:
        total = float(orden["total"] or 0)
        conn.execute(
            "UPDATE ordenes SET estado = 'Pagada', anticipo = ?, saldo = 0 WHERE id = ? AND usuario_id = ?;",
            (total, orden_id, uid)
        )
        conn.commit()
        session["msg"] = f"Cotización {orden['numero_orden']} marcada como pagada."
    conn.close()
    session["tab"] = "ordenes"
    if request.form.get("factura_terminacion") == "1":
        return redirect(url_for("descargar_pdf", orden_id=orden_id, tipo="terminacion"))
    return redirect(url_for("index"))


@app.route("/orden/<int:orden_id>/cancelar", methods=["POST"])
@login_required
def cancelar_orden(orden_id):
    uid = session["usuario_id"]
    conn = get_conn()
    orden = conn.execute(
        "SELECT * FROM ordenes WHERE id = ? AND usuario_id = ?;",
        (orden_id, uid)
    ).fetchone()
    if orden:
        conn.execute(
            "UPDATE ordenes SET estado = 'Cancelada', saldo = 0 WHERE id = ? AND usuario_id = ?;",
            (orden_id, uid)
        )
        conn.commit()
        session["msg"] = f"Cotización {orden['numero_orden']} cancelada."
    conn.close()
    session["tab"] = "ordenes"
    return redirect(url_for("index"))


@app.route("/orden/<int:orden_id>/eliminar", methods=["POST"])
def eliminar_orden(orden_id):
    conn = get_db() if "get_db" in globals() else None
    if conn is not None:
        try:
            conn.execute("DELETE FROM ordenes WHERE id = ?", (orden_id,))
            conn.commit()
        finally:
            conn.close()
    return redirect(url_for("ordenes") if "ordenes" in app.view_functions else request.referrer or "/")

@app.route("/orden/<int:orden_id>/pdf", methods=["GET"])
@login_required
def descargar_pdf(orden_id):
    es_terminacion = request.args.get("tipo") == "terminacion"
    uid = session["usuario_id"]
    conn = get_conn()
    orden = conn.execute(
        "SELECT * FROM ordenes WHERE id = ? AND usuario_id = ?;",
        (orden_id, uid)
    ).fetchone()
    user = conn.execute("SELECT * FROM usuarios WHERE id = ?;", (uid,)).fetchone()
    conn.close()

    if not orden:
        return "Orden no encontrada", 404

    o = dict(orden)
    u = dict(user) if user else {}

    empresa = safe_pdf(u.get("nombre_comercial") or "Mi Negocio")
    telefono = safe_pdf(u.get("telefono") or o.get("telefono_snapshot") or "")
    ciudad = safe_pdf(u.get("ciudad") or "")
    cuentas_pago = safe_pdf(u.get("cuentas_pago") or o.get("pago_metodo_snapshot") or "Por confirmar")
    nota_garantia = safe_pdf(u.get("nota_garantia") or "")

    try:
        items = json.loads(o.get("items_json") or "[]")
    except Exception:
        items = []

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    # Encabezado superior azul vibrante (#1D4ED8) con franja inferior azul oscuro (#1E3A8A)
    pdf.set_fill_color(29, 78, 216)
    pdf.set_text_color(255, 255, 255)
    pdf.rect(0, 0, 210, 38, "F")

    pdf.set_fill_color(30, 58, 138)
    pdf.rect(0, 36, 210, 2.5, "F")

    pdf.set_xy(12, 7)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(122, 8, safe_pdf(empresa.upper()))

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(15, 23, 42)
    pdf.set_draw_color(255, 255, 255)
    pdf.cell(64, 7.5, safe_pdf(o["numero_orden"]), border=1, align="C", fill=True, ln=True)

    pdf.set_x(12)
    pdf.set_font("Helvetica", "", 9)
    sub_hdr = f"Cotizacion / Orden de Servicio  |  Fecha: {o['creado_en']}"
    if ciudad:
        sub_hdr += f"  |  {ciudad}"
    pdf.cell(0, 5.5, safe_pdf(sub_hdr), ln=True)

    if telefono:
        pdf.set_x(12)
        pdf.cell(0, 5.5, safe_pdf(f"Telefono / WhatsApp: {telefono}"), ln=True)

    # Bloque Cliente y Trabajo
    pdf.set_y(44)
    pdf.set_text_color(15, 23, 42)
    pdf.set_draw_color(29, 78, 216)
    pdf.set_line_width(0.45)
    pdf.set_fill_color(239, 246, 255)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7.5, "  INFORMACION DEL CLIENTE Y SERVICIO", border=1, fill=True, ln=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6.5, safe_pdf(f"  Cliente: {o['cliente_nombre']}"), border="LR", ln=True)
    if o.get("cliente_whatsapp"):
        pdf.cell(0, 6.5, safe_pdf(f"  WhatsApp: {o['cliente_whatsapp']}"), border="LR", ln=True)
    pdf.multi_cell(0, 6.5, safe_pdf(f"  Trabajo a realizar: {o['trabajo']}"), border="LBR")

    # Tabla de ítems con cabecera azul
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, "DETALLE DE MANO DE OBRA Y REPUESTOS", ln=True)

    pdf.set_fill_color(29, 78, 216)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(96, 7.5, "  Descripcion", border=1, fill=True)
    pdf.cell(20, 7.5, "Cant.", border=1, align="C", fill=True)
    pdf.cell(35, 7.5, "Unitario", border=1, align="R", fill=True)
    pdf.cell(35, 7.5, "Subtotal", border=1, align="R", fill=True, ln=True)

    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "", 9)
    if items:
        for idx, it in enumerate(items):
            desc = safe_pdf(it.get("descripcion") or "Item")
            cant = float(it.get("cantidad") or 0)
            precio = float(it.get("precio") or 0)
            sub = cant * precio
            if idx % 2 == 1:
                pdf.set_fill_color(239, 246, 255)
            else:
                pdf.set_fill_color(255, 255, 255)
            pdf.cell(96, 7, safe_pdf(f"  {desc[:46]}"), border=1, fill=True)
            pdf.cell(20, 7, safe_pdf(f"{cant:g}"), border=1, align="C", fill=True)
            pdf.cell(35, 7, safe_pdf(fmt_cop(precio)), border=1, align="R", fill=True)
            pdf.cell(35, 7, safe_pdf(fmt_cop(sub)), border=1, align="R", fill=True, ln=True)
    else:
        pdf.cell(186, 7, safe_pdf(f"  {o['trabajo']}"), border=1, ln=True)

    # Resumen financiero en barra azul
    pdf.ln(4)
    pdf.set_fill_color(29, 78, 216)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(136, 7.5, "  TOTAL COTIZACION", border=1, fill=True)
    pdf.cell(50, 7.5, safe_pdf(fmt_cop(o["total"])), border=1, align="R", fill=True, ln=True)

    pdf.set_fill_color(248, 250, 252)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(136, 7, "  Anticipo / Abono recibido", border=1, fill=True)
    pdf.cell(50, 7, safe_pdf(fmt_cop(o["anticipo"])), border=1, align="R", fill=True, ln=True)

    pdf.set_fill_color(219, 234, 254)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(136, 7.5, "  SALDO PENDIENTE POR PAGAR", border=1, fill=True)
    pdf.cell(50, 7.5, safe_pdf(fmt_cop(o["saldo"])), border=1, align="R", fill=True, ln=True)

    # Datos para consignar / pago
    pdf.ln(4)
    pdf.set_line_width(0.55)
    pdf.set_fill_color(29, 78, 216)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7.5, "  DATOS PARA CONSIGNAR / PAGO", border=1, fill=True, ln=True)

    pdf.set_fill_color(239, 246, 255)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, safe_pdf(f"  Cuentas / Nequi / Bancolombia: {cuentas_pago}"), border="LR", fill=True, ln=True)
    pdf.set_font("Helvetica", "", 10)
    if telefono:
        pdf.cell(0, 6.5, safe_pdf(f"  Contacto para enviar comprobante: {telefono}"), border="LBR", fill=True, ln=True)
    else:
        pdf.cell(0, 3, "", border="LBR", fill=True, ln=True)

    # Garantía y firma
    if nota_garantia:
        pdf.ln(4)
        pdf.set_line_width(0.35)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 6, "GARANTIA Y CONDICIONES", border="B", ln=True)
        pdf.ln(1)
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 5, safe_pdf(nota_garantia))

    pdf.ln(8)
    pdf.set_draw_color(15, 23, 42)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(85, 5, "_______________________________", align="C")
    pdf.cell(16, 5, "")
    pdf.cell(85, 5, "_______________________________", align="C", ln=True)
    pdf.cell(85, 5, "Firma / Aceptacion Cliente", align="C")
    pdf.cell(16, 5, "")
    pdf.cell(85, 5, safe_pdf(empresa), align="C", ln=True)

    out = pdf.output(dest="S")
    pdf_bytes = out.encode("latin-1") if isinstance(out, str) else bytes(out)

    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{o['numero_orden']}.pdf"
    )


# PRO_SERVUYEC_HOOK
try:
    from pro_nequi import register_pro_routes, register_pro_api, register_pro_redeem, register_pro_status
    register_pro_routes(app, get_conn, nequi_number=COBRO_APP_CUENTA)
    register_pro_api(app, get_conn)
    register_pro_redeem(app, get_conn)
    register_pro_status(app, get_conn)
except Exception as _e_pro:
    print("Aviso PRO:", _e_pro)

@app.route("/orden/<int:orden_id>/duplicar", methods=["POST"])
@login_required
def duplicar_orden(orden_id):
    uid = session["usuario_id"]
    usuario = get_usuario()
    if not usuario:
        return redirect(url_for("logout"))
    if not usuario["plan_pro"] and usuario["cotizaciones_restantes"] <= 0:
        session["warn"] = (
            f"Agotaste tus {FREE_QUOTA} cotizaciones libres. Sube tu comprobante en PRO para liberar 30 días."
        )
        session["tab"] = "cotizar"
        return redirect(url_for("index"))
    conn = get_conn()
    orden = conn.execute("SELECT * FROM ordenes WHERE id = ? AND usuario_id = ?;", (orden_id, uid)).fetchone()
    if orden:
        o = dict(orden)
        ahora = datetime.now()
        nuevo_num = f"ORD-{ahora.strftime('%Y%m%d%H%M%S')}"
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO ordenes (
                usuario_id, numero_orden, cliente_nombre, cliente_whatsapp, trabajo,
                items_json, total, anticipo, saldo, estado,
                pago_metodo_snapshot, telefono_snapshot, creado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 'Pendiente', ?, ?, ?);
        """, (
            uid, nuevo_num, o["cliente_nombre"], o["cliente_whatsapp"], o["trabajo"],
            o["items_json"], o["total"], o["total"],
            usuario["cuentas_pago"], usuario["telefono"], ahora.strftime("%Y-%m-%d %H:%M:%S")
        ))
        if not usuario["plan_pro"] and usuario["cotizaciones_restantes"] > 0:
            cur.execute("UPDATE usuarios SET cotizaciones_restantes = cotizaciones_restantes - 1 WHERE id = ?;", (uid,))
        conn.commit()
        session["msg"] = f"Cotización duplicada como {nuevo_num}."
    conn.close()
    session["tab"] = "ordenes"
    return redirect(url_for("index"))

_PRO_PANEL_HTML = (
    '<div id="proUploadBox" style="margin-top:12px;padding-top:12px;border-top:1px solid #e2e8f0;text-align:left;">'
    '<input id="proRefInput" type="text" placeholder="Referencia Nequi (opcional)" style="width:100%;padding:8px;margin-bottom:8px;border:1px solid #cbd5e1;border-radius:8px;">'
    '<input id="proReceiptInput" type="file" accept="image/jpeg,image/png,image/webp" style="width:100%;margin-bottom:8px;">'
    '<button id="proUploadBtn" type="button" style="width:100%;padding:10px;border:0;border-radius:10px;background:#16a34a;color:#fff;font-weight:700;">Subir comprobante y activar 30 dias</button>'
    '<div style="margin-top:8px;display:flex;gap:6px;">'
    '<input id="proCodeInput" type="text" placeholder="PRO-..." style="flex:1;padding:8px;border:1px solid #cbd5e1;border-radius:8px;">'
    '<button id="proRedeemBtn" type="button" style="padding:8px 12px;border:0;border-radius:8px;background:#2563eb;color:#fff;font-weight:700;">Activar</button>'
    '</div>'
    '<div id="proStatusMsg" style="margin-top:8px;font-size:13px;"></div>'
    '</div>'
    '<script>(function(){'
    'const upBtn=document.getElementById("proUploadBtn");'
    'const rdBtn=document.getElementById("proRedeemBtn");'
    'const msg=document.getElementById("proStatusMsg");'
    'if(upBtn){upBtn.addEventListener("click",async()=>{const f=document.getElementById("proReceiptInput")?.files?.[0];'
    'if(!f){msg.innerHTML="<span style=color:#b91c1c>Selecciona una imagen.</span>";return;}'
    'const fd=new FormData();fd.append("receipt",f);fd.append("reference",document.getElementById("proRefInput")?.value||"");'
    'upBtn.disabled=true;'
    'const r=await fetch("/api/pro/activate-receipt",{method:"POST",body:fd,credentials:"same-origin"});'
    'const d=await r.json();upBtn.disabled=false;'
    'if(d.ok){document.getElementById("proCodeInput").value=d.code||"";msg.innerHTML="<b style=color:#15803d>PRO activo hasta "+d.expires_at+"</b>";setTimeout(()=>location.reload(),900);}'
    'else{msg.innerHTML="<span style=color:#b91c1c>"+(d.error||"Error")+"</span>";}});}'
    'if(rdBtn){rdBtn.addEventListener("click",async()=>{const code=(document.getElementById("proCodeInput")?.value||"").trim();'
    'const r=await fetch("/api/pro/redeem-code",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({code}),credentials:"same-origin"});'
    'const d=await r.json();'
    'if(d.ok){msg.innerHTML="<b style=color:#15803d>PRO activo hasta "+d.expires_at+"</b>";setTimeout(()=>location.reload(),900);}'
    'else{msg.innerHTML="<span style=color:#b91c1c>"+(d.error||"Error")+"</span>";}});}'
    '})();</script>'
)

@app.after_request
def _inject_servuyec_pro_ui(response):
    if response.content_type and "text/html" in response.content_type:
        body = response.get_data(as_text=True)
        target = '<button type="button" class="submit-main" onclick="cerrarPro()">Entendido</button>'
        if 'id="proModal"' in body and 'id="proUploadBtn"' not in body and target in body:
            body = body.replace(target, _PRO_PANEL_HTML + target, 1)
            response.set_data(body)
    return response

@app.route("/sw.js")
def pwa_sw():
    resp = app.send_static_file("sw.js")
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp

@app.route("/terminos")
def terminos_condiciones():
    html = """<!doctype html><html lang="es"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <link rel="manifest" href="/manifest.json">
    <meta name="theme-color" content="#1d4ed8">
    <title>Términos y Condiciones - Cotiza Pro</title>
    <style>body{font-family:system-ui,sans-serif;max-width:780px;margin:24px auto;padding:0 16px;line-height:1.55;color:#111827}h1{color:#1d4ed8}</style>
    </head><body>
    <h1>Términos y Condiciones de Uso — Cotiza Pro</h1>
    <p><strong>Última actualización:</strong> diciembre de 2026.</p>
    <h2>1. Servicio</h2><p>Cotiza Pro facilita la creación de cotizaciones en PDF, control de saldos y envío de información por WhatsApp. La relación comercial y garantía del trabajo corresponden exclusivamente al usuario y su cliente.</p>
    <h2>2. Cuentas y Plan PRO</h2><p>El usuario es responsable por el acceso a su cuenta. Las funciones PRO y activaciones están sujetas a verificación y políticas internas.</p>
    <h2>3. Datos y Privacidad</h2><p>Los datos de clientes y órdenes ingresados se usan para prestar el servicio. El usuario declara contar con autorización para tratar los números y contactos que registra.</p>
    <h2>4. Disponibilidad</h2><p>El servicio puede presentar interrupciones por mantenimiento o fallas de terceros. Se recomienda mantener copias de seguridad de la información crítica.</p>
    <h2>5. Contacto</h2><p>Para soporte o solicitudes sobre la cuenta, utiliza los canales oficiales habilitados en la aplicación.</p>
    </body></html>"""
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}

@app.route("/manifest.json")
def pwa_manifest():
    return app.send_static_file("manifest.json")


# SERVUYEC_TERMS_PWA_V2
@app.after_request
def _inject_terms_and_pwa(response):
    try:
        ctype = response.content_type or ""
        if "text/html" not in ctype or response.status_code != 200:
            return response
        body = response.get_data(as_text=True)
        if "</body>" not in body:
            return response
        pwa_head = ""
        if 'rel="manifest"' not in body and "rel='manifest'" not in body:
            pwa_head += '<link rel="manifest" href="/manifest.json"><meta name="theme-color" content="#1d4ed8">'
        if "<head>" in body and pwa_head:
            body = body.replace("<head>", "<head>" + pwa_head, 1)
        modal = ""
        if "servuyecTermsModal" not in body:
            modal += """
<div id="servuyecTermsModal" style="position:fixed;inset:0;z-index:99999;background:rgba(15,23,42,.78);display:flex;align-items:center;justify-content:center;padding:16px;">
  <div style="background:#fff;color:#111827;max-width:520px;width:100%;border-radius:14px;padding:20px;box-shadow:0 20px 50px rgba(0,0,0,.35);font-family:system-ui,sans-serif;">
    <h2 style="margin:0 0 8px;font-size:19px;color:#1d4ed8;">Términos y Condiciones — Cotiza Pro</h2>
    <div style="max-height:220px;overflow:auto;border:1px solid #e5e7eb;border-radius:10px;padding:12px;font-size:13px;line-height:1.5;background:#f9fafb;margin-bottom:14px;">
      <p><strong>1. Uso del servicio:</strong> Cotiza Pro permite crear cotizaciones en PDF, gestionar saldos y compartir enlaces o mensajes por WhatsApp.</p>
      <p><strong>2. Responsabilidad:</strong> Precios, garantías y acuerdos comerciales corresponden al usuario y su cliente.</p>
      <p><strong>3. Datos:</strong> El usuario declara contar con autorización para registrar y contactar los datos de sus clientes.</p>
      <p><strong>4. Disponibilidad:</strong> Sujeto a mantenimiento o fallas de terceros; se recomienda respaldar información importante.</p>
      <p style="margin-bottom:0;"><a href="/terminos" target="_blank" style="color:#1d4ed8;">Ver documento completo</a></p>
    </div>
    <label style="display:flex;align-items:center;gap:10px;font-size:14px;cursor:pointer;margin-bottom:14px;">
      <input type="radio" id="servuyecTermsRadio" name="servuyecTermsRadio" style="width:18px;height:18px;accent-color:#1d4ed8;">
      <span>Acepto los términos y condiciones</span>
    </label>
    <button type="button" id="servuyecTermsBtn" disabled style="width:100%;padding:12px;border:0;border-radius:10px;font-size:15px;font-weight:600;background:#9ca3af;color:#fff;cursor:not-allowed;">
      Aceptar y continuar
    </button>
  </div>
</div>
<script>
(function(){
  const KEY = "servuyec_terms_accepted_v1";
  const modal = document.getElementById("servuyecTermsModal");
  const radio = document.getElementById("servuyecTermsRadio");
  const btn = document.getElementById("servuyecTermsBtn");
  if (!modal || !radio || !btn) return;
  if (localStorage.getItem(KEY) === "1") {
    modal.remove();
    return;
  }
  radio.addEventListener("change", function(){
    if (radio.checked) {
      btn.disabled = false;
      btn.style.background = "#1d4ed8";
      btn.style.cursor = "pointer";
    }
  });
  btn.addEventListener("click", function(){
    if (!radio.checked) return;
    localStorage.setItem(KEY, "1");
    modal.remove();
  });
})();
</script>
"""
        sw_script = ""
        if "serviceWorker.register" not in body:
            sw_script = """
<script>
if ("serviceWorker" in navigator) {
  window.addEventListener("load", function () {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function(){});
  });
}
</script>
"""
        response.set_data(body.replace("</body>", modal + sw_script + "</body>", 1))
    except Exception:
        pass
    return response

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    app.run(host="0.0.0.0", port=port, debug=False)

try:
    from pro_nequi import pro_bp, register_pro_routes
    if "pro_nequi" not in app.blueprints:
        app.register_blueprint(pro_bp)
    _db = globals().get("get_db") or globals().get("get_conn")
    if callable(_db):
        register_pro_routes(app, _db, nequi_number="TU_NUMERO_NEQUI")
except Exception as _e:
    print("Aviso pro_nequi:", _e)








# PRO_EVIDENCE_MODAL_HOOK_V2
try:
    from pro_nequi import (
        register_pro_api,
        register_pro_redeem,
        register_pro_status,
        get_plan_status,
        _resolve_user_id,
    )
    _db_fn = globals().get("get_db") or globals().get("get_conn")
    if callable(_db_fn):
        register_pro_api(app, _db_fn)
        register_pro_redeem(app, _db_fn)
        register_pro_status(app, _db_fn)
except Exception as _e:
    print("Aviso pro_api:", _e)


def _pro_active_flag():
    try:
        _db_fn = globals().get("get_db") or globals().get("get_conn")
        if callable(_db_fn):
            conn = _db_fn()
            try:
                st = get_plan_status(conn, _resolve_user_id())
                if st.get("pro_active"):
                    return True, st.get("expires_at")
            finally:
                conn.close()
    except Exception:
        pass
    from flask import session
    return bool(session.get("pro_active") or session.get("plan") == "pro"), None


@app.before_request
def _pro_sync_session_and_bypass():
    from flask import session
    active, exp = _pro_active_flag()
    if active:
        session["plan"] = "pro"
        session["pro_active"] = True
        session["is_pro"] = True
        session["quotes_used"] = 0
        session["free_quotes"] = 999999
        if exp:
            session["pro_expires_at"] = exp.strftime("%Y-%m-%d %H:%M UTC")
    else:
        session["pro_active"] = False
        session["is_pro"] = False


@app.after_request
def _inject_pro_evidence_panel(response):
    if response.content_type and "text/html" in response.content_type:
        body = response.get_data(as_text=True)
        active, exp = _pro_active_flag()
        exp_str = exp.strftime("%Y-%m-%d %H:%M UTC") if exp else "30 días"
        if active:
            body = body.replace("Plan Gratis (0/5 libres)", "Plan PRO (30 días activos)")
            body = body.replace(
                "Agotaste tus 5 cotizaciones libres. Para habilitar más, consigna $29.900 COP a Nequi Bre-B: @NEQUIOSC90242.",
                "Plan PRO activo hasta " + exp_str + ": cotizaciones ilimitadas habilitadas."
            )

        if "Entendido" in body and "proEvidencePanel" not in body:
            panel = """
<div id="proEvidencePanel" style="display:none;margin-top:14px;padding-top:12px;border-top:1px solid #dbe4f0;text-align:left;">
  <p style="margin:0 0 8px;font-size:14px;font-weight:600;">Sube tu captura de Nequi (@NEQUIOSC90242)</p>
  <input id="proRefInput" type="text" placeholder="Referencia (opcional)" style="width:100%;padding:8px;margin-bottom:8px;border:1px solid #cbd5e1;border-radius:8px;">
  <input id="proReceiptFile" type="file" accept="image/jpeg,image/png,image/webp" style="width:100%;margin-bottom:10px;">
  <div id="proPreviewWrap" style="display:none;margin-bottom:10px;border:1px solid #cbd5e1;border-radius:10px;padding:6px;background:#f8fafc;text-align:center;">
    <img id="proPreviewImg" alt="Vista previa recibo Nequi" style="max-width:100%;max-height:320px;object-fit:contain;border-radius:6px;">
  </div>
  <button id="proUploadBtn" type="button" style="width:100%;padding:10px;border:0;border-radius:10px;background:#16a34a;color:#fff;font-weight:700;">Subir y liberar 30 días</button>
  <div style="margin-top:12px;display:flex;gap:8px;">
    <input id="proCodeBox" type="text" readonly placeholder="Código PRO-..." style="flex:1;padding:10px;border:1px solid #94a3b8;border-radius:8px;font-weight:700;background:#f1f5f9;">
    <button id="proActivateBtn" type="button" style="padding:10px 14px;border:0;border-radius:8px;background:#2563eb;color:#fff;font-weight:700;">Activar código</button>
  </div>
  <div id="proUploadResult" style="margin-top:10px;font-size:13px;"></div>
</div>
<script>
(function(){
  if (window.__proEvidenceBound) return;
  window.__proEvidenceBound = true;
  function unlockUi(msg){
    document.querySelectorAll('[disabled]').forEach(el => {
      if (el.closest('form') || (el.textContent || '').toLowerCase().includes('cotiz') || (el.textContent || '').toLowerCase().includes('pdf')) {
        el.disabled = false;
      }
    });
    const out = document.getElementById('proUploadResult');
    if (out && msg) out.innerHTML = msg;
  }
  function runUpload(file){
    const ref = document.getElementById('proRefInput')?.value || '';
    const out = document.getElementById('proUploadResult');
    const btn = document.getElementById('proUploadBtn');
    const img = document.getElementById('proPreviewImg');
    const wrap = document.getElementById('proPreviewWrap');
    const codeBox = document.getElementById('proCodeBox');
    if (!file) return;
    const reader = new FileReader();
    reader.onload = function(e){ if (img && wrap) { img.src = e.target.result; wrap.style.display = 'block'; } };
    reader.readAsDataURL(file);
    const fd = new FormData(); fd.append('receipt', file); fd.append('reference', ref);
    if (btn) { btn.disabled = true; btn.textContent = 'Validando y liberando...'; }
    if (out) out.innerHTML = '<span style="color:#334155">Verificando comprobante y activando 30 días...</span>';
    fetch('/api/pro/activate-receipt', { method: 'POST', body: fd, credentials: 'same-origin' })
      .then(async r => { const t = await r.text(); try { return JSON.parse(t); } catch { return { ok: false, error: 'HTTP ' + r.status + ': ' + t.slice(0, 140) }; } })
      .then(d => {
        if (d.ok) {
          if (codeBox) codeBox.value = d.code || '';
          unlockUi('<div style="color:#15803d;font-weight:700">30 días liberados. Clave: ' + d.code + '</div><div style="color:#334155">Vigente hasta: ' + d.expires_at + '</div>');
          setTimeout(() => location.reload(), 900);
        } else {
          if (out) out.innerHTML = '<span style="color:#b91c1c">' + (d.error || 'No se pudo activar.') + '</span>';
        }
        if (btn) { btn.disabled = false; btn.textContent = 'Subir y liberar 30 días'; }
      })
      .catch(() => {
        if (out) out.innerHTML = '<span style="color:#b91c1c">Error de red al subir la evidencia.</span>';
        if (btn) { btn.disabled = false; btn.textContent = 'Subir y liberar 30 días'; }
      });
  }
  document.addEventListener('change', function(ev){
    if (ev.target && ev.target.id === 'proReceiptFile') {
      const f = ev.target.files && ev.target.files[0];
      if (f) runUpload(f);
    }
  }, true);
  document.addEventListener('click', function(ev){
    const btn = ev.target.closest('button');
    if (!btn) return;
    if (btn.textContent.trim() === 'Entendido') {
      const panel = document.getElementById('proEvidencePanel');
      if (panel) { ev.preventDefault(); ev.stopPropagation(); panel.style.display = 'block'; btn.style.display = 'none'; }
    }
    if (btn.id === 'proUploadBtn') {
      ev.preventDefault();
      const f = document.getElementById('proReceiptFile')?.files?.[0];
      const out = document.getElementById('proUploadResult');
      if (!f) { if (out) out.innerHTML = '<span style="color:#b91c1c">Elige una imagen primero.</span>'; return; }
      runUpload(f);
    }
    if (btn.id === 'proActivateBtn') {
      ev.preventDefault();
      const code = (document.getElementById('proCodeBox')?.value || '').trim();
      const out = document.getElementById('proUploadResult');
      if (!code) { if (out) out.innerHTML = '<span style="color:#b91c1c">Primero sube el comprobante.</span>'; return; }
      btn.disabled = true; btn.textContent = 'Verificando...';
      fetch('/api/pro/redeem-code', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code }),
        credentials: 'same-origin'
      })
        .then(async r => { const t = await r.text(); try { return JSON.parse(t); } catch { return { ok: false, error: 'HTTP ' + r.status }; } })
        .then(d => {
          if (d.ok) {
            unlockUi('<div style="color:#15803d;font-weight:700">Plan PRO activado hasta: ' + d.expires_at + '. Ya puedes cotizar.</div>');
            setTimeout(() => location.reload(), 900);
          } else {
            if (out) out.innerHTML = '<span style="color:#b91c1c">' + (d.error || 'No se pudo activar.') + '</span>';
          }
          btn.disabled = false; btn.textContent = 'Activar código';
        })
        .catch(() => {
          if (out) out.innerHTML = '<span style="color:#b91c1c">Error de red al activar.</span>';
          btn.disabled = false; btn.textContent = 'Activar código';
        });
    }
  }, true);
})();
</script>
"""
            if "</body>" in body:
                body = body.replace("</body>", panel + "</body>", 1)
        response.set_data(body)
    return response

@app.route("/favicon.ico")
def favicon_ico():
    icon = Path("static/icon-192.png")
    if icon.exists():
        return icon.read_bytes(), 200, {"Content-Type": "image/png", "Cache-Control": "public, max-age=86400"}
    return "", 204

