import pathlib

p = pathlib.Path("app.py")
code = p.read_text(encoding="utf-8")

# 1. Cambiar textos de workspace a negocio
code = code.replace("Crear workspace", "Registrar mi negocio")
code = code.replace("Crear cuenta", "Registrar mi negocio")

# 2. Estética minimalista futurista (menos ruido, bordes finos, flujo rápido)
old_style = '''  :root{--bg:#05080f;--card:#0c1322;--line:#1e293b;--cyan:#22d3ee;--blue:#3b82f6;--text:#e2e8f0;--muted:#94a3b8}
  *{box-sizing:border-box}
  body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:radial-gradient(circle at top,#0f1c36 0%,#05080f 55%);color:var(--text);margin:0;padding:14px;min-height:100vh}'''

new_style = '''  :root{--bg:#05070c;--card:#0a0f1a;--line:rgba(148,163,184,.18);--cyan:#22d3ee;--text:#f1f5f9;--muted:#94a3b8}
  *{box-sizing:border-box}
  body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:linear-gradient(180deg,#060a12 0%,#04060a 100%);color:var(--text);margin:0;padding:14px;min-height:100vh}'''

if old_style in code:
    code = code.replace(old_style, new_style, 1)

# 3. Botones rápidos de porcentaje de anticipo y preset de IVA en el formulario
old_adv_input = '<div><label>Anticipo %</label><input name="advance_pct" id="adv" type="number" min="0" max="100" value="50"></div>'
new_adv_input = '''<div>
  <label>Anticipo %</label>
  <input name="advance_pct" id="adv" type="number" min="0" max="100" value="50">
  <div class="actions" style="margin-top:6px">
    <button type="button" onclick="setPct('adv',0)">0%</button>
    <button type="button" onclick="setPct('adv',30)">30%</button>
    <button type="button" onclick="setPct('adv',50)">50%</button>
    <button type="button" onclick="setPct('adv',100)">100%</button>
  </div>
</div>'''

if old_adv_input in code:
    code = code.replace(old_adv_input, new_adv_input, 1)

helper_js = '''
      function setPct(id, val){
        const el = document.getElementById(id);
        if(!el) return;
        el.value = val;
        el.dispatchEvent(new Event('input'));
      }
'''
if "function calc(){" in code and "function setPct(" not in code:
    code = code.replace("function calc(){", helper_js + "\n      function calc(){", 1)

p.write_text(code, encoding="utf-8")
print("UI minimalista + Registrar mi negocio + atajos de porcentaje aplicados.")
