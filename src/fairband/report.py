"""Self-contained HTML dashboard. All data is rendered with textContent (no HTML injection)."""
from __future__ import annotations

import json
import math
from dataclasses import asdict


def _clean(value):
    if isinstance(value, float):
        return None if not math.isfinite(value) else round(value, 3)
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def render(valuations, bonds, summary: dict) -> str:
    rows = []
    for v in valuations:
        row = asdict(v)
        b = bonds[v.bond_id]
        row.update(issuer=b.issuer, rating=b.rating, sector=b.sector, maturity=b.maturity.isoformat())
        rows.append(row)
    payload = json.dumps(_clean({"rows": rows, "summary": summary}), allow_nan=False)
    # keep data from closing the script element
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return TEMPLATE.replace("__DATA__", payload)


def build(engine, level: float, source: str, values=None) -> tuple[dict, str]:
    """Summary tiles and report page for a warmed-up engine."""
    market = engine.market
    values = engine.value_all() if values is None else values
    scored = [r for r in engine.records if r.half_width is not None]
    covered = sum(abs(r.actual - r.predicted) <= r.half_width for r in scored) / max(len(scored), 1)
    priced = sum(v.status == "PRICED" for v in values)
    summary = {
        "asof": engine.dates[-1].isoformat(), "level": round(level * 100), "source": source,
        "priced": priced, "scored": len(scored), "covered": covered,
        "rejected": [f"{where}: {why}" for where, why in market.rejected[:50]],
        "tiles": [["Bonds priced", f"{priced} of {len(values)}"],
                  ["Refused", str(len(values) - priced)],
                  [f"Backtest coverage (target {level:.0%})", f"{covered:.1%}"],
                  ["Out-of-sample trades checked", f"{len(scored):,}"],
                  ["Bad input rows quarantined", str(len(market.rejected))]],
    }
    return summary, render(values, market.bonds, summary)


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FairBand valuation desk</title>
<style>
:root{color-scheme:light dark;--bg:#f4f6f8;--panel:#fff;--ink:#16202a;--mute:#5d6b78;--line:#e1e6eb;--sel:#e8f0fe;--A:#137a4b;--B:#1d5fc4;--C:#a35c00;--X:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#0f141a;--panel:#171e26;--ink:#e8edf2;--mute:#9aa8b5;--line:#2a343f;--sel:#1e2c40;--A:#4cd495;--B:#7fb0ff;--C:#f0b45b;--X:#ff8a80}}
*{box-sizing:border-box}body{margin:0;padding:24px 16px;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,sans-serif}
main{max-width:1280px;margin:auto}h1{margin:0;font-size:26px}h2{font-size:16px;margin:0 0 8px}.mute{color:var(--mute)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.tiles,.guide{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:16px}
.tiles b{display:block;font-size:24px}
.card{text-align:left;font:inherit;color:inherit;cursor:pointer;border-top:4px solid var(--c)}
.card[aria-pressed=true]{outline:2px solid var(--c);background:var(--sel)}.card b{color:var(--c);font-size:16px}.card span{display:block}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:12px;margin-top:16px;align-items:start}
@media (max-width:980px){.layout{grid-template-columns:minmax(0,1fr)}}
input{font:inherit;width:100%;padding:9px 12px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--ink);margin-bottom:8px}
.scroll{overflow:auto;max-height:640px}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{position:sticky;top:0;background:var(--panel);color:var(--mute);font-weight:600}
th button{font:inherit;font-weight:600;color:inherit;background:none;border:0;padding:0;cursor:pointer}
td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){text-align:left}
tbody tr{cursor:pointer}tbody tr:hover,tbody tr.on{background:var(--sel)}
.badge{display:inline-block;min-width:30px;padding:1px 9px;border-radius:99px;font-weight:700;text-align:center;color:var(--c);border:1.5px solid var(--c)}
.gA{--c:var(--A)}.gB{--c:var(--B)}.gC{--c:var(--C)}.gX{--c:var(--X)}
aside{position:sticky;top:12px}.big{font-size:30px;font-weight:700;color:var(--c)}
.range{position:relative;height:10px;border-radius:9px;background:var(--c);opacity:.35;margin:8px 0 2px}
.dot{position:relative;height:0}.dot i{position:absolute;top:-17px;width:12px;height:12px;margin-left:-6px;border-radius:50%;background:var(--c)}
.ends{display:flex;justify-content:space-between}
.receipt{border-top:1px solid var(--line);padding:8px 0;display:flex;justify-content:space-between;gap:8px}
.tools{margin-top:16px}summary{cursor:pointer;font-weight:600}
.files{display:flex;flex-wrap:wrap;gap:12px;margin:10px 0}.files label{display:flex;flex-direction:column;gap:4px}
.act{font:inherit;font-weight:600;padding:8px 16px;border-radius:8px;border:0;background:var(--B);color:var(--panel);cursor:pointer}
.act:disabled{opacity:.6}select{font:inherit;padding:6px}a{color:var(--B)}.bad{color:var(--X)}
.verdict{border:1.5px solid var(--c);border-radius:8px;padding:8px 10px;color:var(--c);font-weight:600}
.up{color:var(--X);font-weight:600}.down{color:var(--A);font-weight:600}
</style></head><body><main>
<h1>FairBand valuation desk</h1>
<div class="mute" id="sub"></div>
<div class="tiles" id="tiles"></div>
<details class="panel tools" id="upload" hidden><summary>Price your own data (upload 3 CSV files)</summary>
<div class="files">
<label>bonds.csv<input type="file" id="f-bonds" accept=".csv"></label>
<label>trades.csv<input type="file" id="f-trades" accept=".csv"></label>
<label>curve.csv<input type="file" id="f-curve" accept=".csv"></label>
<label>Confidence<select id="level"><option value="0.8">80%</option><option value="0.9" selected>90%</option><option value="0.95">95%</option></select></label>
</div>
<button type="button" class="act" id="go">Price my bonds</button> <span id="msg" role="status"></span>
<p class="mute">Need the format? Download the sample <a href="/sample_data/bonds.csv" download>bonds.csv</a>, <a href="/sample_data/trades.csv" download>trades.csv</a> and <a href="/sample_data/curve.csv" download>curve.csv</a>. Needs enough recent trade history (200+ scored trades). <a href="/">Back to the sample market</a></p>
</details>
<details class="panel tools" id="bad" hidden><summary class="bad"></summary><ul></ul></details>
<div class="guide" id="grades" role="group" aria-label="Filter by grade"></div>
<div class="layout">
<section>
<input id="q" placeholder="Search by bond, issuer, rating or sector" aria-label="Search">
<div class="mute" id="count"></div>
<div class="panel scroll"><table><thead><tr id="head"></tr></thead><tbody id="body"></tbody></table></div>
</section>
<aside class="panel" id="detail" aria-live="polite"></aside>
</div>
</main>
<script type="application/json" id="data">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),S=D.summary;
const $=id=>document.getElementById(id);
const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e};
const f=(v,d=2)=>v===null?'-':v.toFixed(d);
const GRADES={A:['Grade A: strong','Narrow band, backed by trades in this bond'],B:['Grade B: fair','Moderate band, use with care'],C:['Grade C: weak','Wide band, review before use'],X:['Refused','No reliable price, reason given']};
const label=g=>g==='X'?'Refused':g;
let grade='',sortKey='bond_id',dir=1,selected=null;
$('sub').textContent='Prices as of '+S.asof+' | '+S.level+'% confidence bands | '+S.source;
for(const [k,v] of S.tiles){const t=el('div',undefined,'panel');t.append(el('span',k,'mute'),el('b',v));$('tiles').append(t)}
for(const [g,[name,text]] of Object.entries(GRADES)){
 const c=el('button',undefined,'panel card g'+g);c.type='button';c.setAttribute('aria-pressed','false');
 c.append(el('b',name+' ('+D.rows.filter(r=>r.grade===g).length+')'),el('span',text,'mute'));
 c.onclick=()=>{grade=grade===g?'':g;for(const x of $('grades').children)x.setAttribute('aria-pressed',String(x===c&&grade===g));draw()};
 $('grades').append(c)}
const COLS=[['Bond','bond_id'],['Issuer','issuer'],['Rating','rating'],['Grade','grade'],['Price','price'],['Low','price_lo'],['High','price_hi'],['Spread bp','spread_bp']];
for(const [name,key] of COLS){const th=el('th'),b=el('button',name);b.type='button';
 b.onclick=()=>{dir=sortKey===key?-dir:1;sortKey=key;draw()};th.append(b);$('head').append(th)}
function detail(r){const box=$('detail');box.replaceChildren();box.className='panel g'+(r?r.grade:'A');
 if(!r){box.append(el('h2','No bond matches'));return}
 box.append(el('h2',r.bond_id),el('div',r.issuer+' | '+r.rating+' | '+r.sector+' | matures '+r.maturity,'mute'),el('span',label(r.grade),'badge'));
 if(r.status==='REFUSED'){box.append(el('p','Not priced: '+r.reason));return}
 box.append(el('div',f(r.price),'big'),el('div','Estimated clean price per 100','mute'));
 const bar=el('div',undefined,'range'),wrap=el('div',undefined,'dot'),dot=el('i');
 dot.style.left=(100*(r.price-r.price_lo)/((r.price_hi-r.price_lo)||1))+'%';wrap.append(dot);
 const ends=el('div',undefined,'ends');ends.append(el('span','Low '+f(r.price_lo)),el('span','High '+f(r.price_hi)));
 box.append(bar,wrap,ends);
 box.append(el('p','Spread '+f(r.spread_bp,0)+' bp (band '+f(r.spread_lo_bp,0)+' to '+f(r.spread_hi_bp,0)+'). Curve alone said '+f(r.curve_bp,0)+' bp. Trades used: '+r.own_trades+' in this bond, '+r.peer_trades+' from the same issuer.'));
 quoteCheck(box,r);
 box.append(el('h2','Why this price'));
 if(!r.receipts.length){box.append(el('div','No usable issuer trades. The price rests on the market curve alone.','mute'));return}
 box.append(el('div','Most influential trades. Red raised the spread (lower price), green lowered it.','mute'));
 for(const c of r.receipts){const line=el('div',undefined,'receipt'),m=c.moved_price_spread_bp;
  line.append(el('span',c.date+' | '+c.bond_id),el('span',(m>0?'+':'')+f(m,1)+' bp',m>0?'up':m<0?'down':''));box.append(line)}}
function quoteCheck(box,r){
 box.append(el('h2','Check a quoted price'));
 const input=el('input'),out=el('div');input.type='number';input.step='0.01';input.placeholder='Price you were offered, e.g. '+f(r.price);input.setAttribute('aria-label','Quoted clean price');out.setAttribute('role','status');
 input.oninput=()=>{const q=parseFloat(input.value);out.replaceChildren();if(!Number.isFinite(q)||q<=0)return;
  let cls,text;const gap=(q-r.price).toFixed(2);
  if(q>r.price_hi){cls='gX';text='Above the band: unusually expensive. Question it before buying.'}
  else if(q<r.price_lo){cls='gX';text='Below the band: unusually cheap. Question it before selling.'}
  else{cls='gA';text='Inside the '+S.level+'% band: consistent with recent evidence.'}
  const v=el('div',text+' ('+(gap>0?'+':'')+gap+' vs our estimate)','verdict '+cls);out.append(v);
  if(r.grade!=='A')out.append(el('div','This is a grade '+r.grade+' price, so treat the verdict with care.','mute'))};
 box.append(input,out)}
function draw(){const q=$('q').value.toLowerCase(),body=$('body');body.replaceChildren();
 const rows=D.rows.filter(r=>(!grade||r.grade===grade)&&(r.bond_id+' '+r.issuer+' '+r.rating+' '+r.sector).toLowerCase().includes(q));
 rows.sort((a,b)=>{const x=a[sortKey],y=b[sortKey];if(x===y)return 0;if(x===null)return 1;if(y===null)return -1;return (x<y?-1:1)*dir});
 if(!rows.includes(selected))selected=rows[0]||null;
 for(const r of rows){const tr=el('tr');tr.tabIndex=0;if(r===selected)tr.className='on';
  [r.bond_id,r.issuer,r.rating].forEach(x=>tr.append(el('td',x)));
  const g=el('td');g.append(el('span',label(r.grade),'badge g'+r.grade));tr.append(g);
  [f(r.price),f(r.price_lo),f(r.price_hi),f(r.spread_bp,0)].forEach(x=>tr.append(el('td',x)));
  const pick=()=>{body.querySelectorAll('.on').forEach(x=>x.classList.remove('on'));tr.classList.add('on');selected=r;detail(r)};
  tr.onclick=pick;tr.onkeydown=e=>{if(e.key==='Enter')pick()};body.append(tr)}
 $('count').textContent='Showing '+rows.length+' of '+D.rows.length+' bonds. Click a column to sort, a row for details.';
 detail(selected)}
$('q').oninput=draw;draw();
if(S.rejected&&S.rejected.length){$('bad').hidden=false;$('bad').querySelector('summary').textContent='Rows left out of the pricing (first '+S.rejected.length+')';for(const x of S.rejected)$('bad').querySelector('ul').append(el('li',x))}
if(location.protocol.startsWith('http'))fetch('/api/ping').then(x=>{if(x.ok)$('upload').hidden=false}).catch(()=>{});
$('go').onclick=async()=>{const msg=$('msg'),body={level:Number($('level').value)};msg.className='';
 for(const n of ['bonds','trades','curve']){const file=$('f-'+n).files[0];if(!file){msg.textContent='Choose '+n+'.csv first.';msg.className='bad';return}body[n]=await file.text()}
 $('go').disabled=true;msg.textContent='Pricing, this can take a little while...';
 try{const res=await fetch('/api/value',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const out=await res.json();
  if(!res.ok)throw new Error(out.error);location.href=out.url}
 catch(e){msg.textContent='Could not price: '+e.message;msg.className='bad';$('go').disabled=false}};
</script></body></html>
"""
