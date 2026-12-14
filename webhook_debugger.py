"""
🪝 Webhook Debugger — Flask API
- Catches ALL paths (any random URL)
- Left panel: live request list (auto-refreshes only the list)
- Right panel: selected request detail (never auto-refreshes)
- Always returns 200 OK for every webhook

Run:
    pip install flask
    python webhook_debugger.py

Send to ANY path:
    curl -X POST http://localhost:5000/anything/you/want -d '{"hi":1}'
"""

from urllib.parse import urlsplit
from flask import Flask, request, jsonify, render_template_string, send_file
import json, time, uuid
from datetime import datetime
from proxy_engine import ProxyController, ProxyError
from flows import webhook_flows, proxy_flows, webhook_flow, new_flow_id

app = Flask(__name__)
STORES = {"webhook": webhook_flows, "proxy": proxy_flows}

METHODS = ["GET","POST","PUT","DELETE","PATCH","OPTIONS","HEAD"]

HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>🪝 Webhook Debugger</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@300;400;600;700&family=Syne:wght@700;800&display=swap" rel="stylesheet"/>
<style>
:root{
  --bg:#0a0c10;--surface:#0e1117;--card:#13181f;--card2:#181e27;
  --border:#1e2530;--border2:#252d3a;
  --accent:#00f5a0;--accent2:#00d9e8;--warn:#f7b731;--err:#ff4757;--purple:#a859ff;
  --muted:#3d4654;--text:#dde4ed;--text2:#7a8799;
}
*{box-sizing:border-box;margin:0;padding:0;}
html,body{height:100%;overflow:hidden;}
body{background:var(--bg);color:var(--text);font-family:'JetBrains Mono',monospace;display:flex;flex-direction:column;}
body::before{content:'';position:fixed;inset:0;
  background-image:linear-gradient(rgba(0,245,160,.025) 1px,transparent 1px),linear-gradient(90deg,rgba(0,245,160,.025) 1px,transparent 1px);
  background-size:44px 44px;pointer-events:none;z-index:0;}

.topbar{position:relative;z-index:2;display:flex;align-items:center;gap:14px;padding:0 18px;
  height:52px;border-bottom:1px solid var(--border);background:var(--surface);flex-shrink:0;}
.topbar h1{font-family:'Syne',sans-serif;font-size:17px;font-weight:800;
  background:linear-gradient(90deg,var(--accent),var(--accent2));-webkit-background-clip:text;-webkit-text-fill-color:transparent;}
.live-dot{width:7px;height:7px;background:var(--accent);border-radius:50%;
  box-shadow:0 0 8px var(--accent);animation:pulse 2s infinite;flex-shrink:0;}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
.topbar-meta{font-size:11px;color:var(--text2);margin-left:auto;}
.topbar-meta span{color:var(--accent);font-weight:700;}
.clear-btn{border:1px solid var(--border2);background:none;color:var(--text2);
  border-radius:6px;padding:5px 13px;font-family:inherit;font-size:11px;cursor:pointer;transition:.15s;}
.clear-btn:hover{border-color:var(--err);color:var(--err);}

.hint-bar{background:var(--card);border-bottom:1px solid var(--border);padding:7px 18px;
  font-size:11px;color:var(--text2);display:flex;align-items:center;gap:8px;flex-shrink:0;z-index:1;position:relative;}
.hint-bar code{background:var(--surface);border:1px solid var(--border2);border-radius:3px;
  padding:1px 6px;color:var(--accent);font-size:11px;}

.main{position:relative;z-index:1;display:flex;flex:1;overflow:hidden;}

/* LEFT */
.left{width:320px;flex-shrink:0;border-right:1px solid var(--border);display:flex;flex-direction:column;background:var(--surface);}
.left-head{padding:10px 12px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:8px;}
#filter{flex:1;background:var(--card);border:1px solid var(--border2);color:var(--text);
  border-radius:6px;padding:6px 11px;font-family:inherit;font-size:11px;outline:none;}
#filter:focus{border-color:var(--accent2);}
.req-count{font-size:10px;color:var(--muted);white-space:nowrap;}
.req-list{flex:1;overflow-y:auto;}
.req-list::-webkit-scrollbar{width:3px;}
.req-list::-webkit-scrollbar-thumb{background:var(--border2);border-radius:2px;}

.req-item{padding:10px 12px;border-bottom:1px solid var(--border);cursor:pointer;transition:.1s;display:flex;flex-direction:column;gap:4px;}
.req-item:hover{background:var(--card);}
.req-item.selected{background:var(--card2);border-left:2px solid var(--accent2);padding-left:10px;}
.req-item.new-flash{animation:nf .5s ease;}
@keyframes nf{0%{background:rgba(0,245,160,.13)}100%{background:transparent}}
.ri-row1{display:flex;align-items:center;gap:7px;}
.ri-method{font-size:10px;font-weight:700;border-radius:3px;padding:2px 7px;letter-spacing:.04em;white-space:nowrap;}
.m-GET   {background:rgba(0,245,160,.12);color:var(--accent);}
.m-POST  {background:rgba(0,217,232,.12);color:var(--accent2);}
.m-PUT   {background:rgba(247,183,49,.12);color:var(--warn);}
.m-DELETE{background:rgba(255,71,87,.12);color:var(--err);}
.m-PATCH {background:rgba(168,89,255,.12);color:var(--purple);}
.m-OTHER {background:rgba(122,135,153,.12);color:var(--text2);}
.ri-path{font-size:12px;color:var(--text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;}
.ri-time{font-size:10px;color:var(--muted);white-space:nowrap;}
.ri-row2{display:flex;gap:8px;font-size:10px;color:var(--muted);}
.empty-left{text-align:center;padding:48px 16px;color:var(--muted);font-size:11px;line-height:1.9;}
.empty-left .big{font-size:30px;margin-bottom:8px;}

/* RIGHT */
.right{flex:1;overflow:hidden;display:flex;flex-direction:column;}
.detail-empty{display:flex;flex-direction:column;align-items:center;justify-content:center;
  height:100%;color:var(--muted);font-size:12px;gap:10px;}
.detail-empty .icon{font-size:44px;}
.detail-wrap{display:flex;flex-direction:column;height:100%;overflow:hidden;}
.detail-topbar{padding:12px 18px;border-bottom:1px solid var(--border);background:var(--surface);
  display:flex;align-items:center;gap:10px;flex-shrink:0;flex-wrap:wrap;}
.detail-method{font-size:11px;font-weight:700;border-radius:4px;padding:3px 9px;letter-spacing:.04em;}
.detail-url{font-size:12px;color:var(--text);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.detail-ts{font-size:10px;color:var(--muted);white-space:nowrap;}
.detail-id{font-size:10px;color:var(--muted);background:var(--card);border:1px solid var(--border2);border-radius:4px;padding:2px 7px;}

.tabs{display:flex;border-bottom:1px solid var(--border);background:var(--surface);flex-shrink:0;overflow-x:auto;}
.tabs::-webkit-scrollbar{height:0;}
.tab-btn{padding:9px 16px;background:none;border:none;border-bottom:2px solid transparent;
  color:var(--text2);font-family:inherit;font-size:11px;cursor:pointer;white-space:nowrap;transition:.12s;}
.tab-btn:hover{color:var(--text);}
.tab-btn.active{color:var(--accent2);border-bottom-color:var(--accent2);}

.tab-content{flex:1;overflow-y:auto;padding:18px;}
.tab-content::-webkit-scrollbar{width:4px;}
.tab-content::-webkit-scrollbar-thumb{background:var(--border2);border-radius:2px;}
.tab-pane{display:none;}
.tab-pane.active{display:block;}

table{width:100%;border-collapse:collapse;font-size:12px;}
th{text-align:left;color:var(--muted);font-size:10px;letter-spacing:.07em;text-transform:uppercase;padding:5px 10px;border-bottom:1px solid var(--border);}
td{padding:7px 10px;border-bottom:1px solid rgba(30,37,48,.5);vertical-align:top;word-break:break-all;}
td:first-child{color:var(--text2);width:32%;white-space:nowrap;}
td:last-child{color:var(--text);}
tr:last-child td{border-bottom:none;}
.empty-row{color:var(--muted);font-style:italic;font-size:11px;}

pre{background:var(--surface);border:1px solid var(--border);border-radius:8px;
  padding:14px;overflow-x:auto;font-size:11px;line-height:1.7;color:var(--text);white-space:pre-wrap;word-break:break-all;}
.copy-btn{border:1px solid var(--border2);background:var(--card);color:var(--text2);
  border-radius:5px;padding:5px 13px;font-family:inherit;font-size:11px;cursor:pointer;transition:.12s;margin-bottom:10px;display:inline-block;}
.copy-btn:hover{border-color:var(--accent2);color:var(--accent2);}
.sec-label{font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin:16px 0 7px;}
.sec-label:first-child{margin-top:0;}

#toast{position:fixed;bottom:22px;right:22px;background:var(--card);border:1px solid var(--accent);
  border-radius:7px;padding:9px 16px;font-size:11px;color:var(--accent);z-index:999;
  opacity:0;transform:translateY(10px);transition:.2s;pointer-events:none;}
#toast.show{opacity:1;transform:translateY(0);}
.mode-switch{display:flex;border:1px solid var(--border2);border-radius:6px;overflow:hidden;}
.mode-btn{background:none;border:none;color:var(--text2);font-family:inherit;font-size:11px;padding:5px 14px;cursor:pointer;}
.mode-btn.active{background:var(--card2);color:var(--accent2);}
#proxy-bar{position:relative;z-index:2;background:var(--card);border-bottom:1px solid var(--border);padding:8px 18px;font-size:11px;color:var(--text2);flex-shrink:0;}
.pb-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:3px 0;}
.pb-lab{color:var(--muted);text-transform:uppercase;font-size:10px;letter-spacing:.07em;}
.cap-btn{border:1px solid var(--border2);background:var(--surface);color:var(--text2);border-radius:6px;padding:5px 13px;font-family:inherit;font-size:11px;cursor:pointer;}
.cap-btn.on{border-color:var(--accent);color:var(--accent);}
#proxy-bar input[type=text],#proxy-bar input[type=number]{background:var(--surface);border:1px solid var(--border2);color:var(--text);border-radius:5px;padding:4px 8px;font-family:inherit;font-size:11px;outline:none;}
#pb-port{width:70px;}
#pb-add{width:300px;}
.pb-link{color:var(--accent2);text-decoration:none;}
.pb-note{color:var(--muted);}
.pb-error{color:var(--err);background:rgba(255,71,87,.08);border:1px solid var(--err);border-radius:5px;padding:5px 10px;margin-top:4px;}
.pb-warn{color:var(--warn);}
.chip{display:inline-flex;align-items:center;gap:6px;background:var(--surface);border:1px solid var(--border2);border-radius:12px;padding:2px 4px 2px 10px;color:var(--text);}
.chip label{color:var(--text2);cursor:pointer;display:inline-flex;align-items:center;gap:3px;}
.chip.icpt{border-color:var(--warn);}
.chip button,#proxy-bar .small-btn{background:none;border:none;color:var(--text2);cursor:pointer;font-family:inherit;font-size:12px;}
#proxy-bar .small-btn{border:1px solid var(--border2);border-radius:5px;padding:3px 9px;font-size:11px;}
.pills{display:flex;gap:4px;padding:6px 12px;border-bottom:1px solid var(--border);}
.pill{background:none;border:1px solid var(--border2);color:var(--text2);border-radius:10px;font-family:inherit;font-size:10px;padding:2px 9px;cursor:pointer;}
.pill.active{border-color:var(--accent2);color:var(--accent2);}
.pbadge{font-size:9px;font-weight:700;border-radius:3px;padding:1px 5px;text-transform:uppercase;}
.p-http{background:rgba(122,135,153,.15);color:var(--text2);}
.p-https{background:rgba(0,245,160,.12);color:var(--accent);}
.p-ws,.p-wss{background:rgba(168,89,255,.15);color:var(--purple);}
.st{font-weight:700;}.st-2{color:var(--accent);}.st-3{color:var(--accent2);}.st-4{color:var(--warn);}.st-5{color:var(--err);}
.ri-flag{color:var(--warn);}
.split{display:flex;flex:1;overflow:hidden;}
.pane{flex:1;min-width:0;display:flex;flex-direction:column;border-right:1px solid var(--border);}
.pane:last-child{border-right:none;}
.pane-title{padding:7px 18px;font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);background:var(--surface);border-bottom:1px solid var(--border);display:flex;gap:10px;align-items:center;}
.pane-title .sum{color:var(--text2);text-transform:none;letter-spacing:0;}
.muted{color:var(--muted);font-size:12px;}.err{color:var(--err);font-size:12px;}
#intercept-bar{display:none;background:rgba(247,183,49,.07);border-bottom:1px solid var(--warn);padding:10px 18px;flex-shrink:0;max-height:46%;overflow-y:auto;}
.ib-head{color:var(--warn);font-size:11px;font-weight:700;margin-bottom:6px;}
.ib-grid{display:grid;grid-template-columns:120px 1fr;gap:6px 10px;font-size:10px;color:var(--muted);margin-bottom:8px;}
.ib-grid label{display:flex;flex-direction:column;gap:2px;}
.ib-grid .wide{grid-column:1 / -1;}
.ib-grid input,.ib-grid textarea{background:var(--surface);border:1px solid var(--border2);color:var(--text);border-radius:5px;padding:5px 8px;font-family:inherit;font-size:11px;}
.copy-btn.danger:hover{border-color:var(--err);color:var(--err);}
</style>
</head>
<body>

<div class="topbar">
  <div class="live-dot"></div>
  <h1>🪝 Webhook Debugger</h1>
  <div class="mode-switch">
    <button class="mode-btn active" data-mode="webhook" onclick="setMode('webhook')">Webhooks</button>
    <button class="mode-btn" data-mode="proxy" onclick="setMode('proxy')">Proxy</button>
  </div>
  <div class="topbar-meta">Captured: <span id="total-count">0</span></div>
  <button class="clear-btn" onclick="clearAll()">🗑 Clear All</button>
</div>
<div class="hint-bar" id="hint-bar">
  Send to <strong>any</strong> path →
  <code id="base-url-hint"></code><code>/stripe/events</code>
  <code>/github/push</code>
  <code>/anything</code>
  &nbsp;— always returns <code>200 OK</code>
</div>
<div id="proxy-bar" style="display:none;">
  <div class="pb-row">
    <button id="cap-btn" class="cap-btn" onclick="toggleCapture()">● Capture OFF</button>
    <label>Port <input id="pb-port" type="number" value="8080" min="1" max="65535"/></label>
    <span id="pb-status"></span>
    <a class="pb-link" href="/api/proxy/ca">⬇ CA certificate</a>
    <span class="pb-note">Point the client's HTTP/HTTPS proxy at 127.0.0.1:port and trust this CA to read HTTPS.</span>
  </div>
  <div class="pb-row">
    <span class="pb-lab">Targets</span>
    <span id="chips"></span>
    <input id="pb-add" type="text" placeholder="add host: api.example.com or *.stripe.com" onkeydown="if(event.key==='Enter')addTarget()"/>
    <button class="small-btn" onclick="addTarget()">Add</button>
    <span class="pb-warn" id="pb-warn"></span>
  </div>
  <div class="pb-error" id="pb-error" style="display:none;"></div>
</div>

<div class="main">
  <!-- LEFT -->
  <div class="left">
    <div class="left-head">
      <input id="filter" type="text" placeholder="Filter path, host, method, IP…" oninput="applyFilter()"/>
      <span class="req-count" id="req-count">0</span>
    </div>
    <div class="pills" id="pills">
      <button class="pill active" data-p="all" onclick="setProto('all')">All</button>
      <button class="pill" data-p="http" onclick="setProto('http')">HTTP</button>
      <button class="pill" data-p="https" onclick="setProto('https')">HTTPS</button>
      <button class="pill" data-p="ws" onclick="setProto('ws')">WebSocket</button>
    </div>
    <div class="req-list" id="req-list">
      <div class="empty-left"><div class="big">📭</div>No requests yet.<br>Send to any path on this host.</div>
    </div>
  </div>

  <!-- RIGHT -->
  <div class="right">
    <div id="detail-empty" class="detail-empty">
      <div class="icon">👈</div>
      <div>Click a request to inspect it</div>
    </div>
    <div id="detail-wrap" class="detail-wrap" style="display:none;">
      <div class="detail-topbar">
        <span class="pbadge" id="d-proto"></span>
        <span class="detail-method" id="d-method"></span>
        <span class="detail-url"    id="d-url"></span>
        <span class="detail-ts"     id="d-ts"></span>
        <span class="detail-id"     id="d-id"></span>
      </div>
      <div id="intercept-bar"></div>
      <div class="split">
        <div class="pane" id="pane-req">
          <div class="pane-title">Request</div>
          <div class="tabs">
            <button class="tab-btn active" data-tab="overview" onclick="switchTab('overview','req')">Overview</button>
            <button class="tab-btn" data-tab="headers" onclick="switchTab('headers','req')">Headers</button>
            <button class="tab-btn" data-tab="params"  onclick="switchTab('params','req')">Query Params</button>
            <button class="tab-btn" data-tab="body"    onclick="switchTab('body','req')">Body</button>
            <button class="tab-btn" data-tab="form"    onclick="switchTab('form','req')">Form / Files</button>
            <button class="tab-btn" data-tab="cookies" onclick="switchTab('cookies','req')">Cookies</button>
            <button class="tab-btn" data-tab="raw"     onclick="switchTab('raw','req')">Raw JSON</button>
          </div>
          <div class="tab-content">
            <div class="tab-pane active" data-tab="overview" id="tab-overview"></div>
            <div class="tab-pane" data-tab="headers" id="tab-headers"></div>
            <div class="tab-pane" data-tab="params"  id="tab-params"></div>
            <div class="tab-pane" data-tab="body"    id="tab-body"></div>
            <div class="tab-pane" data-tab="form"    id="tab-form"></div>
            <div class="tab-pane" data-tab="cookies" id="tab-cookies"></div>
            <div class="tab-pane" data-tab="raw"     id="tab-raw"></div>
          </div>
        </div>
        <div class="pane" id="pane-res">
          <div class="pane-title">Response <span class="sum" id="res-sum"></span></div>
          <div class="tabs">
            <button class="tab-btn" data-tab="frames" data-kind="ws" onclick="switchTab('frames','res')">Frames</button>
            <button class="tab-btn" data-tab="headers" data-kind="both" onclick="switchTab('headers','res')">Headers</button>
            <button class="tab-btn" data-tab="body" data-kind="http" onclick="switchTab('body','res')">Body</button>
            <button class="tab-btn" data-tab="raw" data-kind="both" onclick="switchTab('raw','res')">Raw JSON</button>
            <button class="tab-btn" data-tab="timing" data-kind="http" onclick="switchTab('timing','res')">Timing</button>
          </div>
          <div class="tab-content">
            <div class="tab-pane" data-tab="frames" id="rtab-frames"></div>
            <div class="tab-pane" data-tab="headers" id="rtab-headers"></div>
            <div class="tab-pane" data-tab="body" id="rtab-body"></div>
            <div class="tab-pane" data-tab="raw" id="rtab-raw"></div>
            <div class="tab-pane" data-tab="timing" id="rtab-timing"></div>
          </div>
        </div>
      </div>
    </div>
  </div>
</div>

<div id="toast">✓ Copied!</div>

<script>
document.getElementById('base-url-hint').textContent = location.origin;

let mode='webhook', proto='all', allData=[], filtered=[], selectedId=null, knownIds=new Set();
let tabSel={req:'overview',res:'body'}, lastSig='', ibKey=null, pstate=null, pSig='';

const MC = {GET:'m-GET',POST:'m-POST',PUT:'m-PUT',DELETE:'m-DELETE',PATCH:'m-PATCH'};
function mc(m){ return MC[(m||'').toUpperCase()]||'m-OTHER'; }
function esc(s){ return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
function ago(ts){
  const s=Math.round(Date.now()/1000-ts);
  if(s<5)return 'just now'; if(s<60)return s+'s ago';
  if(s<3600)return Math.floor(s/60)+'m ago'; return Math.floor(s/3600)+'h ago';
}
function toast(){ const t=document.getElementById('toast'); t.classList.add('show'); setTimeout(()=>t.classList.remove('show'),1500); }
function copyText(t){ navigator.clipboard.writeText(t).then(toast); }
function post(url,body){ return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}); }
function isWs(r){ return r.protocol==='ws'||r.protocol==='wss'; }
function cur(){ return allData.find(x=>x.id===selectedId); }
function stc(s){ return 'st st-'+String(s)[0]; }

function tbl(obj){
  if(!obj||!Object.keys(obj).length) return '<table><tr><td colspan="2" class="empty-row">— none —</td></tr></table>';
  return '<table><tr><th>Key</th><th>Value</th></tr>'
    +Object.entries(obj).map(([k,v])=>`<tr><td>${esc(k)}</td><td>${esc(typeof v==='object'?JSON.stringify(v):v)}</td></tr>`).join('')
    +'</table>';
}
function hl(str){
  try{
    const s=JSON.stringify(JSON.parse(str),null,2);
    return s.replace(/("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,m=>{
      let c='color:#79c0ff';
      if(/^"/.test(m)) c=/:$/.test(m)?'color:#ff7b72':'color:#a5d6ff';
      else if(/true|false/.test(m)) c='color:#79c0ff';
      else if(/null/.test(m)) c='color:#6e7681';
      return `<span style="${c}">${esc(m)}</span>`;
    });
  }catch{return esc(str);}
}
function bodyHtml(text,truncated,binary,json){
  if(!text&&!json) return '<p class="muted">— No body —</p>';
  let h='';
  if(binary) h+='<p class="muted">Binary body — hex preview</p>';
  if(truncated) h+='<p class="pb-warn">Body truncated for display (1 MB cap)</p>';
  if(json!==null&&json!==undefined)
    return h+`<button class="copy-btn" onclick="copyText(${esc(JSON.stringify(JSON.stringify(json,null,2)))})">Copy JSON</button><pre>${hl(JSON.stringify(json))}</pre>`;
  let parsed=null; try{ parsed=JSON.parse(text);}catch{}
  const shown=parsed!==null&&typeof parsed==='object'?hl(text):esc(text);
  return h+`<button class="copy-btn" onclick="copyText(${esc(JSON.stringify(text))})">Copy</button><pre>${shown}</pre>`;
}

/* ── MODE / FILTER ── */
function setMode(m){
  mode=m; selectedId=null; knownIds=new Set(); allData=[]; filtered=[]; ibKey=null; lastSig='';
  document.querySelectorAll('.mode-btn').forEach(b=>b.classList.toggle('active',b.dataset.mode===m));
  document.getElementById('hint-bar').style.display=m==='webhook'?'flex':'none';
  document.getElementById('proxy-bar').style.display=m==='proxy'?'block':'none';
  document.getElementById('detail-empty').style.display='flex';
  document.getElementById('detail-wrap').style.display='none';
  renderList(); poll();
}
function setProto(p){
  proto=p;
  document.querySelectorAll('.pill').forEach(b=>b.classList.toggle('active',b.dataset.p===p));
  applyFilter();
}

/* ── LEFT LIST (auto-updates) ── */
function applyFilter(){
  const q=(document.getElementById('filter').value||'').toLowerCase();
  filtered=allData.filter(r=>{
    if(proto==='ws'&&!isWs(r)) return false;
    if((proto==='http'||proto==='https')&&r.protocol!==proto) return false;
    if(!q) return true;
    return [r.method,r.path,r.host,r.remote_addr].some(v=>(v||'').toLowerCase().includes(q));
  });
  renderList();
}
function renderList(){
  document.getElementById('total-count').textContent=allData.length;
  document.getElementById('req-count').textContent=filtered.length;
  const el=document.getElementById('req-list');
  if(!filtered.length){
    el.innerHTML=allData.length
      ?'<div class="empty-left"><div class="big">🔍</div>No matches.</div>'
      :(mode==='proxy'
        ?'<div class="empty-left"><div class="big">🛰</div>No proxied traffic yet.<br>Start capture, add a target host,<br>and route a client through the proxy.</div>'
        :'<div class="empty-left"><div class="big">📭</div>No requests yet.<br>Send to any path.</div>');
    return;
  }
  el.innerHTML=filtered.map(r=>{
    const st=r.response?r.response.status:null;
    return `
<div class="req-item${r.id===selectedId?' selected':''}" id="item-${r.id}" onclick="selectReq('${r.id}')">
  <div class="ri-row1">
    <span class="ri-method ${mc(r.method)}">${esc(r.method)}</span>
    <span class="ri-path">${esc(r.path)}</span>
    ${r.intercept?'<span class="ri-flag">⏸</span>':''}${r.error?'<span class="ri-flag" style="color:var(--err)">✖</span>':''}
    <span class="ri-time">${ago(r.timestamp)}</span>
  </div>
  <div class="ri-row2">
    <span class="pbadge p-${esc(r.protocol)}">${esc(r.protocol)}</span>
    <span>${esc(mode==='proxy'?r.host:(r.remote_addr||''))}</span>
    ${st!==null?`<span class="${stc(st)}">${st}</span>`:''}
    ${r.response&&r.response.duration_ms?`<span>${Math.round(r.response.duration_ms)}ms</span>`:''}
    ${isWs(r)?`<span>${(r.ws_messages||[]).length} frames</span>`:''}
  </div>
</div>`;}).join('');
}

/* ── RIGHT DETAIL ── */
function flowSig(f){
  return JSON.stringify([f.response&&f.response.status,f.response&&f.response.duration_ms,f.error,f.intercept,(f.ws_messages||[]).length]);
}
function selectReq(id,keepTab){
  selectedId=id;
  const r=allData.find(x=>x.id===id); if(!r) return;
  lastSig=flowSig(r);
  document.querySelectorAll('.req-item').forEach(el=>el.classList.toggle('selected',el.id==='item-'+id));
  document.getElementById('detail-empty').style.display='none';
  document.getElementById('detail-wrap').style.display='flex';

  const dm=document.getElementById('d-method');
  dm.textContent=r.method; dm.className='detail-method '+mc(r.method);
  const dp=document.getElementById('d-proto'); dp.textContent=r.protocol; dp.className='pbadge p-'+r.protocol;
  document.getElementById('d-url').textContent=r.url;
  document.getElementById('d-ts').textContent=r.datetime;
  document.getElementById('d-id').textContent='#'+r.id;

  document.getElementById('tab-overview').innerHTML=`<table>
    <tr><th>Field</th><th>Value</th></tr>
    <tr><td>Request ID</td><td>${esc(r.id)}</td></tr>
    <tr><td>Source</td><td>${esc(r.source||'webhook')}</td></tr>
    <tr><td>Protocol</td><td>${esc(r.protocol)}</td></tr>
    <tr><td>Timestamp</td><td>${esc(r.datetime)}</td></tr>
    <tr><td>Method</td><td>${esc(r.method)}</td></tr>
    <tr><td>Full URL</td><td>${esc(r.url)}</td></tr>
    <tr><td>Path</td><td>${esc(r.path)}</td></tr>
    <tr><td>Query String</td><td>${esc(r.query_string||'—')}</td></tr>
    <tr><td>Remote IP</td><td>${esc(r.remote_addr||'—')}</td></tr>
    <tr><td>Host</td><td>${esc(r.host||'—')}</td></tr>
    <tr><td>Scheme</td><td>${esc(r.scheme||'—')}</td></tr>
    <tr><td>Content-Type</td><td>${esc(r.content_type||'—')}</td></tr>
    <tr><td>Content-Length</td><td>${r.content_length!=null?esc(r.content_length)+' bytes':'—'}</td></tr>
    <tr><td>User-Agent</td><td>${esc(r.user_agent||'—')}</td></tr>
  </table>`;
  document.getElementById('tab-headers').innerHTML=tbl(r.headers);
  document.getElementById('tab-params').innerHTML=tbl(r.query_params);
  document.getElementById('tab-body').innerHTML=bodyHtml(r.body_raw,r.body_truncated,r.body_binary,r.json_body);
  document.getElementById('tab-form').innerHTML=
    `<p class="sec-label">Form Fields</p>${tbl(r.form_data)}`
    +`<p class="sec-label">Uploaded Files</p>`
    +(r.files&&r.files.length
      ?'<table><tr><th>Field</th><th>Filename</th><th>Type</th></tr>'
        +r.files.map(f=>`<tr><td>${esc(f.field)}</td><td>${esc(f.filename)}</td><td>${esc(f.content_type)}</td></tr>`).join('')+'</table>'
      :'<table><tr><td class="empty-row">— none —</td></tr></table>');
  document.getElementById('tab-cookies').innerHTML=tbl(r.cookies);
  const raw=JSON.stringify(r,null,2);
  document.getElementById('tab-raw').innerHTML=
    `<button class="copy-btn" onclick="copyText(${esc(JSON.stringify(raw))})">Copy Full JSON</button><pre>${hl(raw)}</pre>`;

  renderResponse(r);
  renderIntercept(r);
  if(!keepTab) tabSel={req:'overview',res:isWs(r)?'frames':'body'};
  switchTab(tabSel.req,'req'); switchTab(tabSel.res,'res');
}

function renderResponse(r){
  const kind=isWs(r)?'ws':'http', resp=r.response;
  document.querySelectorAll('#pane-res .tab-btn').forEach(b=>{
    b.style.display=(b.dataset.kind==='both'||b.dataset.kind===kind)?'':'none';
  });
  const waiting=r.error?`<p class="err">✖ ${esc(r.error)}</p>`
    :(resp?'':'<p class="muted">⏳ Waiting for response…</p>');
  document.getElementById('res-sum').textContent=resp
    ?`${resp.status}${resp.reason?' '+resp.reason:''} · ${Math.round(resp.duration_ms)}ms · ${resp.size!=null?resp.size+' B':''}`
    :(r.error?'error':'pending');
  document.getElementById('rtab-headers').innerHTML=waiting||tbl(resp.headers);
  document.getElementById('rtab-body').innerHTML=waiting||bodyHtml(resp.body,resp.truncated,resp.binary,null);
  const rawResp=JSON.stringify(resp||{error:r.error||null},null,2);
  document.getElementById('rtab-raw').innerHTML=
    `<button class="copy-btn" onclick="copyText(${esc(JSON.stringify(rawResp))})">Copy Full JSON</button><pre>${hl(rawResp)}</pre>`;
  document.getElementById('rtab-timing').innerHTML=waiting||`<table>
    <tr><th>Metric</th><th>Value</th></tr>
    <tr><td>Status</td><td>${esc(resp.status)}</td></tr>
    <tr><td>Total duration</td><td>${esc(resp.duration_ms)} ms</td></tr>
    <tr><td>Body size</td><td>${esc(resp.size!=null?resp.size+' bytes':'—')}</td></tr></table>`;
  const fr=r.ws_messages||[];
  document.getElementById('rtab-frames').innerHTML=fr.length
    ?'<table><tr><th>Dir</th><th>Type</th><th>Payload</th></tr>'
      +fr.map(m=>`<tr><td>${m.direction==='client->server'?'→ client':'← server'}</td><td>${esc(m.opcode)}</td><td>${esc(m.payload)}</td></tr>`).join('')+'</table>'
    :'<p class="muted">No frames yet.</p>';
}

/* ── INTERCEPT ── */
function parseHeaders(t){
  const o={};
  t.split('\n').forEach(l=>{const i=l.indexOf(':'); if(i>0) o[l.slice(0,i).trim()]=l.slice(i+1).trim();});
  return o;
}
function renderIntercept(r){
  const bar=document.getElementById('intercept-bar');
  const key=r.intercept?r.id+':'+r.intercept:'';
  if(key===ibKey) return;
  ibKey=key;
  if(!key){ bar.style.display='none'; bar.innerHTML=''; return; }
  const req=r.intercept==='request';
  const hdrs=Object.entries(req?r.headers:r.response.headers).map(([k,v])=>k+': '+v).join('\n');
  bar.style.display='block';
  bar.innerHTML=`<div class="ib-head">⏸ Intercepted ${esc(r.intercept)} — forwards unchanged automatically after 60s</div>
  <div class="ib-grid">
    ${req?`<label>Method<input id="ib-method" value="${esc(r.method)}"/></label><label>URL<input id="ib-url" value="${esc(r.url)}"/></label>`
         :`<label>Status<input id="ib-status" value="${esc(r.response.status)}"/></label><span></span>`}
    <label class="wide">Headers (Key: Value per line)<textarea id="ib-headers" rows="4">${esc(hdrs)}</textarea></label>
    <label class="wide">Body<textarea id="ib-body" rows="4">${esc(req?r.body_raw:r.response.body)}</textarea></label>
  </div>
  <button class="copy-btn" onclick="ibForward()">▶ Forward</button>
  <button class="copy-btn danger" onclick="ibDrop()">✖ Drop</button>`;
}
async function ibForward(){
  const r=cur(); if(!r||!r.intercept) return;
  const req=r.intercept==='request', e={}, g=id=>document.getElementById(id).value;
  const origH=req?r.headers:r.response.headers, newH=parseHeaders(g('ib-headers'));
  if(JSON.stringify(origH)!==JSON.stringify(newH)) e.headers=newH;
  const ob=(req?r.body_raw:r.response.body)||'';
  if(g('ib-body')!==ob.replace(/\r\n/g,'\n')) e.body=g('ib-body');
  if(req){ if(g('ib-method')!==r.method) e.method=g('ib-method'); if(g('ib-url')!==r.url) e.url=g('ib-url'); }
  else if(String(r.response.status)!==g('ib-status')) e.status=parseInt(g('ib-status'),10);
  await post('/api/flows/'+r.id+'/resume',{edits:e}); ibKey=null; poll();
}
async function ibDrop(){
  const r=cur(); if(!r) return;
  await post('/api/flows/'+r.id+'/drop'); ibKey=null; poll();
}

function switchTab(name,side){
  side=side||'req';
  const pane=document.getElementById('pane-'+side);
  const btns=[...pane.querySelectorAll('.tab-btn')].filter(b=>b.style.display!=='none');
  if(side==='res'&&!btns.some(b=>b.dataset.tab===name)&&btns.length) name=btns[0].dataset.tab;
  tabSel[side]=name;
  pane.querySelectorAll('.tab-pane').forEach(p=>p.classList.toggle('active',p.dataset.tab===name));
  pane.querySelectorAll('.tab-btn').forEach(b=>b.classList.toggle('active',b.dataset.tab===name));
}

/* ── PROXY BAR ── */
function cleanHost(h){ return h.trim().toLowerCase().replace(/^[a-z]+:\/\//,'').replace(/[\/:].*$/,''); }
async function saveProxy(patch){
  const r=await post('/api/proxy',patch), d=await r.json();
  if(r.ok){ pstate=d; } else { pstate=Object.assign({},pstate||{},{error:d.error}); }
  pSig=''; renderProxy();
}
function toggleCapture(){
  const port=parseInt(document.getElementById('pb-port').value,10)||8080;
  saveProxy({running:!(pstate&&pstate.running),port});
}
function addTarget(){
  const inp=document.getElementById('pb-add'), h=cleanHost(inp.value);
  if(!h||!pstate) return;
  inp.value='';
  if(!pstate.targets.includes(h)) saveProxy({targets:[...pstate.targets,h]});
}
function removeTarget(i){
  const h=pstate.targets[i];
  saveProxy({targets:pstate.targets.filter((_,j)=>j!==i),intercept_hosts:pstate.intercept_hosts.filter(x=>x!==h)});
}
function toggleIntercept(i,on){
  const h=pstate.targets[i], rest=pstate.intercept_hosts.filter(x=>x!==h);
  saveProxy({intercept_hosts:on?[...rest,h]:rest});
}
function renderProxy(){
  if(!pstate) return;
  const btn=document.getElementById('cap-btn');
  btn.textContent=pstate.running?'● Capture ON':'● Capture OFF';
  btn.classList.toggle('on',pstate.running);
  const port=document.getElementById('pb-port');
  port.disabled=pstate.running;
  if(document.activeElement!==port) port.value=pstate.port;
  document.getElementById('pb-status').textContent=pstate.running?`Listening on 127.0.0.1:${pstate.port}`:'Stopped';
  const err=pstate.error||(pstate.available?'':'mitmproxy is not installed — run: pip install mitmproxy');
  const eb=document.getElementById('pb-error'); eb.style.display=err?'block':'none'; eb.textContent=err||'';
  document.getElementById('pb-warn').textContent=pstate.targets.length?'':'No targets — nothing will be recorded.';
  const sig=JSON.stringify([pstate.targets,pstate.intercept_hosts]);
  if(sig!==pSig){
    pSig=sig;
    document.getElementById('chips').innerHTML=pstate.targets.map((h,i)=>{
      const on=pstate.intercept_hosts.includes(h);
      return `<span class="chip${on?' icpt':''}">${esc(h)}
        <label><input type="checkbox" ${on?'checked':''} onchange="toggleIntercept(${i},this.checked)"/>intercept</label>
        <button title="Remove" onclick="removeTarget(${i})">×</button></span> `;
    }).join('');
  }
}
async function pollProxy(){
  pstate=await(await fetch('/api/proxy')).json(); renderProxy();
}

/* ── POLL ── */
async function poll(){
  const m=mode;
  try{
    const data=await(await fetch('/api/flows?source='+m)).json();
    if(m!==mode) return;
    const newIds=data.map(r=>r.id).filter(id=>!knownIds.has(id));
    data.forEach(r=>knownIds.add(r.id));
    allData=data;
    applyFilter();
    newIds.forEach(id=>{
      const el=document.getElementById('item-'+id);
      if(el){el.classList.remove('new-flash');void el.offsetWidth;el.classList.add('new-flash');}
    });
    if(m==='proxy') await pollProxy();
    const f=cur();
    if(f&&flowSig(f)!==lastSig) selectReq(selectedId,true);
  }catch(e){console.error(e);}
}

async function clearAll(){
  if(!confirm('Clear all '+(mode==='proxy'?'proxied flows':'requests')+'?')) return;
  await post('/api/clear',{source:mode});
  allData=[];filtered=[];selectedId=null;knownIds=new Set();ibKey=null;
  document.getElementById('detail-empty').style.display='flex';
  document.getElementById('detail-wrap').style.display='none';
  renderList();
}

poll();
setInterval(poll, 1500);
</script>
</body>
</html>
"""

# ── capture helper ──
def capture():
    ts = time.time()
    json_body = None
    try: json_body = request.get_json(force=False, silent=True)
    except: pass
    try: body_raw = request.get_data(as_text=True)
    except: body_raw = ""
    return {
        "id":             new_flow_id(),
        "timestamp":      ts,
        "datetime":       datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "method":         request.method,
        "url":            request.url,
        "path":           request.path,
        "query_string":   request.query_string.decode("utf-8","replace"),
        "query_params":   dict(request.args),
        "host":           request.host,
        "scheme":         request.scheme,
        "remote_addr":    request.remote_addr,
        "content_type":   request.content_type,
        "content_length": request.content_length,
        "user_agent":     request.headers.get("User-Agent",""),
        "headers":        dict(request.headers),
        "form_data":      dict(request.form),
        "files":          [{"field":k,"filename":f.filename,"content_type":f.content_type} for k,f in request.files.items()],
        "json_body":      json_body,
        "body_raw":       body_raw,
        "cookies":        dict(request.cookies),
    }

proxy = ProxyController()
proxy_last_error = None
DEFAULT_PROXY_PORT = 8080


def _proxy_status():
    return {"available": proxy.available(), "running": proxy.running, "port": proxy.port or DEFAULT_PROXY_PORT,
            "targets": proxy.targets, "intercept_hosts": proxy.intercept_hosts, "error": proxy_last_error}


def _host_list(v):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("must be a list of host strings")
    return v


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@app.before_request
def local_host_only():
    """Dashboard + API only answer for localhost Host headers (blocks DNS rebinding).
    Webhook catch-all paths accept any Host so tunnels (ngrok etc.) keep working."""
    if request.path == "/" or request.path.startswith("/api/"):
        host = (urlsplit("//" + request.host).hostname or "").lower()
        if host not in LOCAL_HOSTS:
            return jsonify({"error": "Dashboard is only available on localhost"}), 403


# ── routes ──
@app.route("/")
def dashboard():
    return render_template_string(HTML)

@app.route("/api/flows")
def api_flows():
    return jsonify(STORES.get(request.args.get("source", "webhook"), webhook_flows).list())

@app.route("/api/requests")
def api_requests():
    return jsonify(webhook_flows.list())

@app.route("/api/clear", methods=["POST"])
def api_clear():
    src = (request.get_json(silent=True) or {}).get("source", "webhook")
    STORES.get(src, webhook_flows).clear()
    return jsonify({"status": "cleared"})

@app.route("/api/proxy", methods=["GET", "POST"])
def api_proxy():
    global proxy_last_error
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        try:
            if "targets" in body:
                targets = _host_list(body["targets"])
            if "intercept_hosts" in body:
                intercept = _host_list(body["intercept_hosts"])
            port = int(body["port"]) if "port" in body else (proxy.port or DEFAULT_PROXY_PORT)
        except (ValueError, TypeError) as e:
            return jsonify({"error": f"Invalid input: {e}"}), 400
        if "targets" in body:
            proxy.set_targets(targets)
        if "intercept_hosts" in body:
            proxy.set_intercept_hosts(intercept)
        if body.get("running") is True and not proxy.running:
            if not proxy.available():
                proxy_last_error = "mitmproxy is not installed (pip install mitmproxy)"
                return jsonify({"error": proxy_last_error}), 501
            try:
                proxy.start(port)
                proxy_last_error = None
            except ProxyError as e:
                proxy_last_error = str(e)
                return jsonify({"error": proxy_last_error}), 409
        elif body.get("running") is False:
            proxy.stop()
    return jsonify(_proxy_status())

@app.route("/api/proxy/ca")
def api_proxy_ca():
    path = proxy.ca_cert_path()
    if not path or not path.exists():
        return jsonify({"error": "CA certificate not generated yet. Start the proxy once."}), 404
    return send_file(path, mimetype="application/x-pem-file", as_attachment=True, download_name="webhook-debugger-ca.pem")

@app.route("/api/flows/<flow_id>/resume", methods=["POST"])
def api_flow_resume(flow_id):
    edits = (request.get_json(silent=True) or {}).get("edits")
    if edits is not None and not isinstance(edits, dict):
        return jsonify({"error": "edits must be an object"}), 400
    try:
        resumed = proxy.resume(flow_id, edits)
    except ProxyError as e:
        return jsonify({"error": str(e)}), 400
    return (jsonify({"status": "resumed"}), 200) if resumed else (jsonify({"error": "not paused"}), 404)

@app.route("/api/flows/<flow_id>/drop", methods=["POST"])
def api_flow_drop(flow_id):
    return (jsonify({"status": "dropped"}), 200) if proxy.drop(flow_id) else (jsonify({"error": "not paused"}), 404)

# catch-all — every other path
@app.route("/<path:any_path>", methods=METHODS)
def catch_all(any_path=None):
    entry = webhook_flow(capture())
    webhook_flows.add(entry)
    print(f"[{entry['datetime']}] {entry['method']:7s} {entry['path']}  —  {entry['remote_addr']}")
    return jsonify({"status":"captured","request_id":entry["id"],"message":"Received. Open http://localhost:5000 to inspect."}), 200

if __name__ == "__main__":
    print("="*56)
    print("  🪝  Webhook Debugger")
    print("="*56)
    print("  Dashboard  →  http://localhost:5000/")
    print("  Any path   →  http://localhost:5000/<anything>")
    print()
    print("  curl -X POST http://localhost:5000/stripe/webhook \\")
    print('       -H "Content-Type: application/json" \\')
    print("       -d '{\"event\":\"payment.success\"}'")
    print("="*56)
    app.run(debug=True, port=5000)
