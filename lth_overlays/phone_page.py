"""Phone view puslapis (phone.py). Vienas mažas HTML be bibliotekų; jokių duomenų ar kodo jame nėra."""
from __future__ import annotations

import base64
import hashlib

BG = "#0b0c0f"

_CSS = """
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:#0b0c0f;color:#eef0f3;font:17px/1.4 system-ui,-apple-system,Roboto,sans-serif;
overflow:hidden;overscroll-behavior:none;-webkit-user-select:none;user-select:none;-webkit-text-size-adjust:100%}
#m{position:absolute;inset:0;overflow-y:auto;display:flex;gap:8px;align-items:flex-start;touch-action:pan-y;scrollbar-width:none;
padding:max(8px,env(safe-area-inset-top)) max(8px,env(safe-area-inset-right)) max(8px,env(safe-area-inset-bottom)) max(8px,env(safe-area-inset-left))}
#m::-webkit-scrollbar{display:none}
#m.old{opacity:.3}
.c{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:8px}
canvas{display:block;margin:0 auto;max-width:100%}
#s{position:absolute;inset:0;display:none;flex-direction:column;align-items:center;justify-content:center;gap:10px;padding:28px;
text-align:center;background:#0b0c0f}
#s h1{margin:0;font-size:24px;font-weight:650}
#s p{margin:0;color:#a3a9b5;max-width:420px}
button{min-height:56px;min-width:64px;padding:0 20px;border:1px solid #343a46;border-radius:14px;background:#1b1f27;color:#eef0f3;
font:600 17px system-ui,-apple-system,Roboto,sans-serif;touch-action:manipulation}
#b button{white-space:nowrap}
button:active{background:#2b313d}
#s button{margin-top:12px}
#l{position:absolute;left:50%;top:max(12px,env(safe-area-inset-top));transform:translateX(-50%);display:none;padding:10px 18px;border-radius:12px;
background:#7a1f1f;font-weight:600;white-space:nowrap}
#b{position:absolute;left:50%;bottom:max(14px,env(safe-area-inset-bottom));transform:translateX(-50%);display:none;gap:8px;padding:8px;
border-radius:20px;background:#0b0c0f;border:1px solid #343a46}
#d{position:absolute;right:max(10px,env(safe-area-inset-right));bottom:max(10px,env(safe-area-inset-bottom));display:none;padding:4px 10px;
border-radius:8px;background:#ecbe58;color:#17130a;font-size:13px;font-weight:700}
"""

_JS = """
'use strict';
const $=id=>document.getElementById(id), m=$('m'), K='lth-key', T='lth-text';
const store=(k,v)=>{ try{ if(v===undefined) return localStorage.getItem(k); localStorage.setItem(k,v); }catch(e){} return null; };
let key='', ver='', on=false, demo=false, names=[], ws={}, run=0, ctl=null, fails=0, colsNow=0, placed=false, barT=0, resT=0;
let text=+store(T)||(Math.min(innerWidth,innerHeight)>=600?1.35:1.15);

function readKey(){  // kodas lieka adrese (#k=...): taip jį išsaugo „Add to Home Screen“
  const h=/[#&]k=([\\w-]{22,64})/.exec(location.hash);
  key=h?h[1]:(store(K)||'');
  if(h) store(K,key);
}
function say(title,lines,btn){
  $('s').replaceChildren();
  if(!title){ $('s').style.display='none'; return; }
  const h=document.createElement('h1'); h.textContent=title; $('s').append(h);
  for(const t of lines||[]){ const p=document.createElement('p'); p.textContent=t; $('s').append(p); }
  if(btn){ const b=document.createElement('button'); b.textContent=btn[0]; b.onclick=btn[1]; $('s').append(b); }
  $('s').style.display='flex';
}
const WHERE='LTH Overlays on the PC: Settings, General, Phone view.';
function show(){
  $('d').style.display=demo&&!on&&names.length?'block':'none';
  if(!names.length) say('No widgets chosen',['Pick them in '+WHERE]);
  else if(!on&&!demo) say('Waiting for iRacing',navigator.wakeLock?[]:['Set auto-lock on this device to Never, so the screen stays on.'],
    ['Show sample data',()=>{ demo=true; fresh(); show(); restart(); }]);
  else say('');
}
function fresh(){ for(const n in ws) ws[n].have=0; }

function layout(){
  const dpr=window.devicePixelRatio||1, st=getComputedStyle(m);
  const W=m.clientWidth-parseFloat(st.paddingLeft)-parseFloat(st.paddingRight);
  const n=innerWidth>innerHeight?Math.max(1,Math.min(names.length,3,Math.max(2,Math.floor(W/400)))):1;
  const cw=Math.floor((W-8*(n-1))/n);
  for(const [k] of names){
    const w=ws[k]||(ws[k]={have:0,h:0,cap:0,el:document.createElement('canvas')});
    if(!w.cx){ w.cx=w.el.getContext('2d',{alpha:false}); w.el.width=w.el.height=1; }
    // mastelis - ketvirčiais, plotis - pagal jį: vienas vaizdo taškas = vienas ekrano taškas (ryškus tekstas)
    const z=Math.max(1,Math.min(4,Math.round(text*dpr*4)/4)), lw=Math.max(120,Math.floor(cw*dpr/z));
    if(w.lw!==lw||w.z!==z||w.cap){ w.lw=lw; w.z=z; w.cap=w.h=w.have=0; }
    w.cw=cw; size(w);
  }
  for(const k of Object.keys(ws)) if(!names.some(x=>x[0]===k)){ ws[k].el.remove(); delete ws[k]; }
  if(n!==colsNow||!placed) place(n);
}
function size(w){
  const css=w.el.width/(window.devicePixelRatio||1);
  w.el.style.width=(w.got===w.z&&w.gl===w.lw&&css<=w.cw+1?css:w.cw)+'px';
}
const tall=w=>w.h?w.h/w.el.width*w.cw:200;
function place(n){  // į žemiausią stulpelį; po pirmų kadrų - dar kartą, kai aukščiai žinomi
  colsNow=n; placed=true;
  const cols=[], hs=[];
  for(let i=0;i<n;i++){ const c=document.createElement('div'); c.className='c'; cols.push(c); hs.push(0); }
  for(const [k] of names){
    const w=ws[k]; let i=0;
    for(let j=1;j<n;j++) if(hs[j]<hs[i]) i=j;
    cols[i].append(w.el);
    if(!w.h) placed=false;
    w.i=i; hs[i]+=tall(w)+8;
  }
  m.replaceChildren(...cols);
}
function fit(){  // stulpelis netelpa į ekraną: ilgiausia lentelė rodo mažiau eilučių
  const st=getComputedStyle(m), H=m.clientHeight-parseFloat(st.paddingTop)-parseFloat(st.paddingBottom);
  for(let i=0;i<colsNow;i++){
    const all=names.map(([k])=>ws[k]).filter(w=>w.i===i), sum=all.reduce((s,w)=>s+tall(w)+8,-8);
    const t=all.filter(w=>w.rows).sort((a,b)=>tall(b)-tall(a))[0];
    if(sum<=H+2||!t||!t.have) continue;
    const cap=Math.floor(Math.max(200,H-(sum-tall(t)))/t.cw*t.lw);
    if(!t.cap||cap<t.cap-2){ t.cap=cap; t.have=0; }
  }
}
async function picture(blob){
  if(window.createImageBitmap) return createImageBitmap(blob);
  const u=URL.createObjectURL(blob), i=new Image();
  try{ await new Promise((ok,no)=>{ i.onload=ok; i.onerror=no; i.src=u; }); }finally{ URL.revokeObjectURL(u); }
  return i;
}
async function draw(f,buf,at){
  const w=ws[f.n], parts=[];
  for(const [x,y,len] of f.p){ parts.push([x,y,await picture(new Blob([new Uint8Array(buf,at,len)],{type:'image/png'}))]); at+=len; }
  if(w&&f.l===w.lw&&f.c===w.cap){
    if(w.el.width!==f.w||w.el.height!==f.h){
      w.el.width=f.w; w.el.height=f.h;
      if(f.w>f.p.length&&(f.p.length!==1||parts[0][2].width!==f.w||parts[0][2].height!==f.h)){ w.have=0; return at; }
    }
    for(const [x,y,i] of parts) w.cx.drawImage(i,x,y);
    w.have=f.s; w.h=f.h; w.rows=f.t; w.got=f.z; w.gl=f.l; size(w);
  }
  for(const p of parts) if(p[2].close) p[2].close();
  return at;
}
function lost(yes){
  $('l').style.display=yes?'block':'none'; m.classList.toggle('old',yes);
  if(yes&&$('s').style.display==='flex') $('l').style.display='none';
}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function loop(id){
  while(id===run&&!document.hidden){
    const q=names.map(([n])=>[n,ws[n].have,ws[n].lw,ws[n].cap,ws[n].z].join()).join(';');
    ctl=new AbortController(); const t=setTimeout((c=>()=>c.abort())(ctl),9000);
    try{
      const r=await fetch('/frames?v='+encodeURIComponent(ver)+'&d='+(demo?1:0)+'&w='+encodeURIComponent(q),
        {headers:{'X-LTH-Key':key},cache:'no-store',credentials:'omit',signal:ctl.signal});
      if(r.status===401){ if(id===run){ run++; lost(false); names=[]; $('d').style.display='none'; say('Code expired: scan again',['Show the code in '+WHERE]); } return; }
      if(r.status===429){ if(id===run){ lost(false); say('Too many wrong codes',['Trying again in a minute.']); ver=''; } await wait(20000); continue; }
      if(!r.ok) throw 0;
      const buf=await r.arrayBuffer(); clearTimeout(t);
      if(id!==run) return;
      const n=new DataView(buf).getUint32(0), j=JSON.parse(new TextDecoder().decode(new Uint8Array(buf,4,n)));
      if(fails){ fails=0; lost(false); }
      if(j.v!==ver){
        if(j.v.split('.')[0]!==ver.split('.')[0]) fresh();
        ver=j.v; if(on!==j.on){ on=j.on; if(on) demo=false; placed=false; layout(); }
        if(j.w&&JSON.stringify(j.w)!==JSON.stringify(names)){ names=j.w; placed=false; layout(); }
        show();
      }
      let at=4+n;
      for(const f of j.f) at=await draw(f,buf,at);
      if(!placed&&j.f.length) place(colsNow);
      if(placed&&j.f.length) fit();
    }catch(e){
      if(id!==run||document.hidden) return;
      fails++;
      if(fails>1){ if(names.length&&$('s').style.display!=='flex') lost(true);
        else say('Connection lost, retrying',['Same Wi-Fi as the PC? LTH Overlays open, Phone view on?','If the PC has a new address, scan the code again.']); }
      await wait(Math.min(3000,500*fails));
    }finally{ clearTimeout(t); }
  }
}
function restart(){ run++; if(ctl) ctl.abort(); if(!key) return say('Scan the code',['It is in '+WHERE]); if(!document.hidden) loop(run); }

let lock=null;
async function awake(){ try{ if(navigator.wakeLock&&!document.hidden) lock=await navigator.wakeLock.request('screen'); }catch(e){} }
function bar(yes){ clearTimeout(barT); $('b').style.display=yes?'flex':'none'; if(yes) barT=setTimeout(()=>bar(false),5000); }
function bigger(k){ text=Math.max(.7,Math.min(2.4,Math.round((text+k)*100)/100)); store(T,String(text)); layout(); restart(); bar(true); }
$('b1').onclick=()=>bigger(-.15); $('b2').onclick=()=>bigger(.15);
const el=document.documentElement, full=el.requestFullscreen||el.webkitRequestFullscreen;
if(!full||navigator.standalone||matchMedia('(display-mode: standalone)').matches) $('b3').remove();
else $('b3').onclick=()=>{ const out=document.exitFullscreen||document.webkitExitFullscreen;
  try{ const p=(document.fullscreenElement||document.webkitFullscreenElement)?out.call(document):full.call(el); if(p&&p.catch) p.catch(()=>{}); }catch(e){} bar(false); };
m.onclick=()=>bar($('b').style.display!=='flex');
addEventListener('resize',()=>{ clearTimeout(resT); resT=setTimeout(()=>{ placed=false; layout(); restart(); },200); });
addEventListener('hashchange',()=>{ readKey(); ver=''; say(''); restart(); });
document.addEventListener('visibilitychange',()=>{ if(document.hidden){ run++; if(ctl) ctl.abort(); } else { fresh(); awake(); restart(); } });
addEventListener('pageshow',e=>{ if(e.persisted){ fresh(); restart(); } });
readKey(); awake(); restart();
"""

_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>LTH Overlays</title>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="LTH Overlays"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#0b0c0f"><meta name="color-scheme" content="dark">
<link rel="icon" href="/icon.png"><link rel="apple-touch-icon" href="/icon.png">
<style>%s</style></head><body><div id="m"></div><div id="s"></div><div id="l">Connection lost, retrying</div>
<div id="d">Sample data</div>
<div id="b"><button id="b1" aria-label="Smaller text">A&minus;</button><button id="b2" aria-label="Bigger text">A+</button>
<button id="b3">Full screen</button></div><script>%s</script></body></html>"""


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


PAGE = (_HTML % (_CSS, _JS)).encode("utf-8")
CSP = (f"default-src 'none'; script-src {_hash(_JS)}; style-src {_hash(_CSS)}; img-src 'self' blob:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
