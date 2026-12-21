def _close_cur(cur):
    try:
        if cur is not None and hasattr(cur, "close"):
            _close_cur(cur)
    except Exception:
        pass

import base64
import hashlib
import io
import secrets
from datetime import datetime, timedelta
from flask import Blueprint, request, session, render_template_string, jsonify

pro_bp = Blueprint("pro_nequi", __name__)

ALLOWED_MIMES = {"image/jpeg", "image/png", "image/webp"}
MIN_BYTES = 4 * 1024
MAX_BYTES = 8 * 1024 * 1024
FREE_LIMIT = 5
PRO_DAYS = 30


def _is_sqlite(conn):
    cls = type(conn).__module__ + "." + type(conn).__name__
    return "sqlite" in cls.lower() or hasattr(conn, "row_factory")



def _safe_rollback(conn):
    try:
        raw = getattr(conn, "_raw", None)
        if raw is not None:
            raw.rollback()
        elif hasattr(conn, "rollback"):
            conn.rollback()
    except Exception:
        pass

def _exec(cur, sql, params=(), is_sqlite=False):
    if is_sqlite:
        sql = sql.replace("%s", "?")
    cur.execute(sql, params)


def _row_val(row, idx, key):
    if row is None:
        return None
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[key]
    except Exception:
        return row[idx]


def _resolve_user_id():
    uid = session.get("usuario_id") or session.get("user_id")
    if uid is not None and str(uid).strip():
        return str(uid).strip()
    return "local_demo_user"


def _parse_dt(val):
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    try:
        return datetime.fromisoformat(str(val).replace("Z", "")[:19])
    except Exception:
        return None


def _looks_like_receipt_image(raw, mime):
    if not raw or len(raw) < MIN_BYTES or len(raw) > MAX_BYTES:
        return False, "La imagen debe pesar entre 4 KB y 8 MB."
    is_jpg = raw[:3] == b"\xff\xd8\xff"
    is_png = raw[:8] == b"\x89PNG\r\n\x1a\n"
    is_webp = raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    if not (is_jpg or is_png or is_webp):
        return False, "Solo se aceptan capturas JPG, PNG o WEBP."
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        im.verify()
        im = Image.open(io.BytesIO(raw))
        w, h = im.size
        if w < 180 or h < 220:
            return False, "La captura es demasiado pequeña para ser un comprobante."
    except Exception:
        if mime not in ALLOWED_MIMES:
            return False, "Formato de comprobante no admitido."
    return True, ""


def ensure_pro_schema(conn):
    is_sq = _is_sqlite(conn)
    cur = conn.cursor()
    if is_sq:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS payment_proofs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                image_data TEXT NOT NULL,
                image_sha256 TEXT NOT NULL,
                reference_note TEXT,
                activation_code TEXT NOT NULL,
                status TEXT DEFAULT 'auto_approved',
                expires_at TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_proofs_hash ON payment_proofs(image_sha256)")
        cols = [r[1] for r in cur.execute("PRAGMA table_info(usuarios)").fetchall()]
        if "pro_expires_at" not in cols:
            cur.execute("ALTER TABLE usuarios ADD COLUMN pro_expires_at TEXT")
        if "activation_code" not in cols:
            cur.execute("ALTER TABLE usuarios ADD COLUMN activation_code TEXT")
    else:
        _safe_rollback(conn)
        for stmt in (
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS pro_expires_at TEXT;",
            "ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS activation_code VARCHAR(32);",
        ):
            try:
                cur.execute(stmt)
                conn.commit()
            except Exception:
                _safe_rollback(conn)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS payment_proofs (
                id SERIAL PRIMARY KEY,
                user_id TEXT NOT NULL,
                image_data TEXT NOT NULL,
                image_sha256 VARCHAR(64) NOT NULL,
                reference_note VARCHAR(120),
                activation_code VARCHAR(32) NOT NULL,
                status VARCHAR(20) DEFAULT 'auto_approved',
                expires_at TIMESTAMP NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_proofs_hash ON payment_proofs(image_sha256)")
    conn.commit()
    _close_cur(cur)


def _sync_usuario_pro(conn, uid, active, code, expires_dt):
    is_sq = _is_sqlite(conn)
    cur = conn.cursor()
    exp_val = expires_dt.isoformat() if (is_sq and expires_dt) else expires_dt
    try:
        uid_num = int(uid)
        if active:
            _exec(
                cur,
                "UPDATE usuarios SET plan_pro = 1, pro_expires_at = %s, activation_code = %s WHERE id = %s",
                (exp_val, code, uid_num),
                is_sq,
            )
        else:
            _exec(
                cur,
                "UPDATE usuarios SET plan_pro = 0 WHERE id = %s",
                (uid_num,),
                is_sq,
            )
        conn.commit()
    except Exception:
        pass
    _close_cur(cur)


def get_plan_status(conn, user_id):
    ensure_pro_schema(conn)
    is_sq = _is_sqlite(conn)
    uid = str(user_id)
    now = datetime.utcnow()
    cur = conn.cursor()

    expires_dt = None
    code = None
    plan_pro_db = 0
    try:
        uid_num = int(uid)
        _exec(cur, "SELECT plan_pro, pro_expires_at, activation_code FROM usuarios WHERE id = %s", (uid_num,), is_sq)
        row = cur.fetchone()
        if row:
            plan_pro_db = int(_row_val(row, 0, "plan_pro") or 0)
            expires_dt = _parse_dt(_row_val(row, 1, "pro_expires_at"))
            code = _row_val(row, 2, "activation_code")
    except Exception:
        row = None

    pro_active = bool(plan_pro_db and expires_dt and now < expires_dt)

    if not pro_active:
        _exec(
            cur,
            "SELECT activation_code, expires_at FROM payment_proofs WHERE user_id = %s AND status = 'auto_approved' ORDER BY id DESC LIMIT 1",
            (uid,),
            is_sq,
        )
        pr = cur.fetchone()
        p_exp = _parse_dt(_row_val(pr, 1, "expires_at")) if pr else None
        if pr and p_exp and now < p_exp:
            expires_dt = p_exp
            code = _row_val(pr, 0, "activation_code")
            pro_active = True
            _close_cur(cur)
            _sync_usuario_pro(conn, uid, True, code, expires_dt)
            cur = conn.cursor()
        elif plan_pro_db:
            _close_cur(cur)
            _sync_usuario_pro(conn, uid, False, code, expires_dt)
            cur = conn.cursor()

    _close_cur(cur)
    return {
        "pro_active": pro_active,
        "expires_at": expires_dt,
        "activation_code": code,
    }


def _process_receipt_upload(conn, user_id, file, ref):
    if not file or not file.filename:
        return False, {"ok": False, "error": "Selecciona la captura del comprobante de Nequi."}, 400
    mime = (file.mimetype or "").lower()
    if mime not in ALLOWED_MIMES:
        return False, {"ok": False, "error": "Solo se aceptan imágenes JPG, PNG o WEBP."}, 400

    raw = file.read()
    ok_img, msg_img = _looks_like_receipt_image(raw, mime)
    if not ok_img:
        return False, {"ok": False, "error": msg_img}, 400

    img_hash = hashlib.sha256(raw).hexdigest()
    ensure_pro_schema(conn)
    is_sq = _is_sqlite(conn)
    uid = str(user_id)
    now = datetime.utcnow()

    cur = conn.cursor()
    _exec(
        cur,
        "SELECT id, user_id, activation_code, expires_at FROM payment_proofs WHERE image_sha256 = %s ORDER BY id DESC LIMIT 1",
        (img_hash,),
        is_sq,
    )
    dup = cur.fetchone()
    if dup:
        dup_uid = str(_row_val(dup, 1, "user_id") or "")
        dup_code = _row_val(dup, 2, "activation_code") or ("PRO-" + secrets.token_hex(4).upper())
        dup_exp = _parse_dt(_row_val(dup, 3, "expires_at"))
        if dup_uid == uid and dup_exp and now < dup_exp:
            _close_cur(cur)
            _sync_usuario_pro(conn, uid, True, dup_code, dup_exp)
            return True, {
                "ok": True,
                "code": dup_code,
                "days": PRO_DAYS,
                "expires_at": dup_exp.strftime("%Y-%m-%d %H:%M UTC"),
                "image_data": f"data:{mime};base64,{base64.b64encode(raw).decode('utf-8')}",
            }, 200
        _close_cur(cur)
        return False, {"ok": False, "error": "Comprobante repetido: esta captura ya fue usada."}, 409

    st = get_plan_status(conn, uid)
    base = st["expires_at"] if (st["pro_active"] and st["expires_at"] and st["expires_at"] > now) else now
    expires = base + timedelta(days=PRO_DAYS)
    code = "PRO-" + secrets.token_hex(4).upper()
    b64 = f"data:{mime};base64,{base64.b64encode(raw).decode('utf-8')}"
    exp_val = expires.isoformat() if is_sq else expires

    _exec(
        cur,
        """
        INSERT INTO payment_proofs
            (user_id, image_data, image_sha256, reference_note, activation_code, status, expires_at)
        VALUES (%s, %s, %s, %s, %s, 'auto_approved', %s)
        """,
        (uid, b64, img_hash, ref, code, exp_val),
        is_sq,
    )
    conn.commit()
    _close_cur(cur)

    _sync_usuario_pro(conn, uid, True, code, expires)
    return True, {
        "ok": True,
        "code": code,
        "days": PRO_DAYS,
        "expires_at": expires.strftime("%Y-%m-%d %H:%M UTC"),
        "image_data": b64,
    }, 200


def register_pro_routes(app, get_db_fn, nequi_number="@NEQUIOSC90242"):
    @app.route("/upgrade", methods=["GET", "POST"])
    def upgrade_pro_monthly():
        uid = _resolve_user_id()
        conn = get_db_fn()
        try:
            if request.method == "POST":
                file = request.files.get("receipt")
                ref = (request.form.get("reference") or "").strip()[:120]
                ok, payload, status_code = _process_receipt_upload(conn, uid, file, ref)
                if not ok:
                    return payload["error"], status_code
                return render_template_string(
                    "<h2>Plan PRO activado (30 días)</h2><p>Código: <b>{{ code }}</b></p><p>Vigente hasta (UTC): <b>{{ expires }}</b></p><a href='/'>Volver a Servuyec</a>",
                    code=payload["code"],
                    expires=payload["expires_at"],
                )
            return render_template_string(
                "<h2>Activar Plan PRO (30 días)</h2><p>Consigna a <b>{{ nequi }}</b> y sube tu captura.</p><form method='POST' enctype='multipart/form-data'><input type='text' name='reference' placeholder='Referencia (opcional)'><br><br><input type='file' name='receipt' accept='image/jpeg,image/png,image/webp' required><br><br><button type='submit'>Subir y liberar 30 días</button></form>",
                nequi=nequi_number,
            )
        finally:
            conn.close()


def register_pro_api(app, get_db_fn):
    @app.route("/api/pro/activate-receipt", methods=["POST"])
    def api_activate_receipt():
        uid = _resolve_user_id()
        file = request.files.get("receipt")
        ref = (request.form.get("reference") or "").strip()[:120]
        conn = get_db_fn()
        try:
            ok, payload, status_code = _process_receipt_upload(conn, uid, file, ref)
            return jsonify(payload), status_code
        except Exception as exc:
            _safe_rollback(conn)
            return jsonify({"ok": False, "error": f"Error al guardar comprobante: {exc}"}), 500
        finally:
            conn.close()


def register_pro_redeem(app, get_db_fn):
    @app.route("/api/pro/redeem-code", methods=["POST"])
    def api_pro_redeem_code():
        data = request.get_json(silent=True) or request.form or {}
        code = (data.get("code") or "").strip().upper()
        if not code.startswith("PRO-") or len(code) < 6:
            return jsonify({"ok": False, "error": "Código PRO inválido."}), 400
        uid = _resolve_user_id()
        conn = get_db_fn()
        try:
            ensure_pro_schema(conn)
            is_sq = _is_sqlite(conn)
            cur = conn.cursor()
            _exec(cur, "SELECT expires_at FROM payment_proofs WHERE activation_code = %s ORDER BY id DESC LIMIT 1", (code,), is_sq)
            row = cur.fetchone()
            _close_cur(cur)
            if not row:
                return jsonify({"ok": False, "error": "Código no encontrado."}), 404
            exp_dt = _parse_dt(_row_val(row, 0, "expires_at"))
            if not exp_dt or datetime.utcnow() > exp_dt:
                return jsonify({"ok": False, "error": "Código vencido."}), 400
            _sync_usuario_pro(conn, uid, True, code, exp_dt)
            return jsonify({"ok": True, "code": code, "expires_at": exp_dt.strftime("%Y-%m-%d %H:%M UTC")})
        finally:
            conn.close()


def register_pro_status(app, get_db_fn):
    @app.route("/api/pro/status", methods=["GET"])
    def api_pro_status():
        uid = _resolve_user_id()
        conn = get_db_fn()
        try:
            st = get_plan_status(conn, uid)
            exp = st.get("expires_at")
            return jsonify({
                "ok": True,
                "pro_active": bool(st.get("pro_active")),
                "code": st.get("activation_code"),
                "expires_at": exp.strftime("%Y-%m-%d %H:%M UTC") if exp else None,
            })
        finally:
            conn.close()
