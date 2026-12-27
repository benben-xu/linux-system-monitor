/* ============ 系统监控平台 前端逻辑 ============ */
"use strict";

const API = {
  system: "/api/system",
  metrics: "/api/metrics",
  processes: "/api/processes",
  security: "/api/security",
  compare: "/api/compare",
};
const MAX_POINTS = 60;               // 历史曲线保留 60 个采样点（约 2 分钟）
const POLL_MS = 2000;

/* ---------------- Chart.js 全局配置（像素档案主题） ---------------- */
Chart.defaults.color = "#696d5e";
Chart.defaults.borderColor = "#55594d";
Chart.defaults.font.family = '"Microsoft YaHei",sans-serif';
Chart.defaults.plugins.legend.labels.boxWidth = 14;
const baseOpts = (yTitle, max) => ({
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
  interaction: { mode: "index", intersect: false },
  scales: {
    x: { ticks: { maxTicksLimit: 8 }, grid: { display: false } },
    y: {
      min: 0, max: max || undefined,
      title: { display: !!yTitle, text: yTitle },
      ticks: { maxTicksLimit: 6 },
    },
  },
  plugins: { legend: { position: "top" } },
});
const mkLine = (ctx, labels, datasets, opts) =>
  new Chart(ctx, { type: "line", data: { labels, datasets }, options: opts });

/* ---------------- 状态 ---------------- */
const state = {
  cpu: { labels: [], total: [], top: [] },
  mem: { labels: [], mem: [], swap: [] },
  net: { labels: [], recv: [], sent: [] },
  sys: null,
  procSort: "cpu",
  charts: {},
};

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
const $ = (sel) => document.querySelector(sel);
const fmtTime = (t) => t || new Date().toTimeString().slice(0, 8);

/* ================= Tab 切换 ================= */
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $("#" + btn.dataset.tab).classList.add("active");
    onTabShow(btn.dataset.tab);
  });
});
const shownOnce = {};
function onTabShow(tab) {
  if (tab === "compare" && !shownOnce.compare) { shownOnce.compare = true; loadCompare(); }
  if (tab === "security" && !shownOnce.security) { shownOnce.security = true; loadSecurity(); }
  if (tab === "processes") loadProcesses();
}

/* URL hash 深链接：/#compare、/#security、/#processes 可直接打开对应页签 */
function activateFromHash() {
  const target = (location.hash || "").replace("#", "");
  const btn = document.querySelector(`.tab[data-tab="${CSS.escape(target)}"]`);
  if (btn) btn.click();
}
window.addEventListener("hashchange", activateFromHash);

/* ================= 系统信息（一次） ================= */
async function loadSystem() {
  try {
    const r = await fetch(API.system);
    const { data } = await r.json();
    state.sys = data;
    const badges = [
      ["主机", data.hostname],
      ["系统", data.os],
      ["架构", data.arch],
      ["CPU", `${data.cpu_model} × ${data.cpu_cores_logical}核`],
      ["内存", `${data.total_mem_gb} GB`],
      ["开机于", data.boot_time],
      ["已运行", data.uptime],
    ];
    $("#sysBadges").innerHTML = badges
      .map(([k, v]) => `<span class="badge">${k}: <b>${esc(v)}</b></span>`)
      .join("");
    $("#footPlatform").textContent = `当前平台: ${data.platform} / Python ${data.python}`;
  } catch (e) {
    $("#sysBadges").innerHTML = `<span class="badge" style="color:#9c5446">后端连接失败: ${esc(e)}</span>`;
  }
}

/* ================= 实时指标轮询 ================= */
function initCharts() {
  state.charts.cpu = mkLine($("#chartCpu").getContext("2d"),
    state.cpu.labels,
    [
      { label: "CPU 总使用率 %", data: state.cpu.total, borderColor: "#466a87", backgroundColor: "rgba(70,106,135,.15)", fill: true, tension: .3, pointRadius: 0 },
      { label: "最忙核心 %", data: state.cpu.top, borderColor: "#fb8b35", tension: .3, pointRadius: 0 },
    ],
    baseOpts("百分比", 100));

  state.charts.mem = mkLine($("#chartMem").getContext("2d"),
    state.mem.labels,
    [
      { label: "内存使用率 %", data: state.mem.mem, borderColor: "#58754e", backgroundColor: "rgba(88,117,78,.15)", fill: true, tension: .3, pointRadius: 0 },
      { label: "Swap 使用率 %", data: state.mem.swap, borderColor: "#b69257", tension: .3, pointRadius: 0 },
    ],
    baseOpts("百分比", 100));

  state.charts.net = mkLine($("#chartNet").getContext("2d"),
    state.net.labels,
    [
      { label: "下载 KB/s", data: state.net.recv, borderColor: "#466a87", backgroundColor: "rgba(70,106,135,.15)", fill: true, tension: .3, pointRadius: 0 },
      { label: "上传 KB/s", data: state.net.sent, borderColor: "#9c5446", tension: .3, pointRadius: 0 },
    ],
    baseOpts("KB/s"));

  state.charts.disk = new Chart($("#chartDisk").getContext("2d"), {
    type: "bar",
    data: { labels: [], datasets: [{ label: "分区使用率 %", data: [], backgroundColor: "#466a87", borderRadius: 0 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false, scales: { y: { min: 0, max: 100 } }, plugins: { legend: { display: false } } },
  });

  state.charts.score = new Chart($("#chartScore").getContext("2d"), {
    type: "doughnut",
    data: { labels: ["得分", "扣分"], datasets: [{ data: [0, 100], backgroundColor: ["#58754e", "#d5d6b8"], borderWidth: 0 }] },
    options: { cutout: "72%", plugins: { legend: { display: false }, tooltip: { enabled: false } } },
  });

  state.charts.secDist = new Chart($("#chartSecDist").getContext("2d"), {
    type: "doughnut",
    data: {
      labels: ["通过", "警告", "风险", "提示"],
      datasets: [{ data: [0, 0, 0, 0], backgroundColor: ["#58754e", "#b69257", "#9c5446", "#466a87"], borderWidth: 0 }],
    },
    options: { plugins: { legend: { position: "bottom" } } },
  });

  state.charts.procCpu = new Chart($("#chartProcCpu").getContext("2d"), {
    type: "bar",
    data: { labels: [], datasets: [{ label: "CPU %", data: [], backgroundColor: "#466a87", borderRadius: 0 }] },
    options: { indexAxis: "y", responsive: true, animation: false, plugins: { legend: { display: false } }, scales: { x: { max: 100 } } },
  });
  state.charts.procMem = new Chart($("#chartProcMem").getContext("2d"), {
    type: "bar",
    data: { labels: [], datasets: [{ label: "内存 %", data: [], backgroundColor: "#fb8b35", borderRadius: 0 }] },
    options: { indexAxis: "y", responsive: true, animation: false, plugins: { legend: { display: false } } },
  });
}

function push(arr, v) { arr.push(v); if (arr.length > MAX_POINTS) arr.shift(); }

async function pollMetrics() {
  let d;
  try {
    const r = await fetch(API.metrics);
    d = (await r.json()).data;
  } catch { return; }

  const t = fmtTime(d.cpu.time);
  // ---- CPU ----
  push(state.cpu.labels, t);
  push(state.cpu.total, d.cpu.percent);
  const topCore = Math.max(...d.cpu.per_core, 0);
  push(state.cpu.top, Math.round(topCore * 10) / 10);
  state.charts.cpu.update("none");

  // ---- 内存 ----
  push(state.mem.labels, t);
  push(state.mem.mem, d.memory.percent);
  push(state.mem.swap, d.memory.swap_percent);
  state.charts.mem.update("none");

  // ---- 网络 ----
  push(state.net.labels, t);
  push(state.net.recv, d.network.recv_rate_kbs);
  push(state.net.sent, d.network.sent_rate_kbs);
  state.charts.net.update("none");

  // ---- KPI 卡片 ----
  setKpi("#kpiCpu", d.cpu.percent + "%", d.cpu.percent);
  setKpi("#kpiMem", d.memory.percent + "%", d.memory.percent);
  const worst = d.disk.partitions.reduce((m, p) => Math.max(m, p.percent), 0);
  setKpi("#kpiDisk", (worst ? worst : 0) + "%", worst);
  $("#kpiNet .kpi-value").textContent = `${d.network.recv_rate_kbs} / ${d.network.sent_rate_kbs} KB/s`;
  $("#kpiConn").textContent = `连接: 总 ${d.network.connections_total} · 活动 ${d.network.connections_established} · 监听 ${d.network.connections_listen}`;

  // ---- 磁盘 ----
  const dc = state.charts.disk;
  dc.data.labels = d.disk.partitions.map((p) => p.mount);
  dc.data.datasets[0].data = d.disk.partitions.map((p) => p.percent);
  dc.update("none");
  if (d.disk.io && d.disk.io.read_mb !== undefined) {
    $("#diskIo").innerHTML =
      `累计读 <b>${d.disk.io.read_mb} MB</b>（${d.disk.io.read_count} 次） · 累计写 <b>${d.disk.io.write_mb} MB</b>（${d.disk.io.write_count} 次）` +
      (d.disk.io.busy_time !== undefined ? ` · 忙碌时间 ${d.disk.io.busy_time} ms` : "");
  }

  // ---- CPU 附加信息 ----
  const busiestIdx = d.cpu.per_core.indexOf(topCore);
  $("#cpuExtra").innerHTML = [
    ["负载 1m / 5m / 15m", `${d.cpu.load_avg["1m"]} / ${d.cpu.load_avg["5m"]} / ${d.cpu.load_avg["15m"]}`],
    ["负载(归一化)", d.cpu.load_avg.percent + "%"],
    ["CPU 频率", d.cpu.freq_mhz ? d.cpu.freq_mhz + " MHz" : "-"],
    ["上下文切换", d.cpu.ctx_switches.toLocaleString()],
    ["中断次数", d.cpu.interrupts.toLocaleString()],
    ["最忙核心", `#${busiestIdx >= 0 ? busiestIdx : "-"}（${Math.round(topCore * 10) / 10}%）`],
  ].map(([l, v]) => `<div class="item"><div class="v">${v}</div><div class="l">${l}</div></div>`).join("");
}

function setKpi(sel, text, percent) {
  const el = $(sel);
  el.querySelector(".kpi-value").textContent = text;
  const bar = el.querySelector(".bar i");
  bar.style.width = Math.min(100, percent) + "%";
  bar.style.background = percent >= 85 ? "var(--red)" : percent >= 60 ? "linear-gradient(90deg,var(--yellow),var(--red))" : "linear-gradient(90deg,var(--green),var(--cyan))";
}

/* ================= 进程分析 ================= */
async function loadProcesses() {
  let d;
  try {
    const r = await fetch(`${API.processes}?sort=${state.procSort}&limit=15`);
    d = (await r.json()).data;
  } catch { return; }
  $("#procTotal").textContent = `系统共 ${d.total} 个进程`;
  const tb = $("#procTable tbody");
  tb.innerHTML = d.list.map((p) => `
    <tr>
      <td class="num">${p.pid}</td><td>${esc(p.name)}</td><td>${esc(p.user)}</td>
      <td class="num" style="color:${p.cpu > 50 ? "#9c5446" : p.cpu > 20 ? "#b69257" : "#58754e"}">${p.cpu}</td>
      <td class="num">${p.mem}</td>
      <td><span class="tag ${p.status === "running" ? "ok" : "info"}">${esc(p.status)}</span></td>
    </tr>`).join("");

  const names = d.list.map((p) => `${p.name}(${p.pid})`).reverse();
  state.charts.procCpu.data.labels = names;
  state.charts.procCpu.data.datasets[0].data = d.list.map((p) => p.cpu).reverse();
  state.charts.procCpu.update("none");
  state.charts.procMem.data.labels = names;
  state.charts.procMem.data.datasets[0].data = d.list.map((p) => p.mem).reverse();
  state.charts.procMem.update("none");
}

document.querySelectorAll(".btn.sort").forEach((b) => {
  b.addEventListener("click", () => {
    document.querySelectorAll(".btn.sort").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.procSort = b.dataset.sort;
    loadProcesses();
  });
});

/* ================= 对比分析 ================= */
async function loadCompare() {
  const btn = $("#btnCompare");
  btn.disabled = true; btn.textContent = "采样中（约 3 秒）...";
  try {
    const r = await fetch(API.compare);
    const { data } = await r.json();
    renderCompare(data);
  } catch (e) {
    $("#cmpAvail").innerHTML = `<span style="color:#9c5446">对比采样失败: ${esc(e)}</span>`;
  }
  btn.disabled = false; btn.textContent = "立即采样对比";
}

function renderCompare(d) {
  const av = d.availability;
  const tagOf = (ok) => ok ? '<span class="tag ok">可用</span>' : '<span class="tag risk">不可用</span>';
  const isLinux = d.platform === "Linux";
  $("#cmpAvail").innerHTML =
    `当前平台 <b>${esc(d.platform)}</b> ｜ psutil ${tagOf(true)}　` +
    (isLinux
      ? `vmstat ${tagOf(av.vmstat)}　iostat ${tagOf(av.iostat)}`
      : `vmstat/iostat ${tagOf(false)}（Linux 专属）　typeperf ${tagOf(av.typeperf)}（Windows 替代方案）`) +
    (av.hints || []).map((h) => `<div class="hint" style="margin-top:6px">💡 ${esc(h)}</div>`).join("");

  // ---- 对比柱状图 ----
  const c = state.charts.compare;
  if (c) c.destroy();
  state.charts.compare = new Chart($("#chartCompare").getContext("2d"), {
    type: "bar",
    data: {
      labels: d.charts.labels,
      datasets: [
        { label: "监控工具 (vmstat/iostat/typeperf)", data: d.charts.tool, backgroundColor: "#466a87", borderRadius: 0 },
        { label: "psutil", data: d.charts.psutil.map((v) => (v < 0 ? null : v)), backgroundColor: "#fb8b35", borderRadius: 0 },
      ],
    },
    options: { responsive: true, animation: false, scales: { y: { title: { display: true, text: "%" } } } },
  });

  // ---- 表格 ----
  $("#cmpTable tbody").innerHTML = d.pairs.map((p) => `
    <tr>
      <td>${esc(p.item)}</td>
      <td class="num">${p.tool} ${p.unit}</td>
      <td class="num">${p.psutil < 0 ? "—" : p.psutil + " " + p.unit}</td>
      <td class="num">${p.psutil < 0 ? "—" : p.diff}</td>
      <td class="hint" style="max-width:260px">${esc(p.note)}</td>
    </tr>`).join("");

  // ---- 原始数据 ----
  if (isLinux) {
    if (d.vmstat.available && d.vmstat.rows.length) {
      const head = "r  b  swpd  free  buff  cache  si  so  bi  bo  in  cs  us  sy  id  wa";
      $("#vmstatRaw").textContent = head + "\n" + d.vmstat.rows
        .map((r) => [r.r, r.b, r.swpd, r.free, r.buff, r.cache, r.si, r.so, r.bi, r.bo].join("  ") + "  …  " + [r.us, r.sy, r.id, r.wa].join("  "))
        .join("\n");
    } else {
      $("#vmstatRaw").textContent = "vmstat 不可用: " + (d.vmstat.error || "");
    }
    if (d.iostat.available && d.iostat.devices.length) {
      $("#iostatRaw").textContent = "device    r/s    w/s    rkB/s   wkB/s   %util\n" + d.iostat.devices
        .map((x) => `${x.device.padEnd(9)} ${x.r_s.toFixed(1).padEnd(6)} ${x.w_s.toFixed(1).padEnd(6)} ${x.rkB_s.toFixed(1).padEnd(7)} ${x.wkB_s.toFixed(1).padEnd(7)} ${x.util.toFixed(1)}`)
        .join("\n");
    } else {
      $("#iostatRaw").textContent = "iostat 不可用: " + (d.iostat.error || "");
    }
  } else {
    $("#vmstatRaw").textContent = "vmstat 为 Linux 工具，Windows 平台不可用。\n本项目在 Windows 上自动改用 typeperf（Windows 性能计数器）完成等价对比分析，见上方图表。";
    $("#iostatRaw").textContent = d.typeperf.available && d.typeperf.samples.length
      ? `typeperf "\\Processor(_Total)\\% Processor Time" 采样结果:\n` + d.typeperf.samples.map((v, i) => `样本${i + 1}: ${v.toFixed(3)} %`).join("\n")
      : "typeperf 不可用: " + (d.typeperf.error || "");
  }

  // ---- 结论 ----
  $("#cmpAnalysis").innerHTML = d.analysis.filter(Boolean).map((a) => `<li>${esc(a)}</li>`).join("");
}
$("#btnCompare").addEventListener("click", loadCompare);

/* ================= 安全检测 ================= */
async function loadSecurity() {
  let d;
  try {
    const r = await fetch(API.security);
    d = (await r.json()).data;
  } catch (e) {
    $("#secList").innerHTML = `<div class="sec-item"><span class="tag risk">失败</span><div>${esc(e)}</div></div>`;
    return;
  }
  // 评分环
  const score = d.score;
  state.charts.score.data.datasets[0].data = [score, 100 - score];
  state.charts.score.data.datasets[0].backgroundColor[0] =
    score >= 80 ? "#58754e" : score >= 60 ? "#b69257" : "#9c5446";
  state.charts.score.update("none");
  $("#scoreNum").textContent = score;
  $("#scoreNum").style.color = score >= 80 ? "#58754e" : score >= 60 ? "#b69257" : "#9c5446";
  $("#scoreLevel").textContent = `安全状况: ${d.level}`;
  $("#scoreCounts").innerHTML =
    `✅ 通过 ${d.counts.ok} ｜ ⚠️ 警告 ${d.counts.warn} ｜ ❌ 风险 ${d.counts.risk} ｜ ℹ️ 提示 ${d.counts.info}`;

  state.charts.secDist.data.datasets[0].data = [d.counts.ok, d.counts.warn, d.counts.risk, d.counts.info];
  state.charts.secDist.update("none");

  // 明细
  const lvName = { ok: "通过", warn: "警告", risk: "风险", info: "提示" };
  $("#secList").innerHTML = d.checks.map((c) => `
    <div class="sec-item">
      <span class="tag ${esc(c.level)}">${lvName[c.level]}</span>
      <div>
        <div class="name">${esc(c.name)}</div>
        <div class="detail">${esc(c.detail)}</div>
        ${c.suggestion ? `<div class="sugg">💡 ${esc(c.suggestion)}</div>` : ""}
      </div>
    </div>`).join("");
}
$("#btnSec").addEventListener("click", loadSecurity);

/* ================= 时钟与启动 ================= */
setInterval(() => {
  $("#clock").textContent = new Date().toLocaleString("zh-CN", { hour12: false });
}, 1000);

(function init() {
  loadSystem();
  initCharts();
  pollMetrics();
  setInterval(pollMetrics, POLL_MS);
  setInterval(() => {
    if ($("#processes").classList.contains("active")) loadProcesses();
  }, 3000);
  activateFromHash();
})();
