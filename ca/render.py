"""Current Affairs sheet (Naukari Pakki): JSON -> HTML -> A4 pages -> PNG (all pages stacked) + PDF (one A4 page each).

Layout per page: logo + NAUKARI PAKKI | title + date | small tag, two text columns, footer with date and page number,
logo watermark in the middle. Content: detailed topics (points + Static GK), One Liners, and for weekly / monthly an
"Overview" with lists (sports results, indices & rankings, appointments, books, summits, awards, important days...).
Blocks are packed into the two columns page by page in the browser, so any length (daily 1 page, monthly 6-10 pages) works.

usage: python ca/render.py ca/data/daily/2026-12-08.json out/
"""
import base64
import sys as _s; _s.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
NAVY = "#0d3b8c"
GREEN = "#1fa64a"
PW, PH = 1240, 1754                      # A4 at 150 dpi


def esc(t):
    t = html.escape(str(t))
    out = ""
    for i, part in enumerate(t.split("**")):
        out += (("<b>" if i % 2 else "</b>") if i else "") + part
    return out


def topic_blocks(i, t):
    """A topic is split into small blocks (heading + first point together, then one block per line), so a topic can
    continue in the next column / page and no column is left with an empty gap at the bottom."""
    icon = f'<div class="ic">{t.get("icon", "")}</div>' if t.get("icon") else ""
    if t.get("img"):          # small picture beside the text; the emoji stays as fallback if the picture must go to save a page
        icon = (f'<figure class="ti"><img src="data:image/jpeg;base64,{t["img"]["b64"]}" alt="{esc(t.get("image", ""))}">'
                f'<figcaption>{esc(t["img"]["credit"])}</figcaption></figure>' + icon.replace('class="ic"', 'class="ic alt"'))
    pts, gk = list(t.get("points", [])), list(t.get("static_gk", []))
    out = []
    first = f'<ul class="p"><li>{esc(pts.pop(0))}</li></ul>' if pts else ""
    out.append(f'<div class="blk th"><h2><span class="n">{i}</span>{esc(t["title"])}</h2>{icon}{first}</div>')
    out += [f'<div class="blk tl"><ul class="p"><li>{esc(p)}</li></ul></div>' for p in pts]
    if gk:
        out.append(f'<div class="blk tl"><div class="gkh">Static GK</div><ul class="g"><li>{esc(gk.pop(0))}</li></ul></div>')
        out += [f'<div class="blk tl"><ul class="g"><li>{esc(g)}</li></ul></div>' for g in gk]
    out[-1] = out[-1].replace('class="blk tl"', 'class="blk tl tend"').replace('class="blk th"', 'class="blk th tend"')
    return out


def build(data):
    logo = base64.b64encode((HERE / "logo.png").read_bytes()).decode()
    blocks = [x for i, t in enumerate(data.get("topics", [])) for x in topic_blocks(i + 1, t)]
    ones = data.get("one_liners", [])
    if ones:
        blocks.append('<div class="blk sec keep">One Liners</div>')
        blocks += [f'<div class="blk ol"><span class="k">{i + 1}.</span> {esc(x)}</div>' for i, x in enumerate(ones)]
    for lst in data.get("lists", []):
        items = [x for x in lst.get("items", []) if x]
        if not items:
            continue
        blocks.append(f'<div class="blk sec keep">{esc(lst.get("title", ""))}</div>')
        blocks += [f'<div class="blk li2"><span class="k">{i + 1}.</span> {esc(x)}</div>' for i, x in enumerate(items)]
    title = esc(data.get("kind_label", "CURRENT AFFAIRS"))
    date = esc(data.get("date_label", ""))
    src = "\n".join(blocks)
    colh = PH - 26 - 20 - 86 - 14 - 46
    return f"""<!DOCTYPE html><html lang="hi"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Hind:wght@400;500;600;700&family=Poppins:wght@600;700;800&display=block" rel="stylesheet">
<style>
@page {{ size: {PW}px {PH}px; margin: 0; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {PW}px; background: #fff; }}
body {{ font-family: 'Hind', 'Noto Sans Devanagari', sans-serif; color: #111; }}
#src {{ position: absolute; left: -9999px; top: 0; width: 571px; }}
.pg {{ position: relative; width: {PW}px; height: {PH}px; padding: 26px 34px 20px; overflow: hidden; break-after: page; page-break-after: always; }}
.wm {{ position: absolute; left: 50%; top: 50%; width: 620px; transform: translate(-50%, -50%); opacity: .095; z-index: 0; }}
header {{ display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; border-bottom: 2.5px solid {NAVY}; padding-bottom: 8px; position: relative; z-index: 1; height: 86px; }}
.brand {{ display: flex; align-items: center; gap: 10px; }}
.brand img {{ width: 58px; height: 58px; }}
.brand .nm {{ font: 700 27px 'Poppins'; letter-spacing: 2px; line-height: 1; }}
.a1 {{ color: {NAVY}; }} .a2 {{ color: {GREEN}; }}
.ttl {{ text-align: center; }}
.ttl .a {{ font: 800 30px 'Poppins'; color: {NAVY}; letter-spacing: 1px; line-height: 1.1; }}
.ttl .d {{ font: 600 18px 'Poppins'; color: #222; margin-top: 2px; }}
.rt {{ text-align: right; font: 600 15px 'Poppins'; color: #555; }}
.cols {{ position: relative; z-index: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 26px; margin-top: 14px; height: {colh}px; }}
.col {{ overflow: hidden; height: {colh}px; }}
.col + .col {{ border-left: 1px solid #d5dbe6; padding-left: 13px; margin-left: -13px; }}
footer {{ position: absolute; left: 34px; right: 34px; bottom: 16px; z-index: 1; border-top: 2px solid {GREEN}; padding-top: 6px; display: flex; justify-content: space-between; font: 500 14.5px 'Poppins'; color: #444; }}
footer b {{ color: {NAVY}; font-weight: 700; letter-spacing: .5px; }}
.blk {{ margin-bottom: calc(10px * var(--s)); }}
.th, .tl {{ margin-bottom: 0; }} .tend {{ margin-bottom: calc(11px * var(--s)); }} .th::after {{ content: ''; display: block; clear: both; }}
:root {{ --s: 1; }}
h2 {{ font: 700 calc(18.5px * var(--s)) 'Poppins'; color: {NAVY}; line-height: 1.22; border-bottom: 1.5px solid {NAVY}; padding-bottom: 3px; margin-bottom: 6px; display: flex; gap: 8px; }}
h2 .n {{ flex: none; min-width: 26px; height: 26px; padding: 0 4px; border-radius: 13px; background: {NAVY}; color: #fff; font-size: 14px; display: grid; place-items: center; margin-top: 1px; }}
.ti {{ float: right; width: var(--iw); margin: 2px 0 4px 10px; }} .ti img {{ width: 100%; max-height: calc(var(--iw) * .8); object-fit: cover; border-radius: 6px; border: 1px solid #d5dbe6; display: block; }}
.ti figcaption {{ font: 400 9px 'Hind'; color: #777; line-height: 1.15; margin-top: 1px; overflow: hidden; max-height: 21px; }}
.ic.alt {{ display: none; }} .noimg .ti {{ display: none; }} .noimg .ic.alt {{ display: block; }}
:root {{ --iw: 150px; }}
.ic {{ float: right; width: 54px; height: 54px; margin: 2px 0 4px 8px; font-size: 36px; line-height: 54px; text-align: center; border: 1px solid #d5dbe6; border-radius: 8px; font-family: 'Noto Color Emoji'; }}
ul {{ list-style: none; }}
li {{ position: relative; padding-left: 15px; font-size: calc(15.4px * var(--s)); line-height: 1.36; margin-bottom: 2.5px; }}
li::before {{ content: ''; position: absolute; left: 2px; top: 9px; width: 6px; height: 6px; background: #111; border-radius: 50%; }}
.gkh {{ font: 700 calc(15px * var(--s)) 'Poppins'; color: {NAVY}; margin: 5px 0 2px; }}
.g li::before {{ background: none; border: 1.5px solid #111; width: 5px; height: 5px; }}
.sec {{ font: 700 calc(19px * var(--s)) 'Poppins'; color: {NAVY}; border-bottom: 2.5px solid {NAVY}; padding-bottom: 3px; margin: 4px 0 7px; }}
.ol, .li2 {{ font-size: calc(15.2px * var(--s)); line-height: 1.36; margin-bottom: 5px; }}
.ol .k, .li2 .k {{ font-weight: 700; color: {NAVY}; }}
.li2 b, .ol b {{ color: {NAVY}; }}
</style></head><body>
<div id="src">{src}</div>
<div id="pages"></div>
<template id="tpl"><div class="pg">
<img class="wm" src="data:image/png;base64,{logo}">
<header><div class="brand"><img src="data:image/png;base64,{logo}"><div class="nm"><span class="a1">NAUKARI</span> <span class="a2">PAKKI</span></div></div>
<div class="ttl"><div class="a">{title}</div><div class="d">{date}</div></div><div class="rt">CA · Static GK</div></header>
<div class="cols"><div class="col"></div><div class="col"></div></div>
<footer><span><b>NAUKARI PAKKI</b> · Current Affairs · {date}</span><span class="pn"></span></footer>
</div></template>
<script>
async function layout() {{
  await document.fonts.ready;
  const store = document.getElementById('src');
  const blocks = [...store.children];
  const pages = document.getElementById('pages'), tpl = document.getElementById('tpl');
  const fits = c => c.scrollHeight <= c.clientHeight + 1;
  function run(scale) {{
    blocks.forEach(b => store.appendChild(b)); pages.innerHTML = '';
    document.documentElement.style.setProperty('--s', scale);
    let cols = [], ci = 0;
    const newPage = () => {{ const p = tpl.content.firstElementChild.cloneNode(true); pages.appendChild(p); cols = [...p.querySelectorAll('.col')]; ci = 0; }};
    newPage();
    for (let i = 0; i < blocks.length; i++) {{
      const group = blocks[i].classList.contains('keep') && blocks[i + 1] ? [blocks[i], blocks[i + 1]] : [blocks[i]];
      for (let tries = 0; tries < 6; tries++) {{
        const c = cols[ci];
        const empty = c.children.length === 0;
        group.forEach(x => c.appendChild(x));
        if (fits(c) || empty) break;
        group.forEach(x => store.appendChild(x));
        if (ci === 0) ci = 1; else newPage();
      }}
      if (group.length === 2) i++;
    }}
    const last = pages.lastElementChild, used = [...last.querySelectorAll('.col')].reduce((a, c) => a + [...c.children].reduce((h, e) => h + e.offsetHeight, 0), 0);
    return {{ n: pages.children.length, fill: used / (2 * {colh}) }};
  }}
  // pictures must never add a page: measure without them first, then shrink / drop pictures until the count is the same
  const figs = blocks.filter(b => b.querySelector('.ti'));
  await Promise.all([...document.images].map(i => i.decode ? i.decode().catch(() => 0) : 0));
  const show = (k, w) => {{ document.documentElement.style.setProperty('--iw', w + 'px'); figs.forEach((b, j) => b.classList.toggle('noimg', j >= k)); }};
  let r;
  if (figs.length) {{
    show(0, 150); const n0 = run(1).n; let ok = false;
    for (const w of [150, 125, 100]) {{ show(figs.length, w); r = run(1); if (r.n <= n0) {{ ok = true; break; }} }}
    for (let k = figs.length - 1; !ok && k >= 0; k--) {{ show(k, 100); r = run(1); if (r.n <= n0) ok = true; }}
    window.__imgs = ok ? figs.filter(b => !b.classList.contains('noimg')).length : 0;
  }} else r = run(1);
  if (r.n > 1 && r.fill < 0.45) {{                     // last page almost empty: slightly smaller text to save a page
    let ok = false;
    for (const sc of [0.96, 0.92, 0.89]) {{ const t = run(sc); if (t.n < r.n) {{ ok = true; break; }} }}
    if (!ok) run(1);
  }}
  const all = [...pages.children];
  all.forEach((p, k) => p.querySelector('.pn').textContent = 'Page ' + (k + 1) + ' / ' + all.length);
  store.remove();
  window.__pages = all.length;
}}
layout();
</script></body></html>"""


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads(src.read_text(encoding="utf-8"))
    try:
        from images import attach
        kind = "monthly" if "MONTHLY" in data.get("kind_label", "") else "weekly" if "WEEKLY" in data.get("kind_label", "") else "daily"
        attach(data, kind)
    except Exception as e:
        print("images off:", e)
    page = out / (src.stem + ".html")
    page.write_text(build(data), encoding="utf-8")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": PW, "height": PH}, device_scale_factor=2)
        pg.goto(page.resolve().as_uri(), wait_until="networkidle")
        pg.wait_for_function("window.__pages > 0", timeout=60000)
        pg.wait_for_timeout(600)
        n = pg.evaluate("window.__pages")
        print("pages:", n, "pictures:", pg.evaluate("window.__imgs || 0"))
        if n > 2:                                    # long monthly / weekly sheets: lighter picture for phones
            pg.close()
            pg = b.new_page(viewport={"width": PW, "height": PH}, device_scale_factor=1.3)
            pg.goto(page.resolve().as_uri(), wait_until="networkidle")
            pg.wait_for_function("window.__pages > 0", timeout=60000)
            pg.wait_for_timeout(600)
        pg.screenshot(path=str(out / (src.stem + ".png")), full_page=True)
        pg.pdf(path=str(out / (src.stem + ".pdf")), width=f"{PW}px", height=f"{PH}px", print_background=True,
               margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
        b.close()


if __name__ == "__main__":
    main()
