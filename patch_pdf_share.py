import pathlib

p = pathlib.Path("app.py")
code = p.read_text(encoding="utf-8")

# 1. Mejorar mensaje de WhatsApp para incluir enlace directo al PDF + vista cliente
old_wa = '''    def wa_msg(o):
        link = request.host_url.rstrip("/") + "/q/" + o["slug"]
        txt = f"Hola {o['client_name']}, tu cotización #{o['slug']} ({fmt_money(o['total_minor'], o['currency'])}) está lista aquí: {link}"
        return urllib.parse.quote(txt)'''

new_wa = '''    def wa_msg(o):
        base = request.host_url.rstrip("/")
        link = f"{base}/q/{o['slug']}"
        pdf_link = f"{link}/pdf"
        txt = (
            f"Hola {o['client_name']}, aquí tienes tu cotización #{o['slug']} "
            f"({fmt_money(o['total_minor'], o['currency'])}).\\n"
            f"Ver orden: {link}\\n"
            f"Descargar PDF: {pdf_link}"
        )
        return urllib.parse.quote(txt)'''

if old_wa in code:
    code = code.replace(old_wa, new_wa, 1)

# 2. Agregar botón Compartir (cualquier app) y Copiar enlace en órdenes recientes
old_actions = '''          <div class="actions">
            <a href="/q/{{ o['slug'] }}" target="_blank">Vista cliente</a>
            <a href="/q/{{ o['slug'] }}/pdf">PDF</a>
            <a target="_blank" href="https://wa.me/{{ o['client_phone'] }}?text={{ wa_msg(o) }}">WhatsApp</a>
          </div>'''

new_actions = '''          <div class="actions">
            <a href="/q/{{ o['slug'] }}" target="_blank">Vista cliente</a>
            <a href="/q/{{ o['slug'] }}/pdf" download="orden-{{ o['slug'] }}.pdf">PDF</a>
            <a target="_blank" href="https://wa.me/{{ o['client_phone'] }}?text={{ wa_msg(o) }}">WhatsApp</a>
            <button type="button" onclick="shareQuote('{{ o['slug'] }}', '{{ o['client_name']|e }}')">Compartir</button>
          </div>'''

if old_actions in code:
    code = code.replace(old_actions, new_actions, 1)

# 3. Agregar función JS shareQuote (Web Share API con PDF si el navegador lo soporta, o copia enlace)
share_js = '''
      async function shareQuote(slug, clientName){
        const base = window.location.origin;
        const pageUrl = `${base}/q/${slug}`;
        const pdfUrl = `${pageUrl}/pdf`;
        try{
          const res = await fetch(pdfUrl);
          const blob = await res.blob();
          const file = new File([blob], `orden-${slug}.pdf`, {type: 'application/pdf'});
          if(navigator.canShare && navigator.canShare({files: [file]})){
            await navigator.share({title: `Orden #${slug} - ${clientName}`, text: `Cotización #${slug}: ${pageUrl}`, files: [file]});
            return;
          }
        }catch(e){}
        if(navigator.share){
          try{ await navigator.share({title: `Orden #${slug}`, text: `PDF: ${pdfUrl}`, url: pageUrl}); return; }catch(e){}
        }
        if(navigator.clipboard){
          await navigator.clipboard.writeText(`${pageUrl}\\nPDF: ${pdfUrl}`);
          alert('Enlace y PDF copiados al portapapeles.');
        }
      }
'''

if "function calc(){" in code and "async function shareQuote(" not in code:
    code = code.replace("function calc(){", share_js + "\n      function calc(){", 1)

# 4. En vista pública /q/<slug>, asegurar descarga directa y botón Compartir
old_pub_actions = '''      <div class="actions" style="margin-top:12px">
        <a href="/q/{{ o['slug'] }}/pdf">Descargar PDF</a>
      </div>'''

new_pub_actions = '''      <div class="actions" style="margin-top:12px">
        <a href="/q/{{ o['slug'] }}/pdf" download="orden-{{ o['slug'] }}.pdf">Descargar PDF</a>
        <a target="_blank" href="https://wa.me/?text={{ wa_pub }}">Enviar por WhatsApp</a>
        <button type="button" onclick="sharePub()">Compartir</button>
      </div>'''

if old_pub_actions in code:
    code = code.replace(old_pub_actions, new_pub_actions, 1)
    code = code.replace(
        'return render_page(body, ws=ws, o=quote, items=items, fmt=fmt_money)',
        'wa_pub = urllib.parse.quote(f"Orden #{slug}: {request.host_url.rstrip(\\"/\\")}/q/{slug}/pdf")\n    return render_page(body, ws=ws, o=quote, items=items, fmt=fmt_money, wa_pub=wa_pub)',
        1
    )
    pub_js = '''
    <script>
      async function sharePub(){
        const pageUrl = window.location.href;
        const pdfUrl = pageUrl.replace(/\\/?$/, '') + '/pdf';
        try{
          const res = await fetch(pdfUrl);
          const blob = await res.blob();
          const file = new File([blob], 'orden-{{ o["slug"] }}.pdf', {type: 'application/pdf'});
          if(navigator.canShare && navigator.canShare({files: [file]})){
            await navigator.share({title: 'Orden #{{ o["slug"] }}', files: [file]});
            return;
          }
        }catch(e){}
        if(navigator.share){ try{ await navigator.share({title: 'Orden #{{ o["slug"] }}', url: pdfUrl}); return; }catch(e){} }
        if(navigator.clipboard){ await navigator.clipboard.writeText(pdfUrl); alert('Enlace del PDF copiado.'); }
      }
    </script>'''
    code = code.replace('</div>"""', pub_js + '</div>"""', 1)

p.write_text(code, encoding="utf-8")
print("PDF + WhatsApp + Compartir universal aplicados.")
