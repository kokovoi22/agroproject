const GROUP_NAMES = { low: "Низкая", mid: "Средняя", high: "Высокая" };
const GROUP_RANGES = { low: "< 33 кг", mid: "33–34 кг", high: "≥ 34 кг" };
const GROUP_COLORS = { low: "#5d7f9e", mid: "#c8812d", high: "#2e6b4e" };
const COLOR_BASE = "#a7ada8";
const COLOR_OPT = "#2e6b4e";
const groupLabel = (g) => `${GROUP_NAMES[g]} (${GROUP_RANGES[g]})`;

let state = null;
let result = null;
const charts = {};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function rub(x, digits = 0) {
  return Number(x).toLocaleString("ru-RU", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + " ₽";
}

function num(x, digits = 1) {
  return Number(x).toLocaleString("ru-RU", { maximumFractionDigits: digits });
}

function toast(text, isError = false) {
  const t = $("#toast");
  t.textContent = text;
  t.className = "toast" + (isError ? " error" : "");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), 4000);
}

async function api(url, options = {}) {
  const res = await fetch(url, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(body.detail?.message || "Ошибка сервера");
    err.report = body.detail?.report;
    throw err;
  }
  return body;
}

if (window.Chart) {
  Chart.defaults.font.family = '"Segoe UI", system-ui, sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = "#6c706a";
  Chart.defaults.borderColor = "#ebe9e3";
}

function makeChart(id, config) {
  if (!window.Chart) return;
  if (charts[id]) charts[id].destroy();
  config.options = {
    responsive: true,
    maintainAspectRatio: false,
    animation: { duration: 250 },
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { position: "bottom", align: "start", labels: { boxWidth: 10, boxHeight: 10, padding: 14 } },
      tooltip: { backgroundColor: "#1f2722", padding: 9, cornerRadius: 4, boxPadding: 4 },
    },
    scales: config.type === "bar" && config.options?.indexAxis !== "y"
      ? { x: { grid: { display: false } }, y: { beginAtZero: true } } : undefined,
    ...config.options,
  };
  charts[id] = new Chart(document.getElementById(id), config);
}

const bar = (label, data, color) => ({ label, data, backgroundColor: color, borderRadius: 3, maxBarThickness: 38 });

function route() {
  const hash = location.hash.slice(1) || "dashboard";
  const [page, param] = hash.split("/");
  $$(".page").forEach((p) => p.classList.add("hidden"));
  $$(".sidebar nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === (page === "group" ? "dashboard" : page)));

  if (page === "group" && param) {
    $("#page-group").classList.remove("hidden");
    renderGroup(param);
  } else {
    ($("#page-" + page) || $("#page-dashboard")).classList.remove("hidden");
    if (page === "history") renderHistory();
  }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

async function loadState() {
  state = await api("/api/state");
  result = state.result;
  renderFeeds();
  renderHerd();
  renderSide();
  renderDashboard();
  route();
}

async function calculate(silent = false) {
  const buttons = $$(".calc-btn");
  buttons.forEach((b) => { b.disabled = true; b.dataset.text = b.textContent; b.textContent = "Считаю…"; });
  try {
    result = await api("/api/calculate", { method: "POST" });
    state.history = result.history;
    renderDashboard();
    renderSide();
    route();
    if (!silent) toast(`Готово. Экономия ${num(result.summary.saving_pct, 2)}%, ${rub(result.summary.saving_day)} в сутки`);
  } catch (e) {
    toast(e.message, true);
  } finally {
    buttons.forEach((b) => { b.disabled = false; b.textContent = b.dataset.text; });
  }
}
$$(".calc-btn").forEach((b) => (b.onclick = () => calculate()));

function renderSide() {
  const c = state.cows;
  $("#sideInfo").innerHTML = `
    <div>Стадо: <b>${c ? c.herd + " гол." : "не загружено"}</b></div>
    ${c && c.period ? `<div>Данные за <b>${c.period}</b></div>` : ""}
    <div>Расчёт: <b>${result ? result.calculated_at.slice(0, 16) : "не выполнен"}</b></div>`;
}

const ALERT_TAGS = { danger: "Критично", warning: "Внимание", info: "Заметка", ok: "Норма" };

function alertHtml(a) {
  const link = a.group ? `<a href="#group/${a.group}">открыть группу</a>` : "";
  return `<div class="alert ${a.level}"><span class="tag">${ALERT_TAGS[a.level]}</span><span>${esc(a.text)}</span>${link}</div>`;
}

function groupStatus(code) {
  const levels = result.alerts.filter((a) => a.group === code).map((a) => a.level);
  if (levels.includes("danger")) return ["danger", "проблема"];
  if (levels.includes("warning")) return ["warning", "внимание"];
  return ["ok", "в норме"];
}

function renderDashboard() {
  $("#dashEmpty").classList.toggle("hidden", !!result);
  $("#dashBody").classList.toggle("hidden", !result);
  $("#page-dashboard .page-head .calc-btn").classList.toggle("hidden", !result);
  if (!result) {
    const missing = state.missing || [];
    $("#calcInfo").textContent = state.cows ? `Стадо: ${state.cows.herd} гол.` : "";
    $("#dashEmptyText").innerHTML = missing.length
      ? `Чтобы посчитать рационы, загрузите: <b>${missing.join(", ")}</b>.<br>
         Стадо загружается на странице <a href="#data">«Стадо»</a>, остальное в разделе <a href="#feeds">«Корма и нормы»</a>.`
      : "Все данные загружены, расчёт ещё не выполнялся.";
    $("#dashCalcBtn").classList.toggle("hidden", missing.length > 0);
    return;
  }
  const s = result.summary;
  $("#calcInfo").textContent = `Расчёт от ${result.calculated_at.slice(0, 16)} · период ${s.days} дн.`
    + (state.cows.period ? ` · данные стада за ${state.cows.period}` : "");

  $("#alerts").innerHTML = result.alerts.length
    ? result.alerts.map(alertHtml).join("")
    : alertHtml({ level: "ok", text: "Рационы найдены для всех групп, нормы питательности соблюдены." });

  const avgMilk = result.groups.reduce((acc, g) => acc + g.avg_milk * g.count, 0) / Math.max(s.herd, 1);
  const kpis = [
    { label: "Поголовье", value: `${s.herd}`, sub: result.groups.map((g) => g.count).join(" / ") + " по группам" },
    { label: "Средний удой", value: num(avgMilk, 1) + " кг", sub: "на голову в сутки" },
    { label: `Затраты за ${s.days} дн., было`, value: rub(s.base_period), sub: rub(s.base_day) + " в сутки" },
    { label: `Затраты за ${s.days} дн., стало`, value: rub(s.opt_period), sub: rub(s.opt_day) + " в сутки" },
    { label: "Экономия", value: rub(s.saving_period), sub: `${num(s.saving_pct, 2)}% · ${rub(s.saving_year)} в год`, cls: s.saving_day >= 0 ? "good" : "bad" },
    { label: "Корма на 1 кг молока", value: rub(s.cost_per_kg_milk_opt, 2), sub: "было " + rub(s.cost_per_kg_milk_base, 2) },
  ];
  $("#kpis").innerHTML = kpis.map((k) => `
    <div class="kpi ${k.cls || ""}"><div class="label">${k.label}</div>
    <div class="value">${k.value}</div><div class="sub">${k.sub}</div></div>`).join("");

  $("#groupTable").innerHTML = `<thead><tr><th>Группа</th><th>Коров</th><th>Удой, кг</th><th>Рацион было, ₽/гол.</th>
      <th>Стало, ₽/гол.</th><th>Экономия</th><th>Статус</th></tr></thead><tbody>` +
    result.groups.map((g) => {
      const [cls, text] = groupStatus(g.group);
      return `<tr data-group="${g.group}">
        <td><span class="group-dot" style="background:${GROUP_COLORS[g.group]}"></span>${groupLabel(g.group)}</td>
        <td>${g.count}</td><td>${num(g.avg_milk, 2)}</td><td>${num(g.base.cost, 2)}</td>
        <td>${g.opt ? num(g.opt.cost, 2) : "нет решения"}</td><td>${num(g.saving_pct, 2)}%</td>
        <td><span class="status ${cls}">${text}</span></td></tr>`;
    }).join("") + "</tbody>";
  $$("#groupTable tbody tr").forEach((tr) => (tr.onclick = () => (location.hash = "group/" + tr.dataset.group)));

  const labels = result.groups.map((g) => GROUP_NAMES[g.group]);
  makeChart("chartCost", {
    type: "bar",
    data: { labels, datasets: [
      bar("Исходный рацион", result.groups.map((g) => g.base_total_day), COLOR_BASE),
      bar("Оптимальный", result.groups.map((g) => g.opt_total_day), COLOR_OPT),
    ] },
    options: { onClick: (_, els) => els.length && (location.hash = "group/" + result.groups[els[0].index].group) },
  });
  makeChart("chartPerKg", {
    type: "bar",
    data: { labels, datasets: [
      bar("Было", result.groups.map((g) => g.cost_per_kg_milk_base), COLOR_BASE),
      bar("Стало", result.groups.map((g) => g.cost_per_kg_milk_opt), COLOR_OPT),
    ] },
  });

  const dyn = state.cows.dynamics;
  $("#milkBox").classList.toggle("hidden", !dyn.length);
  $("#milkEmpty").classList.toggle("hidden", dyn.length > 0);
  if (dyn.length) {
    makeChart("chartMilk", {
      type: "line",
      data: {
        labels: dyn.map((r) => r.date),
        datasets: ["low", "mid", "high"].map((g) => ({
          label: GROUP_NAMES[g], data: dyn.map((r) => r[g]), borderColor: GROUP_COLORS[g],
          backgroundColor: GROUP_COLORS[g], borderWidth: 2, pointRadius: 3, tension: 0.25,
        })),
      },
    });
  }
  historyChart("chartHistory");
}

function historyChart(id) {
  const h = state.history || [];
  makeChart(id, {
    type: "line",
    data: {
      labels: h.map((r) => r.at.slice(5, 16)),
      datasets: [
        { label: "Исходный рацион", data: h.map((r) => r.base_day), borderColor: COLOR_BASE, backgroundColor: COLOR_BASE, borderWidth: 2, pointRadius: 3 },
        { label: "Оптимальный", data: h.map((r) => r.opt_day), borderColor: COLOR_OPT, backgroundColor: COLOR_OPT, borderWidth: 2, pointRadius: 3 },
      ],
    },
  });
}

async function renderGroup(code) {
  if (!result) { location.hash = "dashboard"; return; }
  const g = result.groups.find((x) => x.group === code);
  if (!g) { location.hash = "dashboard"; return; }

  $("#groupCrumb").textContent = GROUP_NAMES[code];
  $("#groupTitle").textContent = `${GROUP_NAMES[code]} продуктивность, ${GROUP_RANGES[code]}`;
  $("#groupSub").textContent = `${g.count} коров · удой ${num(g.avg_milk, 2)} кг · жир ${num(g.avg_fat, 2)}% · белок ${num(g.avg_protein, 2)}%`;
  $("#groupAlerts").innerHTML = result.alerts.filter((a) => a.group === code).map((a) => alertHtml({ ...a, group: null })).join("");

  const days = result.summary.days;
  $("#groupKpis").innerHTML = [
    ["Рацион, было", rub(g.base.cost, 2), "на голову в сутки"],
    ["Рацион, стало", g.opt ? rub(g.opt.cost, 2) : "нет решения", "на голову в сутки"],
    [`Группа за ${days} дн., было`, rub(g.base_total_day * days), ""],
    [`Группа за ${days} дн., стало`, rub(g.opt_total_day * days), ""],
    ["Экономия", rub((g.base_total_day - g.opt_total_day) * days), num(g.saving_pct, 2) + "%"],
    ["Корма на 1 кг молока", rub(g.cost_per_kg_milk_opt, 2), "было " + rub(g.cost_per_kg_milk_base, 2)],
  ].map(([l, v, s]) => `<div class="kpi"><div class="label">${l}</div><div class="value">${v}</div><div class="sub">${s}</div></div>`).join("");

  const prices = Object.fromEntries(state.feeds.map((f) => [f.feed_name, f.price_rub_kg]));
  const names = state.feeds.map((f) => f.feed_name).filter((n) => g.base.ration[n] || (g.opt && g.opt.ration[n]));
  const optR = g.opt ? g.opt.ration : {};
  let rows = names.map((n) => {
    const b = g.base.ration[n] || 0, o = optR[n] || 0, diff = o - b;
    const cls = diff > 0.001 ? "up" : diff < -0.001 ? "down" : "";
    return `<tr><td>${esc(n)}</td><td>${num(prices[n], 2)}</td><td>${num(b, 2)}</td>
      <td>${g.opt ? num(o, 2) : "—"}</td><td class="${cls}">${g.opt && Math.abs(diff) > 0.001 ? (diff > 0 ? "+" : "") + num(diff, 2) : ""}</td></tr>`;
  }).join("");
  rows += `<tr class="total"><td>Стоимость, ₽</td><td></td><td>${num(g.base.cost, 2)}</td>
    <td>${g.opt ? num(g.opt.cost, 2) : "—"}</td><td class="down">${g.opt ? num(g.opt.cost - g.base.cost, 2) : ""}</td></tr>`;
  $("#rationTable").innerHTML = `<tr><th>Корм</th><th>₽/кг</th><th>Было, кг</th><th>Стало, кг</th><th>Разница</th></tr>` + rows;

  const n = g.norm;
  const checks = [
    ["Обменная энергия, МДж", "energy", `от ${n.energy_min}`, (v) => v >= n.energy_min * 0.998],
    ["Сырой протеин, г", "protein", `от ${n.protein_min}`, (v) => v >= n.protein_min * 0.998],
    ["Сухое вещество, кг", "dm", `${n.dm_min}–${n.dm_max}`, (v) => v >= n.dm_min - 0.01 && v <= n.dm_max + 0.01],
    ["Концентраты в СВ", "conc_share", `до ${Math.round(n.conc_share_max * 100)}%`, (v) => v <= n.conc_share_max + 0.001],
  ];
  const cell = (val, key, ok) => {
    const text = key === "conc_share" ? Math.round(val * 100) + "%" : num(val, 1);
    return `<td class="${ok(val) ? "" : "fail"}">${text}${ok(val) ? "" : " ✗"}</td>`;
  };
  $("#normTable").innerHTML = `<tr><th>Показатель</th><th>Норма</th><th>Было</th><th>Стало</th></tr>` +
    checks.map(([label, key, norm, ok]) => `<tr><td>${label}</td><td class="muted">${norm}</td>
      ${cell(g.base[key], key, ok)}${g.opt ? cell(g.opt[key], key, ok) : "<td>—</td>"}</tr>`).join("");

  makeChart("chartRation", {
    type: "bar",
    data: { labels: names, datasets: [
      bar("Исходный", names.map((x) => g.base.ration[x] || 0), COLOR_BASE),
      bar("Оптимальный", names.map((x) => optR[x] || 0), COLOR_OPT),
    ] },
    options: {
      indexAxis: "y",
      interaction: { mode: "index", axis: "y", intersect: false },
      scales: { y: { grid: { display: false } } },
    },
  });

  const cows = await api("/api/cows?group=" + code);
  $("#cowCount").textContent = cows.length + " гол.";
  $("#cowTable").innerHTML = `<tr><th>Номер</th><th>Удой, кг/сут.</th><th>Жир, %</th><th>Белок, %</th></tr>` +
    cows.map((c) => `<tr><td>${esc(c.cow_id)}</td><td>${num(c.milk_kg_day)}</td><td>${num(c.fat_pct, 2)}</td><td>${num(c.protein_pct, 2)}</td></tr>`).join("");
}

function renderHerd() {
  const c = state.cows;
  if (!c) { $("#herdInfo").innerHTML = `<div class="empty">Стадо ещё не загружено</div>`; return; }
  $("#herdInfo").innerHTML = `
    <table class="table">
      <tr><th>Группа</th><th>Коров</th><th>Удой, кг</th></tr>
      ${["low", "mid", "high"].map((g) => `<tr><td><span class="group-dot" style="background:${GROUP_COLORS[g]}"></span>${groupLabel(g)}</td>
        <td>${c.groups[g].count}</td><td>${num(c.groups[g].avg_milk, 2)}</td></tr>`).join("")}
      <tr class="total"><td>Всего</td><td>${c.herd}</td><td></td></tr>
    </table>
    <p class="meta">${c.period ? "Последний месяц в файле: " + c.period + ". " : ""}Месяцев в файле: ${c.dynamics.length || 1}.</p>`;
}

function renderReport(report, message) {
  $("#reportCard").hidden = false;
  let html = "";
  if (message) html += alertHtml({ level: "danger", text: message });
  if (report) {
    const level = report.errors.length ? "warning" : report.warnings.length ? "info" : "ok";
    html += alertHtml({ level, text: `Строк в файле ${report.total_rows}: принято ${report.valid_rows}, отклонено ${report.rejected_rows}.` });
    const items = [...report.errors.map((e) => ({ ...e, kind: "ошибка" })), ...report.warnings.map((e) => ({ ...e, kind: "аномалия" }))]
      .sort((a, b) => a.row - b.row);
    if (items.length) {
      html += `<table class="table"><tr><th>Строка</th><th class="left">Тип</th><th class="left">Столбец</th><th class="left">Что не так</th></tr>
        ${items.map((e) => `<tr><td>${e.row}</td><td class="left ${e.kind === "ошибка" ? "fail" : ""}">${e.kind}</td>
        <td class="left"><code>${esc(e.column)}</code></td><td class="left">${esc(e.message)}</td></tr>`).join("")}</table>`;
    }
  }
  $("#report").innerHTML = html;
}

function pickFile(file) {
  $("#cowsFileName").textContent = file ? file.name : "Перетащите CSV сюда или нажмите, чтобы выбрать";
  $("#drop").classList.toggle("picked", !!file);
}
$("#cowsFile").onchange = (e) => pickFile(e.target.files[0]);
const drop = $("#drop");
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = (e) => {
  e.preventDefault();
  drop.classList.remove("over");
  if (e.dataTransfer.files.length) {
    $("#cowsFile").files = e.dataTransfer.files;
    pickFile(e.dataTransfer.files[0]);
  }
};

$("#uploadCowsBtn").onclick = async () => {
  const file = $("#cowsFile").files[0];
  if (!file) { toast("Сначала выберите CSV-файл", true); return; }
  const form = new FormData();
  form.append("file", file);
  try {
    const res = await api("/api/cows/upload", { method: "POST", body: form });
    renderReport(res.report);
    await refreshState();
    if (!state.missing.length) await calculate();
    location.hash = "data";
  } catch (e) {
    renderReport(e.report, e.message);
    toast("Файл не принят: " + e.message, true);
  }
};

const FEED_FIELDS = [
  ["feed_name", "Корм"], ["price_rub_kg", "Цена, ₽/кг"], ["dm_kg", "СВ, кг/кг"], ["energy_mj", "ОЭ, МДж/кг"],
  ["protein_g", "Протеин, г/кг"], ["min_kg", "Мин., кг"], ["max_kg", "Макс., кг"], ["is_concentrate", "Концентрат, 1/0"],
];
const NORM_FIELDS = [
  ["group", "Группа"], ["energy_min", "ОЭ от, МДж"], ["protein_min", "Протеин от, г"],
  ["dm_min", "СВ от, кг"], ["dm_max", "СВ до, кг"], ["conc_share_max", "Доля конц. до"],
];

function editTable(el, fields, rows, textFields) {
  el.innerHTML = `<tr>${fields.map(([, t]) => `<th>${t}</th>`).join("")}</tr>` +
    rows.map((r, i) => `<tr>${fields.map(([k]) => {
      if (k === "group") return `<td>${GROUP_NAMES[r[k]]}</td>`;
      const cls = textFields.includes(k) ? "name" : "";
      return `<td><input class="${cls}" data-row="${i}" data-key="${k}" value="${esc(r[k])}" data-orig="${esc(r[k])}"></td>`;
    }).join("")}</tr>`).join("");
  el.querySelectorAll("input").forEach((inp) => {
    inp.oninput = () => inp.classList.toggle("changed", inp.value !== inp.dataset.orig);
  });
}

function renderFeeds() {
  const none = (text) => `<tr><td class="empty">${text}</td></tr>`;
  if (state.feeds.length) editTable($("#feedsTable"), FEED_FIELDS, state.feeds, ["feed_name"]);
  else $("#feedsTable").innerHTML = none("Справочник кормов не загружен");
  if (state.norms.length) editTable($("#normsTable"), NORM_FIELDS, state.norms, []);
  else $("#normsTable").innerHTML = none("Нормы не загружены");

  const base = state.base || [];
  if (!base.length) {
    $("#baseTable").innerHTML = none("Исходные рационы не загружены");
  } else {
    const feeds = [...new Set(base.map((r) => r.feed_name))];
    const kg = (g, f) => base.find((r) => r.group === g && r.feed_name === f)?.kg;
    $("#baseTable").innerHTML = `<tr><th>Корм</th>${["low", "mid", "high"].map((g) => `<th>${GROUP_NAMES[g]}</th>`).join("")}</tr>` +
      feeds.map((f) => `<tr><td>${esc(f)}</td>${["low", "mid", "high"].map((g) => `<td>${kg(g, f) != null ? num(kg(g, f), 2) : "—"}</td>`).join("")}</tr>`).join("");
  }
  $("#setDays").value = state.settings.days;
  $("#setRed").value = state.settings.red_cost_per_kg;
}

function readTable(el, rows) {
  const copy = rows.map((r) => ({ ...r }));
  el.querySelectorAll("input").forEach((inp) => {
    const v = inp.value.trim().replace(",", ".");
    copy[inp.dataset.row][inp.dataset.key] = inp.dataset.key === "feed_name" ? v : Number(v);
  });
  return copy;
}

$("#saveFeedsBtn").onclick = async () => {
  const json = (body) => ({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  try {
    if (state.feeds.length) await api("/api/feeds", json(readTable($("#feedsTable"), state.feeds)));
    if (state.norms.length) await api("/api/norms", json(readTable($("#normsTable"), state.norms)));
    state.settings = await api("/api/settings", json({ days: Number($("#setDays").value), red_cost_per_kg: Number($("#setRed").value) }));
    await refreshState();
    if (state.missing.length) { toast("Сохранено. Для расчёта не хватает: " + state.missing.join(", ")); return; }
    await calculate();
    location.hash = "dashboard";
  } catch (e) {
    toast(e.message, true);
  }
};
const UPLOAD_NAMES = { feeds: "Справочник кормов", norms: "Нормы", base: "Исходные рационы" };

$$("[data-upload]").forEach((btn) => {
  btn.onclick = async () => {
    const kind = btn.dataset.upload;
    const file = $(`#${kind}File`).files[0];
    if (!file) { toast("Сначала выберите CSV-файл", true); return; }
    const form = new FormData();
    form.append("file", file);
    try {
      await api(`/api/${kind}/upload`, { method: "POST", body: form });
      $(`#${kind}File`).value = "";
      result = null;
      await refreshState();
      toast(`${UPLOAD_NAMES[kind]}: файл загружен` + (state.missing.length ? `. Ещё нужно: ${state.missing.join(", ")}` : ""));
    } catch (e) {
      toast(e.message, true);
    }
  };
});
async function refreshState() {
  const keep = result;
  state = await api("/api/state");
  result = state.result || keep;
  renderFeeds();
  renderHerd();
  renderSide();
  renderDashboard();
}

function renderHistory() {
  const h = state.history || [];
  $("#historyMeta").textContent = h.length ? `Расчётов: ${h.length}, хранятся последние 50` : "Расчётов пока нет";
  historyChart("chartHistory2");
  if (!h.length) { $("#historyTable").innerHTML = `<tr><td class="empty">Здесь появятся расчёты после нажатия «Рассчитать»</td></tr>`; return; }
  $("#historyTable").innerHTML = `<tr><th>Время</th><th>Коров</th><th>Было, ₽/сут.</th><th>Стало, ₽/сут.</th><th>Экономия</th>
      <th>Комбикорм, ₽/кг</th><th>Критичных замечаний</th></tr>` +
    h.slice().reverse().map((r) => {
      const combi = Object.entries(r.prices).find(([k]) => k.toLowerCase().includes("комбикорм"));
      return `<tr><td>${r.at.slice(0, 16)}</td><td>${r.herd}</td><td>${num(r.base_day, 0)}</td><td>${num(r.opt_day, 0)}</td>
        <td>${num(r.saving_pct, 2)}%</td><td>${combi ? num(combi[1], 2) : "—"}</td>
        <td class="${r.alerts ? "fail" : ""}">${r.alerts || "—"}</td></tr>`;
    }).join("");
}

const dialog = $("#clearDialog");

$("#clearDataBtn").onclick = () => {
  const h = (state.history || []).length;
  $("#clearList").innerHTML = `
    <li>история расчётов: ${h} ${h === 1 ? "запись" : "записей"}</li>
    <li>загруженные файлы стада: ${state.uploads || 0} шт.</li>
    <li>результат последнего расчёта на сводке</li>`;
  $("#clearAgree").checked = false;
  $("#clearConfirm").disabled = true;
  dialog.showModal();
};
$("#clearAgree").onchange = (e) => ($("#clearConfirm").disabled = !e.target.checked);

dialog.addEventListener("close", async () => {
  if (dialog.returnValue !== "ok") return;
  try {
    const res = await api("/api/data", { method: "DELETE" });
    state.history = [];
    state.uploads = 0;
    result = null;
    renderHistory();
    renderDashboard();
    renderSide();
    toast(`Удалено: ${res.history} расчётов, ${res.uploads} файлов`);
  } catch (e) {
    toast(e.message, true);
  }
});

loadState().catch((e) => toast("Не удалось загрузить данные: " + e.message, true));
