"use strict";

const exercises = { pushup: "Отжимания", squat: "Приседания" };
const weekdays = [
  ["Пн", "Понедельник"], ["Вт", "Вторник"], ["Ср", "Среда"], ["Чт", "Четверг"],
  ["Пт", "Пятница"], ["Сб", "Суббота"], ["Вс", "Воскресенье"],
];
const tabs = [
  ["stats", "Статистика", "chart"],
  ["group", "Группа", "group"],
  ["goals", "Цели", "goal"],
];
const paths = {
  chart: '<path d="M4 19V5m0 14h16M8 15v-4m5 4V6m5 9v-6"/>',
  group: '<circle cx="9" cy="8" r="3"/><path d="M3 19v-2a6 6 0 0 1 12 0v2m1-14a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5"/>',
  goal: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  debt: '<path d="M3 10a9 9 0 1 1 1 7M3 4v6h6m3-4v6l4 2"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  open: '<path d="M6 18 18 6M8 6h10v10"/>',
};
const telegram = window.Telegram?.WebApp;
const productionApiOrigin = "https://reps.let45fc.com";
const pageLocation = window.location;
const pagesFrontend = pageLocation.origin === "https://holidayman.github.io" &&
  /^\/push-up-counter-bot(?:\/index\.html|\/)?$/.test(pageLocation.pathname);
const productionFrontend = pagesFrontend || pageLocation.origin === productionApiOrigin;
const localFrontend = ["localhost", "127.0.0.1", "[::1]"].includes(pageLocation.hostname);
const apiOrigin = productionFrontend ? productionApiOrigin : localFrontend ? pageLocation.origin : null;
const view = document.querySelector("#view");
const avatar = document.querySelector("#avatar");
const nav = document.querySelector("nav");
const adminLink = document.querySelector("[data-admin]");
const state = {
  tab: "stats",
  periods: { stats: "day", group: "day" },
  dates: { stats: null, group: null },
  groupExercise: "pushup",
  groupSort: "pushup",
  route: [],
  dashboard: null,
  error: "",
  status: "",
  statusForm: "",
  busy: false,
};
let activeLoad;
let historyLoad;
let rankingDashboard;
let videoLoad;
let videoObjectUrl;

const shortDate = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "UTC", day: "numeric", month: "short",
});
const fullDate = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric",
});
function formatDate(day, full = false) {
  const value = new Date(day + "T00:00:00Z");
  const formatted = (full ? fullDate : shortDate).format(value);
  return formatted[0].toLocaleUpperCase("ru") + formatted.slice(1);
}
function dateOffset(day, offset) {
  const value = new Date(day + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + offset);
  return value.toISOString().slice(0, 10);
}
function escapeHtml(value) {
  const characters = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, (character) => characters[character]);
}
function icon(name) {
  return `<svg aria-hidden="true" class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${paths[name]}</svg>`;
}

async function api(path, options = {}) {
  if (!apiOrigin || !path.startsWith("/api/")) throw new Error("Откройте REPS через бота в Telegram.");
  const url = new URL(path, apiOrigin);
  if (url.origin !== apiOrigin || !url.pathname.startsWith("/api/")) {
    throw new Error("Не удалось открыть раздел REPS.");
  }
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: { ...options.headers, Authorization: "tma " + telegram.initData },
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Не удалось подключиться. Попробуйте ещё раз.");
  }
  if (!response.ok) {
    if (path === "/api/benchmark-consent" && response.status === 409) {
      const error = new Error("Настройки изменились. Проверьте текущий выбор и сохраните снова.");
      error.refreshReview = true;
      throw error;
    }
    if (path === "/api/review" && [404, 409].includes(response.status)) {
      const error = new Error("Подход уже изменён. Список обновлён.");
      error.refreshReview = true;
      throw error;
    }
    if (response.status === 409 && ["/api/rest", "/api/training"].includes(path)) {
      const error = await response.json().catch(() => ({}));
      const messages = {
        rest_quota_reached: "На эту неделю уже запланированы или использованы два дня отдыха.",
        rest_training_conflict: "День уже отмечен в другом расписании. Снимите отметку там, сохраните и повторите здесь.",
        training_attendance_unavailable: "Сегодня нельзя подтвердить тренировку. Обновите статистику и проверьте расписание.",
      };
      if (Object.hasOwn(messages, error.error)) throw new Error(messages[error.error]);
    }
    if (response.status === 401 || response.status === 403) {
      if (path.startsWith("/api/admin") && response.status === 403) throw new Error("Нет доступа к разделу.");
      throw new Error("Откройте REPS из группы или меню бота в Telegram.");
    }
    throw new Error("Не удалось получить данные. Попробуйте ещё раз.");
  }
  return response;
}
function dashboardPath(member, before) {
  const period = state.periods[state.tab] ?? "day";
  const date = state.dates[state.tab];
  const exercise = state.tab === "group" && !member ? state.groupExercise : "pushup";
  const query = new URLSearchParams({ exercise, period });
  if (exercise === "all") query.set("sort", state.groupSort);
  if (date && period !== "all") query.set("date", date);
  if (member) query.set("member", member);
  if (state.tab === "goals" && !member) query.set("benchmark_settings", "1");
  if (before) query.set("history_before", before);
  return "/api/dashboard?" + query;
}
async function load(member = state.route[0]?.member) {
  historyLoad?.abort();
  activeLoad?.abort();
  const controller = new AbortController();
  activeLoad = controller;
  state.dashboard = null;
  state.error = "";
  render();
  try {
    const response = await api(dashboardPath(member), { signal: controller.signal });
    const data = await response.json();
    if (activeLoad !== controller) return;
    state.dashboard = data;
  } catch (error) {
    if (activeLoad !== controller) return;
    state.error = error.message || "Не удалось загрузить статистику.";
  }
  render();
}

function periodControls(data, isGroup = false) {
  const period = state.periods[state.tab];
  const choices = [["day", "День"], ["week", "Неделя"]];
  if (isGroup) choices.push(["all", "Всё время"]);
  const { start, end, day, first_day: first } = data;
  const label = start && start !== end ? formatDate(start) + " — " + formatDate(end) : formatDate(end, true);
  return `<div class="switch" aria-label="Период">${choices.map(([value, name]) =>
    `<button data-period="${value}" aria-pressed="${period === value}">${name}</button>`).join("")}</div>
    <div class="date"><strong>${period === "all" && !start ? "За всё время" : label}</strong>
      ${period === "all" ? "" : `<div class="arrows">
        <button data-move="-1" aria-label="Предыдущий период" ${!first || start <= first ? "disabled" : ""}>‹</button>
        <button data-move="1" aria-label="Следующий период" ${end >= day ? "disabled" : ""}>›</button>
      </div>`}</div>`;
}
function meter(value, target) {
  const ratio = target ? Math.max(0, Math.min(100, Math.round(100 * value / target))) : 0;
  return `<span class="meter" role="progressbar" aria-label="Выполнение цели"
    aria-valuemin="0" aria-valuemax="100" aria-valuenow="${ratio}"><b style="width:${ratio}%"></b></span>`;
}
function debtCard(data) {
  const total = Object.values(data.exercises).reduce((sum, exercise) => sum + exercise.debt, 0);
  return `<details class="panel balance"><summary>${icon("debt")}
    <span>Общий долг<small>На сегодня, ${formatDate(data.day)}</small></span><strong>${total}</strong>${icon("down")}
    </summary><p class="muted">Долг за завершённые дни. Сверх дневной цели и в дни отдыха повторы погашают долг по тому же упражнению.</p>
    ${Object.entries(exercises).map(([key, name]) => `<div class="line"><span>${name}</span><b>${data.exercises[key].debt}</b></div>`).join("")}</details>`;
}
function restSummary(data) {
  const days = data.period_rest_days ?? [];
  if (!days.length) return "";
  if (state.periods[state.tab] === "day") return "<small>День отдыха</small>";
  const title = days.length === 1 ? "День отдыха" : "Дни отдыха";
  return `<small>${title} · ${days.map((day) => formatDate(day)).join(", ")}</small>`;
}
function trainingSummary(data) {
  const attended = data.period_training_attendance ?? [];
  const scheduled = (data.period_training_days ?? []).filter((day) => !data.period_rest_days?.includes(day));
  const missed = scheduled.filter((day) => day < data.day && !attended.includes(day));
  if (state.periods[state.tab] === "day") {
    if (attended.length) return "<small>Тренировка подтверждена</small>";
    if (missed.length) return "<small>Тренировка не подтверждена</small>";
    if (scheduled.length) return "<small>Тренировка по расписанию</small>";
    return "";
  }
  const summaries = [
    ["Тренировки подтверждены", attended],
    ["Тренировки не подтверждены", missed],
    ["Тренировка по расписанию", scheduled.filter((day) => day === data.day && !attended.includes(day))],
  ];
  return summaries.filter(([, days]) => days.length)
    .map(([label, days]) => `<small>${label} · ${days.map((day) => formatDate(day)).join(", ")}</small>`).join("");
}
function attendanceForm(data) {
  const training = data.training;
  if (data.end !== data.day || data.rest?.is_rest_day || !training ||
      (!training.can_confirm_training && !training.training_attended && !training.training_skipped)) return "";
  const attended = training.training_attended;
  const skipped = training.training_skipped;
  return `<section class="panel attendance" aria-labelledby="attendance-title">
    <h2 id="attendance-title">Тренировка сегодня</h2>
    <p class="muted">${skipped ? "Вы пропустили тренировку. Сегодня действует обычная цель по повторениям." :
      attended ? "Тренировка засчитана в дневную цель." : "Отметьте, состоялась ли тренировка."}</p>
    <div class="attendance-options">
      ${skipped ? "" : `<form data-settings="training-attendance">
        <button class="${attended ? "back" : "action"}">${attended ? "Снять отметку" : "Тренировка состоялась"}</button>
        ${formStatus("training-attendance")}</form>`}
      ${attended ? "" : `<form data-settings="training-skip">
        <button class="back">${skipped ? "Отменить пропуск" : "Пропустить сегодня"}</button>
        ${formStatus("training-skip")}</form>`}
    </div></section>`;
}
const goalLabels = {
  complete: "★ Цель выполнена", pending: "В процессе", missed: "Цель не выполнена",
  rest: "День отдыха", none: "Без цели",
};
function dailyStatus(entry) {
  return entry.status === "complete" && entry.done < entry.target ? "★ Засчитана тренировка" : goalLabels[entry.status];
}
function reviewCard(data) {
  if (!data.review_sets?.length) return "";
  const options = data.review_sets.map(set =>
    `<option value="${set.id}">${formatDate(set.day, true)} · ${setTime(set, data)}</option>`).join("");
  return `<details class="panel"><summary><strong>Подходы на проверку (${data.review_sets.length})</strong></summary>
    <form class="review-set" data-settings="review">
      <label class="review-date">Подход<select name="setId">${options}</select></label>
      <label>Упражнение<select name="exercise" required>
        <option value="">Выберите</option><option value="pushup">Отжимания</option><option value="squat">Приседания</option>
      </select></label>
      <label>Повторы<input name="reps" type="text" inputmode="numeric" pattern="[0-9]{1,6}" maxlength="6" required></label>
      <button class="action" type="submit">Засчитать</button><small role="status"></small>
    </form></details>`;
}
function dashboard(data) {
  const restDay = state.periods.stats === "day" && data.period_rest_days?.length > 0;
  const attendedDay = state.periods.stats === "day" && data.period_training_attendance?.length > 0;
  const active = Object.entries(exercises).filter(([key]) => {
    const exercise = data.exercises[key];
    return exercise.period_done > 0 || exercise.period_target > 0 || data.history.some((set) => set.exercise === key);
  });
  const amounts = Object.values(data.exercises);
  const days = data.goal_days ?? [];
  const selected = days.filter((entry) => entry.day >= data.start && entry.day <= data.end);
  const target = selected.reduce((sum, entry) => sum + entry.target, 0);
  const done = target ? selected.reduce((sum, entry) => sum + entry.done, 0) :
    amounts.reduce((sum, exercise) => sum + exercise.period_done, 0);
  const fulfilled = selected.reduce((sum, entry) =>
    sum + (entry.status === "complete" ? entry.target : entry.done), 0);
  const remaining = target - fulfilled;
  const completed = state.periods.stats === "day" && selected.at(-1)?.status === "complete";
  const periodName = state.periods.stats === "week" ? "неделю" : "день";
  const cards = active.map(([key, name]) => {
    const exercise = data.exercises[key];
    const remaining = Math.max(0, exercise.period_target - exercise.period_fulfilled);
    const caption = attendedDay ? "<small>Цель закрыта тренировкой</small>" :
      `<span class="line">Осталось <b>${remaining}</b></span>`;
    return `<button data-history="${key}" class="card"><span class="row"><strong>${name}</strong>${icon("open")}</span>
      <span class="num">${exercise.period_done}</span> ${exercise.period_target && !attendedDay ? "/ " + exercise.period_target : "повт."}
      ${exercise.period_target ? meter(exercise.period_fulfilled, exercise.period_target) + caption :
        restDay ? "" : "<small>Без цели</small>"}</button>`;
  }).join("");
  const chart = data.chart ?? [];
  const charts = chart.length ? active.map(([key, name]) => {
    const max = Math.max(1, ...chart.map((day) => day[key]));
    const bars = chart.map((day) => {
      const label = escapeHtml(formatDate(day.day) + " · " + day[key] + " повт.");
      return `<i title="${label}" aria-label="${label}" role="img" style="height:${Math.max(2, 70 * day[key] / max)}px"></i>`;
    }).join("");
    return `<article class="card"><strong>${name}</strong><div class="bars">${bars}</div><div class="row period">
      <small>${formatDate(chart[0].day)}</small><small>${formatDate(chart.at(-1).day)}</small></div></article>`;
  }).join("") : "";
  const unclassified = data.history.filter((set) => !exercises[set.exercise]);
  return `<h1>Моя статистика</h1>${periodControls(data)}
    <section class="hero${completed ? " goal-complete" : ""}"><strong>${completed ? "★ Цель выполнена!" :
      target ? "К цели за " + periodName : "Сделано за " + periodName}</strong>
      <div class="big">${completed ? selected.at(-1).actual : done}${target ?
        ` <span class="goal-target">${completed ? "при цели" : "из"} ${target}</span>` : ""}</div>
      ${completed ? "<small>Поздравляем! Дневная цель закрыта.</small>" : target ? meter(fulfilled, target) +
        `<div class="hero-progress"><small>Выполнено ${Math.round(100 * fulfilled / target)}% цели</small>
          <small>Осталось <b>${remaining}</b> повт.</small></div>` : ""}
      ${restSummary(data)}${trainingSummary(data)}</section>
    ${reviewCard(data)}
    ${attendanceForm(data)}
    ${debtCard(data)}
    ${cards ? `<h2>Упражнения</h2><div class="grid">${cards}</div>` :
      `<p class="muted">${restDay ? "За этот день подходов нет." : "За этот период целей и подсчитанных подходов нет."}</p>`}
    ${dashboardRest(data)}
    ${unclassified.length ? `<h2>Другие отправки</h2><div class="panel">${setRows(unclassified, data)}</div>` : ""}
    ${charts ? `<h2>Динамика</h2><div class="grid">${charts}</div>` : ""}${moreHistory(data)}`;
}

function setLabel(set) {
  if (set.manual) return "Записан вручную";
  if (set.reps != null) return set.estimated ? "Оценка" : "Подтверждён";
  return {
    queued: "Ожидает подсчёта",
    unresolved: "Не удалось подсчитать",
    error: "Не удалось обработать",
    duplicate: "Повторная отправка",
    processing: "Идёт подсчёт",
    uncertain: "Не удалось подсчитать",
    failed: "Не удалось обработать",
    unrecognized: "Упражнение не распознано",
  }[set.status] ?? "Нет результата";
}
function setTime(set, data) {
  if (!set.sent || !data.timezone) return "";
  return new Intl.DateTimeFormat("ru-RU", {
    timeZone: data.timezone, hour: "2-digit", minute: "2-digit",
  }).format(new Date(set.sent * 1000));
}
function setRows(sets, data) {
  return sets.map((set, index) => `<button class="line" data-set="${escapeHtml(set.id)}" data-index="${index + 1}">
    <span>${set.sent && data.timezone ? setTime(set, data) + " · " : ""}Подход ${index + 1}</span>
    <strong>${set.reps == null ? setLabel(set) : set.reps + " повт."} ›</strong></button>`).join("");
}
function history(data, exercise) {
  const groups = new Map();
  for (const set of data.history.filter((entry) => entry.exercise === exercise)) {
    if (!groups.has(set.day)) groups.set(set.day, []);
    groups.get(set.day).push(set);
  }
  const days = [...groups.keys()].sort().reverse();
  return `<h1>${exercises[exercise]}</h1><p>${escapeHtml((data.member ?? data.user).name)} · История по дням</p>
    <div class="stack">${days.map((day) => {
      const sets = groups.get(day);
      return `<section class="panel"><div class="row">
        <h2 class="history-date">${formatDate(day, true)}</h2>
        <b>${sets.reduce((sum, set) => sum + (set.reps ?? 0), 0)} повт.</b></div>${setRows(sets, data)}</section>`;
    }).join("") || '<p class="muted">За этот период подходов нет.</p>'}</div>${moreHistory(data)}`;
}
function isTelegramVideoLink(url) {
  return typeof url === "string" && /^https:\/\/t\.me\/(?:c\/\d+|[A-Za-z0-9_]+)\/\d+(?:\/\d+)?$/.test(url);
}
function detail(data, { set, index, deleteConfirm = false }) {
  const rows = [
    ["Участник", (data.member ?? data.user).name],
    ["Дата", formatDate(set.day, true) + (set.sent && data.timezone ? " · " + setTime(set, data) : "")],
    ["Повторения", set.reps ?? "—"],
    ["Подсчёт", setLabel(set)],
  ];
  const ownSet = String((data.member ?? data.user).id) === String(data.user.id);
  const videoLink = isTelegramVideoLink(set.video_url);
  return `<h1>Подход ${index}</h1><section class="panel">
    <div class="video-actions"><button data-watch class="action">Смотреть видео</button>
    ${videoLink ? `<a data-telegram href="${escapeHtml(set.video_url)}">Открыть в Telegram</a>` : ""}</div>
    <div id="video" aria-live="polite"></div>
    <h2>${exercises[set.exercise] ?? "Видео тренировки"}</h2>
    ${rows.map(([key, value]) => `<div class="line"><span>${key}</span><strong>${escapeHtml(value)}</strong></div>`).join("")}</section>
    ${ownSet ? `<section class="panel delete-set"><button data-delete-set class="action danger" aria-expanded="${deleteConfirm}" aria-controls="delete-confirm" ${deleteConfirm ? "hidden" : ""}>Удалить подход из REPS</button>
      <p class="muted">Повторения будут убраны из статистики. Бот также попробует удалить видео из группы Telegram. Оригинал в другом чате останется.</p>
      <div id="delete-confirm" role="group" aria-labelledby="delete-confirm-title" aria-describedby="delete-confirm-description" ${deleteConfirm ? "" : "hidden"}>
        <h2 id="delete-confirm-title">Удалить подход?</h2>
        <p id="delete-confirm-description">Повторения будут убраны из REPS, а бот попробует удалить видео из группы Telegram. Оригинал в другом чате останется. Отменить удаление нельзя.</p>
        <div class="video-actions"><button data-cancel-delete class="back">Отмена</button>
          <button data-confirm-delete class="action danger">Да, удалить подход</button></div>
      </div>
      <p data-delete-status role="status" class="form-status"></p></section>` : ""}`;
}
function rankedName(member, data) {
  const you = String(member.id) === String(data.user.id) ? " · вы" : "";
  const dayView = state.periods.group === "day";
  const goal = dayView ? member.day_goal : member.today_goal;
  const past = dayView && data.end !== data.day;
  let status = "";
  if (goal) {
    const label = past ? formatDate(goal.day) : "Сегодня";
    let progress = "";
    if (goal.target) {
      progress = dayView && state.groupExercise === "all" && goal.actual > goal.done
        ? goal.actual + " повт. · к цели " + goal.done + "/" + goal.target
        : (goal.status === "complete" ? goal.actual : goal.done) + "/" + goal.target;
    } else if (dayView && goal.actual) {
      progress = goal.actual + " повт.";
    }
    const outcome = past && goal.status === "none" ? "Без записанной цели" : dailyStatus(goal);
    status = `<small class="member-goal">${label} · ${progress ? progress + " · " : ""}${outcome}</small>`;
  }
  const currentStreak = member.today_goal?.streak;
  const streak = currentStreak == null ? "" : `<small class="member-streak">★ Daily streak${past ? " сегодня" : ""} · ${currentStreak}</small>`;
  return `${member.rank}. ${escapeHtml(member.name)}${you}${status}${streak}`;
}
function combinedRanking(data) {
  const headings = Object.entries(exercises).map(([key, name]) => {
    const active = state.groupSort === key;
    return `<th scope="col" ${active ? 'aria-sort="descending"' : ""}>
      <button data-sort="${key}">${name}${active ? ' <span aria-hidden="true">↓</span>' : ""}</button></th>`;
  }).join("");
  return `<table class="ranking-table" aria-label="Повторения по участникам">
    <thead><tr><th scope="col">Участник</th>${headings}</tr></thead>
    <tbody>${data.ranking.map((member) => `<tr>
      <th scope="row"><button data-member="${escapeHtml(member.id)}">${rankedName(member, data)}</button></th>
      ${Object.keys(exercises).map((key) => `<td>${member[key]}</td>`).join("")}</tr>`).join("")}</tbody>
    </table>`;
}
function ranking(data) {
  const choices = { all: "Вместе", ...exercises };
  const empty = '<p class="muted">За этот период результатов нет.</p>';
  const results = state.groupExercise === "all" ? combinedRanking(data) :
    (data.ranking.length ? '<strong>По числу повторений</strong>' : "") +
    data.ranking.map((member) => `<button data-member="${escapeHtml(member.id)}" class="line">
      <span>${rankedName(member, data)}</span>
      <strong>${member.reps} ›</strong></button>`).join("");
  return `<h1>Рейтинг группы</h1>${periodControls(data, true)}
    <div class="switch exercise-switch" aria-label="Упражнение">${Object.entries(choices).map(([key, name]) =>
      `<button data-exercise="${key}" aria-pressed="${state.groupExercise === key}">${name}</button>`).join("")}</div>
    <section class="panel">${results}${data.ranking.length ? "" : empty}</section>`;
}
function profile(data) {
  const subject = data.member ?? data.user;
  const rows = Object.entries(exercises).map(([key, name]) =>
    `<button class="line" data-history="${key}"><span>${name}</span><strong>${data.exercises[key].period_done} повт. ›</strong></button>`
  ).join("");
  return `<h1>${escapeHtml(subject.name)}</h1>
    <p>${formatDate(data.start ?? data.end)}${data.start && data.start !== data.end ? " — " + formatDate(data.end) : ""}</p>
    <div class="period-notes">${restSummary(data)}${trainingSummary(data)}</div>
    <section class="panel">${rows}</section>`;
}
function moreHistory(data) {
  return data.next_history ? '<button data-more class="back">Показать ещё подходы</button><p role="status" id="history-status"></p>' : "";
}
async function loadMore(button) {
  const data = state.dashboard;
  const status = document.querySelector("#history-status");
  const controller = new AbortController();
  historyLoad = controller;
  button.disabled = true;
  try {
    const response = await api(dashboardPath(state.route[0]?.member, data.next_history), {
      signal: controller.signal,
    });
    const page = await response.json();
    if (state.dashboard !== data) return;
    data.history.push(...page.history);
    data.next_history = page.next_history;
    render();
  } catch (error) {
    status.textContent = error.message || "Не удалось загрузить подходы.";
    button.disabled = false;
  }
}
function formStatus(name) {
  return `<p id="status-${name}" class="form-status" role="status">${state.statusForm === name ? escapeHtml(state.status) : ""}</p>`;
}
function scheduleControls(name, schedule, other, limit = weekdays.length) {
  const effective = schedule.effective_day
    ? `Расписание действует с ${formatDate(schedule.effective_day)}.`
    : "Расписание пока не задано.";
  const blocked = new Set(other?.weekdays ?? []);
  const label = name === "rest" ? "Сохранить дни отдыха" : "Сохранить дни тренировок";
  const moveNotice = blocked.size
    ? `Дни в другом расписании: ${[...blocked].map((day) => weekdays[day][0]).join(", ")}. Чтобы перенести день, сначала снимите отметку в том расписании и сохраните его.`
    : "";
  return `<form data-settings="${name}-schedule">
    <fieldset class="weekday-fields" aria-describedby="${name}-schedule">
      <legend>Каждую неделю</legend>
      <div class="weekdays">${weekdays.map(([short, full], index) => {
        const checked = schedule.weekdays.includes(index);
        const conflict = blocked.has(index);
        const disabled = state.busy || (!checked && (conflict || schedule.weekdays.length >= limit));
        return `<label class="weekday"><input type="checkbox" name="weekday" value="${index}" aria-label="${full}"
          ${conflict ? "data-conflict" : ""} ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}><span aria-hidden="true">${short}</span></label>`;
      }).join("")}</div>
    </fieldset>
    <p class="muted" id="${name}-schedule">${effective} Изменения вступают в силу завтра.</p>
    ${moveNotice ? `<p class="muted">${moveNotice}</p>` : ""}
    <button class="action" ${state.busy ? "disabled" : ""}>${label}</button>
    ${formStatus(name + "-schedule")}
  </form>`;
}
function trainingSettings(data) {
  if (!data.training) return "";
  return `<section class="panel schedule-settings">
    <h2>Дни тренировок</h2>
    <p class="muted">Отмечайте посещение в статистике в день тренировки. Подтверждение закрывает дневные цели. Если выбрать «Пропустить сегодня», цель можно закрыть повторениями до конца дня.</p>
    ${scheduleControls("training", data.training, data.rest)}
  </section>`;
}
function restMoveForm(rest) {
  const sources = rest.movable_days ?? [];
  const destinations = rest.destination_days ?? [];
  if (!sources.length || !destinations.length) return "";
  const options = days => days.map(day => `<option value="${escapeHtml(day)}">${formatDate(day, true)}</option>`).join("");
  return `<form data-settings="rest-move">
    <h3>Перенести выходной</h3><p class="muted">Только на этой неделе.</p>
    <label class="field">С какой даты<select name="from_day">${options(sources)}</select></label>
    <label class="field">На какую дату<select name="to_day">${options(destinations)}</select></label>
    <button class="action">Перенести выходной</button>${formStatus("rest-move")}</form>`;
}
function restTodayForm(rest, content, label, className = "") {
  return `<form data-settings="rest-today" class="${className}" aria-label="Выходной сегодня">
    ${content}
    ${rest.can_rest_today ? `<button type="submit" class="action" ${state.busy ? "disabled" : ""}>${label}</button>` : ""}
    ${formStatus("rest-today")}
  </form>`;
}
function dashboardRest(data) {
  if (data.end !== data.day || !data.rest) return "";
  if (!data.rest.can_rest_today) {
    return state.statusForm === "rest-today" && state.status ?
      formStatus("rest-today") : "";
  }
  return restTodayForm(data.rest, "<strong>Сегодня не тренируешься? Возьми выходной</strong>",
    "Взять выходной", "panel dashboard-rest");
}
function restSettings(data) {
  const rest = data.rest;
  if (!rest) return "";
  const remaining = Math.max(0, rest.week_limit - rest.week_used);
  const today = rest.is_rest_day ? "Сегодня уже день отдыха." :
    data.training?.training_attended ? "Сегодня уже подтверждена тренировка." :
    data.training?.is_training_day && rest.can_rest_today ? "Если пропустили тренировку, можно выбрать отдых на сегодня." :
    rest.can_rest_today ? "Можно выбрать сегодня, если остался свободный день с учётом расписания." :
    "Все дни отдыха на эту неделю использованы или запланированы.";
  return `<section class="panel schedule-settings">
    <h2>Дни отдыха</h2>
    <p class="muted">До двух дней в неделю, с понедельника по воскресенье. Если цель не закрыта, бот перенесёт ближайший оставшийся выходной этой недели на день пропуска. Если переносить нечего, используется свободный выходной. Когда оба уже потрачены, серию защищает доступная заморозка. В день отдыха нет обязательных повторений. Сделанные повторы погашают прежний долг по тому же упражнению. Если утром долга не было и вы выполнили все дневные цели, день прибавится к серии, а выходной освободится.</p>
    ${scheduleControls("rest", rest, data.training, rest.week_limit)}
    ${rest.week_days?.length ? `<p class="muted">Выходные на этой неделе: ${rest.week_days.map(day => formatDate(day)).join(", ")}.</p>` : ""}
    ${restMoveForm(rest)}
    ${restTodayForm(rest, `<div class="row"><strong>Отдых сегодня</strong><small>Свободно на этой неделе: ${remaining} из ${rest.week_limit}</small></div>
      <p class="muted">${today}</p>`, "Отдыхать сегодня")}
  </section>`;
}
function benchmarkSettings(data) {
  const pref = data.benchmark;
  if (!pref) return "";
  const time = new Intl.DateTimeFormat("ru-RU", {
    timeZone: data.timezone, day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
  const modes = { off: "Доступ закрыт", selected: "Только выбранные видео", all: "Все мои исправленные видео, включая будущие" };
  return `<form data-settings="benchmark-consent" class="panel">
    <strong>Видео для проверки счётчика</strong>
    <p class="muted">Тестовые агенты REPS смогут скачивать оригиналы ваших исправленных видео и проверять подсчёт локально. При отзыве скачивание прекращается, а тестовые копии удаляются при следующей синхронизации.</p>
    <label class="field">Доступ к видео<select name="mode">
      ${Object.entries(modes).map(([key, title]) => `<option value="${key}" ${key === pref.mode ? "selected" : ""}>${title}</option>`).join("")}
    </select></label>
    <fieldset data-clip-selection ${pref.mode === "selected" ? "" : "hidden"}><legend>Мои исправленные подходы</legend>
      ${pref.clips.map((clip) => `<label class="benchmark-clip"><input type="checkbox" name="clip" value="${clip.id}" ${clip.selected ? "checked" : ""}>
        ${time.format(clip.sent * 1000)} · ${exercises[clip.exercise]} · ${clip.count} повт.</label>`).join("") || '<p class="muted">Пока нет исправленных подходов.</p>'}
    </fieldset>
    <button class="action">Сохранить доступ</button>${formStatus("benchmark-consent")}
  </form>`;
}
function goalPage(data) {
  return `<h1>Мои цели</h1><div class="stack"><form data-settings="goal" class="panel"><strong>Повторения в день</strong>
    <p class="muted">Первая цель действует с сегодняшнего дня, изменения — с завтрашнего. Введите 0, чтобы отключить упражнение.</p>
    ${Object.entries(exercises).map(([key, name]) => {
      const { target, configured_target: configured = target, scheduled } = data.exercises[key];
      return `<label class="field">${name}
        <input name="${key}" type="number" inputmode="numeric" min="0" max="999999" required value="${scheduled?.target ?? configured}">
        <small>${data.rest?.is_rest_day ? "Сегодня день отдыха" : target ? "Сегодня " + target + " повт." : "Сегодня без цели"}
          ${scheduled ? " · с " + formatDate(scheduled.day) + " — " + (scheduled.target || "без цели") : ""}</small>
        </label>`;
    }).join("")}<button class="action" ${state.busy ? "disabled" : ""}>Сохранить цели</button>
    ${formStatus("goal")}</form>
    <p class="muted schedule-history">Изменения расписания и целей сохраняют результаты за прошлые дни.</p>
    ${benchmarkSettings(data)}${trainingSettings(data)}${restSettings(data)}</div>`;
}

function releaseVideo() {
  videoLoad?.abort();
  videoLoad = null;
  if (videoObjectUrl) {
    URL.revokeObjectURL(videoObjectUrl);
    videoObjectUrl = null;
  }
}
async function watchVideo(button) {
  const { set } = state.route.at(-1);
  const player = view.querySelector("#video");
  const controller = new AbortController();
  videoLoad = controller;
  button.disabled = true;
  player.textContent = "Загружаем видео…";
  const fail = () => {
    if (videoLoad !== controller) return;
    releaseVideo();
    player.textContent = set.video_url ? "Видео недоступно здесь. Откройте его в Telegram." : "Видео недоступно.";
    button.hidden = false;
    button.disabled = false;
  };
  try {
    const response = await api("/api/video/" + encodeURIComponent(set.id), {
      signal: controller.signal, redirect: "error",
    });
    if (!response.headers.get("Content-Type")?.toLowerCase().startsWith("video/")) throw new Error();
    const blob = await response.blob();
    if (videoLoad !== controller) return;
    videoObjectUrl = URL.createObjectURL(blob);
    const video = document.createElement("video");
    video.controls = true;
    video.playsInline = true;
    video.preload = "metadata";
    video.addEventListener("error", fail, { once: true });
    video.src = videoObjectUrl;
    const close = document.createElement("button");
    close.className = "back";
    close.textContent = "Закрыть видео";
    close.addEventListener("click", () => {
      releaseVideo();
      player.replaceChildren();
      button.hidden = false;
      button.disabled = false;
      button.focus();
    });
    player.replaceChildren(video, close);
    button.hidden = true;
  } catch {
    fail();
  }
}
window.addEventListener("pagehide", releaseVideo);

const adminStatuses = {
  queued: "Ожидает подсчёта",
  confirmed: "Подтверждён",
  estimated: "Оценка",
  unresolved: "Не удалось подсчитать",
  error: "Ошибка обработки",
  duplicate: "Повторная отправка",
};
const adminReasons = {
  mixed_exercises: "В видео обнаружены разные упражнения.",
  engine_dependency_or_provider_error: "Сбой системы распознавания.",
  TelegramError: "Не удалось получить видео из Telegram.",
  TimeoutError: "Время обработки истекло.",
  TimeoutExpired: "Время обработки истекло.",
};
function adminCounts(rows) {
  return `<dl class="grid admin-counts">${rows.map(([label, count]) =>
    `<div class="card"><dt>${label}</dt><dd>${escapeHtml(count ?? "—")}</dd></div>`
  ).join("")}</dl>`;
}
function adminEntry(entry, formatter) {
  const { person, exercise, reps, status, reason, votes, received_at: receivedAt } = entry;
  const outcome = entry.manual ? "Записан вручную" : Object.hasOwn(adminStatuses, status) ? adminStatuses[status] : "Нет результата";
  const explanation = Object.hasOwn(adminReasons, reason) ? adminReasons[reason] :
    status === "error" ? "Видео не удалось обработать." : "";
  const confidence = { high: "Высокая уверенность", limited: "Ограниченная уверенность" }[entry.count_confidence];
  const measurements = [["pose", "Поза"], ["motion", "Движение"], ["vision", "Визуальная проверка"]]
    .filter(([key]) => Number.isFinite(votes?.[key])).map(([key, label]) => label + " " + votes[key]);
  return `<li class="line"><span><strong>${escapeHtml(person)}</strong> · ${exercises[exercise] ?? "Упражнение не определено"}</span>
    <strong>${reps == null ? "" : escapeHtml(reps) + " повт. · "}${outcome}</strong>
    ${receivedAt != null ? `<small class="muted">В группе: ${formatter.format(new Date(receivedAt * 1000))}</small>` : ""}
    ${explanation ? `<small>${explanation}</small>` : ""}
    ${confidence ? `<small class="muted">${confidence}</small>` : ""}
    ${measurements.length ? `<small class="muted">${measurements.join(" · ")}</small>` : ""}
    ${isTelegramVideoLink(entry.video_url) ? `<small><a data-telegram href="${escapeHtml(entry.video_url)}">Открыть в Telegram</a></small>` : ""}</li>`;
}
function adminSummary({ timezone, revision, queue, outbox, processing, recent }) {
  const formatter = new Intl.DateTimeFormat("ru-RU", { timeZone: timezone, dateStyle: "medium", timeStyle: "short" });
  return `${revision ? `<p class="muted">Версия бота ${escapeHtml(revision)}</p>` : ""}
    <h2>Очередь</h2>${adminCounts([
      ["Видео в очереди", queue.pending], ["На повторной обработке", queue.retries],
      ["Уведомления в очереди", outbox.pending], ["Ошибки доставки", outbox.failed],
    ])}
    <h2>Результаты обработки</h2>
    <p class="muted">${formatDate(processing.start)} — ${formatDate(processing.end)} · Сохранённые отправки по дате появления в группе</p>
    ${adminCounts([
      ["Подтверждено", processing.confirmed], ["Оценено", processing.estimated],
      ["Без результата", processing.unresolved], ["Ошибки обработки", processing.error],
      ["Дубликаты", processing.duplicate],
    ])}
    <h2>Последние отправки</h2>
    ${recent.length ? `<ul class="panel admin-submissions">${recent.map((entry) => adminEntry(entry, formatter)).join("")}</ul>` :
      '<p class="panel muted">Сохранённых отправок пока нет.</p>'}`;
}
async function loadAdmin(route) {
  route.loading = true;
  route.error = "";
  render();
  try {
    const response = await api("/api/admin", { signal: route.controller.signal });
    route.data = await response.json();
  } catch (error) {
    route.data = null;
    route.error = error.message || "Не удалось загрузить данные.";
  } finally {
    route.loading = false;
    if (state.route.at(-1) === route) {
      render();
      view.querySelector("[data-admin-refresh]")?.focus({ preventScroll: true });
    }
  }
}

async function saveQuietMode(route) {
  route.savingQuietMode = true;
  route.quietModeStatus = "Сохраняем…";
  render();
  try {
    const response = await api("/api/admin/quiet-mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quiet_mode: !route.data.quiet_mode }),
      signal: route.controller.signal,
    });
    const settings = await response.json();
    route.data.quiet_mode = settings.quiet_mode;
    route.quietModeStatus = "Сохранено.";
  } catch (error) {
    route.quietModeStatus = error.message || "Не удалось сохранить настройку.";
  } finally {
    route.savingQuietMode = false;
    if (state.route.at(-1) === route) {
      render();
      view.querySelector("[data-admin-quiet-mode]")?.focus({ preventScroll: true });
    }
  }
}

function adminQuietMode(route) {
  const enabled = route.data?.quiet_mode;
  if (typeof enabled !== "boolean") return "";
  return `<section class="panel">
    <div class="row"><strong id="quiet-mode-label">Тихий режим</strong>
      <button type="button" role="switch" class="quiet-switch" data-admin-quiet-mode
        aria-labelledby="quiet-mode-label" aria-describedby="quiet-mode-description"
        aria-checked="${enabled}" ${route.loading || route.savingQuietMode ? "disabled" : ""}></button>
    </div>
    <p id="quiet-mode-description" class="muted">Уверенные результаты приходят как 👍 на видео. В выключенном режиме бот пишет число повторений в чат.</p>
    <small role="status">${escapeHtml(route.quietModeStatus ?? "")}</small>
  </section>`;
}

function adminPage(route) {
  return `<button data-back class="back">‹ Назад</button>
    <div class="row admin-heading"><h1>Работа бота</h1>
      <button class="action" data-admin-refresh ${route.loading || route.savingQuietMode ? "disabled" : ""}>Обновить</button>
    </div>
    ${route.loading ? '<p role="status">Загружаем данные…</p>' : ""}
    ${route.error ? `<div class="panel"><p role="alert">${escapeHtml(route.error)}</p></div>` : ""}
    ${adminQuietMode(route)}
    ${route.data ? adminSummary(route.data) : ""}`;
}

function render() {
  releaseVideo();
  nav.hidden = !telegram?.initData;
  nav.innerHTML = tabs.map(([key, title, symbol]) =>
    `<button data-tab="${key}" ${state.tab === key ? 'aria-current="page"' : ""}>${icon(symbol)}<span>${title}</span></button>`
  ).join("");
  const data = state.dashboard;
  const route = state.route.at(-1);
  updateStreakButton(data?.viewer_streak);
  adminLink.hidden = !telegram?.initData || data?.is_admin !== true || Boolean(route?.admin);
  if (!telegram?.initData) {
    const launch = productionFrontend
      ? '<a class="action" href="https://t.me/pushups_count_bot?start=reps">Открыть в Telegram</a>' : "";
    view.innerHTML = `<div class="panel notice"><p>Откройте REPS из группы или меню бота в Telegram.</p>${launch}</div>`;
    return;
  }
  if (state.error) {
    view.innerHTML = `<div class="panel notice"><p role="alert">${escapeHtml(state.error)}</p>
      <button data-retry class="action">Повторить</button>
      ${state.route.length ? '<button data-back class="back">‹ Назад</button>' : ""}</div>`;
    return;
  }
  if (!data) {
    view.innerHTML = '<p role="status">Загружаем статистику…</p>';
    return;
  }
  renderViewer(data.user);
  if (route?.admin && data.is_admin === true) {
    view.innerHTML = adminPage(route);
    return;
  }
  if (route) {
    view.innerHTML = '<button data-back class="back">‹ Назад</button>' +
      (route.set ? detail(data, route) : route.exercise ? history(data, route.exercise) : profile(data));
  } else {
    view.innerHTML = { stats: dashboard, group: ranking, goals: goalPage }[state.tab](data);
  }
  if (["set-delete", "review"].includes(state.statusForm) && state.status) {
    view.insertAdjacentHTML("afterbegin", `<p role="status" class="panel">${escapeHtml(state.status)}</p>`);
  }
}
document.addEventListener("click", (event) => {
  const video = event.target.closest("[data-telegram]");
  if (video && telegram?.openTelegramLink) {
    event.preventDefault();
    telegram.openTelegramLink(video.href);
    return;
  }
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  const data = state.dashboard;
  const action = button.dataset;
  if (state.busy) return;
  if ("deleteSet" in action) {
    state.route.at(-1).deleteConfirm = true;
    render();
    view.querySelector("[data-cancel-delete]")?.focus();
    return;
  }
  if ("cancelDelete" in action) {
    cancelDelete();
    return;
  }
  if ("confirmDelete" in action) {
    deleteSet(button);
    return;
  }
  if ("watch" in action) {
    watchVideo(button);
    return;
  }
  if ("admin" in action) {
    if (data?.is_admin !== true || state.route.at(-1)?.admin) return;
    const route = { admin: true, controller: new AbortController() };
    state.route.push(route);
    loadAdmin(route);
    view.querySelector("[data-back]")?.focus({ preventScroll: true });
  } else if ("adminRefresh" in action) {
    const route = state.route.at(-1);
    if (data?.is_admin === true && route?.admin && !route.loading && !route.savingQuietMode) loadAdmin(route);
    return;
  } else if ("adminQuietMode" in action) {
    const route = state.route.at(-1);
    if (data?.is_admin === true && route?.admin && !route.loading && !route.savingQuietMode) saveQuietMode(route);
    return;
  } else if (action.tab && (action.tab !== state.tab || state.route.at(-1)?.admin)) {
    state.route.at(-1)?.controller?.abort();
    rankingDashboard = null;
    state.tab = action.tab;
    state.route = [];
    state.status = "";
    state.statusForm = "";
    load();
  } else if (action.period && action.period !== state.periods[state.tab]) {
    state.periods[state.tab] = action.period;
    state.dates[state.tab] = null;
    load();
  } else if (action.move) {
    state.dates[state.tab] = Number(action.move) < 0 ? dateOffset(data.start, -1) : dateOffset(data.end, 1);
    load();
  } else if (action.exercise && action.exercise !== state.groupExercise) {
    state.groupExercise = action.exercise;
    load();
  } else if (action.sort && action.sort !== state.groupSort) {
    state.groupSort = action.sort;
    load().then(() => view.querySelector('[aria-sort="descending"] button')?.focus({ preventScroll: true }));
    return;
  } else if (action.member) {
    rankingDashboard = data;
    state.route.push({ member: action.member });
    load(action.member);
  } else if ("more" in action) {
    loadMore(button);
    return;
  } else if (action.history) {
    state.route.push({ exercise: action.history });
    render();
  } else if (action.set) {
    const set = data.history.find((entry) => String(entry.id) === action.set);
    if (!set) return;
    state.route.push({ set, index: Number(action.index) });
    render();
  } else if ("back" in action) {
    if (state.route.at(-1)?.deleteConfirm) {
      cancelDelete();
      return;
    }
    const leaving = state.route.pop();
    if (leaving?.admin) {
      leaving.controller.abort();
      render();
      adminLink.focus({ preventScroll: true });
      window.scrollTo(0, 0);
      return;
    }
    if (rankingDashboard && state.route.length === 0) {
      historyLoad?.abort();
      state.dashboard = rankingDashboard;
      state.error = "";
      rankingDashboard = null;
    }
    render();
  } else if ("retry" in action) {
    load();
  } else {
    return;
  }
  window.scrollTo(0, 0);
});
function cancelDelete() {
  const route = state.route.at(-1);
  if (!route?.deleteConfirm || state.busy) return;
  route.deleteConfirm = false;
  render();
  view.querySelector("[data-delete-set]")?.focus();
}
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && state.route.at(-1)?.deleteConfirm && !state.busy) {
    event.preventDefault();
    cancelDelete();
  }
});
async function deleteSet(button) {
  const data = state.dashboard;
  const set = state.route.at(-1)?.set;
  if (!set || !state.route.at(-1).deleteConfirm || String((data.member ?? data.user).id) !== String(data.user.id)) return;
  state.busy = true;
  button.disabled = true;
  const status = view.querySelector("[data-delete-status]");
  status.textContent = "Удаляем подход…";
  try {
    const response = await api("/api/sets/" + encodeURIComponent(set.id) + "/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const result = await response.json();
    state.statusForm = "set-delete";
    state.status = result.telegram_deleted
      ? "Подход удалён из REPS и видео удалено из группы Telegram."
      : "Подход удалён из REPS. Видео не удалось удалить из группы Telegram: проверьте права бота и срок удаления сообщения.";
    rankingDashboard = null;
    state.route.pop();
    await load();
  } catch (error) {
    status.textContent = error.message || "Не удалось удалить подход.";
  } finally {
    state.busy = false;
    button.disabled = false;
  }
}
function selectedWeekdays(form) {
  return [...form.querySelectorAll("input:checked")].map((input) => Number(input.value));
}
function updateWeekdays(form) {
  const atLimit = form.dataset.settings === "rest-schedule" &&
    selectedWeekdays(form).length >= state.dashboard.rest.week_limit;
  for (const input of form.querySelectorAll("input")) {
    input.disabled = state.busy || (!input.checked && (atLimit || "conflict" in input.dataset));
  }
}
document.addEventListener("change", (event) => {
  const form = event.target.form;
  if (form?.dataset.settings === "benchmark-consent" && event.target.name === "mode") {
    form.querySelector("[data-clip-selection]").hidden = event.target.value !== "selected";
  }
  if (form?.dataset.settings?.endsWith("-schedule")) updateWeekdays(form);
});
function goalChanges(form) {
  return Object.fromEntries(Object.keys(exercises).flatMap((key) => {
    const { target, configured_target: configured = target, scheduled } = state.dashboard.exercises[key];
    const value = form.elements[key].valueAsNumber;
    return value === (scheduled?.target ?? configured) ? [] : [[key, value]];
  }));
}
function settingsChange(form) {
  const name = form.dataset.settings;
  if (name === "benchmark-consent") {
    const mode = form.elements.mode.value;
    const ids = mode === "selected" ? [...form.querySelectorAll("input[name=clip]:checked")].map(input => Number(input.value)) : [];
    return { resource: name, payload: { mode, ids, revision: state.dashboard.benchmark.revision }, saved: "Доступ к видео сохранён." };
  }
  if (name === "review") return { resource: "review",
    payload: { id: Number(form.elements.setId.value), exercise: form.elements.exercise.value, reps: Number(form.elements.reps.value) },
    saved: "Подход записан вручную." };
  if (name === "goal") {
    const goals = goalChanges(form);
    return { resource: "goals", payload: { goals }, saved: "Цели сохранены.",
      unchanged: !Object.keys(goals).length && "Цели без изменений." };
  }
  const resource = name.split("-")[0];
  if (name.endsWith("-schedule")) {
    const weekdays = selectedWeekdays(form);
    return { resource, payload: { weekdays }, saved: "Расписание сохранено.",
      unchanged: weekdays.join(",") === state.dashboard[resource].weekdays.join(",") && "Расписание без изменений." };
  }
  if (name === "rest-move") {
    return { resource, payload: { from_day: form.elements.from_day.value, to_day: form.elements.to_day.value },
      saved: "Выходной перенесён на " + formatDate(form.elements.to_day.value) + "." };
  }
  if (name === "training-skip") {
    const skipped = !state.dashboard.training.training_skipped;
    return { resource, payload: { skipped }, saved: skipped ? "Пропуск отмечен." : "Пропуск отменён." };
  }
  if (name === "training-attendance") {
    const attended = !state.dashboard.training.training_attended;
    return { resource, payload: { attended }, saved: attended ? "Тренировка подтверждена." : "Отметка снята." };
  }
  return { resource, payload: { today: true }, saved: "День отдыха добавлен." };
}
document.addEventListener("submit", async (event) => {
  const form = event.target;
  const name = form.dataset.settings;
  if (!name) return;
  event.preventDefault();
  if (state.busy) return;
  const { resource, payload, saved, unchanged } = settingsChange(form);
  const status = form.querySelector('[role="status"]');
  if (unchanged) {
    status.textContent = unchanged;
    return;
  }
  state.busy = true;
  state.status = "";
  state.statusForm = name;
  status.textContent = "Сохраняем…";
  const controls = [...view.querySelectorAll("form :is(button,input,select):enabled")];
  controls.forEach((control) => { control.disabled = true; });
  try {
    const response = await api("/api/" + resource, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.status = saved;
    if (name === "rest-today" || name === "rest-move") {
      const rest = await response.json();
      const kept = name === "rest-today" ? rest.is_rest_day : rest.week_days.includes(payload.to_day);
      if (!kept) state.status = "Цель выполнена. День засчитан в серию, выходной свободен.";
    }
    state.busy = false;
    await load();
    if (name === "rest-today") {
      const result = view.querySelector("#status-rest-today");
      if (result) {
        result.tabIndex = -1;
        result.focus({ preventScroll: true });
      }
    }
    if (name === "training-attendance") {
      view.querySelector('[data-settings="training-attendance"] button')?.focus({ preventScroll: true });
    }
  } catch (error) {
    state.status = error.message || "Не удалось сохранить изменения.";
    status.textContent = state.status;
    if (error.refreshReview) await load();
  } finally {
    state.busy = false;
    controls.forEach((control) => { control.disabled = false; });
  }
});
const streakButton = document.querySelector("#streak-toggle");
const streakDialog = document.querySelector("#streak-dialog");
const streakContent = document.querySelector("#streak-content");
const dumbbell = '<svg class="dumbbell" aria-hidden="true" viewBox="0 0 32 20" fill="currentColor"><rect x="1" y="6" width="4" height="8" rx="1"/><rect x="6" y="2" width="5" height="16" rx="1.5"/><rect x="10" y="8" width="12" height="4"/><rect x="21" y="2" width="5" height="16" rx="1.5"/><rect x="27" y="6" width="4" height="8" rx="1"/></svg>';
const calendarMarks = {
  complete: ["★", "Цель выполнена"], rest: ["★", "Выходной"], training: [dumbbell, "Тренировка"],
  frozen: ["❄", "Заморозка"], missed: ["−", "Пропуск"], pending: ["◌", "В процессе"],
};
let shownMonth;
let calendarRequest;
function renderViewer(user) {
  avatar.hidden = false;
  avatar.setAttribute("aria-label", user.name);
  const photo = telegram.initDataUnsafe?.user?.photo_url;
  if (avatar.dataset.viewer === String(user.id) && avatar.dataset.photo === (photo || "")) return;
  avatar.dataset.viewer = String(user.id);
  avatar.dataset.photo = photo || "";
  const initials = user.name.trim().split(/\s+/).slice(0, 2).map((part) => [...part][0]).join("").toUpperCase();
  avatar.textContent = initials;
  if (typeof photo === "string" && photo.startsWith("https://")) {
    const img = new Image();
    img.alt = user.name;
    img.referrerPolicy = "no-referrer";
    img.onerror = () => { if (img.parentNode === avatar) avatar.textContent = initials; };
    avatar.replaceChildren(img);
    img.src = photo;
  }
}
function updateStreakButton(streak) {
  if (!streakButton) return;
  streakButton.hidden = !streak;
  if (!streak) return;
  streakButton.querySelector("b").textContent = streak.days;
  streakButton.style.setProperty("--fill", Math.round(100 * (streak.complete ? 1 : streak.progress)) + "%");
  streakButton.classList.toggle("lit", streak.complete);
  streakButton.setAttribute("aria-label", "Daily streak · " + streak.days + ". Открыть календарь");
}
function monthOffset(month, delta) {
  const d = new Date(month + "-01T00:00:00Z");
  d.setUTCMonth(d.getUTCMonth() + delta);
  return d.toISOString().slice(0, 7);
}
function showMonth(streak, month, today) {
  shownMonth = month;
  const first = new Date(month + "-01T00:00:00Z");
  const count = new Date(monthOffset(month, 1) + "-01T00:00:00Z");
  count.setUTCDate(0);
  const marks = new Map(streak.calendar.map(entry => [entry.day, entry]));
  const cells = Array.from({length: count.getUTCDate()}, (_, i) => {
    const day = month + "-" + String(i + 1).padStart(2, "0");
    const entry = marks.get(day);
    const status = entry?.status;
    const mark = status === "complete" && entry.training ? ["★" + dumbbell, "Цель выполнена, тренировка"] : calendarMarks[status];
    return `<span class="cal-day ${mark ? status : ""}" ${day === today ? 'aria-current="date"' : ""}
      aria-label="${formatDate(day, true)}${mark ? ", " + mark[1] : ""}" role="img">
      <span>${i + 1}</span><b aria-hidden="true">${mark?.[0] ?? ""}</b></span>`;
  }).join("");
  streakContent.innerHTML = `<p class="streak-balance">★ Daily streak · <b>${streak.days}</b>　❄ Заморозки · <b>${streak.freezes}</b></p>
    <div class="row calendar-month"><button data-month="-1" aria-label="Предыдущий месяц"
      ${month <= (streak.first_day || today).slice(0, 7) ? "disabled" : ""}>‹</button>
      <strong>${first.toLocaleDateString("ru", {month:"long", year:"numeric", timeZone:"UTC"})}</strong>
      <button data-month="1" aria-label="Следующий месяц" ${month >= today.slice(0, 7) ? "disabled" : ""}>›</button></div>
    <div class="calendar-grid">${weekdays.map(([day]) => `<small>${day}</small>`).join("")}
    ${'<span aria-hidden="true"></span>'.repeat((first.getUTCDay()+6)%7)}${cells}</div>
    <div class="calendar-legend">${Object.entries(calendarMarks).map(([key,[symbol,label]]) =>
      `<span><b class="${key}">${symbol}</b> ${label}</span>`).join("")}</div><p role="status" id="calendar-status"></p>`;
}
streakButton?.addEventListener("click", () => {
  const data = state.dashboard;
  if (!data?.viewer_streak) return;
  showMonth(data.viewer_streak, data.day.slice(0, 7), data.day);
  streakDialog.showModal();
});
streakDialog?.addEventListener("close", () => calendarRequest?.abort());
streakDialog?.addEventListener("click", async event => {
  if (event.target.closest("[data-close-streak]")) {
    streakDialog.close();
    return;
  }
  const button = event.target.closest("[data-month]");
  if (!button || button.disabled) return;
  const month = monthOffset(shownMonth, Number(button.dataset.month));
  const status = streakContent.querySelector("#calendar-status");
  status.textContent = "Загружаем месяц…";
  calendarRequest?.abort();
  const controller = new AbortController();
  calendarRequest = controller;
  try {
    const response = await api("/api/dashboard?period=day&streak_month=" + month, {signal: controller.signal});
    const data = await response.json();
    if (controller.signal.aborted) return;
    if (!data.viewer_streak) { streakDialog.close(); load(); return; }
    showMonth(data.viewer_streak, month, data.day);
    (streakContent.querySelector(`[data-month="${button.dataset.month}"]:enabled`) ||
      streakContent.querySelector("[data-month]:enabled"))?.focus();
  } catch (error) {
    if (!controller.signal.aborted) status.textContent = error.message;
  }
});
telegram?.ready();
telegram?.expand();
if (telegram?.initData) load();
else render();
