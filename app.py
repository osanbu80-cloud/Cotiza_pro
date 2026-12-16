import os
import json
import secrets
import sqlite3
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, request, jsonify, session, render_template_string, Response, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
DEFAULT_PRO_CODE = os.environ.get("PRO_CODE", "")
SOPORTE_WHATSAPP = os.environ.get("SOPORTE_WHATSAPP", "573053341662")
FREE_LIMIT_PER_MONTH = int(os.environ.get("FREE_LIMIT", "3"))
DEFAULT_EXTRA_PACK = int(os.environ.get("EXTRA_COT_PACK", "5"))
DB_PATH = os.environ.get("DB_PATH", "servuyec_comercial.db")
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "uploads/comprobantes")
BACKUP_DIR = os.environ.get("BACKUP_DIR", "backups")
LLAVE_BREB_SERVUYEC = os.environ.get("LLAVE_BREB", "@NEQUIOSC90242")
PRECIO_MENSUAL_COP = int(os.environ.get("PRECIO_MENSUAL_COP", "25000"))

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(BACKUP_DIR, exist_ok=True)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            usuario_login TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            es_pro INTEGER DEFAULT 0,
            vence_pro TEXT DEFAULT '',
            cotizaciones_extra INTEGER DEFAULT 0,
            creado_en TEXT NOT NULL
        )
    """)
    try:
        c.execute("ALTER TABLE usuarios ADD COLUMN cotizaciones_extra INTEGER DEFAULT 0")
    except Exception:
        pass

    c.execute("""
        CREATE TABLE IF NOT EXISTS perfiles (
            usuario_id INTEGER PRIMARY KEY,
            negocio TEXT DEFAULT 'Servicios Técnicos Pro',
            telefono TEXT DEFAULT '',
            ciudad TEXT DEFAULT 'Cali, Colombia',
            datos_pago TEXT DEFAULT 'Nequi Bre-B: @NEQUIOSC90242',
            garantia TEXT DEFAULT 'Garantía de 30 días sobre mano de obra.',
            FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS cotizaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            numero TEXT NOT NULL,
            fecha TEXT NOT NULL,
            cliente_nombre TEXT NOT NULL,
            cliente_tel TEXT DEFAULT '',
            servicio_titulo TEXT NOT NULL,
            items_json TEXT NOT NULL,
            total REAL NOT NULL DEFAULT 0,
            abono REAL NOT NULL DEFAULT 0,
            estado TEXT NOT NULL DEFAULT 'Pendiente',
            FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS comprobantes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL,
            archivo_nombre TEXT NOT NULL,
            codigo_liberado TEXT NOT NULL DEFAULT 'PENDIENTE',
            estado TEXT NOT NULL DEFAULT 'Pendiente',
            creado_en TEXT NOT NULL,
            FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS codigos_cotizacion (
            codigo TEXT PRIMARY KEY,
            usuario_id INTEGER NOT NULL,
            cantidad INTEGER NOT NULL DEFAULT 5,
            usado INTEGER NOT NULL DEFAULT 0,
            creado_en TEXT NOT NULL,
            FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    conn.close()


init_db()


def login_requerido(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = session.get("usuario_id")
        if not uid:
            return jsonify({"error": "Sesión no iniciada", "auth": False}), 401
        return fn(*args, **kwargs)
    return wrapper


def admin_requerido(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not ADMIN_KEY:
            return jsonify({"error": "ADMIN_KEY no configurada en el servidor"}), 503
        clave = (
            request.headers.get("X-Admin-Key")
            or request.args.get("admin_key")
            or (request.get_json(silent=True) or {}).get("admin_key")
            or ""
        )
        if clave != ADMIN_KEY:
            return jsonify({"error": "No autorizado"}), 403
        return fn(*args, **kwargs)
    return wrapper


def usuario_es_pro_activo(row_usuario):
    if not row_usuario or not row_usuario["es_pro"]:
        return False
    vence = (row_usuario["vence_pro"] or "").strip()
    if not vence:
        return True
    try:
        return datetime.strptime(vence, "%Y-%m-%d").date() >= datetime.now().date()
    except ValueError:
        return bool(row_usuario["es_pro"])


@app.route("/manifest.json")
def manifest():
    data = {
        "name": "Servuyec - Cotizaciones y Cobros",
        "short_name": "Servuyec",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#f1f5f9",
        "theme_color": "#1d4ed8",
        "icons": []
    }
    return Response(json.dumps(data), mimetype="application/manifest+json")


@app.route("/sw.js")
def service_worker():
    js = """
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
    if (e.request.method !== 'GET') return;
    e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
"""
    return Response(js, mimetype="application/javascript")


HTML_APP = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <meta name="theme-color" content="#1d4ed8">
    <link rel="manifest" href="/manifest.json">
    <title>Servuyec - Cotizaciones, Órdenes y Cobros</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/html2pdf.js/0.10.1/html2pdf.bundle.min.js"></script>
    <style>
        body { -webkit-tap-highlight-color: transparent; }
        .tab-active { color: #2563eb; border-top: 2px solid #2563eb; font-weight: 700; }
    </style>
</head>
<body class="bg-slate-100 text-slate-800 min-h-screen">

    <div id="auth-screen" class="min-h-screen flex items-center justify-center p-4">
        <div class="bg-white w-full max-w-md rounded-2xl shadow-lg border border-slate-200 p-5 space-y-4">
            <div class="text-center space-y-1">
                <h1 class="text-2xl font-extrabold text-blue-700">Servuyec</h1>
                <p class="text-xs text-slate-500">Cotizaciones PDF, control de saldos y cobros por WhatsApp</p>
            </div>

            <div class="grid grid-cols-2 bg-slate-100 p-1 rounded-xl text-xs font-bold">
                <button type="button" onclick="modoAuth('login')" id="btn-modo-login" class="bg-white text-blue-700 py-2 rounded-lg shadow-sm">Iniciar Sesión</button>
                <button type="button" onclick="modoAuth('registro')" id="btn-modo-registro" class="text-slate-600 py-2 rounded-lg">Crear Cuenta</button>
            </div>

            <div id="campo-nombre-reg" class="hidden">
                <label class="text-xs font-semibold text-slate-600">Tu nombre o nombre del negocio</label>
                <input type="text" id="auth-nombre" placeholder="Ej: Juan Pérez - Refrigeración" class="w-full border border-slate-300 rounded-xl px-3 py-2 text-sm mt-1">
            </div>

            <div>
                <label class="text-xs font-semibold text-slate-600">Correo o celular de acceso</label>
                <input type="text" id="auth-usuario" placeholder="Ej: 3151234567 o correo@ejemplo.com" class="w-full border border-slate-300 rounded-xl px-3 py-2 text-sm mt-1">
            </div>

            <div>
                <label class="text-xs font-semibold text-slate-600">Contraseña</label>
                <input type="password" id="auth-password" placeholder="Mínimo 4 caracteres" class="w-full border border-slate-300 rounded-xl px-3 py-2 text-sm mt-1">
            </div>

            <p id="auth-error" class="text-xs text-red-600 font-semibold hidden"></p>

            <button type="button" onclick="enviarAuth()" id="btn-auth-submit" class="w-full bg-blue-600 hover:bg-blue-700 text-white font-bold py-3 rounded-xl shadow text-sm">
                Entrar a mi cuenta
            </button>
        </div>
    </div>

    <div id="app-screen" class="hidden pb-24">
        <header class="bg-blue-700 text-white px-4 py-3 shadow-md sticky top-0 z-20 flex justify-between items-center gap-2">
            <div class="min-w-0">
                <h1 class="text-lg font-bold tracking-tight truncate" id="hdr-negocio">Servuyec</h1>
                <p class="text-xs text-blue-200 truncate" id="hdr-plan">Plan Gratis</p>
            </div>
            <div class="flex items-center gap-2 shrink-0">
                <button type="button" onclick="abrirModalPro()" class="bg-amber-400 text-slate-900 text-xs font-extrabold px-3 py-1.5 rounded-full shadow">
                    ⭐ PRO
                </button>
                <button type="button" onclick="cerrarSesion()" class="bg-blue-800 hover:bg-blue-900 text-white text-xs font-semibold px-2.5 py-1.5 rounded-lg">
                    Salir
                </button>
            </div>
        </header>

        <section class="p-3 grid grid-cols-3 gap-2">
            <div class="bg-white p-2.5 rounded-xl shadow-sm border border-slate-200">
                <p class="text-[11px] text-slate-500">Cobrado Mes</p>
                <p class="text-sm font-bold text-emerald-600" id="stat-cobrado">$0</p>
            </div>
            <div class="bg-white p-2.5 rounded-xl shadow-sm border border-slate-200">
                <p class="text-[11px] text-slate-500">Por Cobrar</p>
                <p class="text-sm font-bold text-amber-600" id="stat-pendiente">$0</p>
            </div>
            <div class="bg-white p-2.5 rounded-xl shadow-sm border border-slate-200">
                <p class="text-[11px] text-slate-500">Órdenes</p>
                <p class="text-sm font-bold text-blue-600" id="stat-total">0</p>
            </div>
        </section>

        <main id="view-nueva" class="px-3 space-y-3">
            <div class="bg-white p-4 rounded-xl shadow-sm border border-slate-200 space-y-3">
                <h2 class="font-bold text-slate-800 text-base border-b pb-2">Nueva Cotización / Orden</h2>

                <div class="grid grid-cols-1 gap-2.5">
                    <input type="text" id="cli-nombre" placeholder="Nombre del cliente (Ej: Carlos Pérez)" class="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500">
                    <input type="tel" id="cli-tel" placeholder="WhatsApp del cliente (Ej: 3151234567)" class="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500">
                    <input type="text" id="srv-titulo" placeholder="Trabajo a realizar (Ej: Mantenimiento Aire Acondicionado)" class="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-blue-500">
                </div>

                <div class="pt-2">
                    <div class="flex justify-between items-center mb-2">
                        <span class="text-xs font-bold uppercase text-slate-500">Mano de obra y repuestos</span>
                        <button type="button" onclick="agregarItem()" class="text-xs bg-blue-50 text-blue-700 font-bold px-2.5 py-1 rounded-lg border border-blue-200">+ Agregar ítem</button>
                    </div>
                    <div id="items-container" class="space-y-2"></div>
                </div>

                <div class="bg-slate-50 p-3 rounded-lg border border-slate-200 space-y-2">
                    <div class="flex justify-between text-sm">
                        <span class="text-slate-600">Total Cotización:</span>
                        <span class="font-extrabold text-base text-slate-900" id="lbl-total">$0</span>
                    </div>
                    <div class="flex items-center justify-between gap-2">
                        <label class="text-xs text-slate-600">Anticipo / Abono ($):</label>
                        <input type="number" id="inp-abono" value="0" min="0" oninput="recalcularTotal()" class="w-32 border border-slate-300 rounded px-2 py-1 text-right text-sm font-semibold">
                    </div>
                    <div class="flex justify-between text-xs pt-1 border-t">
                        <span class="text-slate-500">Saldo pendiente:</span>
                        <span class="font-bold text-amber-700" id="lbl-saldo">$0</span>
                    </div>
                </div>

                <button type="button" onclick="guardarYGenerar()" class="w-full bg-blue-600 hover:bg-blue-700 text-white font-bold py-3 rounded-xl shadow-md text-sm">
                    Guardar y Enviar PDF por WhatsApp
                </button>
            </div>
        </main>

        <main id="view-historial" class="px-3 space-y-3 hidden">
            <div class="flex justify-between items-center">
                <h2 class="font-bold text-slate-800 text-base">Mis Órdenes y Saldos</h2>
                <select id="filtro-estado" onchange="cargarCotizaciones()" class="text-xs border rounded-lg px-2 py-1 bg-white">
                    <option value="TODOS">Todos los estados</option>
                    <option value="Pendiente">Pendiente</option>
                    <option value="Abonada">Abonada</option>
                    <option value="Pagada">Pagada</option>
                </select>
            </div>
            <div id="lista-cotizaciones" class="space-y-2.5"></div>
        </main>

        <main id="view-perfil" class="px-3 space-y-3 hidden">
            <div class="bg-white p-4 rounded-xl shadow-sm border border-slate-200 space-y-3">
                <h2 class="font-bold text-slate-800 text-base border-b pb-2">Datos de tu Negocio (Salen en el PDF)</h2>
                <div>
                    <label class="text-xs font-semibold text-slate-600">Nombre comercial o tuyo</label>
                    <input type="text" id="prf-negocio" class="w-full border rounded-lg px-3 py-2 text-sm mt-1">
                </div>
                <div>
                    <label class="text-xs font-semibold text-slate-600">Teléfono / WhatsApp</label>
                    <input type="text" id="prf-telefono" class="w-full border rounded-lg px-3 py-2 text-sm mt-1">
                </div>
                <div>
                    <label class="text-xs font-semibold text-slate-600">Ciudad</label>
                    <input type="text" id="prf-ciudad" class="w-full border rounded-lg px-3 py-2 text-sm mt-1">
                </div>
                <div>
                    <label class="text-xs font-semibold text-slate-600">Cuentas para recibir pagos (Nequi / Bancolombia)</label>
                    <input type="text" id="prf-pago" class="w-full border rounded-lg px-3 py-2 text-sm mt-1">
                </div>
                <div>
                    <label class="text-xs font-semibold text-slate-600">Nota de garantía o condiciones</label>
                    <textarea id="prf-garantia" rows="2" class="w-full border rounded-lg px-3 py-2 text-sm mt-1"></textarea>
                </div>
                <button type="button" onclick="guardarPerfil()" class="w-full bg-slate-800 text-white font-bold py-2.5 rounded-xl text-sm">
                    Guardar Configuración
                </button>
            </div>
        </main>

        <div id="pdf-wrapper" class="hidden">
            <div id="pdf-content" class="p-6 bg-white text-slate-800 font-sans" style="width: 720px;">
                <div class="flex justify-between items-start border-b-2 border-blue-700 pb-4">
                    <div>
                        <h1 class="text-2xl font-extrabold text-blue-800" id="pdf-negocio"></h1>
                        <p class="text-xs text-slate-500" id="pdf-ciudad"></p>
                        <p class="text-xs text-slate-600 font-semibold" id="pdf-tel"></p>
                    </div>
                    <div class="text-right">
                        <span class="bg-blue-100 text-blue-800 text-xs font-bold px-2.5 py-1 rounded">COTIZACIÓN / ORDEN</span>
                        <p class="text-sm font-bold mt-1" id="pdf-numero"></p>
                        <p class="text-xs text-slate-500" id="pdf-fecha"></p>
                    </div>
                </div>

                <div class="my-4 bg-slate-50 p-3 rounded border border-slate-200">
                    <p class="text-xs text-slate-500 uppercase font-bold">Cliente</p>
                    <p class="text-sm font-bold text-slate-800" id="pdf-cli-nombre"></p>
                    <p class="text-xs text-slate-600" id="pdf-cli-tel"></p>
                    <p class="text-xs text-blue-700 font-semibold mt-1" id="pdf-servicio"></p>
                </div>

                <table class="w-full text-left border-collapse my-4 text-sm">
                    <thead>
                        <tr class="bg-slate-800 text-white text-xs">
                            <th class="p-2">Descripción</th>
                            <th class="p-2 text-center">Cant.</th>
                            <th class="p-2 text-right">Valor Unit.</th>
                            <th class="p-2 text-right">Subtotal</th>
                        </tr>
                    </thead>
                    <tbody id="pdf-tabla-items" class="divide-y divide-slate-200"></tbody>
                </table>

                <div class="flex justify-end mt-4">
                    <div class="w-64 space-y-1 text-sm">
                        <div class="flex justify-between"><span>Total:</span><span class="font-bold" id="pdf-total"></span></div>
                        <div class="flex justify-between text-emerald-700"><span>Abono recibido:</span><span id="pdf-abono"></span></div>
                        <div class="flex justify-between text-base font-extrabold border-t pt-1 text-slate-900"><span>Saldo pendiente:</span><span id="pdf-saldo"></span></div>
                    </div>
                </div>

                <div class="mt-6 pt-3 border-t border-slate-200 text-xs text-slate-600 space-y-1">
                    <p><strong>Medios de pago:</strong> <span id="pdf-pago"></span></p>
                    <p><strong>Garantía:</strong> <span id="pdf-garantia"></span></p>
                    <p id="pdf-watermark" class="text-[10px] text-slate-400 pt-2 text-center">Generado con Servuyec</p>
                </div>
            </div>
        </div>

        <div id="modal-pro" class="fixed inset-0 bg-black/60 hidden items-center justify-center p-4 z-50 overflow-y-auto">
            <div class="bg-white rounded-2xl max-w-sm w-full p-5 space-y-3 shadow-xl my-auto">
                <h3 class="text-lg font-extrabold text-slate-900">Activa Servuyec PRO ⭐</h3>
                <p class="text-xs text-slate-600">El plan gratuito permite hasta <strong id="lbl-limite-free">3</strong> órdenes al mes por cuenta (más cotizaciones extra que hayas canjeado). Pasa a PRO para desbloquear:</p>
                <ul class="text-xs text-slate-700 space-y-1 list-disc pl-4">
                    <li>Órdenes y PDF ilimitados en tu cuenta</li>
                    <li>PDF sin marca de agua de Servuyec</li>
                    <li>Control de abonos, saldos y cobros</li>
                </ul>
                <div class="bg-blue-50 p-3 rounded-xl text-center border border-blue-200 space-y-1">
                    <p class="text-xs text-blue-700 font-semibold">Suscripción Mensual</p>
                    <p class="text-2xl font-extrabold text-blue-900" id="lbl-precio-cop">$25.000 COP</p>
                    <p class="text-xs font-bold text-slate-800 pt-1" id="lbl-llave-breb">Consigna a Nequi: @NEQUIOSC90242</p>
                    <p class="text-[11px] text-slate-600">Copia la llave, consigna en Nequi y sube tu comprobante aquí para que se apruebe y libere tu código.</p>
                </div>
                <button type="button" id="btn-copiar-llave" onclick="copiarLlaveBreB()" class="block w-full text-center bg-emerald-600 hover:bg-emerald-700 text-white font-bold py-2.5 rounded-xl text-sm shadow">
                    📋 Copiar llave Bre-B
                </button>
                <div class="pt-2 border-t space-y-2">
                    <p class="text-[11px] font-bold text-slate-700">Sube tu comprobante de Nequi para solicitar código:</p>
                    <input type="file" id="inp-comprobante" accept="image/*,application/pdf" class="w-full text-xs border border-slate-300 rounded-lg p-1.5 bg-slate-50">
                    <button type="button" onclick="subirComprobante()" class="w-full bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold py-2 rounded-lg">
                        Enviar comprobante y solicitar código
                    </button>
                    <div id="estado-comprobante" class="text-[11px] text-slate-600 bg-slate-50 p-2 rounded-lg border border-slate-200 hidden"></div>
                </div>
                <div class="pt-2 border-t flex gap-2">
                    <input type="text" id="codigo-activacion" placeholder="Código de activación / cotizaciones" class="border rounded-lg px-2 py-1 text-xs flex-1">
                    <button type="button" onclick="activarCodigo()" class="bg-slate-800 text-white text-xs px-3 py-1 rounded-lg font-bold">Activar</button>
                </div>
                <button type="button" onclick="cerrarModalPro()" class="w-full text-xs text-slate-500 pt-1">Cerrar</button>
            </div>
        </div>

        <nav class="fixed bottom-0 inset-x-0 bg-white border-t border-slate-200 grid grid-cols-3 text-center text-xs py-2 z-30">
            <button type="button" onclick="cambiarVista('nueva')" id="tab-nueva" class="tab-active py-1">➕ Cotizar</button>
            <button type="button" onclick="cambiarVista('historial')" id="tab-historial" class="text-slate-500 py-1">📋 Órdenes</button>
            <button type="button" onclick="cambiarVista('perfil')" id="tab-perfil" class="text-slate-500 py-1">⚙️ Mi Negocio</button>
        </nav>
    </div>

<script>
let llaveBrebActual = "@NEQUIOSC90242";
let modoActualAuth = 'login';
let estadoCuenta = { es_pro: false, free_limit: 3, cotizaciones_extra: 0, soporte_wa: '573053341662', llave_breb: '@NEQUIOSC90242', precio_cop: 25000 };
let perfilActual = {};

function formatoCOP(valor) {
    return '$' + Math.round(valor || 0).toLocaleString('es-CO');
}

function modoAuth(modo) {
    modoActualAuth = modo;
    document.getElementById('auth-error').classList.add('hidden');
    if (modo === 'login') {
        document.getElementById('btn-modo-login').className = 'bg-white text-blue-700 py-2 rounded-lg shadow-sm';
        document.getElementById('btn-modo-registro').className = 'text-slate-600 py-2 rounded-lg';
        document.getElementById('campo-nombre-reg').classList.add('hidden');
        document.getElementById('btn-auth-submit').innerText = 'Entrar a mi cuenta';
    } else {
        document.getElementById('btn-modo-registro').className = 'bg-white text-blue-700 py-2 rounded-lg shadow-sm';
        document.getElementById('btn-modo-login').className = 'text-slate-600 py-2 rounded-lg';
        document.getElementById('campo-nombre-reg').classList.remove('hidden');
        document.getElementById('btn-auth-submit').innerText = 'Crear cuenta gratis';
    }
}

async function enviarAuth() {
    const errEl = document.getElementById('auth-error');
    errEl.classList.add('hidden');
    const usuario = document.getElementById('auth-usuario').value.trim();
    const password = document.getElementById('auth-password').value;
    const nombre = document.getElementById('auth-nombre').value.trim();

    if (!usuario || !password) {
        errEl.innerText = 'Ingresa tu correo o celular y contraseña.';
        errEl.classList.remove('hidden');
        return;
    }

    try {
        const ruta = modoActualAuth === 'login' ? '/api/auth/login' : '/api/auth/registro';
        const res = await fetch(ruta, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ usuario, password, nombre })
        });
        const data = await res.json();
        if (!res.ok) {
            errEl.innerText = data.error || 'No se pudo completar el acceso';
            errEl.classList.remove('hidden');
            return;
        }
        await arrancarApp();
    } catch (e) {
        errEl.innerText = 'Error de conexión con el servidor.';
        errEl.classList.remove('hidden');
    }
}

async function cerrarSesion() {
    await fetch('/api/auth/logout', { method: 'POST' });
    document.getElementById('app-screen').classList.add('hidden');
    document.getElementById('auth-screen').classList.remove('hidden');
}

function cambiarVista(vista) {
    ['nueva', 'historial', 'perfil'].forEach(v => {
        document.getElementById('view-' + v).classList.add('hidden');
        document.getElementById('tab-' + v).classList.remove('tab-active');
        document.getElementById('tab-' + v).classList.add('text-slate-500');
    });
    document.getElementById('view-' + vista).classList.remove('hidden');
    document.getElementById('tab-' + vista).classList.add('tab-active');
    document.getElementById('tab-' + vista).classList.remove('text-slate-500');
    if (vista === 'historial') cargarCotizaciones();
}

function agregarItem(desc = '', cant = 1, precio = '') {
    const div = document.createElement('div');
    div.className = 'grid grid-cols-12 gap-1.5 items-center item-row';
    div.innerHTML = `
        <input type="text" placeholder="Descripción" value="${desc}" class="col-span-6 border border-slate-300 rounded px-2 py-1.5 text-xs item-desc">
        <input type="number" value="${cant}" min="1" oninput="recalcularTotal()" class="col-span-2 border border-slate-300 rounded px-1.5 py-1.5 text-xs text-center item-cant">
        <input type="number" placeholder="Valor" value="${precio}" oninput="recalcularTotal()" class="col-span-3 border border-slate-300 rounded px-2 py-1.5 text-xs text-right item-precio">
        <button type="button" onclick="this.parentElement.remove(); recalcularTotal();" class="col-span-1 text-red-500 font-bold text-sm">×</button>
    `;
    document.getElementById('items-container').appendChild(div);
}

function limpiarFormulario() {
    document.getElementById('cli-nombre').value = '';
    document.getElementById('cli-tel').value = '';
    document.getElementById('srv-titulo').value = '';
    document.getElementById('inp-abono').value = '0';
    document.getElementById('items-container').innerHTML = '';
    agregarItem('Mano de obra especializada', 1, 80000);
    recalcularTotal();
}

function recalcularTotal() {
    let total = 0;
    document.querySelectorAll('.item-row').forEach(row => {
        const cant = parseFloat(row.querySelector('.item-cant').value) || 0;
        const precio = parseFloat(row.querySelector('.item-precio').value) || 0;
        total += cant * precio;
    });
    const abono = Math.max(0, parseFloat(document.getElementById('inp-abono').value) || 0);
    const saldo = Math.max(0, total - abono);
    document.getElementById('lbl-total').innerText = formatoCOP(total);
    document.getElementById('lbl-saldo').innerText = formatoCOP(saldo);
    return { total, abono, saldo };
}

async function cargarPerfil() {
    const res = await fetch('/api/perfil');
    if (res.status === 401) return false;
    const data = await res.json();
    perfilActual = data.perfil;
    estadoCuenta = data.cuenta;
    llaveBrebActual = estadoCuenta.llave_breb || llaveBrebActual;

    const extraTxt = estadoCuenta.cotizaciones_extra > 0 ? ` + ${estadoCuenta.cotizaciones_extra} extra` : '';
    document.getElementById('hdr-negocio').innerText = perfilActual.negocio;
    document.getElementById('hdr-plan').innerText = estadoCuenta.es_pro
        ? `Plan PRO Activo${estadoCuenta.vence_pro ? ' (hasta ' + estadoCuenta.vence_pro + ')' : ''} ⭐`
        : `Plan Gratis (Máx. ${estadoCuenta.free_limit}/mes${extraTxt})`;
    document.getElementById('lbl-limite-free').innerText = estadoCuenta.free_limit;
    document.getElementById('lbl-precio-cop').innerText = `${formatoCOP(estadoCuenta.precio_cop || 25000)} COP`;
    document.getElementById('lbl-llave-breb').innerText = `Consigna a Nequi: ${llaveBrebActual}`;

    document.getElementById('prf-negocio').value = perfilActual.negocio;
    document.getElementById('prf-telefono').value = perfilActual.telefono;
    document.getElementById('prf-ciudad').value = perfilActual.ciudad;
    document.getElementById('prf-pago').value = perfilActual.datos_pago;
    document.getElementById('prf-garantia').value = perfilActual.garantia;
    return true;
}

async function guardarPerfil() {
    const payload = {
        negocio: document.getElementById('prf-negocio').value,
        telefono: document.getElementById('prf-telefono').value,
        ciudad: document.getElementById('prf-ciudad').value,
        datos_pago: document.getElementById('prf-pago').value,
        garantia: document.getElementById('prf-garantia').value
    };
    const res = await fetch('/api/perfil', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    });
    if (res.ok) {
        await cargarPerfil();
        alert('Datos de tu negocio guardados.');
    }
}

async function guardarYGenerar() {
    const cliente_nombre = document.getElementById('cli-nombre').value.trim();
    const cliente_tel = document.getElementById('cli-tel').value.trim();
    const servicio_titulo = document.getElementById('srv-titulo').value.trim();
    if (!cliente_nombre || !servicio_titulo) return alert('Ingresa nombre del cliente y trabajo a realizar.');

    const items = [];
    document.querySelectorAll('.item-row').forEach(row => {
        const desc = row.querySelector('.item-desc').value.trim();
        const cant = parseFloat(row.querySelector('.item-cant').value) || 1;
        const precio = parseFloat(row.querySelector('.item-precio').value) || 0;
        if (desc) items.push({ desc, cant, precio });
    });
    if (items.length === 0) return alert('Agrega al menos un ítem.');

    const { total, abono } = recalcularTotal();
    const res = await fetch('/api/cotizaciones', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cliente_nombre, cliente_tel, servicio_titulo, items, total, abono })
    });
    const data = await res.json();
    if (!res.ok) {
        if (data.limite) abrirModalPro();
        else alert(data.error || 'Error al guardar orden');
        return;
    }

    await generarPDF(data.cotizacion);
    await cargarPerfil();
    await cargarCotizaciones();
    limpiarFormulario();
}

async function generarPDF(cot) {
    document.getElementById('pdf-negocio').innerText = perfilActual.negocio;
    document.getElementById('pdf-ciudad').innerText = perfilActual.ciudad;
    document.getElementById('pdf-tel').innerText = perfilActual.telefono ? 'Tel / WhatsApp: ' + perfilActual.telefono : '';
    document.getElementById('pdf-numero').innerText = cot.numero;
    document.getElementById('pdf-fecha').innerText = cot.fecha;
    document.getElementById('pdf-cli-nombre').innerText = cot.cliente_nombre;
    document.getElementById('pdf-cli-tel').innerText = cot.cliente_tel ? 'Tel: ' + cot.cliente_tel : '';
    document.getElementById('pdf-servicio').innerText = 'Trabajo: ' + cot.servicio_titulo;

    const tbody = document.getElementById('pdf-tabla-items');
    tbody.innerHTML = '';
    const items = typeof cot.items_json === 'string' ? JSON.parse(cot.items_json) : (cot.items || []);
    items.forEach(it => {
        tbody.innerHTML += `
            <tr>
                <td class="p-2">${it.desc}</td>
                <td class="p-2 text-center">${it.cant}</td>
                <td class="p-2 text-right">${formatoCOP(it.precio)}</td>
                <td class="p-2 text-right font-semibold">${formatoCOP(it.cant * it.precio)}</td>
            </tr>
        `;
    });

    const saldo = Math.max(0, cot.total - cot.abono);
    document.getElementById('pdf-total').innerText = formatoCOP(cot.total);
    document.getElementById('pdf-abono').innerText = formatoCOP(cot.abono);
    document.getElementById('pdf-saldo').innerText = formatoCOP(saldo);
    document.getElementById('pdf-pago').innerText = perfilActual.datos_pago;
    document.getElementById('pdf-garantia').innerText = perfilActual.garantia;
    document.getElementById('pdf-watermark').style.display = estadoCuenta.es_pro ? 'none' : 'block';

    const nombreArchivo = `${cot.numero}_${(cot.cliente_nombre || 'Cliente').replace(/[^a-zA-Z0-9_-]+/g, '_')}.pdf`;
    const msgTexto = `Hola ${cot.cliente_nombre}, te envío la cotización *${cot.numero}* por *${cot.servicio_titulo}*. Total: *${formatoCOP(cot.total)}* | Abono: *${formatoCOP(cot.abono)}* | Saldo pendiente: *${formatoCOP(saldo)}*. Pago: ${perfilActual.datos_pago}`;

    const wrapper = document.getElementById('pdf-wrapper');
    wrapper.classList.remove('hidden');
    const element = document.getElementById('pdf-content');

    let blob;
    try {
        const pdf = await html2pdf().set({
            margin: 8,
            filename: nombreArchivo,
            html2canvas: { scale: 1.5, useCORS: true },
            jsPDF: { unit: 'mm', format: 'a4', orientation: 'portrait' }
        }).from(element).toPdf().get('pdf');
        blob = pdf.output('blob');
    } finally {
        wrapper.classList.add('hidden');
    }

    const archivoPdf = new File([blob], nombreArchivo, { type: 'application/pdf' });

    if (typeof navigator.share === 'function') {
        try {
            if (!navigator.canShare || navigator.canShare({ files: [archivoPdf] })) {
                await navigator.share({
                    title: nombreArchivo,
                    text: msgTexto,
                    files: [archivoPdf]
                });
                return;
            }
        } catch (err) {
            if (err && err.name === 'AbortError') return;
        }
    }

    const urlDescarga = URL.createObjectURL(blob);
    const enlace = document.createElement('a');
    enlace.href = urlDescarga;
    enlace.download = nombreArchivo;
    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();
    setTimeout(() => URL.revokeObjectURL(urlDescarga), 4000);
    alert(`Tu navegador no permitió compartir el archivo directo; se descargó "${nombreArchivo}". Ábrelo o compártelo a WhatsApp desde Descargas.`);
}

async function cargarCotizaciones() {
    const res = await fetch('/api/cotizaciones');
    if (res.status === 401) return;
    const data = await res.json();
    document.getElementById('stat-cobrado').innerText = formatoCOP(data.stats.cobrado);
    document.getElementById('stat-pendiente').innerText = formatoCOP(data.stats.pendiente);
    document.getElementById('stat-total').innerText = data.stats.total;

    const filtro = document.getElementById('filtro-estado').value;
    const cont = document.getElementById('lista-cotizaciones');
    cont.innerHTML = '';

    const filtradas = data.lista.filter(c => filtro === 'TODOS' || c.estado === filtro);
    if (filtradas.length === 0) {
        cont.innerHTML = '<div class="bg-white p-4 rounded-xl text-center text-xs text-slate-500 border">No hay órdenes en este estado.</div>';
        return;
    }

    filtradas.forEach(c => {
        const saldo = Math.max(0, c.total - c.abono);
        const badgeColor = c.estado === 'Pagada'
            ? 'bg-emerald-100 text-emerald-800'
            : (c.estado === 'Abonada' ? 'bg-blue-100 text-blue-800' : 'bg-amber-100 text-amber-800');
        const cotJson = encodeURIComponent(JSON.stringify(c));
        cont.innerHTML += `
            <div class="bg-white p-3.5 rounded-xl shadow-sm border border-slate-200 space-y-2">
                <div class="flex justify-between items-start gap-2">
                    <div>
                        <span class="text-[11px] font-bold text-slate-400">${c.numero} • ${c.fecha}</span>
                        <h3 class="font-bold text-sm text-slate-900">${c.cliente_nombre}</h3>
                        <p class="text-xs text-slate-600">${c.servicio_titulo}</p>
                    </div>
                    <span class="text-[11px] font-bold px-2 py-0.5 rounded-full ${badgeColor}">${c.estado}</span>
                </div>
                <div class="flex justify-between text-xs pt-2 border-t border-slate-100">
                    <span>Total: <strong>${formatoCOP(c.total)}</strong></span>
                    <span>Abono: <strong>${formatoCOP(c.abono)}</strong></span>
                    <span class="text-amber-700">Saldo: <strong>${formatoCOP(saldo)}</strong></span>
                </div>
                <div class="flex gap-2 pt-1">
                    <button type="button" onclick="generarPDF(JSON.parse(decodeURIComponent('${cotJson}')))" class="flex-1 bg-slate-100 text-slate-800 font-semibold py-1.5 rounded-lg text-xs">📄 Enviar PDF</button>
                    ${saldo > 0 ? `<button type="button" onclick="registrarAbono(${c.id}, ${saldo})" class="flex-1 bg-blue-600 text-white font-semibold py-1.5 rounded-lg text-xs">💵 Abonar</button>` : ''}
                    ${c.estado !== 'Pagada' ? `<button type="button" onclick="marcarPagada(${c.id})" class="flex-1 bg-emerald-600 text-white font-semibold py-1.5 rounded-lg text-xs">✅ Pagada</button>` : ''}
                </div>
            </div>
        `;
    });
}

async function registrarAbono(id, saldoActual) {
    const entrada = prompt(`Saldo pendiente: ${formatoCOP(saldoActual)}. ¿Cuánto abona el cliente hoy?`, String(Math.round(saldoActual)));
    if (entrada === null) return;
    const monto = parseFloat(entrada);
    if (isNaN(monto) || monto <= 0) return alert('Ingresa un monto válido mayor a 0.');
    const res = await fetch(`/api/cotizaciones/${id}/abonar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ monto })
    });
    if (res.ok) cargarCotizaciones();
}

async function marcarPagada(id) {
    const res = await fetch(`/api/cotizaciones/${id}/pagar`, { method: 'POST' });
    if (res.ok) cargarCotizaciones();
}

async function copiarLlaveBreB() {
    let copiado = false;
    try {
        if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(llaveBrebActual);
            copiado = true;
        }
    } catch (e) {}

    if (!copiado) {
        try {
            const ta = document.createElement("textarea");
            ta.value = llaveBrebActual;
            ta.setAttribute("readonly", "");
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            ta.setSelectionRange(0, 99999);
            copiado = document.execCommand("copy");
            ta.remove();
        } catch (e) {}
    }

    const btn = document.getElementById("btn-copiar-llave");
    if (btn) {
        btn.innerText = `✅ ¡Llave ${llaveBrebActual} copiada!`;
        setTimeout(() => {
            btn.innerText = "📋 Copiar llave Bre-B";
        }, 3500);
    }
    alert(`Llave ${llaveBrebActual} copiada. Realiza el pago y sube aquí el comprobante.`);
}

async function subirComprobante() {
    const inp = document.getElementById('inp-comprobante');
    const box = document.getElementById('estado-comprobante');
    if (!inp.files || !inp.files[0]) {
        return alert('Selecciona primero la captura o PDF de tu comprobante.');
    }
    const fd = new FormData();
    fd.append('comprobante', inp.files[0]);

    const res = await fetch('/api/comprobantes', {
        method: 'POST',
        body: fd
    });
    const data = await res.json();
    box.classList.remove('hidden');
    if (!res.ok) {
        box.innerText = data.error || 'No se pudo subir el comprobante.';
        return;
    }
    inp.value = '';
    box.innerHTML = `Comprobante <strong>#${data.comprobante.id}</strong> enviado. Queda en revisión hasta verificar el pago; al aprobarse se liberará tu código de cotizaciones.`;
}

async function consultarComprobantes() {
    const res = await fetch('/api/comprobantes');
    if (!res.ok) return;
    const data = await res.json();
    const box = document.getElementById('estado-comprobante');
    if (!data.lista || data.lista.length === 0) return;
    const ult = data.lista[0];
    box.classList.remove('hidden');
    if (ult.estado === 'Aprobado') {
        box.innerHTML = `✅ Comprobante <strong>#${ult.id}</strong> aprobado. Tu código de cotizaciones es: <strong>${ult.codigo_liberado}</strong>.`;
        const inpCod = document.getElementById('codigo-activacion');
        if (inpCod && !inpCod.value) inpCod.value = ult.codigo_liberado;
    } else if (ult.estado === 'Rechazado') {
        box.innerHTML = `❌ Comprobante <strong>#${ult.id}</strong> rechazado. Verifica el pago y sube un comprobante válido.`;
    } else {
        box.innerHTML = `⏳ Comprobante <strong>#${ult.id}</strong> (${ult.estado}). Esperando verificación de pago para liberar código.`;
    }
}

function abrirModalPro() {
    document.getElementById('modal-pro').classList.remove('hidden');
    document.getElementById('modal-pro').classList.add('flex');
    consultarComprobantes();
}

function cerrarModalPro() {
    document.getElementById('modal-pro').classList.add('hidden');
    document.getElementById('modal-pro').classList.remove('flex');
}

async function activarCodigo() {
    const codigo = document.getElementById('codigo-activacion').value.trim();
    const res = await fetch('/api/activar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ codigo })
    });
    const dAct = await res.json().catch(() => ({}));
    if (res.ok) {
        document.getElementById('codigo-activacion').value = '';
        cerrarModalPro();
        await cargarPerfil();
        if (dAct.tipo === 'cotizaciones') {
            alert(`¡Listo! Se agregaron +${dAct.agregadas} cotizaciones a tu cuenta.`);
        } else {
            alert('¡Plan PRO activado por 30 días en tu cuenta!');
        }
    } else {
        alert(dAct.error || 'Código inválido o comprobante aún no aprobado.');
    }
}

async function arrancarApp() {
    const ok = await cargarPerfil();
    if (!ok) {
        document.getElementById('app-screen').classList.add('hidden');
        document.getElementById('auth-screen').classList.remove('hidden');
        return;
    }
    document.getElementById('auth-screen').classList.add('hidden');
    document.getElementById('app-screen').classList.remove('hidden');
    if (document.getElementById('items-container').children.length === 0) {
        agregarItem('Mano de obra especializada', 1, 80000);
        recalcularTotal();
    }
    await cargarCotizaciones();
}

window.onload = async () => {
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
    await arrancarApp();
};
</script>
</body>
</html>
"""

HTML_ADMIN = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Servuyec - Panel de Cobros y Aprobaciones</title>
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-slate-100 text-slate-800 p-4 space-y-4">
    <div class="max-w-3xl mx-auto space-y-4">
        <div class="bg-white p-4 rounded-2xl shadow border space-y-2">
            <h1 class="text-xl font-extrabold text-blue-800">Panel de Control Comercial - Servuyec</h1>
            <p class="text-xs text-slate-500">Llave Bre-B: <strong>@NEQUIOSC90242</strong> • Suscripción base: <strong>$25.000 COP</strong></p>
            <div class="flex gap-2 pt-1">
                <input type="password" id="adm-key" placeholder="Ingresa tu ADMIN_KEY" class="border rounded-lg px-3 py-2 text-xs flex-1">
                <button type="button" onclick="cargarPanel()" class="bg-blue-700 text-white font-bold px-4 py-2 rounded-lg text-xs">Cargar</button>
            </div>
        </div>
        <div id="adm-contenido" class="space-y-3"></div>
    </div>

<script>
function getKey() {
    const k = document.getElementById('adm-key').value.trim();
    if (k) sessionStorage.setItem('servuyec_adm_key', k);
    return k || sessionStorage.getItem('servuyec_adm_key') || '';
}
document.getElementById('adm-key').value = sessionStorage.getItem('servuyec_adm_key') || '';

async function cargarPanel() {
    const key = getKey();
    const res = await fetch('/api/admin/resumen', { headers: { 'X-Admin-Key': key } });
    const data = await res.json();
    if (!res.ok) return alert(data.error || 'Clave inválida');

    const cont = document.getElementById('adm-contenido');
    let html = `<div class="bg-white p-4 rounded-2xl shadow border grid grid-cols-3 gap-2 text-center">
        <div><p class="text-[11px] text-slate-500">Usuarios</p><p class="text-lg font-extrabold">${data.usuarios.length}</p></div>
        <div><p class="text-[11px] text-slate-500">Comprobantes</p><p class="text-lg font-extrabold text-blue-700">${data.comprobantes.length}</p></div>
        <div><p class="text-[11px] text-slate-500">Pendientes</p><p class="text-lg font-extrabold text-amber-600">${data.comprobantes.filter(x => x.estado === 'Pendiente').length}</p></div>
    </div>`;

    html += `<div class="bg-white p-4 rounded-2xl shadow border space-y-2"><h2 class="font-bold text-sm">Comprobantes subidos</h2>`;
    if (data.comprobantes.length === 0) html += `<p class="text-xs text-slate-500">Sin comprobantes aún.</p>`;
    data.comprobantes.forEach(c => {
        const esImg = /\.(jpg|jpeg|png|webp)$/i.test(c.archivo_nombre);
        html += `<div class="border rounded-xl p-3 space-y-2 text-xs bg-slate-50">
            <div class="flex justify-between font-bold">
                <span>#${c.id} • ${c.usuario_login} (${c.nombre_usuario})</span>
                <span>${c.estado}</span>
            </div>
            <p class="text-slate-600">Fecha: ${c.creado_en} • Código: <strong>${c.codigo_liberado}</strong></p>
            ${esImg ? `<img src="/api/admin/comprobante-archivo/${encodeURIComponent(c.archivo_nombre)}?admin_key=${encodeURIComponent(key)}" class="max-h-56 rounded border">` : `<a href="/api/admin/comprobante-archivo/${encodeURIComponent(c.archivo_nombre)}?admin_key=${encodeURIComponent(key)}" target="_blank" class="text-blue-700 underline">Ver archivo ${c.archivo_nombre}</a>`}
            <div class="flex gap-2 pt-1">
                <button type="button" onclick="aprobarComp(${c.id}, 5)" class="bg-emerald-600 text-white font-bold px-3 py-1.5 rounded-lg">Aprobar (+5 cotizaciones)</button>
                <button type="button" onclick="rechazarComp(${c.id})" class="bg-red-600 text-white font-bold px-3 py-1.5 rounded-lg">Rechazar</button>
            </div>
        </div>`;
    });
    html += `</div>`;

    html += `<div class="bg-white p-4 rounded-2xl shadow border space-y-2"><h2 class="font-bold text-sm">Cuentas registradas</h2>`;
    data.usuarios.forEach(u => {
        html += `<div class="border rounded-xl p-2.5 flex justify-between items-center text-xs gap-2">
            <div>
                <p class="font-bold">${u.nombre} (${u.usuario_login})</p>
                <p class="text-slate-500">PRO: ${u.es_pro ? 'Sí (' + u.vence_pro + ')' : 'No'} • Extra: ${u.cotizaciones_extra || 0}</p>
            </div>
            <button type="button" onclick="activarProUsuario('${u.usuario_login}')" class="bg-amber-400 text-slate-900 font-extrabold px-3 py-1.5 rounded-lg">Activar PRO 30d</button>
        </div>`;
    });
    html += `</div>`;
    cont.innerHTML = html;
}

async function aprobarComp(id, cotizaciones) {
    const res = await fetch('/api/admin/aprobar-comprobante', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ admin_key: getKey(), comprobante_id: id, cotizaciones })
    });
    const d = await res.json();
    alert(res.ok ? `Aprobado. Código liberado: ${d.codigo_liberado}` : (d.error || 'Error'));
    cargarPanel();
}

async function rechazarComp(id) {
    const res = await fetch('/api/admin/rechazar-comprobante', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ admin_key: getKey(), comprobante_id: id })
    });
    const d = await res.json();
    alert(res.ok ? 'Comprobante marcado como Rechazado.' : (d.error || 'Error'));
    cargarPanel();
}

async function activarProUsuario(usuario) {
    const res = await fetch('/api/admin/activar-usuario', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ admin_key: getKey(), usuario, dias: 30 })
    });
    const d = await res.json();
    alert(res.ok ? `PRO activado para ${usuario} hasta ${d.vence_pro}` : (d.error || 'Error'));
    cargarPanel();
}
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML_APP)


@app.route("/admin")
def panel_admin_vista():
    return render_template_string(HTML_ADMIN)


@app.route("/api/auth/registro", methods=["POST"])
def api_registro():
    d = request.json or {}
    usuario_login = (d.get("usuario") or "").strip().lower()
    password = d.get("password") or ""
    nombre = (d.get("nombre") or "").strip() or usuario_login
    if not usuario_login or len(password) < 4:
        return jsonify({"error": "Ingresa correo/celular y una contraseña de al menos 4 caracteres."}), 400

    conn = get_db()
    existe = conn.execute("SELECT id FROM usuarios WHERE usuario_login=?", (usuario_login,)).fetchone()
    if existe:
        conn.close()
        return jsonify({"error": "Ese correo o celular ya tiene una cuenta registrada."}), 409

    pw_hash = generate_password_hash(password)
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        "INSERT INTO usuarios (nombre, usuario_login, password_hash, creado_en) VALUES (?, ?, ?, ?)",
        (nombre, usuario_login, pw_hash, ahora)
    )
    uid = cur.lastrowid
    conn.execute("INSERT INTO perfiles (usuario_id, negocio) VALUES (?, ?)", (uid, nombre))
    conn.commit()
    conn.close()
    session["usuario_id"] = uid
    return jsonify({"ok": True})


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    d = request.json or {}
    usuario_login = (d.get("usuario") or "").strip().lower()
    password = d.get("password") or ""
    conn = get_db()
    user = conn.execute("SELECT * FROM usuarios WHERE usuario_login=?", (usuario_login,)).fetchone()
    conn.close()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Credenciales incorrectas."}), 401
    session["usuario_id"] = user["id"]
    return jsonify({"ok": True})


@app.route("/api/auth/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/perfil", methods=["GET", "POST"])
@login_requerido
def api_perfil():
    uid = session["usuario_id"]
    conn = get_db()
    if request.method == "POST":
        d = request.json or {}
        conn.execute(
            "UPDATE perfiles SET negocio=?, telefono=?, ciudad=?, datos_pago=?, garantia=? WHERE usuario_id=?",
            (
                (d.get("negocio") or "Servicios Técnicos Pro").strip(),
                (d.get("telefono") or "").strip(),
                (d.get("ciudad") or "").strip(),
                (d.get("datos_pago") or "").strip(),
                (d.get("garantia") or "").strip(),
                uid,
            ),
        )
        conn.commit()

    perfil = conn.execute("SELECT * FROM perfiles WHERE usuario_id=?", (uid,)).fetchone()
    user = conn.execute("SELECT id, nombre, usuario_login, es_pro, vence_pro, cotizaciones_extra FROM usuarios WHERE id=?", (uid,)).fetchone()
    conn.close()
    return jsonify({
        "perfil": dict(perfil),
        "cuenta": {
            "id": user["id"],
            "nombre": user["nombre"],
            "usuario_login": user["usuario_login"],
            "es_pro": usuario_es_pro_activo(user),
            "vence_pro": user["vence_pro"],
            "cotizaciones_extra": int(user["cotizaciones_extra"] or 0),
            "free_limit": FREE_LIMIT_PER_MONTH,
            "soporte_wa": SOPORTE_WHATSAPP,
            "llave_breb": LLAVE_BREB_SERVUYEC,
            "precio_cop": PRECIO_MENSUAL_COP,
        },
    })


@app.route("/api/cotizaciones", methods=["GET", "POST"])
@login_requerido
def api_cotizaciones():
    uid = session["usuario_id"]
    conn = get_db()
    if request.method == "POST":
        user = conn.execute("SELECT * FROM usuarios WHERE id=?", (uid,)).fetchone()
        mes_actual = datetime.now().strftime("%Y-%m")
        count_mes = conn.execute(
            "SELECT COUNT(*) FROM cotizaciones WHERE usuario_id=? AND fecha LIKE ?",
            (uid, f"{mes_actual}%"),
        ).fetchone()[0]

        extra_disp = int(user["cotizaciones_extra"] or 0)
        limite_efectivo = FREE_LIMIT_PER_MONTH + extra_disp
        if not usuario_es_pro_activo(user) and count_mes >= limite_efectivo:
            conn.close()
            return jsonify({"error": "Límite de cotizaciones alcanzado", "limite": True}), 403

        d = request.json or {}
        cliente_nombre = (d.get("cliente_nombre") or "").strip()
        servicio_titulo = (d.get("servicio_titulo") or "").strip()
        if not cliente_nombre or not servicio_titulo:
            conn.close()
            return jsonify({"error": "Faltan datos obligatorios"}), 400

        total_usuario = conn.execute("SELECT COUNT(*) FROM cotizaciones WHERE usuario_id=?", (uid,)).fetchone()[0]
        numero = f"COT-{total_usuario + 1:04d}"
        fecha = datetime.now().strftime("%Y-%m-%d")
        total = max(0.0, float(d.get("total") or 0))
        abono = max(0.0, float(d.get("abono") or 0))
        estado = "Pagada" if total > 0 and abono >= total else ("Abonada" if abono > 0 else "Pendiente")

        cur = conn.execute(
            """
            INSERT INTO cotizaciones (usuario_id, numero, fecha, cliente_nombre, cliente_tel, servicio_titulo, items_json, total, abono, estado)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                numero,
                fecha,
                cliente_nombre,
                (d.get("cliente_tel") or "").strip(),
                servicio_titulo,
                json.dumps(d.get("items") or []),
                total,
                abono,
                estado,
            ),
        )
        if not usuario_es_pro_activo(user) and count_mes >= FREE_LIMIT_PER_MONTH and extra_disp > 0:
            conn.execute(
                "UPDATE usuarios SET cotizaciones_extra = MAX(0, COALESCE(cotizaciones_extra, 0) - 1) WHERE id=?",
                (uid,),
            )

        conn.commit()
        nueva = conn.execute("SELECT * FROM cotizaciones WHERE id=? AND usuario_id=?", (cur.lastrowid, uid)).fetchone()
        conn.close()
        return jsonify({"cotizacion": dict(nueva)})

    rows = conn.execute("SELECT * FROM cotizaciones WHERE usuario_id=? ORDER BY id DESC", (uid,)).fetchall()
    lista = [dict(r) for r in rows]
    cobrado = sum(r["total"] if r["estado"] == "Pagada" else r["abono"] for r in lista)
    pendiente = sum(max(0.0, r["total"] - r["abono"]) for r in lista if r["estado"] != "Pagada")
    conn.close()
    return jsonify({"lista": lista, "stats": {"cobrado": cobrado, "pendiente": pendiente, "total": len(lista)}})


@app.route("/api/cotizaciones/<int:cid>/abonar", methods=["POST"])
@login_requerido
def api_abonar(cid):
    uid = session["usuario_id"]
    monto = max(0.0, float((request.json or {}).get("monto") or 0))
    if monto <= 0:
        return jsonify({"error": "Monto inválido"}), 400
    conn = get_db()
    row = conn.execute("SELECT * FROM cotizaciones WHERE id=? AND usuario_id=?", (cid, uid)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Orden no encontrada"}), 404
    nuevo_abono = min(float(row["total"]), float(row["abono"]) + monto)
    nuevo_estado = "Pagada" if nuevo_abono >= float(row["total"]) and float(row["total"]) > 0 else "Abonada"
    conn.execute("UPDATE cotizaciones SET abono=?, estado=? WHERE id=? AND usuario_id=?", (nuevo_abono, nuevo_estado, cid, uid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/cotizaciones/<int:cid>/pagar", methods=["POST"])
@login_requerido
def api_pagar(cid):
    uid = session["usuario_id"]
    conn = get_db()
    cur = conn.execute("UPDATE cotizaciones SET estado='Pagada', abono=total WHERE id=? AND usuario_id=?", (cid, uid))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return jsonify({"error": "Orden no encontrada"}), 404
    return jsonify({"ok": True})


@app.route("/api/comprobantes", methods=["GET", "POST"])
@login_requerido
def api_comprobantes():
    uid = session["usuario_id"]
    conn = get_db()
    if request.method == "POST":
        archivo = request.files.get("comprobante")
        if not archivo or not archivo.filename:
            conn.close()
            return jsonify({"error": "Debes adjuntar un archivo de comprobante."}), 400
        ext = os.path.splitext(archivo.filename)[1].lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp", ".pdf"}:
            conn.close()
            return jsonify({"error": "Formato no permitido. Usa JPG, PNG, WEBP o PDF."}), 400
        nombre_seguro = f"u{uid}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}{ext}"
        archivo.save(os.path.join(UPLOAD_DIR, nombre_seguro))

        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            "INSERT INTO comprobantes (usuario_id, archivo_nombre, codigo_liberado, estado, creado_en) VALUES (?, ?, 'PENDIENTE', 'Pendiente', ?)",
            (uid, nombre_seguro, ahora),
        )
        conn.commit()
        comp = conn.execute("SELECT * FROM comprobantes WHERE id=? AND usuario_id=?", (cur.lastrowid, uid)).fetchone()
        conn.close()
        return jsonify({"ok": True, "comprobante": dict(comp)})

    rows = conn.execute("SELECT * FROM comprobantes WHERE usuario_id=? ORDER BY id DESC LIMIT 5", (uid,)).fetchall()
    conn.close()
    return jsonify({"lista": [dict(r) for r in rows]})


@app.route("/api/activar", methods=["POST"])
@login_requerido
def api_activar():
    uid = session["usuario_id"]
    codigo = (request.json or {}).get("codigo", "").strip().upper()
    conn = get_db()

    cod_row = conn.execute(
        "SELECT * FROM codigos_cotizacion WHERE codigo=? AND usuario_id=?",
        (codigo, uid),
    ).fetchone()
    if cod_row:
        if cod_row["usado"]:
            conn.close()
            return jsonify({"error": "Ese código de cotizaciones ya fue utilizado."}), 400
        cant_extra = int(cod_row["cantidad"] or DEFAULT_EXTRA_PACK)
        conn.execute("UPDATE codigos_cotizacion SET usado=1 WHERE codigo=?", (codigo,))
        conn.execute(
            "UPDATE usuarios SET cotizaciones_extra = COALESCE(cotizaciones_extra, 0) + ? WHERE id=?",
            (cant_extra, uid),
        )
        conn.commit()
        total_extra = conn.execute("SELECT cotizaciones_extra FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        conn.close()
        return jsonify({"ok": True, "tipo": "cotizaciones", "agregadas": cant_extra, "cotizaciones_extra": total_extra})

    if DEFAULT_PRO_CODE and codigo == DEFAULT_PRO_CODE.upper():
        vence = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
        conn.execute("UPDATE usuarios SET es_pro=1, vence_pro=? WHERE id=?", (vence, uid))
        conn.commit()
        conn.close()
        return jsonify({"ok": True, "tipo": "pro", "vence_pro": vence})

    conn.close()
    return jsonify({"error": "Código inválido o comprobante aún no aprobado"}), 400


@app.route("/api/admin/resumen", methods=["GET"])
@admin_requerido
def api_admin_resumen():
    conn = get_db()
    usuarios = [dict(r) for r in conn.execute("SELECT id, nombre, usuario_login, es_pro, vence_pro, cotizaciones_extra, creado_en FROM usuarios ORDER BY id DESC").fetchall()]
    comprobantes = [dict(r) for r in conn.execute("""
        SELECT c.*, u.usuario_login, u.nombre AS nombre_usuario
        FROM comprobantes c
        JOIN usuarios u ON u.id = c.usuario_id
        ORDER BY c.id DESC
    """).fetchall()]
    conn.close()
    return jsonify({"ok": True, "usuarios": usuarios, "comprobantes": comprobantes})


@app.route("/api/admin/comprobante-archivo/<path:filename>", methods=["GET"])
@admin_requerido
def api_admin_comprobante_archivo(filename):
    safe_name = os.path.basename(filename)
    return send_from_directory(UPLOAD_DIR, safe_name)


@app.route("/api/admin/aprobar-comprobante", methods=["POST"])
@admin_requerido
def api_admin_aprobar_comprobante():
    d = request.json or {}
    comp_id = d.get("comprobante_id")
    cotizaciones_pack = int(d.get("cotizaciones") or DEFAULT_EXTRA_PACK)
    conn = get_db()
    comp = conn.execute("SELECT * FROM comprobantes WHERE id=?", (comp_id,)).fetchone()
    if not comp:
        conn.close()
        return jsonify({"error": "Comprobante no encontrado"}), 404
    codigo_liberado = comp["codigo_liberado"]
    if not codigo_liberado or not codigo_liberado.startswith("COTEX-"):
        codigo_liberado = "COTEX-" + secrets.token_hex(3).upper()
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE comprobantes SET estado='Aprobado', codigo_liberado=? WHERE id=?",
        (codigo_liberado, comp_id),
    )
    conn.execute(
        "INSERT OR REPLACE INTO codigos_cotizacion (codigo, usuario_id, cantidad, usado, creado_en) VALUES (?, ?, ?, 0, ?)",
        (codigo_liberado, comp["usuario_id"], cotizaciones_pack, ahora),
    )
    conn.commit()
    conn.close()
    return jsonify({
        "ok": True,
        "comprobante_id": comp_id,
        "codigo_liberado": codigo_liberado,
        "cotizaciones_pack": cotizaciones_pack,
    })


@app.route("/api/admin/rechazar-comprobante", methods=["POST"])
@admin_requerido
def api_admin_rechazar_comprobante():
    d = request.json or {}
    comp_id = d.get("comprobante_id")
    conn = get_db()
    cur = conn.execute("UPDATE comprobantes SET estado='Rechazado' WHERE id=?", (comp_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return jsonify({"error": "Comprobante no encontrado"}), 404
    return jsonify({"ok": True, "comprobante_id": comp_id, "estado": "Rechazado"})


@app.route("/api/admin/activar-usuario", methods=["POST"])
@admin_requerido
def api_admin_activar():
    d = request.json or {}
    usuario_login = (d.get("usuario") or "").strip().lower()
    dias = int(d.get("dias") or 30)
    vence = (datetime.now() + timedelta(days=dias)).strftime("%Y-%m-%d")
    conn = get_db()
    cur = conn.execute("UPDATE usuarios SET es_pro=1, vence_pro=? WHERE usuario_login=?", (vence, usuario_login))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return jsonify({"error": "Usuario no encontrado"}), 404
    return jsonify({"ok": True, "usuario": usuario_login, "vence_pro": vence})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    app.run(host="0.0.0.0", port=port, debug=False)
