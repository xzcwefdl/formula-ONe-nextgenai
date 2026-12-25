"use strict";
// Интерфейс. Все цифры приходят с сервера готовыми, здесь только показ.

const $app = document.getElementById("app");
let me = null;             // данные ученика
let weekStart = null;      // какой понедельник открыт в расписании
let freshLink = null;      // только что созданная ссылка: PIN живёт в памяти до закрытия окна
let answer = null;         // ответ помощника

// ---------- помощники ----------

/** Собирает элемент. Текст вставляется только как текст, поэтому HTML из данных не выполнится. */
function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value" || k === "checked") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(3)) if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  return el;
}

/** Иконка из простых фигур: [тег, свойства]. Класс b рисует светлую часть. */
const ICONS = {
  home: [["path", { d: "M4 11 12 4l8 7v9H4z", class: "b" }], ["path", { d: "M2.5 11.5 12 3l9.5 8.5-1.6 1.7L12 6.200 4.100 13.200z" }], ["rect", { x: 10, y: 14, width: 4, height: 6 }]],
  path: [["path", { d: "M6 18V6h12", class: "l" }], ["circle", { cx: 6, cy: 18, r: 3.6 }], ["circle", { cx: 6, cy: 6, r: 3.6, class: "b" }], ["circle", { cx: 18, cy: 6, r: 3.6 }]],
  schedule: [["circle", { cx: 12, cy: 12, r: 9, class: "b" }], ["path", { d: "M12 6.500V12l3.800 2.300", class: "s" }]],
  friends: [["circle", { cx: 16.5, cy: 9, r: 3, class: "b" }], ["path", { d: "M12 19c0-3.500 2-5.500 4.500-5.500S21.500 15.500 21.500 19z", class: "b" }], ["circle", { cx: 9, cy: 8, r: 3.6 }], ["path", { d: "M2.500 20c0-4.200 2.800-6.800 6.500-6.800s6.500 2.600 6.500 6.800z" }]],
  parents: [["rect", { x: 3, y: 5, width: 18, height: 14, rx: 3, class: "b" }], ["path", { d: "M12 16.500 8.300 13a2.300 2.300 0 0 1 3.300-3.200l.4.4.4-.4a2.300 2.300 0 0 1 3.300 3.200z" }]] };
function svgNode(tag, props, ...kids) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}
const icon = (name) => svgNode("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, ...ICONS[name].map(([tag, props]) => svgNode(tag, props)));

// У каждого направления свой цвет, он один и тот же на всех экранах (цвета в style.css, классы c0-c10)
const SKILL_ORDER = ["Генеративный ИИ", "Программирование", "Разработка игр", "Робототехника", "Кинопроизводство", "Графический дизайн", "Анимация", "3D-моделирование", "Цифровая музыка", "Веб-разработка", "Моушн-дизайн"];
const skillClass = (skill) => ".c" + Math.max(0, SKILL_ORDER.indexOf(skill));
const skillLabel = (skill) => h("span.skill" + skillClass(skill), null, skillName(skill));

/** Рисунок «траектория» для экрана входа: кольца направлений на общей линии. */
function trajectory() {
  const dots = [[70, 60, 8, "full"], [70, 150, 8, "ring"], [70, 240, 8, "ring"], [190, 240, 3, "full"], [190, 330, 3, "ring"], [190, 420, 3, "full"], [310, 420, 9, "ring"], [310, 510, 9, "full"], [430, 510, 2, "ring"], [430, 600, 2, "ring"]];
  const line = svgNode("path", { d: "M70 0V215q0 25 25 25h70q25 0 25 25v130q0 25 25 25h70q25 0 25 25v40q0 25 25 25h70q25 0 25 25V680", class: "way" });
  return svgNode("svg", { viewBox: "0 0 500 680", class: "trajectory", "aria-hidden": "true", preserveAspectRatio: "xMidYMid slice" }, line,
    ...dots.flatMap(([x, y, c, kind]) => [svgNode("circle", { cx: x, cy: y, r: 30, class: `c${c} ${kind}` }), svgNode("circle", { cx: x, cy: y, r: 9, class: `c${c} dot-${kind}` })]));
}

async function api(url, body) {
  let res, data;
  try {
    res = await fetch(url, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    data = await res.json();
  } catch (e) { throw { error: "net" }; }
  if (!res.ok) throw data;
  return data;
}
const errText = (e) => ("err_" + (e && e.error) in TEXTS ? t("err_" + e.error, e) : t("err_other"));

let toastTimer;
function toast(text) {
  const box = document.getElementById("toast");
  box.textContent = text; box.className = "on";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { box.className = ""; }, 3500);
}

/** Действие ученика: сервер возвращает обновлённые данные, экран перерисовывается. */
async function act(url, body, done) {
  try {
    me = await api(url, body);
    renderLearner(true);
    if (done) toast(done);
    return me;
  } catch (e) {
    if (e.error === "login_required") { me = null; renderLogin(errText(e)); }
    else toast(errText(e));
    return null;
  }
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); } catch (e) {
    const area = h("textarea.offscreen", { value: text });
    (document.querySelector("dialog[open]") || document.body).append(area);
    area.select(); document.execCommand("copy"); area.remove();
  }
  toast(t("copied"));
}

/** Кнопка опасного действия срабатывает со второго нажатия. */
function sureButton(label, question, run, cls = "quiet") {
  let armed = false;
  const b = h("button.btn." + cls, { type: "button", onclick: () => {
    if (armed) return run();
    armed = true; b.textContent = question; b.classList.add("armed");
    setTimeout(() => { armed = false; b.textContent = label; b.classList.remove("armed"); }, 4000);
  } }, label);
  return b;
}

const langButton = () => h("button.lang", { type: "button", lang: LANG ? "ru" : "kk", onclick: () => {
  LANG = LANG ? 0 : 1;
  try { localStorage.setItem("lang", LANG ? "kk" : "ru"); } catch (e) { /* не сохранится */ }
  answer = null; start(true);
} }, LANG ? "Русский" : "Қазақша");

function field(label, props, hint) {
  const id = "f" + Math.random().toString(36).slice(2, 9);
  return h("div.field", null, h("label", { for: id }, label), h("input", Object.assign({ id }, props)), hint && h("p.hint", null, hint));
}
function passwordField(label, name, autocomplete) {
  const box = field(label, { type: "password", name, autocomplete, required: true, maxlength: 200 });
  const input = box.querySelector("input");
  const eye = h("button.eye", { type: "button", onclick: () => {
    input.type = input.type === "password" ? "text" : "password";
    eye.textContent = t(input.type === "password" ? "show" : "hide");
  } }, t("show"));
  input.after(eye); box.classList.add("with-eye");
  return box;
}
function form(submitLabel, fields, run) {
  const error = h("p.error", { role: "alert" });
  const button = h("button.btn.primary", { type: "submit" }, submitLabel);
  return h("form", { onsubmit: async (ev) => {
    ev.preventDefault(); error.textContent = ""; button.disabled = true;
    try { await run(Object.fromEntries(new FormData(ev.target)), ev.target); }
    catch (e) { error.textContent = errText(e); }
    button.disabled = false;
  } }, fields, error, button);
}

const section = (title, ...kids) => box("", title, kids);
const box = (cls, title, ...kids) => h("section" + cls, null, title && h("h2", null, title), kids);
const facts = (rows) => h("dl.facts", null, rows.filter(Boolean).map(([k, v]) => h("div", null, h("dt", null, k), h("dd", null, v))));
const tag = (cls, text) => h("span.tag." + cls, null, text);
const meter = (done, total) => h("span.meter", { "aria-hidden": "true" },
  Array.from({ length: total }, (_, i) => h("i" + (i < done ? ".on" : ""))));

// ---------- схема этажа ----------

const mapCache = {};
async function floorMap(place, zoom) {
  const text = mapCache[place.floor] = mapCache[place.floor] || await fetch(`/api/map/${place.floor}.svg`).then((r) => {
    if (!r.ok) throw new Error("map"); return r.text(); });
  const svg = document.importNode(new DOMParser().parseFromString(text, "image/svg+xml").documentElement, true);
  const target = svg.querySelector("#" + CSS.escape(place.svg_id));
  const shape = target.querySelector("rect");
  const num = (k) => Number(shape.getAttribute(k));
  const cx = num("x") + num("width") / 2, cy = num("y") + num("height") / 2;
  target.classList.add("target");
  const pin = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  for (const [k, v] of Object.entries({ cx, cy, r: 90, class: "ping" })) pin.setAttribute(k, v);
  target.before(pin);
  if (zoom) {   // на главной показываем только окрестность кабинета
    const x = Math.min(Math.max(cx - 260, 0), 480), y = Math.min(Math.max(cy - 190, 0), 620);
    svg.setAttribute("viewBox", `${x} ${y} 520 380`);
    svg.setAttribute("preserveAspectRatio", "xMidYMid slice");
  }
  svg.removeAttribute("width"); svg.removeAttribute("height");
  svg.setAttribute("role", "img"); svg.setAttribute("aria-label", placeText(place));
  svg.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
  return svg;
}
const placeName = (p) => (p.room.startsWith("SL") ? t("zone_sl") : t("room", { room: p.room }));
const placeText = (p) => (p ? `${placeName(p)}, ${t("floor", { n: p.floor })}` : t("ask_place"));

async function openMap(place) {
  const self = place.room.startsWith("SL");
  const holder = h("div.map-full", null, t("loading"));
  const other = place.room === "SL" ? { room: "SL2", floor: 2, svg_id: "room-SL2" } : { room: "SL", floor: 3, svg_id: "room-SL" };
  openDialog(placeText(place), [
    h("p.lead", null, HOW[place.room][LANG]), holder,
    self && h("p.hint", null, t("sl_free") + " " + t(place.room === "SL" ? "sl_also" : "sl_main"), " ",
      h("button.link", { type: "button", onclick: () => openMap(other) }, t("show_map"))),
    h("p.hint", null, h("a", { href: `/api/map/${place.floor}.png`, target: "_blank", rel: "noopener" }, t("map_png")))]);
  try { holder.replaceChildren(await floorMap(place)); } catch (e) { holder.textContent = t("err_net"); }
}

function openDialog(title, body, onclose) {
  document.querySelectorAll("dialog").forEach((d) => d.remove());
  const d = h("dialog", { "aria-label": title, onclose: () => { d.remove(); if (onclose) onclose(); },
    onclick: (ev) => { if (ev.target === d) d.close(); } },
    h("div.dialog-in", null, h("header", null, h("h2", null, title),
      h("button.btn.quiet", { type: "button", onclick: () => d.close() }, t("close"))), body));
  document.body.append(d); d.showModal();
}

// ---------- вход ----------

function shell(cls, ...kids) {
  $app.className = "";
  return h("div.gate." + cls, null, h("div.gate-art", null, trajectory()),
    h("div.gate-side", null, h("header.gate-top", null, h("span.brand", null, h("i"), t("app")), langButton()), h("main", null, kids), h("p.gate-note", { role: "contentinfo" }, t("demo_note"))));
}
function renderLogin(message) {
  document.title = t("app");
  $app.replaceChildren(shell("login",
    h("h1", null, t("login_title")), h("p.lead", null, t("login_lead")),
    message && h("p.note.warn", { role: "alert" }, message),
    form(t("sign_in"), [
      field(t("username"), { name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false", required: true, maxlength: 80 }),
      passwordField(t("password"), "password", "current-password")],
    async (f) => { await api("/api/login", f); me = await api("/api/me"); location.hash = "#home"; renderLearner(); }),
    h("p.hint", null, t("login_help")), h("p.hint", null, t("login_parent"))));
}

// ---------- каркас кабинета ----------

const PAGES = { home: pageHome, path: pagePath, schedule: pageSchedule, friends: pageFriends, parents: pageParents, me: pageMe, portfolio: pagePortfolio };
const NAV = ["home", "path", "schedule", "friends", "parents"];
const currentPage = () => { const p = location.hash.slice(1).split("/")[0]; return p in PAGES ? p : "home"; };

function renderLearner(keepScroll) {
  const page = currentPage(), y = window.scrollY;
  const openIds = [...document.querySelectorAll("details[open][data-key]")].map((d) => d.dataset.key);
  document.documentElement.lang = LANG ? "kk" : "ru";
  document.title = (page === "portfolio" ? t("portfolio") : t("nav_" + page)) + " · " + t("app");
  const incoming = me.friends.incoming.length;
  $app.className = "cabinet";
  $app.replaceChildren(
    h("header.top", null,
      h("a.brand", { href: "#home" }, h("i"), h("span", null, t("app"))),
      h("nav", { "aria-label": t("app") }, NAV.map((n) => h("a", { href: "#" + n, "aria-current": n === page && "page" },
        icon(n), h("span", null, t("nav_" + n)), n === "friends" && incoming > 0 && h("b.badge", null, String(incoming))))),
      langButton(),
      h("p.who", null, h("strong", null, me.profile.first_name + " " + me.profile.last_name), h("span", null, t("coach") + ": " + me.profile.coach)),
      h("a.avatar", { href: "#me", "aria-label": me.profile.first_name[0] + me.profile.last_name[0] + ", " + t("nav_me"), "aria-current": page === "me" && "page" }, me.profile.first_name[0] + me.profile.last_name[0])),
    h("main.page." + page, { tabindex: "-1" }, PAGES[page]()),
    h("footer", null, t("data_date")));
  if (keepScroll) {
    openIds.forEach((k) => { const d = document.querySelector(`details[data-key="${CSS.escape(k)}"]`); if (d) d.open = true; });
    window.scrollTo(0, y);
  } else { window.scrollTo(0, 0); }
}

// ---------- главная ----------

function whenText(iso) {
  const n = Math.round((toDate(iso) - toDate(me.today)) / 864e5);
  return n === 0 ? t("today") : n === 1 ? t("tomorrow") : t("in_days", { n });
}
const classTitle = (s) => s.title || t("kind_" + s.kind);

function nextClassCard(s, today) {
  const map = h("div.hero-map");
  if (s.place) floorMap(s.place, true).then((svg) => map.replaceChildren(svg)).catch(() => map.remove());
  return h("section.hero" + (s.place ? "" : ".solo"), null,
    h("div.hero-text", null,
      h("h2", null, t("next_class")),
      h("p.hero-when", null, h("strong", null, dateDay(s.date)), " ", tag("lime", today)),
      h("p.hero-time", null, s.time.replace("-", " – ")),
      h("p.hero-what", null, classTitle(s), s.number && h("span", null, " · " + t("session_n", { a: s.number, b: s.sessions }))),
      h("p.hero-place", null, h("strong", null, placeText(s.place)), s.place && h("span", null, HOW[s.place.room][LANG])),
      me.freeze.frozen && h("p.hero-pause", null, t("paused"))),
    s.place && h("button.hero-pic", { type: "button", onclick: () => openMap(s.place) }, map, h("span.btn.lime", null, t("show_map"))));
}

function stepText(s) {
  const a = s.activity, title = { frozen: t("st_frozen"), risk: t("st_risk"), can_enroll: t("st_can_enroll", { title: s.title }),
    ready: t("st_ready", { title: s.title }), orientation: t("st_orientation", { skill: s.skill && skillName(s.skill) }) }[s.code]
    || t("st_" + s.code, { a: a.title });
  let text = "";
  if (s.code === "none") text = s.title ? "" : t("st_none_d", { level: a.branch.replace("Level II", "Level 2").replace("Level I", "Level 1"), skill: skillName(a.skill) });
  else if (s.code !== "reject") text = t("st_" + s.code + "_d", { coach: s.coach, a: a && a.title, date: s.date && dateText(s.date), days: s.days && daysText(s.days), time: s.time });
  return [title,
    [text, a && s.title && t("st_need", { title: s.title, date: dateText(s.date) }), s.code === "can_enroll" && !s.fits_pair && t("st_pair_note")].filter(Boolean).join(" "),
    a && a.feedback];
}
function stepsBlock() {
  const items = me.steps.map((s) => {
    const [title, text, note] = stepText(s);
    return h("li.step." + s.code, null, h("strong", null, title), text && h("p", null, text), note && h("p.feedback", null, t("feedback", { text: note })));
  });
  return section(t("steps"), items.length ? h("ol.steps", null, items.slice(0, 3)) : h("p", null, t("steps_none")),
    items.length > 3 && h("details", { "data-key": "steps" }, h("summary", null, t("more_steps", { n: items.length - 3 })), h("ol.steps", null, items.slice(3))));
}

const prereqLine = (p) => h("span.prereq", null, meter(p.done, p.total), " " + t("prereqs") + ": " + t("prereqs_done", { a: p.done, b: p.total }));
function workshopFact(w, prereqs) {
  return [h("strong.ws" + skillClass(w.skill), null, w.title), h("small", null, `${skillName(w.skill)} · ${daysText(w.days)}, ${w.time} · ${placeText(w)}`),
    h("small", null, `${dateText(w.start_date)} – ${dateText(w.end_date)} · ${t("leader")}: ${w.workshop_leader}`),
    prereqs && h("a.small", { href: "#path" }, prereqLine(prereqs))];
}
const statusTag = (st) => tag(st === "Active" ? "ok" : "bad", st);

function freezeNote() {
  const f = me.freeze;
  if (!f.risk) return null;
  const key = f.frozen ? "alert_frozen" : "alert_risk";
  return h("div.note." + (f.frozen ? "bad" : "warn"), { role: "status" }, h("strong", null, t(key)), h("p", null, t(key + "_d", { came: f.came, planned: f.planned, coach: me.profile.coach })));
}

function pageHome() {
  const p = me.profile, a = me.attendance;
  return [
    h("h1", null, p.first_name + " " + p.last_name),
    freezeNote(),
    !me.account.password_changed && h("div.note.soft", null, h("p", null, t("alert_password"), " ", h("a", { href: "#me" }, t("change_it")))),
    h("div.columns", null,
      h("div", null, me.next_class && nextClassCard(me.next_class, whenText(me.next_class.date)), stepsBlock(), askBlock()),
      h("div", null, box(".factbox", t("my_facts"), facts([
        [t("status"), statusTag(p.status)],
        [t("attendance"), h("a.big", { href: "#schedule/attendance" }, a.percent === null ? "–" : a.percent + "%")],
        [t("current_ws"), me.current ? workshopFact(me.current) : t(me.orientation ? "no_current_onb" : "no_current")],
        [t("next_ws"), me.next ? workshopFact(me.next, me.next_prereqs) : t("no_next")],
        [t("passed_ws"), h("a.big", { href: "#portfolio" }, String(me.completed))],
        [t("stage"), p.stage],
        [t("skills"), p.skills.length ? h("ul.plain", null, p.skills.map((s) => h("li", null, skillLabel(s)))) : t("skills_later")],
        [t("coach"), p.coach],
        [t("pair"), `${daysText(p.pair_days)}, ${p.pair_time}`]]))))];
}

// ---------- помощник: ищет тему вопроса и отвечает по данным ученика ----------

const blockedList = () => [...me.path.flatMap((s) => [...s.levels.flatMap((l) => l.items), ...s.extra])].filter((a) => a.state === "blocked");
const INTENTS = [
  [/парол|құпия|взлом|подобра/, () => [t("a_password"), "me"]],
  [/participated|участи|complete|incomplete|withdrawn|мәртебе/, () => ["Participated: " + t("g_Participated") + " Complete: " + t("g_Complete"), "path"]],
  [/freeze|фриз|замороз|заморож/, () => { const f = me.freeze, k = f.frozen ? "alert_frozen_d" : f.risk ? "alert_risk_d" : "freeze_ok_d";
    return [t("a_freeze") + " " + t(f.risk ? (f.frozen ? "alert_frozen" : "alert_risk") : "freeze_ok") + ". " + t(k, { came: f.came, planned: f.planned, coach: me.profile.coach }), "schedule/attendance"]; }],
  [/незнаком|бөтен|(заблокир|бұғатта).*(человек|друг|чат|адам|дос)|(чат).*(заблок|бұғат)/, () => [t("a_block_user"), "friends"]],
  [/сидеть|самообуч|мест|отыр|өзіндік/, () => [t("a_seat", { how: HOW.SL[LANG] }), "schedule"]],
  [/заблок|reject|реджект|бұғат/, () => { const b = blockedList();
    return [b.length ? t("a_blocked", { list: b.map((x) => x.title).join(", "), coach: me.profile.coach }) : t("a_blocked_none"), "path"]; }],
  [/родител|мам|пап|ссылк|ата-?ана|анам|әке|сілтеме/, () => [t("a_parent"), "parents"]],
  [/друз|друг|дос/, () => { const f = me.friends.accepted.filter((x) => x.today);
    return [f.length ? t("a_friends", { list: f.map((x) => `${x.name} (${x.time})`).join(", ") }) : t("a_friends_none"), "friends"]; }],
  [/процент|посещаем|пайыз|қатысу/, () => [t("a_percent", { p: me.attendance.percent, came: me.attendance.came, all: me.attendance.counted }), "schedule/attendance"]],
  [/пропус|прогул|босат/, () => { const dec = me.attendance.months.find((m) => m.month === "2026-12");
    return [t("a_missed", { dec: dec ? dec.absent : 0, all: me.attendance.absent, exc: me.attendance.excused }), "schedule/attendance"]; }],
  [/пройден|прошёл|прошел|прошла|өттім|өтілген/, () => [t("a_passed", { n: me.completed, list: me.workshops.filter((w) => w.status === "Complete").map((w) => w.title).join(", ") }), "portfolio"]],
  [/пререквизит|сдать|тапсыр|записа/, () => prereqAnswer()],
  [/следующ.*воркшоп|воркшоп.*(когда|следующ)|когда.*воркшоп|келесі.*воркшоп|воркшоп.*қашан/, () => prereqAnswer()],
  [/коуч/, () => [t("a_coach", { coach: me.profile.coach, days: daysText(me.profile.pair_days), time: me.profile.pair_time }), "home"]],
  [/где|куда|кабинет|сидеть|схем|расписан|занят|когда|қайда|кесте|сабақ|қашан/, () => { const s = me.next_class;
    return [t("a_where", { date: dateDay(s.date), time: s.time, what: classTitle(s), place: placeText(s.place), how: s.place ? HOW[s.place.room][LANG] : "" }).trim(), "schedule"]; }],
];
function prereqAnswer() {
  if (!me.next) return [t("a_next_none") + " " + t("a_prereq_info"), "path"];
  const left = me.next_prereqs.items.filter((i) => i.state !== "award").map((i) => i.title), w = me.next;
  return [t("a_next", { title: w.title, date: dateText(w.start_date), days: daysText(w.days), time: w.time, place: placeText(w) }) + " "
    + (left.length ? t("a_prereq_left", { list: left.join(", ") }) : t("a_prereq_ok")), "path"];
}
const SKILL_WORDS = [["Генеративный ИИ", /генератив|нейросет|(^|\s)(ии|жи)(\s|\?|$)/], ["Разработка игр", /игр|ойын|game/], ["Программирование", /программир|бағдарлама|programming/], ["Робототехника", /робот/],
  ["Кинопроизводство", /кино|film/], ["Графический дизайн", /граф/], ["Анимация", /анимац/], ["3D-моделирование", /3d|модел/], ["Цифровая музыка", /музык/], ["Веб-разработка", /веб|сайт|web/], ["Моушн-дизайн", /моушн|motion/]];
function skillAnswer(q) {
  const found = SKILL_WORDS.find(([, re]) => re.test(q));
  if (!found || !/воркшоп|когда|сда|запис|қашан|тапсыр|жазыл/.test(q)) return null;
  const skill = found[0], w = me.upcoming.find((x) => x.skill === skill);
  if (me.next && me.next.skill === skill) return prereqAnswer();
  if (!w) return null;
  const mine = me.path.find((s) => s.skill === skill), left = mine && mine.levels.find((l) => l.level === w.level).items.filter((i) => i.state !== "award").map((i) => i.title);
  return [[t("a_skill", { skill: skillName(skill), title: w.title, date: dateText(w.start_date), days: daysText(w.days), time: w.time }), t(mine ? "a_skill_not" : "a_skill_other"),
    mine && (left.length ? t("a_prereq_left", { list: left.join(", ") }) : t("a_prereq_ok"))].filter(Boolean).join(" "), "path"];
}
function ask(question) {
  const q = question.toLowerCase().replace(/ё/g, "е");
  const hit = INTENTS.find(([re]) => re.test(q) || re.test(question.toLowerCase()));
  const [text, page] = skillAnswer(question.toLowerCase()) || (hit ? hit[1]() : [t("a_unknown"), null]);
  answer = { question, text, page };
  document.getElementById("answer").replaceChildren(...answerNodes());
}
const answerNodes = () => (answer ? [h("p.q", null, answer.question), h("p", null, answer.text),
  answer.page && answer.page !== "home" && h("a", { href: "#" + answer.page }, t("a_open"))].filter(Boolean) : []);
function askBlock() {
  const input = h("input", { name: "q", placeholder: t("ask_ph"), "aria-label": t("ask_title"), maxlength: 200, autocomplete: "off" });
  return box(".askbox", t("ask_title"),
    h("form.ask", { onsubmit: (ev) => { ev.preventDefault(); if (input.value.trim()) ask(input.value.trim()); } }, input, h("button.btn.primary", null, t("ask_btn"))),
    h("div.chips", null, ["q_next", "q_missed", "q_where", "q_part", "q_freeze", "q_blocked"].map((k) =>
      h("button.chip", { type: "button", onclick: () => ask(t(k)) }, t(k)))),
    h("div.answer", { id: "answer", "aria-live": "polite" }, answerNodes()),
    h("p.hint", null, t("ask_note")));
}

// ---------- путь ----------

function activityRow(a) {
  return h("li.act." + a.state, null, h("span.mark", { "aria-hidden": "true" }), h("div", null, h("span", null, a.title),
    a.rejects > 0 && a.state !== "award" && h("small", null, t("rejects", { n: a.rejects }))), h("span.state", null, t("s_" + a.state)),
    a.feedback && h("p.feedback", null, t("feedback", { text: a.feedback })));
}
const workshopTag = (s) => tag({ Complete: "ok", Ongoing: "lime", Subscribed: "info" }[s] || "mute", t("w_" + s) + " · " + s);

function januaryRow(w) {
  const state = w.subscribed ? workshopTag("Subscribed") : w.ready ? tag("ok", t("jan_ready")) : tag("mute", t("jan_left", { n: w.missing.length }));
  return h("li", null, h("div", null, workshopFact(w), h("p.jan", null, prereqLine(w)),
    w.missing.length > 0 && h("small", null, t("jan_missing", { list: w.missing.join(", ") })),
    !w.fits_pair && !w.subscribed && h("small", null, t("st_pair_note"))), state);
}

function pagePath() {
  const onb = me.orientation && (() => {
    const done = me.orientation.filter((o) => o.done).length;
    return section(t("onb_title"), h("p", null, h("strong", null, t("onb_done", { a: done, b: 11 - done })), " ", t("onb_note", { coach: me.profile.coach })),
      h("ul.acts", null, me.orientation.map((o) => h("li.act." + (o.done ? "award" : "none") + skillClass(o.skill), null, h("span.mark", { "aria-hidden": "true" }),
        h("div", null, h("span", null, skillName(o.skill)), h("small", null, o.items.map((i) => i.title).join(", "))), h("span.state", null, t(o.done ? "s_award" : "s_none"))))));
  })();
  const levelBlock = (s, l) => {
    const ws = s.workshops.filter((w) => w.level === l.level);
    return h("details.level" + (l.ready ? ".ready" : l.done ? ".some" : ""), { "data-key": s.skill + l.level, open: l.items.some((i) => ["reject", "blocked"].includes(i.state))
        || (me.next && me.next.skill === s.skill && me.next.level === l.level && !l.ready) },
      h("summary", null, h("span.knob", { "aria-hidden": "true" }), h("strong", null, t("level", { n: l.level })),
        l.total ? h("span.count", null, meter(l.done, l.total), " ", t("prereqs_done", { a: l.done, b: l.total })) : h("span.count", null, t("level_empty")),
        ws.map((w) => workshopTag(w.status))),
      h("ul.acts", null, l.items.map(activityRow)));
  };
  return [h("h1", null, t("nav_path")), onb,
    me.path.length > 0 && h("p.lead", null, t("path_lead")),
    h("div.tracks", null, me.path.map((s) => h("section.track" + skillClass(s.skill), null, h("h2", null, skillName(s.skill)), s.levels.map((l) => levelBlock(s, l)),
      h("details.extra", { "data-key": s.skill + "x" }, h("summary", null, t("extra", { a: s.extra.filter((a) => a.state === "award").length, b: s.extra.length })), h("ul.acts", null, s.extra.map(activityRow)))))),
    me.january.length > 0 && section(t("jan_title"), h("p.hint", null, t("jan_lead", { coach: me.profile.coach })), h("ul.rows", null, me.january.map(januaryRow))),
    section(t("my_workshops"),
      me.workshops.length ? h("ul.rows", null, me.workshops.map((w) => h("li", null, h("div", null, workshopFact(w)), workshopTag(w.status)))) : h("p", null, t("no_workshops")),
      h("details", { "data-key": "gloss" }, h("summary", null, t("glossary")),
        facts(["Complete", "Participated", "Incomplete", "Withdrawn", "Ongoing", "Subscribed"].map((s) => [s, t("g_" + s)]))),
      h("p", null, h("a", { href: "#portfolio" }, t("portfolio")), h("small", null, t("portfolio_d"))))];
}

function pagePortfolio() {
  const p = me.profile, done = me.workshops.filter((w) => w.status === "Complete");
  const awards = (me.path.length ? me.path.map((s) => [s.skill, [...s.levels.flatMap((l) => l.items), ...s.extra]]) : me.orientation.map((o) => [o.skill, o.items]))
    .map(([s, items]) => [s, items.filter((i) => i.state === "award")]).filter(([, i]) => i.length);
  return [h("p.no-print", null, h("a", { href: "#path" }, t("back"))), h("h1", null, p.first_name + " " + p.last_name),
    h("p.lead", null, `TUMO Astana · ${p.stage} · ${t("joined")} ${dateText(p.joined)} ${p.joined.slice(0, 4)}`),
    section(`${t("passed_ws")}: ${me.completed}`, h("ul.rows", null, done.map((w) => h("li", null, h("div", null, h("strong", null, w.title),
      h("small", null, `${skillName(w.skill)} · ${dateText(w.start_date)} – ${dateText(w.end_date)} · ${t("leader")}: ${w.workshop_leader}`)))))),
    section(`${t("accepted_acts")}: ${awards.reduce((n, [, i]) => n + i.length, 0)}`, facts(awards.map(([s, i]) => [skillName(s), i.map((a) => a.title).join(", ")]))),
    h("p.hint", null, t("pf_date")), h("button.btn.primary.no-print", { type: "button", onclick: () => window.print() }, t("print"))];
}

// ---------- расписание и посещаемость ----------

function pageSchedule() {
  const att = location.hash.endsWith("/attendance");
  return [h("h1", null, t("nav_schedule")),
    h("div.tabs", null, h("a", { href: "#schedule", "aria-current": !att && "page" }, t("tab_week")), h("a", { href: "#schedule/attendance", "aria-current": att && "page" }, t("tab_att"))),
    att ? attendancePart(me.attendance, true) : weekPart()];
}
function classRow(s, clickable) {
  return h("li.class" + (s.past ? ".past" : ""), null,
    h("div.class-date", null, h("strong", null, dateDay(s.date)), h("span", null, s.time.replace("-", " – "))),
    h("div.class-what", null, h("strong", null, classTitle(s)), h("span", null, placeText(s.place), s.number && " · " + t("session_n", { a: s.number, b: s.sessions })),
      s.between_cycles && h("small", null, t("between"))),
    s.status ? tag(s.status, t(s.status)) : s.place && clickable && h("button.btn.quiet", { type: "button", onclick: () => openMap(s.place) }, t("show_map")));
}
function weekPart() {
  const today = toDate(me.today), monday = (d) => addDays(d, -weekIndex(d));
  weekStart = weekStart || monday(today);
  const first = monday(toDate(me.schedule[0].date)), last = monday(toDate(me.schedule[me.schedule.length - 1].date));
  const days = Array.from({ length: 7 }, (_, i) => isoOf(addDays(weekStart, i)));
  const rows = me.schedule.filter((s) => s.date >= days[0] && s.date <= days[6]);
  const go = (n) => { weekStart = n === 0 ? monday(today) : addDays(weekStart, n * 7); renderLearner(true); };
  return [me.freeze.frozen && h("div.note.bad", null, t("frozen_sched")),
    h("p.lead", null, t("your_pair", { days: daysText(me.profile.pair_days), time: me.profile.pair_time })),
    h("div.week-nav", null,
      h("button.btn.quiet", { type: "button", disabled: weekStart <= first, "aria-label": t("prev_week"), onclick: () => go(-1) }, "‹"),
      h("strong", null, `${dateText(days[0])} – ${dateText(days[6])}`),
      h("button.btn.quiet", { type: "button", disabled: weekStart >= last, "aria-label": t("next_week"), onclick: () => go(1) }, "›"),
      isoOf(weekStart) !== isoOf(monday(today)) && h("button.link", { type: "button", onclick: () => go(0) }, t("this_week"))),
    h("ol.strip", { "aria-hidden": "true" }, days.map((d, i) => { const s = rows.find((r) => r.date === d);
      return h("li" + (s ? ".busy" : "") + (d === me.today ? ".now" : ""), null, h("span", null, DAYS_SHORT[LANG][i]), h("b", null, String(toDate(d).getDate())), h("small", null, s ? s.time.slice(0, 5) : "")); })),
    rows.length ? h("ul.classes", null, rows.map((s) => classRow(s, true))) : h("p", null, t("no_classes")),
    h("p", null, h("button.btn.quiet", { type: "button", onclick: downloadCalendar }, t("ics"))), h("p.hint", null, t("ics_d"))];
}
const icsText = (s) => s.replace(/[\\,;]/g, "\\$&");
function saveCalendar(file, events) {
  const zone = ["BEGIN:VTIMEZONE", "TZID:Asia/Almaty", "BEGIN:STANDARD", "DTSTART:20240301T000000", "TZOFFSETFROM:+0500", "TZOFFSETTO:+0500", "END:STANDARD", "END:VTIMEZONE"];
  const url = URL.createObjectURL(new Blob([["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TUMO path//RU", ...zone, ...events, "END:VCALENDAR"].join("\r\n")], { type: "text/calendar" }));
  h("a", { href: url, download: file }).click(); setTimeout(() => URL.revokeObjectURL(url), 5000);
}
/** Напоминание внутри события: телефон покажет его сам, без рассылок. */
const alarm = (before, text) => ["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:" + icsText(text), "TRIGGER:" + before, "END:VALARM"];
/** Родителю: каждое воскресенье в 19:00 открыть недельную сводку. */
function downloadWeekly(k) {
  const sunday = isoOf(addDays(toDate(k.today), 6 - weekIndex(toDate(k.today)))).replace(/-/g, ""), title = t("p_rem_title", { name: k.first_name });
  saveCalendar("tumo-weekly.ics", ["BEGIN:VEVENT", `UID:weekly-${k.id}@tumo-path`, "DTSTAMP:20261222T000000Z", `DTSTART;TZID=Asia/Almaty:${sunday}T190000`, `DTEND;TZID=Asia/Almaty:${sunday}T191500`,
    "RRULE:FREQ=WEEKLY", "SUMMARY:" + icsText(title), "URL:" + location.origin + "/parent", "DESCRIPTION:" + location.origin + "/parent", ...alarm("PT0M", title), "END:VEVENT"]);
}
function downloadCalendar() {
  const at = (s, i) => s.date.replace(/-/g, "") + "T" + s.time.split("-")[i].replace(":", "") + "00";
  const events = me.schedule.filter((s) => !s.past && !s.between_cycles).flatMap((s) => ["BEGIN:VEVENT", `UID:${s.date}@tumo-path`, "DTSTAMP:20261222T000000Z",
    "DTSTART;TZID=Asia/Almaty:" + at(s, 0), "DTEND;TZID=Asia/Almaty:" + at(s, 1), "SUMMARY:TUMO: " + icsText(classTitle(s)), "LOCATION:" + icsText(placeText(s.place)), ...alarm("-PT1H", "TUMO: " + classTitle(s)), "END:VEVENT"]);
  saveCalendar("tumo.ics", events);
}

function attendancePart(a, own) {
  const missed = a.rows.filter((r) => r.status === "absent");
  const rowName = (r) => r.workshop || t({ "Self-learning": "kind_self", Workshop: "kind_workshop" }[r.mode] || "kind_onboarding");
  return [
    h("div.att-head", null, h("p.percent", null, a.percent === null ? "–" : a.percent + "%"),
      h("div", null, h("ol.dots", { "aria-hidden": "true" }, a.rows.map((r) => h("li." + r.status, { title: `${dateText(r.date)}: ${t(r.status)}` }))),
        h("p.legend", null, ["present", "late", "absent", "excused"].map((s) => h("span", null, h("i." + s), `${t(s)}: ${a[s]}`))))),
    own && (me.freeze.risk ? freezeNote() : h("div.note.good", null, h("strong", null, t("freeze_ok")), h("p", null, t("freeze_ok_d", { came: me.freeze.came, planned: me.freeze.planned })))),
    h("div.columns.even", null,
      h("div", null, section(t("how_counted"), h("p.formula", null, t("formula", { p: a.present, l: a.late, c: a.counted, x: a.percent })), h("p", null, t("formula_note", { e: a.excused })), own && h("p.hint", null, t("differs"))),
        section(t("by_month"), facts(a.months.map((m) => [MONTH_NAMES[LANG][Number(m.month.slice(5)) - 1], [h("strong", null, m.percent === null ? "–" : m.percent + "%"), " ", t("m_visits", { a: m.came, b: m.counted, c: m.absent })]]))),
        own && section(t("forecast"), facts([[t("fc_come"), a.if_come + "%"], [t("fc_miss"), a.if_miss + "%"]]),
          h("p", null, a.need_for_guide ? t("fc_need", { g: a.guide, n: a.need_for_guide }) : t("fc_ok", { g: a.guide })))),
      h("div", null, section(`${t("missed_list")}: ${missed.length}`, missed.length ? h("ul.lines", null, missed.map((r) => h("li", null, h("strong", null, dateDay(r.date)), h("span", null, rowName(r))))) : h("p", null, t("no_missed"))),
        h("details", { "data-key": "all" }, h("summary", null, t("all_classes")), h("ul.lines", null, a.rows.slice().reverse().map((r) =>
          h("li", null, h("strong", null, dateDay(r.date)), h("span", null, rowName(r)), tag(r.status, t(r.status)))))))) ];
}

// ---------- друзья ----------

function pageFriends() {
  const f = me.friends, doIt = (action, id) => act("/api/friends/action", { action, id });
  const today = f.accepted.filter((x) => x.today);
  const manage = (x) => h("details.manage", null, h("summary", null, t("actions")), sureButton(t("remove"), t("sure"), () => doIt("remove", x.id)), sureButton(t("block"), t("sure"), () => doIt("block", x.id)));
  return [h("h1", null, t("nav_friends")),
    h("div.columns", null, h("div", null,
      f.incoming.length > 0 && section(t("fr_in"), h("ul.rows", null, f.incoming.map((x) => h("li", null, h("div", null, h("strong", null, x.name), h("small", null, dateText(x.since))),
        h("div.btns", null, h("button.btn.primary", { type: "button", onclick: () => doIt("accept", x.id) }, t("accept")), h("button.btn.quiet", { type: "button", onclick: () => doIt("decline", x.id) }, t("decline")),
          sureButton(t("block"), t("sure"), () => doIt("block", x.id))))))),
      section(t("fr_today"), today.length ? h("ul.rows", null, today.map((x) => h("li", null, h("strong", null, x.name), h("span.when", null, x.time)))) : h("p", null, t("a_friends_none")), h("p.hint", null, t("fr_today_d"))),
      section(`${t("fr_all")}: ${f.accepted.length}`, f.accepted.length ? h("ul.rows", null, f.accepted.map((x) => h("li", null, h("div", null, h("strong", null, x.name),
        h("small", null, x.days ? `${daysText(x.days)}, ${x.time}` : t("hidden")), x.common.length > 0 && h("small", null, t("common", { list: x.common.map(skillName).join(", ") }))), manage(x)))) : h("p", null, t("fr_none"))),
      f.outgoing.length > 0 && section(t("fr_out"), h("ul.rows", null, f.outgoing.map((x) => h("li", null, h("div", null, h("strong", null, x.name), h("small", null, t("fr_wait"))), h("button.btn.quiet", { type: "button", onclick: () => doIt("cancel", x.id) }, t("cancel")))))),
      f.blocked.length > 0 && section(t("blocked"), h("ul.rows", null, f.blocked.map((x) => h("li", null, h("strong", null, x.name), h("button.btn.quiet", { type: "button", onclick: () => doIt("unblock", x.id) }, t("unblock"))))))),
    h("div", null,
      section(t("add_friend"), form(t("send"), [field(t("friend_code"), { name: "code", placeholder: "ABCD-2345", autocapitalize: "characters", autocomplete: "off", required: true, maxlength: 12 })],
        async (v) => { me = await api("/api/friends/add", v); renderLearner(true); toast(t("sent")); })),
      section(t("my_code"), h("p.code", null, me.account.friend_code), h("div.btns", null, h("button.btn.quiet", { type: "button", onclick: () => copyText(me.account.friend_code) }, t("copy")),
        sureButton(t("new_code"), t("sure"), () => act("/api/settings", { new_code: true }))), h("p.hint", null, t("code_note"))),
      presenceBlock()))];
}
const presenceBlock = () => h("section", null, h("label.check", null, h("input", { type: "checkbox", checked: me.account.show_presence,
  onchange: (ev) => act("/api/settings", { show_presence: ev.target.checked }) }), h("span", null, t("presence"))), h("p.hint", null, t("presence_d")));

// ---------- доступ родителей ----------

const SECTIONS = ["attendance", "workshops", "activities", "schedule"];
function pageParents() {
  const boxes = (on, change) => SECTIONS.map((s) => h("label.check", null, h("input", { type: "checkbox", name: "s_" + s, checked: on.includes(s), onchange: change }), h("span", null, t("sec_" + s))));
  const create = form(t("par_create"), [
    field(t("par_for"), { name: "label", placeholder: t("par_for_ph"), required: true, maxlength: 30, autocomplete: "off" }),
    h("fieldset", null, h("legend", null, t("par_days")), h("div.choice", null, [7, 30, 90].map((n) => h("label", null, h("input", { type: "radio", name: "days", value: String(n), checked: n === 30 }), h("span", null, t("days_n", { n })))))),
    h("fieldset", null, h("legend", null, t("par_see")), boxes(SECTIONS), h("p.hint", null, t("par_always")))],
  async (v) => {
    const got = await api("/api/links/create", { label: v.label, days: Number(v.days), sections: SECTIONS.filter((s) => v["s_" + s]) });
    freshLink = got.created; delete got.created; me = got; renderLearner(true); showFreshLink();
  });
  const card = (l) => {
    const el = h("li.linkcard", null, h("div", null, h("strong", null, l.label), h("small", null, t("l_" + l.state, { until: t("until", { date: stampText(l.expires) }) }) + " · " + t("opens", { n: l.opens })
      + (l.last_open ? ", " + t("last_open", { when: stampText(l.last_open, true) }) : ""))),
      l.state === "active" && [h("div.sections", null, boxes(l.sections, () => act("/api/links/update", { id: l.id, sections: SECTIONS.filter((s) => el.querySelector(`[name=s_${s}]`).checked) }))),
        sureButton(t("revoke"), t("yes_revoke"), () => act("/api/links/revoke", { id: l.id }, t("l_revoked")), "danger")]);
    return el;
  };
  return [h("h1", null, t("par_title")), h("p.lead", null, t("par_lead")),
    h("div.columns.even", null, section(t("par_new"), create), section(t("par_mine"), me.links.length ? h("ul.rows", null, me.links.map(card)) : h("p", null, t("par_none"))))];
}
function showFreshLink() {
  const url = `${location.origin}/parent#${freshLink.token}`;
  openDialog(t("par_ready", { label: freshLink.label }), [
    h("h3", null, t("par_link")), h("p.code.long", null, url), h("button.btn.primary", { type: "button", onclick: () => copyText(url) }, t("copy")),
    h("h3", null, t("pin")), h("p.code.pin", null, freshLink.pin), h("button.btn.quiet", { type: "button", onclick: () => copyText(freshLink.pin) }, t("copy")),
    h("p.hint", null, t("par_once"))], () => { freshLink = null; });
}

// ---------- профиль ----------

function pageMe() {
  const p = me.profile, a = me.account;
  return [h("h1", null, t("nav_me")), h("div.columns.even", null, h("div", null,
    section(p.first_name + " " + p.last_name, facts([[t("username"), a.username], [t("status"), statusTag(p.status)], [t("stage"), p.stage], [t("age"), String(p.age)], [t("joined"), `${dateText(p.joined)} ${p.joined.slice(0, 4)}`],
      [t("coach"), p.coach], [t("pair"), `${daysText(p.pair_days)}, ${p.pair_time}`]]),
      h("p", null, h("a", { href: "#portfolio" }, t("portfolio"))),
      h("button.btn.quiet", { type: "button", onclick: async () => { try { await api("/api/logout", { kind: "learner" }); } catch (e) { return toast(errText(e)); } me = null; answer = null; weekStart = null; renderLogin(); } }, t("logout"))),
    presenceBlock()),
  h("div", null, section(t("me_security"), form(t("change_pass"), [passwordField(t("old_pass"), "old", "current-password"), passwordField(t("new_pass"), "new", "new-password")],
    async (v) => { me = await api("/api/password", v); renderLearner(true); toast(t("pass_ok")); })),
  section(t("log"), h("ul.lines", null, a.log.map((l) => h("li", null, h("strong", null, stampText(l.at, true)), h("span", null, l.device), tag(l.ok ? "ok" : "bad", t(l.ok ? "log_ok" : "log_fail"))))),
    h("p.hint", null, t("log_hint")), h("p", null, t("sess", { n: a.sessions })), a.sessions > 1 && h("button.btn.quiet", { type: "button", onclick: () => act("/api/sessions/end", {}, t("sess_ok")) }, t("sess_end")))))];
}

// ---------- страница родителя ----------

let kids = [], kidIndex = 0;
async function startParent() {
  const token = location.hash.slice(1);
  try { kids = (await api("/api/parent")).children; } catch (e) { kids = []; }
  if (token) {
    history.replaceState(null, "", "/parent");       // ссылка не остаётся в истории браузера
    try { await api("/api/parent/check", { token }); renderPin(token); } catch (e) { kids.length ? (renderParent(), toast(errText(e))) : renderPin(null, errText(e)); }
  } else if (kids.length) renderParent();
  else renderPin(null, t("p_none"));
}
function renderPin(token, message) {
  document.title = t("p_title");
  $app.replaceChildren(shell("login", h("h1", null, t("p_title")),
    message && h("p.note.warn", { role: "alert" }, message),
    token && [h("p.lead", null, t("p_enter")), form(t("open"), [field(t("pin"), { name: "pin", inputmode: "numeric", pattern: "[0-9]{6}", maxlength: 6, autocomplete: "off", required: true })],
      async (v) => { kids = (await api("/api/parent/open", { token, pin: v.pin })).children; kidIndex = kids.length - 1; renderParent(); })]));
}
function parentWeek(k) {
  const w = k.week, out = [];
  if (w.attendance) out.push(t("p_week_att", { a: w.attendance.came, b: w.attendance.counted }));
  if (w.awards) out.push(t("p_week_awards", { n: w.awards.length }) + (w.awards.length ? ` (${w.awards.map((a) => a.title).join(", ")})` : ""));
  if (k.attendance) out.push(`${t("attendance")}: ${k.attendance.percent}%`);
  if (k.schedule && k.schedule[0]) out.push(`${t("next_class")}: ${dateDay(k.schedule[0].date)}, ${k.schedule[0].time}`);
  return out;
}
function renderParent() {
  if (!kids.length) return renderPin(null, t("p_none"));
  kidIndex = Math.min(kidIndex, kids.length - 1);
  const k = kids[kidIndex], name = (c) => c.first_name + " " + c.last_name, weekTitle = t("p_week", { a: dateText(k.week.from), b: dateText(k.week.to) });
  document.documentElement.lang = LANG ? "kk" : "ru"; document.title = t("p_title");
  const pick = (i) => { kidIndex = i; renderParent(); };
  $app.className = "";
  const lines = parentWeek(k), onbDone = k.orientation && k.orientation.filter((o) => o.done).length;
  $app.replaceChildren(h("header.top.parent", null, h("span.brand", null, h("i"), h("span", null, t("p_title"))), langButton()),
    h("main.page", null,
      kids.length > 1 && h("section", null, h("h2", null, t("p_kids")), h("div.kids", null, kids.map((c, i) => h("button", { type: "button", "aria-pressed": String(i === kidIndex), onclick: () => pick(i) },
        h("strong", null, name(c)), h("span", null, [c.attendance && `${t("attendance")}: ${c.attendance.percent}%`, c.schedule && c.schedule[0] && `${dateText(c.schedule[0].date)}, ${c.schedule[0].time}`].filter(Boolean).join(" · ")))))),
      h("h1", null, name(k)),
      k.status === "Freeze" ? h("div.note.bad", null, h("strong", null, t("alert_frozen")), h("p", null, t("p_frozen"))) : k.freeze && k.freeze.risk && h("div.note.warn", null, h("strong", null, t("alert_risk")), h("p", null, t("p_risk"))),
      h("div.columns", null, h("div", null,
        lines.length > 0 && section(weekTitle, h("ul.week", null, lines.map((l) => h("li", null, l))), h("div.btns.no-print", null, h("button.btn.quiet", { type: "button", onclick: () => copyText([name(k), weekTitle, ...lines].join("\n")) }, t("p_week_copy")), h("button.btn.quiet", { type: "button", onclick: () => downloadWeekly(k) }, t("p_rem"))), h("p.hint", null, t("p_week_hint"))),
        k.orientation && section(t("p_onb"), h("p", null, t("p_onb_left", { a: onbDone, b: 11 - onbDone })), meter(onbDone, 11)),
        k.path && k.path.length > 0 && section(t("sec_activities"), k.path.map((s) => h("div.ptrack" + skillClass(s.skill), null, h("h3", null, skillName(s.skill)), s.levels.filter((l) => l.total).map((l) =>
          h("details", null, h("summary", null, h("strong", null, t("level", { n: l.level })), h("span.count", null, meter(l.done, l.total), " ", t("prereqs_done", { a: l.done, b: l.total }))), h("ul.acts", null, l.items.map(activityRow))))))),
        k.attendance && section(t("attendance"), h("p", null, t("p_last", { date: k.attendance.last_visit ? dateDay(k.attendance.last_visit) : "–" })), attendancePart(k.attendance, false))),
      h("div", null, section(null, facts([
        k.status && [t("status"), statusTag(k.status)], [t("stage"), k.stage],
        k.workshops && [t("current_ws"), k.current ? workshopFact(k.current) : t(k.stage === "Онбординг" ? "no_current_onb" : "no_current")],
        k.workshops && [t("next_ws"), k.next ? workshopFact(k.next) : t("no_next")],
        k.workshops && [t("passed_ws"), h("strong.big", null, String(k.completed))],
        [t("skills"), k.skills.length ? h("ul.plain", null, k.skills.map((s) => h("li", null, skillLabel(s)))) : t("p_skills_later")],
        k.coach && [t("coach"), k.coach], k.pair_days && [t("pair"), `${daysText(k.pair_days)}, ${k.pair_time}`]])),
      k.workshops && k.workshops.length > 0 && section(t("sec_workshops"), h("ul.rows", null, k.workshops.map((w) => h("li", null, h("strong", null, w.title), workshopTag(w.status))))),
      k.schedule && section(t("p_upcoming"), h("ul.classes.compact", null, k.schedule.slice(0, 4).map((s) => classRow(s, false)))),
      h("section.no-print", null, h("p.hint", null, t("p_valid", { date: stampText(k.expires) })),
        h("details", null, h("summary", null, t("p_add")), h("p.hint", null, t("p_add_d")), form(t("open"), [field(t("par_link"), { name: "link", required: true, autocomplete: "off", maxlength: 300 })],
          async (v) => { const token = v.link.trim().split("#").pop(); await api("/api/parent/check", { token }); renderPin(token); })),
        h("div.btns", null, h("button.btn.quiet", { type: "button", onclick: () => window.print() }, t("print")),
          sureButton(t("p_forget"), t("sure"), async () => { try { kids = (await api("/api/parent/forget", { id: k.id })).children; renderParent(); } catch (e) { toast(errText(e)); } })))))),
    h("footer", null, t("data_date")));
}

// ---------- кабинет центра ----------

let center = null, group = "risk", coachPick = "";
const GROUPS = { risk: (l) => l.risk, low: (l) => l.percent < 70, blocked: (l) => l.blocked.length, missing: (l) => l.missing.length, pending: (l) => l.pending.length };
function renderCenter() {
  document.title = t("c_title");
  if (!center) return $app.replaceChildren(shell("login", h("h1", null, t("c_title")), form(t("sign_in"), [passwordField(t("c_code"), "code", "off")],
    async (v) => { await api("/api/center/login", { code: v.code }); center = await api("/api/center"); renderCenter(); })));
  $app.className = "";
  const pool = center.learners.filter((l) => !coachPick || l.coach === coachPick);
  const rows = GROUPS[group] ? pool.filter(GROUPS[group]) : [];
  const detail = (l) => ({ blocked: l.blocked, pending: l.pending, missing: l.missing }[group] || []).join(", ");
  $app.replaceChildren(h("header.top.parent", null, h("span.brand", null, h("i"), h("span", null, t("c_title"))), langButton(),
    h("button.btn.quiet", { type: "button", onclick: async () => { try { await api("/api/logout", { kind: "center" }); } catch (e) { return toast(errText(e)); } center = null; renderCenter(); } }, t("logout"))),
  h("main.page", null, h("h1", null, t("c_title")),
    h("div.groups", null, [...Object.keys(GROUPS), "messages"].map((g) => h("button", { type: "button", "aria-pressed": String(g === group), onclick: () => { group = g; renderCenter(); } },
      h("b", null, String(g === "messages" ? center.messages.length : pool.filter(GROUPS[g]).length)), h("span", null, t("c_" + g))))),
    group === "messages" ? [h("p.lead", null, t("c_msg_lead")), h("ul.rows", null, center.messages.map((m) => h("li.msg", null, h("small", null, `${m.message_id} · ${m.sender}`), h("p", null, m.text), h("small", null, t("c_solved", { where: SOLVED[m.message_id] || "–" })))))]
      : [h("div.field.narrow", null, h("label", { for: "coach" }, t("coach")), h("select", { id: "coach", onchange: (ev) => { coachPick = ev.target.value; renderCenter(); } }, h("option", { value: "" }, t("c_all")),
        center.coaches.map((c) => h("option", { value: c, selected: c === coachPick }, c)))),
      rows.length ? h("ul.rows", null, rows.map((l) => h("li", null, h("div", null, h("strong", null, l.name), h("small", null, `${t("coach")}: ${l.coach} · ${daysText(l.days)}, ${l.time}`),
        group === "missing" && h("small", null, l.next), detail(l) && h("p", null, detail(l))), h("div.btns", null, tag("mute", l.percent + "%"), l.risk && tag(l.frozen ? "bad" : "warn", l.frozen ? "Freeze" : t("alert_risk")))))) : h("p", null, t("c_empty"))]),
  h("footer", null, t("data_date")));
}

// ---------- запуск ----------

async function start(redraw) {
  document.documentElement.lang = LANG ? "kk" : "ru";
  const page = location.pathname;
  if (page === "/parent") return redraw && kids.length ? renderParent() : redraw && document.querySelector("[name=pin]") ? null : startParent();
  if (page === "/center") { if (!center) try { center = await api("/api/center"); } catch (e) { center = null; } return renderCenter(); }
  if (redraw) return me ? renderLearner(true) : renderLogin();
  try { me = await api("/api/me"); renderLearner(); } catch (e) { renderLogin(e.error === "net" ? errText(e) : null); }
}
window.addEventListener("hashchange", () => { if (location.pathname === "/parent") { if (location.hash.length > 1) startParent(); } else if (me) renderLearner(); });
window.addEventListener("DOMContentLoaded", () => start());
