"""本地网页面板：http.server 提供单页 HTML + JSON 接口，提供区间统计和数据保留设置。

可独立运行（python run.py dashboard），也可由 app 模式调用（带停止回调）。
"""

import datetime
import json
import sqlite3
import sys
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from .config import load_config, resolve_db_path
from .storage import Storage
from . import retention, upgrade, __version__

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
  .wrap { padding:18px 24px; max-width:1240px; margin:0 auto; }
  .controls { display:flex; flex-wrap:wrap; gap:14px; align-items:center;
              background:var(--card); border:1px solid var(--line); border-radius:10px;
              padding:14px 16px; margin-bottom:16px; }
  .controls label { color:var(--mut); margin-right:6px; }
  :root { color-scheme:dark; }
  .period { display:flex; gap:12px; flex-wrap:wrap; align-items:center; width:100%; }
  .period label { display:flex; align-items:center; gap:5px; margin:0; }
  #apply { background:var(--accent); color:#07111d; padding:7px 18px; border:none;
           border-radius:6px; cursor:pointer; font-weight:600; }
  #range-status { width:100%; color:#ffbd72; }
  #range-status:empty { display:none; }
  select, input[type=date], input[type=number] {
    background:#0d1117; color:var(--fg); border:1px solid var(--line);
    border-radius:6px; padding:6px 8px; font-size:14px; }
  .seg { display:inline-flex; border:1px solid var(--line); border-radius:6px; overflow:hidden; }
  .seg button { background:#0d1117; color:var(--mut); border:0; padding:6px 12px;
                cursor:pointer; font-size:14px; }
  .seg button.active { background:var(--accent); color:#001; font-weight:600; }
  .summary { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:10px; margin:12px 0; }
  .summary div, .trends { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; }
  .summary div { font-size:13px; color:var(--mut); }
  .summary b { display:block; font:600 clamp(16px,2vw,24px) "Segoe UI",sans-serif; color:var(--fg); margin-top:6px; }
  .summary div:first-child { background:#162942; border-color:#305282; }
  .summary div:nth-child(2) b { color:var(--accent); }
  .summary div:nth-child(3) b { color:var(--direct); }
  .trends { margin-bottom:20px; }
  h2 { font-size:16px; }
  #plot,#result { overflow-x:auto; }
  #coverage { color:var(--mut); margin-top:10px; font-size:12px; }
  #quick { flex-wrap:wrap; }
  @media(max-width:800px) {
    .summary { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .summary div:first-child { grid-column:span 2; }
    .wrap { padding:12px; }
    .seg button { padding-inline:8px; }
  }
  .trend-toolbar { display:flex; align-items:center; justify-content:space-between;
                                   flex-wrap:wrap; gap:8px 12px; }
  .trend-toolbar h2 { margin:0 auto 0 0; }
  #trend-key { width:min(17em, 52vw); min-width:0; text-overflow:ellipsis; }
  .trend-legend { display:flex; gap:12px; color:var(--mut); font-size:12px; }
  .trend-legend span::before { content:""; display:inline-block; width:8px; height:8px;
                               border-radius:2px; margin-right:5px; background:var(--series); }
  .trend-proxy { --series:var(--bar); }
  .trend-direct { --series:var(--direct); }
  .trend-readout { margin:6px 0 12px; min-height:1.4em; color:var(--mut); font-size:12px;
                    font-variant-numeric:tabular-nums; }
  .trend-plot { display:grid; grid-template-columns:max-content minmax(0,1fr); gap:6px 8px; }
  .trend-axis { display:flex; flex-direction:column; justify-content:space-between;
                 text-align:right; color:var(--mut); font-size:11px; font-variant-numeric:tabular-nums; }
  .trend-bars { position:relative; display:grid; grid-template-columns:repeat(var(--days), minmax(0,1fr));
                gap:0; height:212px; border-block:1px solid var(--line); }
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
  .storage { margin-bottom:14px; color:var(--mut); font-size:13px; }
  .storage summary { cursor:pointer; width:fit-content; padding:6px 0; }
  .storage summary strong { color:var(--fg); margin-right:12px; }
  .storage summary span { color:var(--accent); }
  .storage form { margin-top:8px; padding:14px; background:var(--card);
                  border:1px solid var(--line); border-radius:10px; }
  .storage input { width:92px; margin:0 5px; }
  .storage p { margin:8px 0; line-height:1.6; }
  .storage button { padding:7px 14px; font-weight:600; border:0; border-radius:6px;
                    background:var(--accent); color:#07111d; cursor:pointer; }
  .storage button:disabled { opacity:.5; }
  #storage-message { display:inline-block; margin-left:10px; color:var(--fg); }
  header, .versions { flex-wrap:wrap; gap:10px; }
  .versions { display:flex; align-items:center; font-size:13px; color:var(--mut); }
  .versions button { font:inherit; color:var(--accent); background:var(--card);
                     border:1px solid var(--line); padding:7px 12px; border-radius:6px; cursor:pointer; }
  .versions button:hover { border-color:var(--accent); }
  .versions button:disabled { opacity:.55; cursor:default; }
  #upgrade:enabled { background:var(--accent); color:#07111d; }
  #update-message { color:var(--mut); font-size:13px; margin:0 0 10px; }
  #update-message:empty { display:none; }
</style>
</head>
<body>
<header>
  <h1>ProxyTrace <small>代理流量都去了哪些网站</small></h1>
  <div class="versions">
    <span id="version">v__VERSION__</span>
    <button id="check-update">检查更新</button>
    <button id="upgrade" disabled title="便携版检查到新版本后可升级">立即升级</button>
    <a href="https://github.com/__REPO__/releases/latest" target="_blank" rel="noopener" style="color:var(--accent)">发布说明</a>
  </div>
  <button class="stopbtn" id="stop">⏻ 停止采集并退出</button>
</header>
<div class="wrap">
  <div id="update-message" role="status"></div>
  <details class="storage">
    <summary>数据占用 <strong id="size">读取中…</strong> <span id="keep">保留设置</span></summary>
    <form id="storage-form">
      <div id="size-detail"></div>
      <p><label>保留最近 <input type="number" id="days" min="0" max="36500" required disabled>天</label>（含今天，0 为永久保留）</p>
      <p id="cleanup-note"></p>
      <p>清理后数据库会复用空闲空间，文件大小可能暂时不变。</p>
      <button id="save-days" disabled>保存设置</button><span id="storage-message" role="status"></span>
    </form>
  </details>
  <div class="controls">
    <div class="period">
      <div class="seg" id="quick">
        <button data-range="today" id="today">今日</button><button data-range="yesterday">昨日</button>
        <button data-range="24">近 24 小时</button><button data-range="7">近 7 天</button>
        <button data-range="30">近 30 天</button>
      </div>
      <label>从 <input type="date" id="date"><select id="from-hour" aria-label="开始小时"></select></label>
      <label>至 <input type="date" id="end"><select id="to-hour" aria-label="结束小时"></select></label>
      <button id="apply">查询</button>
    </div>
    <div id="range-status" role="status"></div>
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

  <div class="trend-toolbar">
    <h2 id="period-title">区间汇总</h2>
    <label><span id="scope-label">域名</span> <select id="trend-key" aria-label="统计对象"><option value="">全部</option></select></label>
  </div>
  <div class="summary" id="summary"></div>
  <section class="trends">
    <div class="trend-toolbar">
      <h2>流量趋势</h2>
      <div class="trend-legend">
        <span class="trend-proxy" id="legend-proxy">代理</span>
        <span class="trend-direct" id="legend-direct">直连</span>
      </div>
      <div class="seg" id="resolution"><button data-v="hour" class="active">按小时</button><button data-v="day">按天</button></div>
      <div class="seg" id="view"><button data-v="line" class="active">折线</button><button data-v="bars">柱状</button></div>
    </div>
    <p class="trend-readout" id="readout"></p>
    <div id="plot"></div>
    <div id="coverage"></div>
  </section>
  <h2>流量明细</h2>
  <div id="result"></div>
</div>
<div class="overlay" id="overlay">已停止采集，程序已退出。<br>可以关闭此页面了。</div>

<script>
const $ = (s) => document.querySelector(s);
const dimNames = {host:"域名", process:"软件", node:"节点", policy:"策略组"};
let dim = "host", proxied = "all";
let requestId = 0, resolution = "hour", view = "line", preset = "today";
const trendObservers = new WeakMap();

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

const pad = n => String(n).padStart(2, "0");
const localDate = d => d.toLocaleDateString("sv");
for (let h = 0; h < 24; h++) {
  $("#from-hour").add(new Option(pad(h)+":00:00", pad(h)));
  $("#to-hour").add(new Option(pad(h)+":59:59", pad(h)));
}

function setPeriod(name) {
  preset = name;
  const now = new Date(), first = new Date(now), last = new Date(now);
  if (name === "yesterday") {
    first.setDate(first.getDate()-1);
    last.setDate(last.getDate()-1);
  } else if (name === "24") {
    first.setHours(first.getHours()-23);
  } else if (name === "7" || name === "30") {
    first.setDate(first.getDate()-Number(name)+1);
  }
  $("#date").value = localDate(first);
  $("#end").value = localDate(last);
  $("#from-hour").value = name === "24" ? pad(first.getHours()) : "00";
  $("#to-hour").value = name === "24" ? pad(last.getHours()) : "23";
  highlightPeriod();
}

function highlightPeriod() {
  for (const b of document.querySelectorAll("#quick button"))
    b.classList.toggle("active", b.dataset.range === preset);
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
        ctx.arc(x, y, values.length > 100 ? 1 : 2.5, 0, 2 * Math.PI);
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
  const hourly = resolution === "hour";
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
  const count = Math.min(values.length, chart.clientWidth < 600 ? 3 : 7);
  const ticks = Array.from({length:count}, (_,i) => Math.round(i*(values.length-1)/Math.max(1,count-1)));
  const tickLabels = ticks.map(i => {
    const point = values[i];
    const edge = i === 0 || i === values.length - 1;
    return hourly && (edge || values[0].date !== values.at(-1).date) ? `${point.date.slice(5)} ${point.time}` : point.time;
  });
  clearTrend(chart);
  chart.innerHTML = `<div class="trend-plot" style="min-width:${values.length * 5}px">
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

async function loadDashboard() {
  const id = ++requestId;
  const start = $("#date").value + "T" + $("#from-hour").value;
  const end = $("#end").value + "T" + $("#to-hour").value;
  const top = $("#top").value;
  const status = $("#range-status");
  clearTrend($("#plot"));
  for (const selector of ["#summary","#result","#readout","#coverage","#period-title"])
    $(selector).replaceChildren();
  if (!$("#date").value || !$("#end").value || start > end ||
      Date.parse($("#end").value)-Date.parse($("#date").value) >= 90*86400000) {
    status.textContent = "请按先后顺序选择起止时间，最多查询 90 个自然日。";
    return;
  }
  if (!top || !$("#top").checkValidity()) {
    status.textContent = "显示数量请填写 5 到 500 之间的整数。";
    return;
  }
  const params = new URLSearchParams({start,end,dim,proxied,top,resolution});
  const selected = readFilter(`trend-selection.${dim}`) || "";
  if (selected.startsWith("key:")) params.set("key", selected.slice(4));
  status.textContent = "正在查询…";
  try {
    const response = await fetch(`/api/range?${params}`);
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (id !== requestId) return;
    saveFilter("period", JSON.stringify({start,end,preset}));
    saveFilter("top",top);
    $("#scope-label").textContent = dimNames[dim];
    const picker = $("#trend-key");
    picker.replaceChildren(new Option("全部",""), ...data.keys.map(k => new Option(k || "（空）","key:"+k)));
    picker.value = selected;
    $("#period-title").textContent = `${start.replace("T"," ")}:00:00 — ${end.replace("T"," ")}:59:59`;
    $("#legend-proxy").hidden = proxied === "0";
    $("#legend-direct").hidden = proxied === "1";
    render(data);
    renderTrend($("#plot"), $("#readout"), data.points, "total", view === "bars" ? "day-bars" : resolution+"-line");
    const missing = data.points.filter(p => !p.recorded).length;
    $("#coverage").textContent = `共 ${data.points.length} 个${resolution==="hour"?"小时":"自然日"} · 按本机时间统计，包含起止小时` +
      (missing ? ` · ${missing} 个时段暂无采集记录，折线留空` : "");
    if (data.unplotted > 0)
      $("#coverage").textContent += ` · 另有 ${fmt(data.unplotted)} 仅有日汇总，已计入区间总量，无法分配到小时`;
    status.textContent = "";
  } catch {
    if (id === requestId) status.textContent = "区间查询失败，请检查采集服务后重新查询。";
  }
}

function render(j) {
  const s = j.summary;
  const total = s.upload+s.download;
  const metrics = [["区间总流量",total],["代理 · "+pct(s.proxied_bytes,total),s.proxied_bytes],
                   ["直连 · "+pct(s.direct_bytes,total),s.direct_bytes],["↓ 下载",s.download],["↑ 上传",s.upload]];
  $("#summary").innerHTML = metrics.map(([name,n]) => `<div>${name}<b>${fmt(n)}</b></div>`).join("");

  const rows = j.rows || [];
  if (!rows.length) {
    $("#result").innerHTML = `<div class="empty">所选区间和筛选条件下暂无数据。<br>请确认采集程序正在运行，并稍候产生流量后刷新。</div>`;
    return;
  }
  const max = total || 1;
  const dimName = dimNames[dim];
  let html = `<table><thead><tr>
      <th class="rank">#</th><th>${dimName}</th><th class="barcell">流量占比</th>
      <th class="num">下行</th><th class="num">上行</th><th class="num">合计</th>
      <th>出口/类型</th></tr></thead><tbody>`;
  rows.forEach((r, i) => {
    const w = r.total / max * 100;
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
      <td class="barcell"><div class="bar" title="${pct(r.total,total)}" style="width:${w}%"></div></td>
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
bindSeg("resolution", v => resolution = v);
bindSeg("view", v => view = v);
$("#top").value = readFilter("top") || "30";
$("#top").onchange = loadDashboard;
for (const input of document.querySelectorAll(".period input,.period select")) {
  input.onchange = () => {
    preset = "custom";
    highlightPeriod();
    loadDashboard();
  };
}
for (const b of document.querySelectorAll("#quick button")) {
  b.onclick = () => {
    setPeriod(b.dataset.range);
    const unit = ["7","30"].includes(preset) ? "day" : "hour";
    $(`#resolution button[data-v="${unit}"]`).click();
  };
}
$("#apply").onclick = () => {
  if (preset !== "custom") setPeriod(preset);
  loadDashboard();
};
$("#trend-key").onchange = event => {
  saveFilter(`trend-selection.${dim}`, event.target.value);
  loadDashboard();
};
const daysInput = $("#days"), saveDays = $("#save-days"), message = $("#storage-message");
function retentionDate(days) {
  if (!days) return null;
  const date = new Date();
  date.setDate(date.getDate() - days + 1);
  return localDate(date);
}

function showCutoff() {
  const valid = daysInput.validity.valid;
  const before = valid && retentionDate(daysInput.valueAsNumber);
  $("#cleanup-note").textContent = !valid ? "请输入 0 到 36500 之间的整数。" : before
    ? `保存后立即清理 ${before} 之前的流量记录，以后在启动采集和每天跨日时自动清理。`
    : "永久保留，停止自动清理历史流量。";
  saveDays.disabled = !valid;
}

async function refreshStorage(reset = false) {
  try {
    const response = await fetch("/api/storage", {cache:"no-store"});
    if (!response.ok) throw new Error();
    const {sizes, days} = await response.json();
    $("#size").textContent = fmt(sizes.db + sizes.wal + sizes.shm);
    $("#size-detail").textContent = `主库 ${fmt(sizes.db)} · 写入日志 ${fmt(sizes.wal)} · 共享内存文件 ${fmt(sizes.shm)}`;
    $("#keep").textContent = (days ? `保留 ${days} 天` : "永久保留") + " · 设置";
    if (reset || daysInput.disabled) {
      daysInput.disabled = false;
      daysInput.value = days;
      showCutoff();
    }
  } catch {
    $("#size").textContent = "读取失败";
  }
}

daysInput.oninput = () => {
  message.textContent = "";
  showCutoff();
};
$("#storage-form").onsubmit = async event => {
  event.preventDefault();
  const days = daysInput.valueAsNumber, cutoff = retentionDate(days);
  if (cutoff && !confirm(`保留最近 ${days} 天（含今天）。将永久删除 ${cutoff} 之前的流量记录，无法撤销。确认保存并清理？`)) return;
  saveDays.disabled = daysInput.disabled = true;
  message.textContent = "正在保存…";
  try {
    const response = await fetch("/api/retention", {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({days,cutoff})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    message.textContent = cutoff ? "已保存并清理过期记录" : "已保存";
    loadDashboard();
  } catch (error) {
    message.textContent = error.message;
  } finally {
    daysInput.disabled = false;
    showCutoff();
    await refreshStorage(true);
  }
};
refreshStorage(true);
setInterval(() => { if (!document.hidden) refreshStorage(); }, 30000);

const checkButton = $("#check-update"), installButton = $("#upgrade"), updateNote = $("#update-message");
async function updateRequest(action, body = {}) {
  const response = await fetch("/api/update/" + action, {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}
checkButton.onclick = async () => {
  checkButton.disabled = true;
  installButton.disabled = true;
  installButton.textContent = "立即升级";
  updateNote.textContent = "正在检查 GitHub Releases…";
  try {
    const info = await updateRequest("check");
    updateNote.textContent = `GitHub 最新正式版 ${info.tag}。` +
      (info.available ? "发现新版本。" : "当前已是最新或更高版本。") +
      (info.portable ? "" : " 当前为源码版，请通过 Git 更新。");
    if (info.token) {
      installButton.disabled = false;
      installButton.title = "备份并安装新版本";
      installButton.textContent = "升级到 " + info.tag;
      installButton.onclick = () => installRelease(info);
    }
  } catch (err) {
    updateNote.textContent = err.message;
  } finally {
    checkButton.disabled = false;
  }
};
async function installRelease(info) {
  if (!confirm(`确认升级到 ${info.tag}？下载校验通过后会暂停采集，备份配置、数据库和程序到 backups 目录，随后重启。已有的保留策略会继续生效。`)) return;
  checkButton.disabled = installButton.disabled = $("#stop").disabled = true;
  updateNote.textContent = "正在准备升级…";
  try {
    await updateRequest("install", {token:info.token});
    updateNote.textContent = "请查看升级窗口进度。面板将短暂断开，重启后自动刷新。";
    const deadline = Date.now() + 300000;
    const timer = setInterval(async () => {
      if (Date.now() > deadline) {
        clearInterval(timer);
        updateNote.textContent = "正在等待服务恢复，请查看升级窗口后刷新。";
        resetUpdate();
        return;
      }
      try {
        const res = await fetch("/api/version", {cache:"no-store"});
        const state = await res.json();
        if (state.version !== "__VERSION__") {
          clearInterval(timer);
          location.reload();
        } else if (!state.busy) {
          clearInterval(timer);
          updateNote.textContent = "升级未完成，请查看升级窗口。";
          resetUpdate();
        }
      } catch {}
    }, 2500);
  } catch (err) {
    updateNote.textContent = err.message;
    resetUpdate();
  }
}
function resetUpdate() {
  installButton.disabled = true;
  installButton.textContent = "立即升级";
  checkButton.disabled = $("#stop").disabled = false;
}

$("#stop").addEventListener("click", async () => {
  if (!confirm("确定要停止采集并退出程序吗？\n停止后将不再记录流量，网页也会失效。")) return;
  try { await fetch("/api/shutdown"); } catch (e) {}
  $("#overlay").style.display = "flex";
});

let savedPeriod;
try { savedPeriod = JSON.parse(readFilter("period")); } catch {}
if (savedPeriod?.preset === "custom") {
  preset = "custom";
  [$("#date").value, $("#from-hour").value] = savedPeriod.start.split("T");
  [$("#end").value, $("#to-hour").value] = savedPeriod.end.split("T");
} else if (!savedPeriod && readFilter("date") && readFilter("date") !== localDate(new Date())) {
  setPeriod("today");
  $("#date").value = $("#end").value = readFilter("date");
  preset = "custom";
  highlightPeriod();
} else setPeriod(savedPeriod?.preset || "today");
loadDashboard();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # 静默，避免刷屏

    def _send(self, body: bytes, ctype):
        self.send_response(200)
        self.send_header("X-Frame-Options", "DENY")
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

    def do_POST(self):
        if self.path not in ("/api/retention", "/api/update/check", "/api/update/install"):
            self._json({"error": "not found"}, 404)
            return
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if (self.headers.get("Origin") not in (origin, origin.replace("127.0.0.1", "localhost"))
                or self.headers.get_content_type() != "application/json"):
            self._json({"error": "仅允许本机面板操作"}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 512:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if self.path.startswith("/api/update/"):
                self._update(data)
                return
            retention.update(self.server.db_path, data["days"], data["cutoff"])
        except (ValueError, TypeError, KeyError):
            self._json({"error": "请检查保留天数及配置文件，刷新后重试。"}, 400)
            return
        except sqlite3.Error:
            self._json({"error": "设置已保存，清理失败，请稍后重新保存。"}, 503)
            return
        except OSError:
            self._json({"error": "请检查配置和数据目录的读写权限。"}, 500)
            return
        self._json({"ok": True})

    def _update(self, data):
        server = self.server
        if not server.update_lock.acquire(blocking=False):
            self._json({"error": "正在处理更新，请稍后再试。"}, 409)
            return
        try:
            if server.updating():
                self._json({"error": "升级正在进行中。"}, 409)
                return
            if self.path == "/api/update/check":
                tag, _, digest = upgrade.latest(include_current=True)
                portable = bool(getattr(sys, "frozen", False) and server.on_shutdown)
                token = secrets.token_hex(24) if portable and digest else None
                server.pending = (token, tag, digest) if token else None
                self._json(dict(tag=tag, available=bool(digest), portable=portable, token=token))
                return
            if not server.pending or not isinstance(data, dict) or data.get("token") != server.pending[0]:
                self._json({"error": "请先重新检查版本。"}, 409)
                return
            _, tag, digest = server.pending
            server.pending = None
            server.helper = upgrade.launch_worker(tag, digest)
            self._json({"ok": True})
        except (KeyError, TypeError, ValueError, OSError, RuntimeError, AttributeError) as exc:
            if self.path == "/api/update/check":
                code = getattr(exc, "code", None)
                detail = f"HTTP {code}" if code else "请检查网络连接及发布包信息"
                self._json({"error": f"检查 GitHub 版本失败，{detail}。"}, 502)
            else:
                self._json({"error": "升级助手启动失败，请检查备份目录权限和可用空间。"}, 502)
        finally:
            server.update_lock.release()

    def do_GET(self):
        u = urlparse(self.path)
        db_path = self.server.db_path

        if u.path in ("/", "/index.html"):
            self._send(PAGE.replace("__VERSION__", __version__).replace("__REPO__", upgrade.REPO).encode("utf-8"), "text/html; charset=utf-8")
            return

        if u.path == "/api/version":
            state = dict(version=__version__, busy=self.server.updating())
            if self.server.on_shutdown and not getattr(sys, "frozen", False):
                state["source_pid"] = os.getpid()
            self._json(state)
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

        if u.path == "/api/storage":
            try:
                self._json(retention.usage(db_path))
            except (ValueError, OSError):
                self._json({"error": "读取存储设置失败"}, 500)
            return

        if u.path == "/api/dates":
            st = Storage(db_path)
            try:
                self._json({"dates": st.available_dates()})
            finally:
                st.close()
            return

        if u.path == "/api/range":
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            try:
                start, end = (datetime.datetime.strptime(q[k], "%Y-%m-%dT%H") for k in ("start", "end"))
                resolution = q.get("resolution", "hour")
                dim = q.get("dim", "host")
                scope = {"all": None, "1": True, "0": False}[q.get("proxied", "all")]
                limit = int(q.get("top", "30"))
                if resolution not in ("hour", "day") or not 1 <= limit <= 500:
                    raise ValueError
                st = Storage(db_path)
                try:
                    st.conn.execute("BEGIN")
                    result = st.query_range(start, end, resolution == "hour", dim, q.get("key"), scope, limit)
                    if dim == "process":
                        paths = st.process_paths()
                        for row in result["rows"]:
                            row["paths"] = paths.get(row["key"].casefold(), [])
                finally:
                    st.close()
            except (KeyError, ValueError):
                self._json({"error": "invalid range"}, 400)
                return
            self._json(result)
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
        self.update_lock = threading.Lock()
        self.pending = None
        self.helper = None

    def updating(self):
        return self.helper is not None and self.helper.poll() is None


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
