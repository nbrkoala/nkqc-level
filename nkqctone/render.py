"""Renderização do relatório de nivelamento em HTML autocontido."""

from __future__ import annotations

import html
from datetime import date



def _esc(value) -> str:
    return html.escape(str(value))


def _num(value: float) -> str:
    text = f"{value:.1f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


CSS = """
:root{--bg:#f6f3ee;--ink:#1d1d1f;--muted:#6b6b70;--card:#fff;--line:#e3ddd2;--accent:#c2410c;--dark:#1c1917}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
header{background:var(--dark);color:#fafaf9;padding:26px 32px}
header .brand{font-weight:800;letter-spacing:.16em;font-size:11px;color:#fdba74;text-transform:uppercase}
header h1{margin:6px 0 4px;font-size:30px;line-height:1.15}
header .meta{color:#d6d3d1;font-size:13px}
main{max-width:1080px;margin:0 auto;padding:26px 20px 50px}
section{margin:0 0 26px}
h2{font-size:17px;margin:0 0 10px;padding-bottom:6px;border-bottom:2px solid var(--line);letter-spacing:.02em}
p{margin:8px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.chain{display:flex;flex-wrap:wrap;gap:6px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.node{border:1px solid var(--line);border-radius:8px;padding:7px 9px;background:#fffbeb;font-size:12px;line-height:1.25}
.node b{display:block;font-size:10px;letter-spacing:.1em;color:var(--muted);margin-bottom:2px}
.node.edge{background:#f5f5f4}
.arrow{color:#a8a29e;font-weight:700}
.block{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.block summary{cursor:pointer;display:flex;gap:8px;align-items:center;padding:11px 13px;background:#faf8f4;list-style:none}
.block summary::-webkit-details-marker{display:none}
.slot{font:700 11px/1 ui-monospace,monospace;background:var(--dark);color:#fff;border-radius:5px;padding:4px 5px}
.role{font-weight:700;letter-spacing:.07em;font-size:12px}
.model{color:var(--muted);font-size:12px;margin-left:auto;text-align:right}
.badge{font-size:9px;text-transform:uppercase;letter-spacing:.07em;border:1px solid var(--line);border-radius:99px;padding:2px 6px;color:var(--muted);white-space:nowrap}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:6px 13px;border-top:1px solid #f1ece3;vertical-align:top}
th{color:var(--muted);font-weight:600;width:42%}
td.val{font-family:ui-monospace,monospace;font-weight:600}
.copy{border:1px solid var(--line);background:#fff;border-radius:6px;cursor:pointer;font-size:11px;padding:1px 6px;margin-left:8px;color:var(--muted)}
.copy:hover{background:#f5f0e6}
.qc-line{padding:9px 13px;font-size:12px;color:var(--muted);border-top:1px dashed var(--line)}
.qc-line [contenteditable]{border-bottom:1px dotted #a8a29e;min-width:170px;display:inline-block;color:var(--ink);outline:none}
.note{padding:0 13px 11px;color:var(--muted);font-size:12px;margin:0}
.num{font-family:ui-monospace,monospace;white-space:nowrap}
.warn{background:#fff7ed;border:1px solid #fed7aa;border-radius:12px;padding:10px 18px;margin:0}
.warn li{margin:5px 0}
.ref{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px 16px;font-size:14px}
.ref .k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
.ref code{font-size:12px}
.muted{color:var(--muted)}
.pill{display:inline-block;border:1px solid var(--line);border-radius:99px;padding:1px 8px;font-size:11px;color:var(--muted);margin-right:4px}
.ok{color:#15803d;font-weight:600}
.limit{color:#b45309;font-weight:600}
footer{max-width:1080px;margin:0 auto;padding:0 20px 36px;color:var(--muted);font-size:11px}
.steps{margin:8px 0 0 18px;padding:0}
.steps li{margin:4px 0}
@media print{
  body{background:#fff}
  header{background:#fff;color:#000;border-bottom:2px solid #000}
  header .brand{color:#000}
  header .meta{color:#333}
  .copy{display:none}
  .block{break-inside:avoid}
  section{break-inside:avoid}
  main{padding:10px 0}
  footer{display:none}
}
"""

COPY_JS = """
(function(){
  async function copy(text){
    try { await navigator.clipboard.writeText(text); return true; }
    catch(e){
      var t=document.createElement('textarea'); t.value=text; document.body.appendChild(t);
      t.select(); var ok=false; try{ ok=document.execCommand('copy'); }catch(_){}
      t.remove(); return ok;
    }
  }
  document.querySelectorAll('.copy').forEach(function(btn){
    btn.addEventListener('click', async function(){
      var ok = await copy(btn.dataset.copy);
      var old = btn.textContent;
      btn.textContent = ok ? 'copiado' : 'falhou';
      setTimeout(function(){ btn.textContent = old; }, 900);
    });
  });
})();
"""


def _page(title: str, header: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>{CSS}</style>
</head>
<body>
{header}
<main>
{body}
</main>
<footer>NKQCtone v0.1 · gerado automaticamente · não substitui seu ouvido. Quad Cortex é marca da Neural DSP; este app não é afiliado.</footer>
<script>{COPY_JS}</script>
</body>
</html>
"""


def _header(title: str, meta: str) -> str:
    return f"""<header>
<div class="brand">NKQCtone · ficha de timbre</div>
<h1>{_esc(title)}</h1>
<div class="meta">{_esc(meta)}</div>
</header>"""


def render_leveling(rows: list[dict], meta: dict) -> str:
    mode = "igualar cenas (âncora na mais alta)" if meta.get("match") else f"alvo {meta.get('target')} dB RMS"
    source = meta.get("source")
    files = meta.get("files") or {}
    file_rows = "".join(
        f'<li><strong>{_esc(name)}</strong> · <code>{_esc(path)}</code></li>'
        for name, path in files.items()
    )
    files_html = f'<ul class="steps">{file_rows}</ul>' if file_rows else ""
    source_html = f"<p>{_esc(source)}</p>" if source else ""
    table = "".join(
        f"<tr><td><strong>{_esc(r['scene'])}</strong></td>"
        f'<td class="num">{r["rms_db"]:.1f}</td>'
        f'<td class="num">{r["peak_db"]:.1f}</td>'
        f'<td class="num">{r["delta_db"]:+.1f} dB</td>'
        f'<td class="num">{r["final_peak_db"]:.1f}</td>'
        f'<td class="{"ok" if r["status"] == "ok" else "limit"}">{_esc(r["status"])}</td></tr>'
        for r in rows
    )
    body = f"""
<section>
  <h2>Nivelamento assistido</h2>
  <p>Modo: <strong>{_esc(mode)}</strong> · teto de pico {meta.get("ceiling")} dBFS · medição RMS (aproximação de loudness; LUFS na v0.2).</p>
  {source_html}
  <table><thead><tr><th>Cena</th><th>RMS dBFS</th><th>Pico dBFS</th><th>Ajuste</th><th>Pico final</th><th>Status</th></tr></thead>
  <tbody>{table}</tbody></table>
  <ol class="steps">
    <li>No QC, abra a cena indicada.</li>
    <li>Aplique o ajuste no <strong>nível da cena</strong> ou no output do preset — nunca no ganho do amp, para não mudar o timbre.</li>
    <li>Repita a gravação e o comando até o delta ficar dentro de ±0,5 dB.</li>
  </ol>
  {files_html}
</section>
"""
    return _page("Nivelamento NKQCtone", _header("Nivelamento de cenas", f"Relatório · {date.today().isoformat()}"), body)
