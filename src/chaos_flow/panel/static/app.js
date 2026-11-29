"use strict";

/* chaos-flow 面板前端（零依赖，原生 DOM/SVG）。
 * 三视图：/flow 状态机流程图 · /quality 质量看板 · /timeline/<id> 任务时间线。
 * 用户数据一律走 textContent 渲染，XSS 面由结构保证。
 */

const state = { meta: null, summary: null, flow: null, timeline: null, localTime: false };

function el(tag, attrs) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  return node;
}

function svg(tag, attrs, text) {
  const NS = "http://www.w3.org/2000/svg";
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}

async function fetchJSON(url) {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(url + " → HTTP " + res.status);
  return res.json();
}

function fmtSeconds(sec) {
  if (sec === 0) return "0s";
  if (sec < 60) return sec + "s";
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  if (m < 60) return s ? m + "m" + s + "s" : m + "m";
  const h = Math.floor(m / 60);
  return h + "h" + (m % 60) + "m";
}

function fmtTs(ts) {
  if (!ts) return "—";
  if (!state.localTime) return String(ts);  // UTC 直显（默认）
  const d = new Date(ts);
  return d.toLocaleString();
}

/* ------------------------------------------------------------------ 启动 */
async function boot() {
  try {
    state.meta = await fetchJSON("/api/meta");
  } catch (err) {
    document.getElementById("view").appendChild(el("p", { class: "error", text: "无法加载 /api/meta：" + err.message }));
    return;
  }
  document.getElementById("meta-label").textContent = state.meta.source + " · " + state.meta.tasks.length + " 个任务";
  document.getElementById("source-label").textContent = state.meta.source;
  if (state.meta.skipped_tasks && state.meta.skipped_tasks.length) {
    // 跳过不静默：坏 task.yaml 的任务在看板顶部给出可见提示
    const banner = el("div", { class: "skip-banner" });
    banner.appendChild(el("strong", { text: "注意：" }));
    banner.appendChild(document.createTextNode(
      state.meta.skipped_tasks.map((s) => s.task_id + "（" + s.reason + "）").join("、")
        + " 不在下述统计中",
    ));
    const view0 = document.getElementById("view");
    view0.parentNode.insertBefore(banner, view0);
  }
  const select = document.getElementById("task-select");
  for (const id of state.meta.tasks) {
    select.appendChild(el("option", { value: id, text: id }));
  }
  select.addEventListener("change", onTaskChange);

  markActiveTab();
  const path = location.pathname;
  if (path === "/" ) { location.replace("/flow"); return; }
  if (path.startsWith("/quality")) return renderQuality();
  if (path.startsWith("/timeline")) {
    const m = path.match(/^\/timeline\/([A-Za-z0-9-]+)$/);
    const taskId = m ? m[1] : null;
    if (!taskId) {
      // /timeline 无任务：跳到第一个任务（首页一键到达三视图的落点）
      if (state.meta.tasks.length) { location.replace("/timeline/" + state.meta.tasks[0]); return; }
      renderEmptyTimeline();
      return;
    }
    return renderTimeline(taskId);
  }
  return renderFlow();
}

function markActiveTab() {
  const path = location.pathname;
  document.querySelectorAll(".tabs a").forEach((a) => {
    const href = a.getAttribute("href");
    a.classList.toggle("active", path === href || (href === "/timeline" && path.startsWith("/timeline")));
  });
  const timeTab = document.querySelector('.tabs a[href="/timeline"]');
  if (timeTab && path.startsWith("/timeline/")) timeTab.setAttribute("href", "/timeline/" + (location.pathname.split("/")[2] || ""));
}

function onTaskChange() {
  const taskId = document.getElementById("task-select").value;
  const path = location.pathname;
  if (path.startsWith("/timeline/")) {
    history.pushState(null, "", "/timeline/" + taskId);
    renderTimeline(taskId);
  } else if (state.flow && state.summary) {
    highlightTask(taskId);
  }
}

function renderEmptyTimeline() {
  const view = document.getElementById("view");
  view.appendChild(el("h2", { text: "任务时间线" }));
  view.appendChild(el("p", { class: "muted", text: "当前数据源没有任务。" }));
}

/* ------------------------------------------------------------- 状态机视图 */
const NODE_W = 170, NODE_H = 44;

async function renderFlow() {
  const view = document.getElementById("view");
  view.textContent = "";
  try {
    const [flow, summary] = await Promise.all([fetchJSON("/api/flow"), fetchJSON("/api/summary")]);
    state.flow = flow;
    state.summary = summary;
  } catch (err) {
    view.appendChild(el("p", { class: "error", text: "无法加载 /api/flow：" + err.message }));
    return;
  }
  view.appendChild(el("h2", { text: "状态机流程图（" + state.flow.nodes.length + " 节点 / " + state.flow.edges.length + " 边）" }));
  const holder = el("div", { class: "flow-wrap" });
  const svgRoot = svg("svg", { viewBox: "0 0 980 900", class: "flow-svg" });
  svgRoot.appendChild(defs());
  drawEdges(svgRoot);
  drawNodes(svgRoot);
  holder.appendChild(svgRoot);
  view.appendChild(holder);
  view.appendChild(el("p", {
    class: "muted",
    text: "红色边 = 产物门禁拒绝过的流转（A 形状，徽标为次数）；节点右上角红标 = 门禁检查拒绝（B 形状）。"
      + "绿框 = 任务经过的状态；蓝框 = 选中任务当前状态。点击节点或拒绝边查看原始记录。",
  }));
  if (state.meta.tasks.length) highlightTask(state.meta.tasks[0]);
}

function defs() {
  const d = svg("defs");
  for (const [id, color] of [["arrow", "#94a3b8"], ["arrow-reject", "#dc2626"]]) {
    const m = svg("marker", { id: id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
    m.appendChild(svg("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: color }));
    d.appendChild(m);
  }
  return d;
}

function centerOf(nodeId) {
  const n = state.flow.nodes.find((x) => x.id === nodeId);
  return n ? [n.x, n.y] : [0, 0];
}

function edgePath(frm, to) {
  const [fx, fy] = centerOf(frm);
  const [tx, ty] = centerOf(to);
  const hw = NODE_W / 2, hh = NODE_H / 2;
  const dx = tx - fx, dy = ty - fy;
  if (Math.abs(dx) < 5) {
    const backward = dy < 0;
    const y1 = fy + (backward ? -hh : hh);
    const y2 = ty + (backward ? hh : -hh);
    if (backward) {
      const cx = fx - 110;
      return "M " + fx + " " + y1 + " Q " + cx + " " + ((y1 + y2) / 2) + " " + fx + " " + y2;
    }
    return "M " + fx + " " + y1 + " L " + fx + " " + y2;
  }
  const sx = Math.sign(dx);
  return "M " + (fx + sx * hw) + " " + fy + " L " + (tx - sx * hw) + " " + ty;
}

function drawEdges(root) {
  const pairs = new Set(state.flow.edges.map((e) => e.from + ">" + e.to));
  for (const edge of state.flow.edges) {
    const reject = edge.reject_count > 0;
    const [fx, fy] = centerOf(edge.from);
    const [tx, ty] = centerOf(edge.to);
    const sameCol = Math.abs(tx - fx) < 5;
    const backward = sameCol && ty < fy;
    const lateral = !sameCol;
    let d;
    if (lateral) {
      const mx = (fx + tx) / 2, my = (fy + ty) / 2;
      const bulge = (ty >= fy ? -1 : 1) * (backward ? 90 : 70);
      const reverseExists = pairs.has(edge.to + ">" + edge.from);
      const off = reverseExists ? bulge : bulge * 1.6;
      d = "M " + fx + " " + fy + " Q " + mx + " " + (my + off) + " " + tx + " " + ty;
    } else {
      d = edgePath(edge.from, edge.to);
    }
    const p = svg("path", {
      d: d, fill: "none",
      stroke: reject ? "#dc2626" : "#cbd5e1",
      "stroke-width": reject ? 2.5 : 1.4,
      "marker-end": reject ? "url(#arrow-reject)" : "url(#arrow)",
      class: reject ? "edge reject" : "edge",
    });
    p.addEventListener("click", () => showEdgeDetail(edge));
    root.appendChild(p);
    if (reject) {
      const mx = lateral ? (fx + tx) / 2 : fx;
      const my = lateral ? (fy + ty) / 2 - (pairs.has(edge.to + ">" + edge.from) ? 55 : 45) : (fy + ty) / 2;
      const badge = svg("g", { class: "reject-badge" });
      badge.appendChild(svg("circle", { cx: mx, cy: my, r: 11, fill: "#dc2626" }));
      badge.appendChild(svg("text", { x: mx, y: my + 4, "text-anchor": "middle", class: "badge-text" }, String(edge.reject_count)));
      badge.addEventListener("click", () => showEdgeDetail(edge));
      root.appendChild(badge);
    }
  }
}

function drawNodes(root) {
  const stateRejects = {};
  for (const nr of state.flow.node_rejections) {
    stateRejects[nr.state] = stateRejects[nr.state] || [];
    stateRejects[nr.state].push(nr);
  }
  for (const node of state.flow.nodes) {
    const g = svg("g", { class: "node kind-" + node.kind + (node.entered_by.length ? " visited" : ""), "data-id": node.id });
    g.appendChild(svg("rect", { x: node.x - NODE_W / 2, y: node.y - NODE_H / 2, width: NODE_W, height: NODE_H, rx: 8 }));
    g.appendChild(svg("text", { x: node.x, y: node.y + 5, "text-anchor": "middle", class: "node-label" }, node.id));
    g.addEventListener("click", () => showNodeDetail(node.id));
    root.appendChild(g);
    if (stateRejects[node.id]) {
      const total = stateRejects[node.id].reduce((a, b) => a + b.count, 0);
      const badge = svg("g", { class: "node-reject-badge" });
      badge.appendChild(svg("circle", { cx: node.x + NODE_W / 2 - 4, cy: node.y - NODE_H / 2 + 4, r: 10, fill: "#b91c1c" }));
      badge.appendChild(svg("text", { x: node.x + NODE_W / 2 - 4, y: node.y - NODE_H / 2 + 8, "text-anchor": "middle", class: "badge-text" }, String(total)));
      badge.addEventListener("click", () => showNodeDetail(node.id));
      root.appendChild(badge);
    }
  }
}

function highlightTask(taskId) {
  if (!state.summary) return;
  const task = state.summary.tasks.find((t) => t.id === taskId);
  document.querySelectorAll(".node.current").forEach((n) => n.classList.remove("current"));
  showTaskCard(task);
  if (!task) return;
  const node = document.querySelector('.node[data-id="' + CSS.escape(task.status) + '"]');
  if (node) node.classList.add("current");
}

function showTaskCard(task) {
  const detail = document.getElementById("detail");
  detail.hidden = false;
  detail.textContent = "";
  detail.appendChild(el("h3", { text: "任务" }));
  if (!task) { detail.appendChild(el("p", { text: "（未选择任务）" })); return; }
  const rows = [
    ["ID", task.id], ["标题", task.title], ["状态", task.status], ["类型", task.type],
    ["风险", String(task.risk_level) + "（score " + task.risk_score + "）"],
    ["标签", task.tags.join(", ") || "—"],
    ["门禁", "通过 " + task.gate_passed + " / 拒绝 " + task.gate_failed],
    ["回退", task.has_backward_transition ? "有（见 quality 视图返工卡）" : "无"],
    ["经过状态数", String(task.stages_visited)],
    ["创建", fmtTs(task.created_at)], ["更新", fmtTs(task.updated_at)],
  ];
  detail.appendChild(kvTable(rows));
  if (task.risk_reasons && task.risk_reasons.length) {
    detail.appendChild(el("p", { class: "muted", text: "风险理由：" + task.risk_reasons.join("；") }));
  }
}

function kvTable(rows) {
  const table = el("table", { class: "kv" });
  for (const [k, v] of rows) {
    const tr = el("tr");
    tr.appendChild(el("th", { text: k }));
    tr.appendChild(el("td", { text: v }));
    table.appendChild(tr);
  }
  return table;
}

async function showEdgeDetail(edge) {
  const detail = document.getElementById("detail");
  detail.hidden = false;
  detail.textContent = "";
  detail.appendChild(el("h3", { text: edge.kind === "check" ? "门禁检查拒绝（B 形状）" : "产物门禁拒绝（A 形状）" }));
  detail.appendChild(el("p", {
    class: "muted",
    text: (edge.kind === "check" ? edge.from + " · 门禁 " + edge.gate : edge.from + " → " + edge.to)
      + " · 共 " + edge.count + " 次",
  }));
  const list = el("ul", { class: "events" });
  for (const eid of edge.event_ids) list.appendChild(el("li", { text: eid }));
  detail.appendChild(list);
  detail.appendChild(el("h4", { text: "原始记录（点击事件号可跳转时间线）" }));
  const box = el("pre", { class: "raw" });
  const events = await loadEventDetails(edge.event_ids);
  box.textContent = events.map((p) => JSON.stringify(p, null, 2)).join("\n\n---\n\n");
  detail.appendChild(box);
  const link = el("a", { class: "jump", text: "在时间线中查看 →" });
  link.setAttribute("href", "#");
  link.addEventListener("click", (ev) => { ev.preventDefault(); jumpToTimeline(edge.event_ids[0]); });
  detail.appendChild(link);
}

async function showNodeDetail(nodeId) {
  const detail = document.getElementById("detail");
  detail.hidden = false;
  detail.textContent = "";
  detail.appendChild(el("h3", { text: "状态 " + nodeId }));
  const nrs = state.flow.node_rejections.filter((n) => n.state === nodeId);
  const taskList = (state.summary ? state.summary.tasks : []).filter((t) => t.status === nodeId);
  const visited = (state.flow.nodes.find((n) => n.id === nodeId) || { entered_by: [] }).entered_by;
  detail.appendChild(el("p", { text: "经过此状态的任务：" + (visited.join(", ") || "无") }));
  detail.appendChild(el("p", { text: "当前停留在此状态的任务：" + (taskList.map((t) => t.id).join(", ") || "无") }));
  if (nrs.length) {
    detail.appendChild(el("h4", { text: "该状态的门禁检查拒绝" }));
    for (const nr of nrs) {
      detail.appendChild(el("p", { class: "muted", text: "门禁 " + nr.gate + " · 拒绝 " + nr.count + " 次 · " + nr.event_ids.join(", ") }));
    }
  }
}

async function loadEventDetails(eventIds) {
  const out = [];
  for (const taskId of state.meta.tasks) {
    try {
      const tl = await fetchJSON("/api/timeline/" + taskId);
      for (const p of tl.points) if (eventIds.includes(p.event_id)) out.push(p);
    } catch (err) { /* 时间线不可达时跳过该任务 */ }
  }
  return out;
}

function jumpToTimeline(eventId) {
  const taskId = state.meta.tasks.length ? state.meta.tasks[0] : "";
  if (!taskId) return;
  location.href = "/timeline/" + taskId + "?focus=" + encodeURIComponent(eventId);
}

/* -------------------------------------------------------------- 质量看板 */
async function renderQuality() {
  const view = document.getElementById("view");
  view.textContent = "";
  let s;
  try {
    s = await fetchJSON("/api/summary");
    state.summary = s;
  } catch (err) {
    view.appendChild(el("p", { class: "error", text: "无法加载 /api/summary：" + err.message }));
    return;
  }
  view.appendChild(el("h2", { text: "质量看板（数据源 " + s.meta.source + " · " + s.totals.tasks + " 个任务）" }));

  const grid = el("div", { class: "cards" });
  grid.appendChild(numberCard("事件总数", String(s.totals.events), "全部任务 events.jsonl（仅计入有任务卡的事件）"));
  grid.appendChild(numberCard("任务数", String(s.totals.tasks), "tasks 目录下有 task.yaml 的任务"));
  grid.appendChild(numberCard("门禁通过 / 拒绝", s.totals.gate_passed + " : " + s.totals.gate_failed,
    "gate.passed : gate.failed 事件数"));
  grid.appendChild(numberCard("无风险级别事件", String(s.totals.risk_null_events), "risk_level=null 的门禁事件，≠ R0"));
  view.appendChild(grid);

  // ---- 各阶段拒绝（分子/分母都显示）----
  const totalFailed = s.totals.gate_failed || 1;
  view.appendChild(el("h3", { text: "各阶段门禁拒绝（stage_rejections / 合计 " + s.totals.gate_failed + "）" }));
  const stageData = Object.entries(s.stage_rejections).sort((a, b) => b[1] - a[1]);
  view.appendChild(barChart(stageData.map(([k, v]) => ({ label: k, value: v, tip: v + "/" + totalFailed })), totalFailed, "#dc2626"));

  // ---- 拒绝原因三组 ----
  view.appendChild(el("h3", { text: "拒绝原因分类" }));
  const reasons = el("div", { class: "reason-grid" });
  const rr = s.rejection_reasons;
  reasons.appendChild(countTable("A 形状 · 拒绝码（事件数）", rr.codes, "gate.failed details.code 计数"));
  reasons.appendChild(countTable("A 形状 · violation 条数", rr.violation_kinds,
    "逐条 violation 计数（" + Object.values(rr.violation_kinds).reduce((a, b) => a + b, 0) + " 条，分布在 " + (rr.codes.artifact_missing || 0) + " 次事件）"));
  reasons.appendChild(countTable("B 形状 · 失败检查项", rr.failed_checks, "checks[].passed=false 计数"));
  view.appendChild(reasons);

  // ---- 风险分布 ----
  view.appendChild(el("h3", { text: "风险等级分布" }));
  const risk = el("div", { class: "cards" });
  const tl = s.risk_distribution.task_levels;
  const ev = s.risk_distribution.event_levels;
  risk.appendChild(numberCard("任务级风险", Object.entries(tl).map(([k, v]) => k + ":" + v).join(" · ") || "—", "task.yaml risk.level"));
  const evParts = Object.entries(ev).map(([k, v]) => k + ":" + v);
  risk.appendChild(numberCard("事件级风险", evParts.join(" · "), 'risk_level=null 单列（无风险级别 ≠ R0）'));
  risk.appendChild(numberCard("null 事件占比", (ev.null || 0) + "/" + s.totals.events, "全部门禁执行事件的风险记录缺失"));
  view.appendChild(risk);

  // ---- 阶段停留 ----
  const nTasks = Math.max(1, s.totals.tasks);
  view.appendChild(el("h3", { text: "各阶段停留（任务求和；" + (s.totals.tasks > 1 ? "每任务平均 / 求和" : "单任务") + "）" }));
  const stayRows = Object.entries(s.stage_stay.per_stage_total)
    .filter(([, v]) => v > 0)
    .sort((a, b) => b[1] - a[1]);
  view.appendChild(barChart(
    stayRows.map(([k, v]) => ({ label: k, value: v, tip: fmtSeconds(v) + (s.totals.tasks > 1 ? "（均 " + fmtSeconds(Math.round(v / nTasks)) + "）" : "") })),
    Math.max(...stayRows.map(([, v]) => v), 1),
    "#2563eb"
  ));

  // ---- 返工 ----
  view.appendChild(el("h3", { text: "返工指标" }));
  const reworkCard = el("div", { class: "cards" });
  reworkCard.appendChild(numberCard("review_cycles", String(s.rework.review_cycles), "REVIEWING→IMPLEMENTING 循环次数（task.yaml execution）"));
  reworkCard.appendChild(numberCard("implementation_retries", String(s.rework.implementation_retries), ""));
  reworkCard.appendChild(numberCard("test_retries", String(s.rework.test_retries), ""));
  const bw = (s.rework.backward_transitions || []).map((b) => b.from + "→" + b.to + " ×" + b.count).join(" · ");
  reworkCard.appendChild(numberCard("回退边（事件口径）", bw || "无", "与 review_cycles 交叉核对"));
  view.appendChild(reworkCard);

  // ---- 任务类型分布 ----
  view.appendChild(el("h3", { text: "任务类型分布" }));
  const typeCount = {};
  for (const t of s.tasks) typeCount[t.type] = (typeCount[t.type] || 0) + 1;
  view.appendChild(barChart(
    Object.entries(typeCount).map(([k, v]) => ({ label: k, value: v, tip: v + " 个" })),
    Math.max(...Object.values(typeCount), 1),
    "#0d9488"
  ));

  view.appendChild(el("p", { class: "muted", text: "指标口径：全局 = 各任务之和（孤儿事件不计入）；停留单位为秒；时间显示 UTC。" }));
}

function numberCard(label, value, note) {
  const card = el("div", { class: "num-card" });
  card.appendChild(el("div", { class: "num-label", text: label }));
  card.appendChild(el("div", { class: "num-value", text: value }));
  if (note) card.appendChild(el("div", { class: "num-note", text: note }));
  return card;
}

function countTable(title, counts, note) {
  const box = el("div", { class: "count-box" });
  box.appendChild(el("h4", { text: title }));
  if (note) box.appendChild(el("p", { class: "muted", text: note }));
  const table = el("table", { class: "kv" });
  for (const [k, v] of Object.entries(counts).sort((a, b) => b[1] - a[1])) {
    const tr = el("tr");
    tr.appendChild(el("th", { text: k }));
    tr.appendChild(el("td", { text: String(v) }));
    table.appendChild(tr);
  }
  if (!Object.keys(counts).length) {
    const tr = el("tr");
    tr.appendChild(el("th", { text: "（无）" }));
    tr.appendChild(el("td", { text: "0" }));
    table.appendChild(tr);
  }
  box.appendChild(table);
  return box;
}

function barChart(items, maxVal, color) {
  const wrap = el("div", { class: "bars" });
  for (const it of items) {
    const row = el("div", { class: "bar-row" });
    row.appendChild(el("span", { class: "bar-label", text: it.label }));
    const track = el("div", { class: "bar-track", title: it.tip });
    const w = Math.max(2, Math.round((it.value / maxVal) * 100));
    track.appendChild(el("div", { class: "bar-fill", text: "" }));
    track.firstChild.style.width = w + "%";
    track.firstChild.style.background = color;
    row.appendChild(track);
    row.appendChild(el("span", { class: "bar-value", text: it.tip || String(it.value) }));
    wrap.appendChild(row);
  }
  if (!items.length) wrap.appendChild(el("p", { class: "muted", text: "（无数据）" }));
  return wrap;
}

/* --------------------------------------------------------------- 时间线 */
async function renderTimeline(taskId, opts) {
  const skipFocus = !!(opts && opts.skipFocus);
  const view = document.getElementById("view");
  view.textContent = "";
  document.getElementById("task-select").value = taskId;
  let tl;
  try {
    tl = await fetchJSON("/api/timeline/" + encodeURIComponent(taskId));
    state.timeline = tl;
  } catch (err) {
    view.appendChild(el("p", { class: "error", text: "无法加载时间线（" + taskId + "）：" + err.message }));
    return;
  }

  // 页眉：数据源 + UTC/本地切换
  const head = el("div", { class: "tl-head" });
  head.appendChild(el("h2", { text: "任务时间线 · " + taskId }));
  const tags = el("span", { class: "tl-tag", text: "数据源：" + (tl.data_source === "history" ? "task.yaml history（events.jsonl 缺失降级）" : "events.jsonl") });
  head.appendChild(tags);
  const tzBtn = el("button", { class: "tz-toggle", text: state.localTime ? "显示 UTC" : "显示本地时间" });
  tzBtn.addEventListener("click", () => {
    state.localTime = !state.localTime;
    const params = new URLSearchParams(location.search);
    const focus = params.get("focus");
    history.replaceState(null, "", location.pathname + (focus ? "?focus=" + encodeURIComponent(focus) : "") + (state.localTime ? "#local" : ""));
    renderTimeline(taskId);
  });
  head.appendChild(tzBtn);
  view.appendChild(head);
  if (tl.task) {
    view.appendChild(el("p", {
      class: "muted",
      text: tl.task.title + " · " + tl.task.type + " · " + tl.task.risk_level + "（score " + tl.task.risk_score + "） · 门禁 "
        + tl.task.gate_passed + " 通过 / " + tl.task.gate_failed + " 拒绝 · 总停留 " + fmtSeconds(tl.stay.total_seconds),
    }));
  }

  // 泳道说明（泳道名在网格左列固定，null → 门禁泳道）
  view.appendChild(el("p", {
    class: "muted",
    text: "泳道：每个 agent 一条纵向泳道（null 事件归「门禁」泳道）；点击泳道名折叠/展开该列，"
      + "点击有事件的格子展开该时刻全簇事件；◆ 决策点 = 带说明的回退性推进。",
  }));

  // 纵向泳道网格：行 = 时间步，列 = 泳道；左侧固定时间列
  view.appendChild(el("h3", { text: "时间轴（同秒成簇，格内标记可点击展开）" }));
  const axis = el("div", { class: "axis" });
  const clusters = clusterByTs(tl.points);
  const params = new URLSearchParams(location.search);
  const focusId = params.get("focus");
  const grid = renderSwimGrid(tl, clusters);
  axis.appendChild(grid);
  const expand = el("div", { class: "tl-expand", id: "tl-expand" });
  axis.appendChild(expand);
  view.appendChild(axis);
  if (focusId && !skipFocus) {
    requestAnimationFrame(() => focusSwimEvent(clusters, focusId));
  }

  // 停留带状图
  view.appendChild(el("h3", { text: "阶段停留（stay.segments，秒）" }));
  view.appendChild(stayBelt(tl));

  // 报告原文
  if (tl.report_markdown) {
    const details = el("details", { class: "report" });
    const summary = el("summary", { text: "最终报告原文（" + taskId + ".report.md）" });
    details.appendChild(summary);
    const pre = el("pre", { class: "raw" });
    pre.textContent = tl.report_markdown;
    details.appendChild(pre);
    view.appendChild(details);
  }
}

/* ------------------------------------------------------- 纵向泳道时间轴 */
function clusterByTs(points) {
  const byTs = new Map();
  for (const p of points) {
    if (!byTs.has(p.ts)) byTs.set(p.ts, []);
    byTs.get(p.ts).push(p);
  }
  return Array.from(byTs.entries())
    .sort((a, b) => (a[0] < b[0] ? -1 : 1))
    .map(([ts, pts]) => ({ ts, points: pts, ids: pts.map((p) => p.event_id) }));
}

function lanesOf(tl) {
  return tl.lanes.map((l) => (l.agent === null || l.agent === undefined ? null : l.agent));
}

const LANE_COLLAPSED = new Set();

function pointLaneKey(p) {
  return p.agent === null || p.agent === undefined ? null : p.agent;
}

function renderSwimGrid(tl, clusters) {
  const laneKeys = lanesOf(tl);
  const grid = el("div", { class: "swim-grid" });
  grid.style.gridTemplateColumns = "128px repeat(" + laneKeys.length + ", minmax(64px, 1fr))";
  // 首行：角标 + 泳道名（可折叠）
  const corner = el("div", { class: "swim-corner", text: "时间（点击泳道名折叠）" });
  grid.appendChild(corner);
  for (const key of laneKeys) {
    const head = el("button", { class: "swim-head" + (LANE_COLLAPSED.has(key) ? " collapsed" : "") });
    head.appendChild(el("span", { class: "swim-name", text: key === null ? "门禁" : key }));
    head.appendChild(el("span", { class: "swim-count", text: String(countLaneEvents(tl, key)) }));
    head.addEventListener("click", () => {
      if (LANE_COLLAPSED.has(key)) LANE_COLLAPSED.delete(key);
      else LANE_COLLAPSED.add(key);
      renderTimeline(currentTaskId());
    });
    grid.appendChild(head);
  }
  // 时间行：每行 = 一个时间步；格子 = (时间步, 泳道)
  for (const cluster of clusters) {
    const tsCell = el("div", { class: "swim-ts", text: fmtTs(cluster.ts) });
    grid.appendChild(tsCell);
    for (const key of laneKeys) {
      const pts = cluster.points.filter((p) => pointLaneKey(p) === key);
      const collapsed = LANE_COLLAPSED.has(key);
      const cell = el("div", { class: "swim-cell" + (pts.length ? " has-events" : "") + (collapsed ? " lane-collapsed" : "") });
      if (!collapsed) {
        for (const p of pts) {
          const style = POINT_STYLE[p.kind] || POINT_STYLE.other;
          const mark = el("button", {
            class: "swim-mark " + style.cls + (isDecision(p) ? " pt-decision" : ""),
            text: isDecision(p) ? "◆" : style.mark,
            title: pointTitle(p),
          });
          mark.addEventListener("click", () => expandClusterInto(cluster));
          cell.appendChild(mark);
        }
      } else if (pts.length) {
        cell.appendChild(el("span", { class: "swim-dots", text: "···" }));
      }
      grid.appendChild(cell);
    }
  }
  return grid;
}

function countLaneEvents(tl, key) {
  return tl.points.filter((p) => pointLaneKey(p) === key).length;
}

function isDecision(p) {
  // 决策点：带说明的推进（reason 非空，如「修 high 项与 medium 项」）
  return p.kind === "transition" && !!p.reason;
}

function currentTaskId() {
  const m = location.pathname.match(/^\/timeline\/([A-Za-z0-9-]+)$/);
  return m ? m[1] : (state.meta && state.meta.tasks[0]) || "";
}

function expandClusterInto(cluster) {
  const expand = document.getElementById("tl-expand");
  if (!expand) return;
  expand.textContent = "";
  const head = el("div", { class: "cluster-head open static" });
  head.appendChild(el("span", { class: "cluster-ts", text: fmtTs(cluster.ts) }));
  head.appendChild(el("span", { class: "cluster-count", text: cluster.points.length + " 事件" }));
  expand.appendChild(head);
  const body = el("div", { class: "cluster-body visible" });
  for (const p of cluster.points) {
    body.appendChild(eventRow(p));
  }
  expand.appendChild(body);
  expand.classList.add("open");
  expand.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function focusSwimEvent(clusters, focusId) {
  const cluster = clusters.find((c) => c.ids.includes(focusId));
  if (!cluster) return;
  // 目标事件所在泳道若被折叠：先展开再重渲染一次（skipFocus 防递归），然后定位
  const target = cluster.points.find((p) => p.event_id === focusId);
  const key = target ? pointLaneKey(target) : null;
  if (key !== null && LANE_COLLAPSED.has(key)) {
    LANE_COLLAPSED.delete(key);
    renderTimeline(currentTaskId(), { skipFocus: true }).then(() => locateFocus(focusId, cluster));
    return;
  }
  locateFocus(focusId, cluster);
}

function locateFocus(focusId, cluster) {
  let node = document.querySelector('[data-event-id="' + CSS.escape(focusId) + '"]');
  if (!node) {
    // 簇还在格子里未展开：先展开该秒整簇再定位
    expandClusterInto(cluster);
    node = document.querySelector('[data-event-id="' + CSS.escape(focusId) + '"]');
  }
  if (node) {
    node.classList.add("focused");
    node.scrollIntoView({ block: "center" });
  }
}

const POINT_STYLE = {
  created: { mark: "●", cls: "pt-created", label: "创建" },
  risk_assessed: { mark: "◆", cls: "pt-risk", label: "风险评估" },
  transition: { mark: "→", cls: "pt-transition", label: "阶段推进" },
  gate_failed: { mark: "✖", cls: "pt-fail", label: "门禁拒绝" },
  gate_passed: { mark: "✔", cls: "pt-pass", label: "门禁通过" },
  completed: { mark: "★", cls: "pt-done", label: "完成" },
  other: { mark: "·", cls: "pt-other", label: "其他" },
};

function pointTitle(p) {
  const style = POINT_STYLE[p.kind] || POINT_STYLE.other;
  let text = style.label + " · " + p.event_id;
  if (p.kind === "transition") text += " · " + p.from + " → " + p.to + (p.reason ? " · " + p.reason : "");
  if (p.kind === "gate_failed") {
    if (p.edge_kind === "artifact") text += " · " + p.from + " → " + p.to + " · " + (p.code || "");
    else text += " · 门禁 " + p.gate + "（检查拒绝）";
  }
  if (p.kind === "gate_passed") text += " · " + p.gate + " @ " + p.stage;
  if (p.agent) text += " · agent=" + p.agent;
  return text;
}

function eventRow(p) {
  const style = POINT_STYLE[p.kind] || POINT_STYLE.other;
  const row = el("div", { class: "event-row " + style.cls });
  row.setAttribute("data-event-id", p.event_id);
  row.appendChild(el("span", { class: "event-mark", text: style.mark }));
  const main = el("div", { class: "event-main" });
  const title = el("div", { class: "event-title" });
  title.appendChild(el("strong", { text: style.label + " · " + p.event_id }));
  if (p.agent) title.appendChild(el("span", { class: "event-agent", text: "agent=" + p.agent }));
  else title.appendChild(el("span", { class: "event-agent", text: "门禁" }));
  main.appendChild(title);
  const body = el("div", { class: "event-detail" });
  body.appendChild(el("div", { class: "muted", text: fmtTs(p.ts) + " · " + describePoint(p) }));
  if (p.kind === "gate_failed") {
    if (p.violations && p.violations.length) {
      const ul = el("ul", { class: "events" });
      for (const v of p.violations) {
        ul.appendChild(el("li", { text: "[" + v.kind + "] " + v.artifact + "：" + v.detail }));
      }
      body.appendChild(ul);
    }
    if (p.checks && p.checks.length) {
      const ul = el("ul", { class: "events" });
      for (const c of p.checks) {
        ul.appendChild(el("li", { text: (c.passed ? "✔ " : "✖ ") + c.name + "：" + c.detail + (c.advisory ? "（报告项）" : "") }));
      }
      body.appendChild(ul);
    }
  }
  main.appendChild(body);
  row.appendChild(main);
  return row;
}

function describePoint(p) {
  switch (p.kind) {
    case "created": return "创建任务 @ " + (p.stage || "") + " · 风险 " + (p.risk_level || "—");
    case "risk_assessed": {
      const d = p.details || {};
      return "score=" + String(d.score) + (Array.isArray(d.reasons) && d.reasons.length ? " · " + d.reasons.join("；") : "");
    }
    case "transition": return p.from + " → " + p.to + (p.reason ? " · " + p.reason : "");
    case "gate_failed":
      if (p.edge_kind === "artifact") return p.from + " → " + p.to + " 拒绝（" + (p.code || "") + "）" + (p.reasons && p.reasons.length ? "：" + p.reasons.join("；") : "");
      return "门禁 " + p.gate + " @ " + p.state + "：检查未全部通过";
    case "gate_passed": return "门禁 " + p.gate + " @ " + p.stage + " 通过";
    case "completed": return "任务完成（history " + String(p.history_len) + " 条）";
    default: return "事件类型 " + (p.event_type || "未知");
  }
}

function stayBelt(tl) {
  const wrap = el("div", { class: "belt-wrap" });
  const total = Math.max(1, tl.stay.total_seconds);
  const belt = el("div", { class: "belt" });
  for (const seg of tl.stay.segments) {
    const piece = el("div", { class: "belt-seg", title: seg.state + " " + fmtSeconds(seg.total_seconds) + "（" + seg.entries + " 次进入：" + seg.parts_seconds.map(fmtSeconds).join(" + ") + "）" });
    piece.style.flexGrow = String(Math.max(seg.total_seconds, 0.0001));
    wrap.dataset.state = seg.state;
    belt.appendChild(piece);
  }
  wrap.appendChild(belt);
  const legend = el("div", { class: "belt-legend" });
  for (const seg of tl.stay.segments) {
    legend.appendChild(el("span", {
      class: "belt-key",
      text: seg.state + " " + fmtSeconds(seg.total_seconds) + "（" + seg.entries + " 段：" + seg.parts_seconds.map(fmtSeconds).join(" + ") + "）",
    }));
  }
  wrap.appendChild(legend);
  return wrap;
}

boot();
