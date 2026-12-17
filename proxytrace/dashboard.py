"""本地网页面板：http.server 提供单页 HTML + JSON 接口，从 SQLite 只读查询。

可独立运行（python run.py dashboard），也可由 app 模式调用（带停止回调）。
"""

import datetime
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from .config import load_config, resolve_db_path
from .storage import Storage

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ProxyTrace · 代理流量去向</title>
<style>
  :root { --bg:#0f1419; --card:#1a2230; --line:#2a3343; --fg:#e6edf3; --mut:#8b97a7;
          --bar:#3b82f6; --direct:#34b488; --accent:#60a5fa; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg);
         font-family:"Microsoft YaHei","Segoe UI",system-ui,sans-serif; font-size:14px; }
  header { padding:16px 24px; border-bottom:1px solid var(--line);
           display:flex; align-items:center; justify-content:space-between; }
  h1 { margin:0; font-size:18px; font-weight:600; }
  h1 small { color:var(--mut); font-weight:400; font-size:13px; margin-left:8px; }
  .stopbtn { background:#3a1f24; color:#fda4af; border:1px solid #5b2a32;
             border-radius:6px; padding:7px 14px; cursor:pointer; font-size:13px; }
  .stopbtn:hover { background:#4a262c; }
  .wrap { padding:18px 24px; max-width:1100px; margin:0 auto; }
  .controls { display:flex; flex-wrap:wrap; gap:14px; align-items:center;
              background:var(--card); border:1px solid var(--line); border-radius:10px;
              padding:14px 16px; margin-bottom:16px; }
  .controls label { color:var(--mut); margin-right:6px; }
  .date-filter { display:inline-flex; align-items:center; gap:6px; }
  .date-filter label { margin-right:0; }
  .today-btn { padding:6px 9px; border:1px solid var(--line); border-radius:6px;
                background:#0d1117; color:var(--accent); font:inherit; cursor:pointer; }
  .today-btn:hover { border-color:var(--accent); }
  select, input[type=date], input[type=number] {
    background:#0d1117; color:var(--fg); border:1px solid var(--line);
    border-radius:6px; padding:6px 8px; font-size:14px; }
  .seg { display:inline-flex; border:1px solid var(--line); border-radius:6px; overflow:hidden; }
  .seg button { background:#0d1117; color:var(--mut); border:0; padding:6px 12px;
                cursor:pointer; font-size:14px; }
  .seg button.active { background:var(--accent); color:#001; font-weight:600; }
  .summary { display:flex; flex-wrap:wrap; gap:18px; margin-bottom:14px; color:var(--mut); }
  .summary b { color:var(--fg); }
  .trends { margin:16px 0 20px; padding:14px 0; border-block:1px solid var(--line); }
  .trend-toolbar, .trend-heading { display:flex; align-items:center; justify-content:space-between;
                                   flex-wrap:wrap; gap:8px 12px; }
  .trend-toolbar h2 { font-size:16px; margin:0; }
  .trend-filters { display:flex; align-items:center; flex-wrap:wrap; gap:8px 16px; min-width:0; }
  .trend-filters label { display:flex; align-items:center; gap:8px; min-width:0; color:var(--mut); }
  #trend-key { width:min(17em, 52vw); min-width:0; text-overflow:ellipsis; }
  .trend-legend { display:flex; gap:12px; color:var(--mut); font-size:12px; }
  .trend-legend span::before { content:""; display:inline-block; width:8px; height:8px;
                               border-radius:2px; margin-right:5px; background:var(--series); }
  .trend-proxy { --series:var(--bar); }
  .trend-direct { --series:var(--direct); }
  .trend-grid { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:20px; margin-top:14px; }
  .trend-panel + .trend-panel { border-left:1px solid var(--line); padding-left:20px; }
  .trend-heading { min-height:32px; }
  .trend-heading h3 { margin:0; font-size:14px; }
  .trend-resolution button { padding:4px 12px; font-size:12px; }
  .trend-resolution button[aria-pressed="true"] { background:var(--accent); color:#001; font-weight:600; }
  .trend-readout { margin:6px 0 12px; min-height:1.4em; color:var(--mut); font-size:12px;
                    font-variant-numeric:tabular-nums; }
  .trend-plot { display:grid; grid-template-columns:max-content minmax(0,1fr); gap:6px 8px; }
  .trend-axis { display:flex; flex-direction:column; justify-content:space-between;
                 text-align:right; color:var(--mut); font-size:11px; font-variant-numeric:tabular-nums; }
  .trend-bars { position:relative; display:grid; grid-template-columns:repeat(var(--days), minmax(0,1fr));
                gap:2px; height:126px; border-block:1px solid var(--line); }
  .trend-bars::before { content:""; position:absolute; top:50%; inset-inline:0;
                         border-top:1px solid var(--line); pointer-events:none; }
  .trend-line { position:absolute; inset:0; width:100%; height:100%; pointer-events:none; }
  .trend-day { position:relative; min-width:0; padding:0; border:0; cursor:pointer;
                display:flex; flex-direction:column; justify-content:flex-end; background:transparent; }
  .trend-day:hover, .trend-day:focus-visible { background:rgba(96,165,250,.12); }
  .trend-day:focus-visible { outline:2px solid var(--accent); outline-offset:-2px; z-index:1; }
  .trend-day span { width:100%; background:var(--series); }
  .trend-day[data-recorded="false"]::after { content:""; width:100%; border-bottom:1px dashed var(--mut); }
  .trend-ticks { grid-column:2; display:flex; justify-content:space-between;
                 color:var(--mut); font-size:11px; font-variant-numeric:tabular-nums; }
  @media (max-width:700px) {
    .trend-grid { grid-template-columns:1fr; gap:12px; }
    .trend-panel + .trend-panel { border-left:0; border-top:1px solid var(--line); padding:12px 0 0; }
  }
  table { width:100%; border-collapse:collapse; background:var(--card);
          border:1px solid var(--line); border-radius:10px; overflow:hidden; }
  th, td { padding:9px 12px; text-align:left; border-bottom:1px solid var(--line); }
  th { color:var(--mut); font-weight:500; font-size:12px; }
  tr:last-child td { border-bottom:0; }
  td.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .key { font-weight:600; max-width:320px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .barcell { width:30%; }
  .bar { height:16px; background:var(--bar); border-radius:3px; min-width:2px; }
  .tag { font-size:11px; padding:1px 7px; border-radius:10px; white-space:nowrap; }
  .tag.proxy { background:rgba(59,130,246,.18); color:#93c5fd; }
  .tag.direct { background:rgba(34,197,94,.16); color:#86efac; }
  .node { color:var(--mut); font-size:12px; }
  .empty { color:var(--mut); padding:30px; text-align:center; }
  .rank { color:var(--mut); width:30px; }
  .overlay { position:fixed; inset:0; background:rgba(10,14,20,.92); display:none;
             align-items:center; justify-content:center; text-align:center; font-size:18px; }
</style>
</head>
<body>
<header>
  <h1>ProxyTrace <small>代理流量都去了哪些网站</small></h1>
  <button class="stopbtn" id="stop">⏻ 停止采集并退出</button>
</header>
<div class="wrap">
  <div class="controls">
    <span class="date-filter">
      <label for="date">日期</label><input type="date" id="date">
      <button type="button" class="today-btn" id="today">今日</button>
    </span>
    <span><label>维度</label>
      <span class="seg" id="dim">
        <button data-v="host" class="active">域名</button>
        <button data-v="process">软件</button>
        <button data-v="node">节点</button>
        <button data-v="policy">策略组</button>
      </span>
    </span>
    <span><label>范围</label>
      <span class="seg" id="proxied">
        <button data-v="all" class="active">全部</button>
        <button data-v="1">仅代理</button>
        <button data-v="0">仅直连</button>
      </span>
    </span>
    <span><label>显示前</label><input type="number" id="top" value="30" min="5" max="500" style="width:70px"> 项</span>
  </div>

  <div class="summary" id="summary"></div>
  <section class="trends" aria-labelledby="trend-title">
    <div class="trend-toolbar">
      <h2 id="trend-title">流量趋势</h2>
      <div class="trend-filters">
        <label for="trend-key"><span id="trend-key-label">域名</span>
          <select id="trend-key" aria-label="趋势对象" disabled><option value="">全部</option></select>
        </label>
        <label for="trend-days">按天区间
          <select id="trend-days">
            <option value="7">近 7 天</option><option value="14">近 14 天</option><option value="30">近 30 天</option>
          </select>
        </label>
      </div>
      <div class="trend-legend" role="group" aria-label="图例">
        <span class="trend-proxy" id="legend-proxy">代理</span>
        <span class="trend-direct" id="legend-direct">直连</span>
      </div>
    </div>
    <div class="trend-grid">
      <section class="trend-panel" aria-labelledby="trend-bar-title">
        <div class="trend-heading"><h3 id="trend-bar-title">每日流量柱状图</h3></div>
        <p class="trend-readout" id="trend-bar-note" aria-live="polite">正在读取…</p>
        <div id="trend-bar-chart"></div>
      </section>
      <section class="trend-panel" aria-labelledby="trend-line-title">
        <div class="trend-heading">
          <h3 id="trend-line-title">流量折线图</h3>
          <div class="seg trend-resolution" id="trend-resolution" role="group" aria-label="折线图时间粒度">
            <button type="button" data-resolution="day" aria-pressed="true">天</button>
            <button type="button" data-resolution="hour" aria-pressed="false">小时</button>
          </div>
        </div>
        <p class="trend-readout" id="trend-line-note" aria-live="polite">正在读取…</p>
        <div id="trend-line-chart"></div>
      </section>
    </div>
  </section>
  <div id="result"></div>
</div>
<div class="overlay" id="overlay">已停止采集，程序已退出。<br>可以关闭此页面了。</div>

<script>
const $ = (s) => document.querySelector(s);
const dimNames = {host:"域名", process:"软件", node:"节点", policy:"策略组"};
let dim = "host", proxied = "all";
let tableRequest = 0, trendRequest = 0, lineRequest = 0;
const trendSelections = new Map();
const trendObservers = new WeakMap();
let trendDimension = null, trendData = null, lineResolution = "day";

function readFilter(id) {
  try { return localStorage.getItem(`proxytrace.filter.${id}`); }
  catch { return null; }
}

function saveFilter(id, value) {
  try { localStorage.setItem(`proxytrace.filter.${id}`, value); }
  catch {}
}

function fmt(n) {
  n = Number(n || 0);
  const u = ["B","KB","MB","GB","TB","PB"]; let i = 0;
  while (n >= 1024 && i < u.length-1) { n /= 1024; i++; }
  return (i === 0 ? n.toFixed(0) : n.toFixed(2)) + " " + u[i];
}
function pct(a, b) { return b > 0 ? (a/b*100).toFixed(1) + "%" : "0%"; }

function localToday() {
  return new Date().toLocaleDateString("sv");
}

async function loadDates() {
  try {
    const r = await fetch("/api/dates"); const j = await r.json();
    const d = $("#date");
    if (!d.value) d.value = (j.dates && j.dates.length) ? j.dates[0] : localToday();
  } catch (e) {}
}

async function load() {
  const request = ++tableRequest;
  const date = $("#date").value;
  const top = $("#top").value || 30;
  try {
    const r = await fetch(`/api/top?date=${date}&dim=${dim}&top=${top}&proxied=${proxied}`);
    const data = await r.json();
    if (request === tableRequest) render(data);
  } catch (e) {
    if (request !== tableRequest) return;
    $("#result").innerHTML = `<div class="empty">读取数据失败，程序可能已停止。</div>`;
  }
}

function clearTrend(chart) {
  trendObservers.get(chart)?.disconnect();
  trendObservers.delete(chart);
  chart.replaceChildren();
}

function observeLines(chart, values, scale, channels) {
  const canvas = chart.querySelector("canvas");
  const colors = getComputedStyle(chart);
  const draw = () => {
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    for (const [key, , color] of channels) {
      ctx.strokeStyle = ctx.fillStyle = colors.getPropertyValue(color).trim();
      ctx.beginPath();
      let connected = false;
      const dots = [];
      values.forEach((point, i) => {
        if (!point.recorded) {
          connected = false;
          return;
        }
        const x = (i + .5) * width / values.length;
        const y = height - 3 - point[key] / scale * (height - 6);
        if (connected) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
        connected = true;
        dots.push([x, y]);
      });
      ctx.stroke();
      for (const [x, y] of dots) {
        ctx.beginPath();
        ctx.arc(x, y, 2.5, 0, 2 * Math.PI);
        ctx.fill();
      }
    }
  };
  const observer = new ResizeObserver(draw);
  observer.observe(canvas);
  trendObservers.set(chart, observer);
  draw();
}

function renderTrend(chart, note, rows, series, mode) {
  const line = mode !== "day-bars";
  const hourly = mode === "hour-line";
  const values = rows.map(row => ({
    date: row.date, recorded: row.recorded,
    time: hourly ? `${String(row.hour).padStart(2, "0")}:00` : row.date.slice(5),
    proxy: proxied === "0" ? 0 : row[series][0],
    direct: proxied === "1" ? 0 : row[series][1],
  }));
  const channels = [];
  if (proxied !== "0") channels.push(["proxy", "代理", "--bar"]);
  if (proxied !== "1") channels.push(["direct", "直连", "--direct"]);
  const peak = Math.max(0, ...values.map(point => line ? Math.max(point.proxy, point.direct) : point.proxy + point.direct));
  const scale = peak || 1;
  const labels = values.map(point => {
    const time = hourly ? `${point.date} ${point.time}` : point.date;
    if (!point.recorded) return `${time} · 暂无采集记录`;
    const parts = [time, `合计 ${fmt(point.proxy + point.direct)}`];
    for (const [key, name] of channels) parts.push(`${name} ${fmt(point[key])}`);
    return parts.join(" · ");
  });
  const columns = values.map((point, i) => {
    const label = escapeHtml(labels[i]);
    const bars = line ? "" : `
      <span class="trend-proxy" style="height:${point.proxy / scale * 100}%"></span>
      <span class="trend-direct" style="height:${point.direct / scale * 100}%"></span>`;
    return `<button type="button" class="trend-day" data-day="${i}" data-recorded="${point.recorded}"
                    aria-label="${label}" title="${label}">${bars}</button>`;
  });
  const ticks = hourly ? [0, 6, 12, 18, 23] : [0, Math.floor((values.length - 1) / 2), values.length - 1];
  const tickLabels = ticks.map(i => {
    const point = values[i];
    const edge = i === 0 || i === values.length - 1;
    return hourly && edge ? `${point.date.slice(5)} ${point.time}` : point.time;
  });
  clearTrend(chart);
  chart.innerHTML = `<div class="trend-plot">
    <div class="trend-axis" aria-hidden="true"><span>${fmt(peak)}</span><span>${peak ? fmt(peak / 2) : ""}</span><span>0</span></div>
    <div class="trend-bars" style="--days:${values.length}">${columns.join("")}${line ? '<canvas class="trend-line" aria-hidden="true"></canvas>' : ""}</div>
    <div class="trend-ticks" aria-hidden="true">${tickLabels.map(label => `<span>${escapeHtml(label)}</span>`).join("")}</div>
  </div>`;
  const latest = values.map(point => point.recorded).lastIndexOf(true);
  note.textContent = latest >= 0 ? labels[latest] : (hourly ? "该日暂无小时采集记录" : labels[labels.length - 1]);
  if (line) observeLines(chart, values, scale, channels);
  for (const el of chart.querySelectorAll(".trend-day")) {
    const showPoint = () => { note.textContent = labels[Number(el.dataset.day)]; };
    el.addEventListener("mouseenter", showPoint);
    el.addEventListener("focus", showPoint);
    el.addEventListener("click", showPoint);
  }
}

function trendSelection(scope) {
  const selection = trendSelections.get(scope) ?? readFilter(`trend-selection.${scope}`);
  if (selection !== null) return selection;
  const previous = readFilter(`trend-key.${scope}`);
  return previous === null ? "" : `key:${previous}`;
}

async function loadTrendLine() {
  const request = ++lineRequest;
  if (!trendData) return;
  const {params, days, series} = trendData;
  const chart = $("#trend-line-chart"), note = $("#trend-line-note");
  const hourly = lineResolution === "hour";
  $("#trend-line-title").textContent = hourly ? "近 24 小时折线图" : "流量折线图";
  if (!hourly) {
    renderTrend(chart, note, days, series, "day-line");
    return;
  }
  clearTrend(chart);
  note.textContent = "正在读取近 24 小时…";
  const query = new URLSearchParams(params);
  query.delete("date");
  query.set("resolution", "rolling-hour");
  try {
    const response = await fetch(`/api/trend?${query}`);
    if (!response.ok) throw new Error("hourly trend request failed");
    const data = await response.json();
    if (request === lineRequest) renderTrend(chart, note, data.hours, series, "hour-line");
  } catch (e) {
    if (request === lineRequest) note.textContent = "读取小时趋势失败";
  }
}

async function loadTrend() {
  const request = ++trendRequest;
  ++lineRequest;
  trendData = null;
  const keyInput = $("#trend-key");
  const scope = dim;
  const params = new URLSearchParams({date: $("#date").value, days: $("#trend-days").value,
                                    dim: scope, proxied});
  const selection = trendSelection(scope);
  if (selection.startsWith("key:")) params.set("key", selection.slice(4));
  else params.set("selection", "all");
  if (trendDimension !== scope) keyInput.disabled = true;
  try {
    const response = await fetch(`/api/trend?${params}`);
    if (!response.ok) throw new Error("trend request failed");
    const data = await response.json();
    if (request !== trendRequest) return;
    trendDimension = scope;
    const series = data.key === null ? "total" : "item";
    $("#trend-key-label").textContent = dimNames[scope];
    $("#legend-proxy").hidden = proxied === "0";
    $("#legend-direct").hidden = proxied === "1";
    keyInput.replaceChildren(new Option("全部", ""), ...data.keys.map(key => new Option(key || "（空）", `key:${key}`)));
    keyInput.value = data.key === null ? "" : `key:${data.key}`;
    keyInput.disabled = false;
    renderTrend($("#trend-bar-chart"), $("#trend-bar-note"), data.days, series, "day-bars");
    trendData = {params, days: data.days, series};
    await loadTrendLine();
  } catch (e) {
    if (request !== trendRequest) return;
    for (const type of ["bar", "line"]) {
      clearTrend($(`#trend-${type}-chart`));
      $(`#trend-${type}-note`).textContent = "读取趋势失败";
    }
  }
}

function loadDashboard() {
  return Promise.all([load(), loadTrend()]);
}

function render(j) {
  const s = j.summary || {};
  const grand = (s.proxied_total||0) + (s.direct_total||0);
  $("#summary").innerHTML =
    `当日总流量 <b>${fmt(grand)}</b>` +
    ` ·  代理 <b>${fmt(s.proxied_total)}</b> (${pct(s.proxied_total, grand)})` +
    ` ·  直连 <b>${fmt(s.direct_total)}</b>` +
    ` ·  下行 <b>${fmt(s.download)}</b> 上行 <b>${fmt(s.upload)}</b>` +
    ` ·  涉及域名 <b>${s.hosts||0}</b> 个`;

  const rows = j.rows || [];
  if (!rows.length) {
    $("#result").innerHTML = `<div class="empty">该日暂无数据。<br>请确认采集程序正在运行，并稍候产生流量后刷新。</div>`;
    return;
  }
  const max = rows[0].total || 1;
  const dimName = dimNames[dim];
  let html = `<table><thead><tr>
      <th class="rank">#</th><th>${dimName}</th><th class="barcell">流量占比</th>
      <th class="num">下行</th><th class="num">上行</th><th class="num">合计</th>
      <th>出口/类型</th></tr></thead><tbody>`;
  rows.forEach((r, i) => {
    const w = Math.max(2, Math.round((r.total / max) * 100));
    const isProxy = (r.proxied_bytes||0) >= (r.direct_bytes||0) && (r.proxied_bytes||0) > 0;
    const tag = (dim === "node")
      ? ""
      : (isProxy ? `<span class="tag proxy">代理</span>` : `<span class="tag direct">直连</span>`);
    const node = (dim === "node") ? "" : `<span class="node">${escapeHtml(r.node||"")}</span> `;
    const tooltip = dim === "process" && r.paths?.length
      ? [r.key, ...r.paths].join("\n")
      : r.key || "";
    html += `<tr>
      <td class="rank">${i+1}</td>
      <td class="key" title="${escapeHtml(tooltip)}">${escapeHtml(r.key||"")}</td>
      <td class="barcell"><div class="bar" style="width:${w}%"></div></td>
      <td class="num">${fmt(r.download)}</td>
      <td class="num">${fmt(r.upload)}</td>
      <td class="num"><b>${fmt(r.total)}</b></td>
      <td>${node}${tag}</td>
    </tr>`;
  });
  html += `</tbody></table>`;
  $("#result").innerHTML = html;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}

function bindSeg(id, setter) {
  const buttons = document.querySelectorAll(`#${id} button`);
  const saved = readFilter(id);
  const select = button => {
    buttons.forEach(b => b.classList.toggle("active", b === button));
    setter(button.dataset.v);
  };
  buttons.forEach(button => {
    if (button.dataset.v === saved) select(button);
    button.onclick = () => {
      select(button);
      saveFilter(id, button.dataset.v);
      loadDashboard();
    };
  });
}

bindSeg("dim", v => dim = v);
bindSeg("proxied", v => proxied = v);
for (const id of ["date", "top"]) {
  const input = $(`#${id}`);
  const saved = readFilter(id);
  if (saved !== null) input.value = saved;
  input.addEventListener("change", () => {
    saveFilter(id, input.value);
    if (id === "date") loadDashboard();
    else load();
  });
}
$("#today").addEventListener("click", () => {
  const date = $("#date");
  date.value = localToday();
  date.dispatchEvent(new Event("change"));
});

const resolutionButtons = document.querySelectorAll("#trend-resolution button");
function selectLineResolution(resolution) {
  lineResolution = resolution === "hour" ? "hour" : "day";
  for (const button of resolutionButtons) {
    button.setAttribute("aria-pressed", String(button.dataset.resolution === lineResolution));
  }
}
const previousResolution = readFilter("trend-mode") === "hour-line" ? "hour" : "day";
selectLineResolution(readFilter("trend-line-resolution") ?? previousResolution);
for (const button of resolutionButtons) {
  button.addEventListener("click", () => {
    if (button.dataset.resolution === lineResolution) return;
    selectLineResolution(button.dataset.resolution);
    saveFilter("trend-line-resolution", lineResolution);
    loadTrendLine();
  });
}
const trendDays = $("#trend-days");
const savedDays = readFilter("trend-days");
if (["7", "14", "30"].includes(savedDays)) trendDays.value = savedDays;
trendDays.addEventListener("change", () => {
  saveFilter("trend-days", trendDays.value);
  loadTrend();
});
$("#trend-key").addEventListener("change", event => {
  const selection = event.currentTarget.value;
  trendSelections.set(dim, selection);
  saveFilter(`trend-selection.${dim}`, selection);
  loadTrend();
});
$("#stop").addEventListener("click", async () => {
  if (!confirm("确定要停止采集并退出程序吗？\n停止后将不再记录流量，网页也会失效。")) return;
  try { await fetch("/api/shutdown"); } catch (e) {}
  $("#overlay").style.display = "flex";
});

(async () => { await loadDates(); await loadDashboard(); })();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # 静默，避免刷屏

    def _send(self, body: bytes, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        db_path = self.server.db_path

        if u.path in ("/", "/index.html"):
            self._send(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return

        if u.path == "/api/shutdown":
            self._json({"ok": True})
            cb = getattr(self.server, "on_shutdown", None)
            if cb:
                try:
                    cb()
                except Exception:
                    pass
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        if u.path == "/api/dates":
            st = Storage(db_path)
            try:
                self._json({"dates": st.available_dates()})
            finally:
                st.close()
            return

        if u.path == "/api/trend":
            self._serve_trend(parse_qs(u.query, keep_blank_values=True))
            return

        if u.path == "/api/top":
            q = parse_qs(u.query)
            date = (q.get("date") or [datetime.date.today().strftime("%Y-%m-%d")])[0]
            dim = (q.get("dim") or ["host"])[0]
            try:
                top = int((q.get("top") or ["30"])[0])
            except ValueError:
                top = 30
            pr = (q.get("proxied") or ["all"])[0]
            proxied = True if pr == "1" else (False if pr == "0" else None)
            st = Storage(db_path)
            try:
                rows = st.query_top(date, date, dim=dim, top_n=top, proxied=proxied)
                if dim == "process" and rows:
                    paths = st.process_paths()
                    for row in rows:
                        row["paths"] = paths.get(row["key"].casefold(), [])
                summary = st.query_summary(date, date)
            finally:
                st.close()
            self._json({"rows": rows, "summary": summary})
            return

        self._json({"error": "not found"}, 404)

    def _serve_trend(self, query):
        raw_date = query.get("date", [""])[0] or datetime.date.today().isoformat()
        dim = query.get("dim", ["host"])[0]
        resolution = query.get("resolution", ["day"])[0]
        hourly = resolution in ("hour", "rolling-hour")
        try:
            if dim not in ("host", "process", "node", "policy"):
                raise ValueError
            if resolution == "rolling-hour":
                last_hour = datetime.datetime.now().replace(minute=0, second=0, microsecond=0)
                first_hour = last_hour - datetime.timedelta(hours=23)
                start, end = first_hour.date(), last_hour.date()
            else:
                end = datetime.date.fromisoformat(raw_date)
                if resolution == "hour":
                    start = end
                    first_hour = datetime.datetime.combine(end, datetime.time())
                elif resolution == "day":
                    days = int(query.get("days", ["7"])[0])
                    if days not in (7, 14, 30):
                        raise ValueError
                    start = end - datetime.timedelta(days=days - 1)
                else:
                    raise ValueError
        except (ValueError, OverflowError):
            self._json({"error": "invalid trend filters"}, 400)
            return

        date_from, date_to = start.isoformat(), end.isoformat()
        scope = query.get("proxied", ["all"])[0]
        proxied = True if scope == "1" else (False if scope == "0" else None)
        st = Storage(self.server.db_path)
        try:
            st.conn.execute("BEGIN")
            keys = [row["key"] for row in st.query_top(date_from, date_to, dim=dim, top_n=30, proxied=proxied)]
            key = query.get("key", [None])[0]
            if key is None and query.get("selection", ["auto"])[0] != "all" and keys:
                key = keys[0]
            if hourly:
                by_date = {date: st.query_hourly(date, dim, key)
                           for date in dict.fromkeys((date_from, date_to))}
            else:
                totals = st.query_daily(date_from, date_to)
                item = st.query_daily(date_from, date_to, dim, key) if key is not None else {}
        finally:
            st.close()
        if key is not None and key not in keys:
            keys.insert(0, key)
        result = {"keys": keys, "key": key}
        if hourly:
            result["hours"] = []
            for offset in range(24):
                point = first_hour + datetime.timedelta(hours=offset)
                date, hour = point.date().isoformat(), point.hour
                records = by_date[date]
                total, detail = records.get(hour, ((0, 0), (0, 0)))
                result["hours"].append({"date": date, "hour": hour, "recorded": hour in records,
                                        "total": total, "item": detail})
        else:
            result["days"] = []
            for offset in range(days):
                date = (start + datetime.timedelta(days=offset)).isoformat()
                result["days"].append({"date": date, "recorded": date in totals,
                                       "total": totals.get(date, (0, 0)), "item": item.get(date, (0, 0))})
        self._json(result)


class TraceServer(ThreadingHTTPServer):
    daemon_threads = True
    # 关闭地址复用：Windows 上 SO_REUSEADDR 会让重复实例也能绑定同一端口而不报错，
    # 关掉后第二个实例 bind 会抛 OSError，从而被识别为「已在运行」。
    allow_reuse_address = False

    def __init__(self, addr, db_path, on_shutdown=None):
        super().__init__(addr, Handler)
        self.db_path = db_path
        self.on_shutdown = on_shutdown


def create_server(cfg, on_shutdown=None):
    """创建面板服务器；若端口被占用会抛 OSError（表示已有实例在运行）。"""
    db_path = resolve_db_path(cfg)
    port = int(cfg.get("dashboard_port", 8788))
    return TraceServer(("127.0.0.1", port), db_path, on_shutdown)


def run_server(server, open_browser=False):
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"[dashboard] 面板地址：{url}")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[dashboard] 正在停止……")
    finally:
        server.server_close()


def run(argv=None):
    cfg = load_config()
    server = create_server(cfg)
    run_server(server, open_browser=False)
