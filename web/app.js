"use strict";

const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector('meta[name="token"]').content;

// ---------- Til ----------
// Matnlar kodda o'zbekcha. Tarjimasi tarjima.json da, server tanlangan tilini /lang.js (WORDS) da beradi.

const LANG = document.documentElement.lang; // uz, ru yoki en

// t("Muddat: {0}", "3-may") -> tanlangan tildagi matn
function t(text, ...values) {
  return (WORDS[text] ?? text).replace(/\{(\d)\}/g, (_, i) => values[i]);
}

// index.html dagi tayyor yozuvlar. Bir marta, ma'lumotlar chiqishidan oldin ishlaydi.
function translatePage() {
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const node = texts.currentNode;
    const text = node.data.trim();
    if (WORDS[text]) node.data = node.data.replace(text, () => WORDS[text]);
  }
  for (const name of ["aria-label", "placeholder", "alt", "data-title"]) {
    document.querySelectorAll(`[${name}]`).forEach((node) => node.setAttribute(name, t(node.getAttribute(name))));
  }
}
translatePage();

const MONTHS = {
  uz: ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul", "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"],
  ru: ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"],
  en: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
}[LANG];
const WEEKDAYS = {
  uz: ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"],
  ru: ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"],
  en: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
}[LANG];
// Son bilan keladigan so'z: [qolgan, o'tgan]. Ruscha va inglizchada songa qarab o'zgaradi.
const DAYS = {
  uz: { other: ["kun qoldi", "kun o'tdi"] },
  ru: { one: ["день остался", "день прошёл"], few: ["дня осталось", "дня прошло"], other: ["дней осталось", "дней прошло"] },
  en: { one: ["day left", "day ago"], other: ["days left", "days ago"] },
}[LANG];
const SPEECH_LANG = { uz: "uz-UZ", ru: "ru-RU", en: "en-US" }[LANG];

const MOODS = {
  idle: "Savolingizni kutyapman",
  thinking: "O'ylayapman",
  listening: "Eshityapman",
  preparing: "Ovoz tayyorlayapman, biroz kuting",
  speaking: "Gapiryapman",
  asking: "Ruxsatingiz kerak",
};

let state = null;       // serverdagi ma'lumotlarning oxirgi nusxasi
let selected = null;    // kalendarda tanlangan kun, "2030-01-05"
let shown = null;       // kalendarda ko'rinib turgan oy, [yil, oy]
let busy = false;       // javob kutilyaptimi
let askedId = null;     // ekrandagi ruxsat savoli
const announced = new Set();

// ---------- Yordamchi funksiyalar ----------

// "2027-02-02" -> "2-fevral, 2027". Vaqti bo'lsa: "2-fevral, 2027, 09:00"
function niceDate(text) {
  const [year, month, day] = text.slice(0, 10).split("-").map(Number);
  const time = text.slice(11, 16);
  const date = LANG === "uz" ? `${day}-${MONTHS[month - 1].toLowerCase()}, ${year}`
    : new Date(year, month - 1, day).toLocaleDateString(LANG === "en" ? "en-GB" : "ru-RU", { day: "numeric", month: "long", year: "numeric" });
  return date + (time ? `, ${time}` : "");
}

async function api(path, body = {}) {
  let response;
  try {
    response = await fetch("/api/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Token": TOKEN },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error(t("Zukkobek javob bermayapti. U yopilgan bo'lishi mumkin, qayta oching."));
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data.result;
}

// Matn doim textContent orqali qo'yiladi: begona matn HTML bo'lib qolmaydi.
function make(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function setMood(mood) {
  $("avatar").dataset.mood = mood;
  $("mood").textContent = t(MOODS[mood]);
}

function showProblem(text) {
  const box = make("div", "", "alert problem");
  const close = make("button", t("Yopish"), "quiet");
  close.onclick = () => box.remove();
  box.append(make("span", text), close);
  $("alerts").querySelector(".problem:not(.fixed)")?.remove();
  $("alerts").append(box);
}

async function act(path, body) {
  try {
    await api(path, body);
    await refresh();
    return true;
  } catch (error) {
    showProblem(error.message);
    return false;
  }
}

const useTool = (name, args) => act("tool", { name, arguments: args });

function confirmDialog(text, yesLabel) {
  $("dialog-text").textContent = text;
  $("yes").textContent = yesLabel;
  return new Promise((resolve) => {
    const finish = (answer) => {
      $("dialog").oncancel = null;
      $("dialog").close();
      resolve(answer);
    };
    $("yes").onclick = () => finish(true);
    $("no").onclick = () => finish(false);
    $("dialog").oncancel = () => finish(false);
    $("dialog").showModal();
    $("no").focus();
  });
}

function removeButton(label, action) {
  const button = make("button", "×", "remove");
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.onclick = action;
  return button;
}

// ---------- Ma'lumotlarni ko'rsatish ----------

async function refresh() {
  state = await api("state");
  if (!selected) selected = state.today;
  if (!shown) shown = [Number(state.today.slice(0, 4)), Number(state.today.slice(5, 7)) - 1];
  showDates();
  showTasks();
  showToday();
  showCalendar();
  showDocuments();
  showVoice();
  showAlerts();
}

function countdown(days) {
  if (days === 0) return t("bugun");
  const words = DAYS[new Intl.PluralRules(LANG).select(Math.abs(days))] || DAYS.other;
  return words[days > 0 ? 0 : 1];
}

function showDates() {
  $("dates").replaceChildren(...state.dates.map(({ name, days }) => {
    const row = make("div", "", "date");
    if (days) row.append(make("b", Math.abs(days)));
    row.append(make("span", `${countdown(days)}: ${name}`));
    return row;
  }));
  $("date-list").replaceChildren(...state.dates.map(({ id, date, name }) => {
    const row = make("li");
    const text = make("span", name);
    text.append(make("small", niceDate(date)));
    row.append(text, removeButton(t("O'chirish: {0}", name), async () => {
      if (await confirmDialog(t("\"{0}\" sanasi o'chirilsinmi?", name), t("Ha, o'chirilsin"))) act("date/delete", { id });
    }));
    return row;
  }));
  if (!state.dates.length) $("date-list").append(emptyRow(t("Hali sana yozilmagan.")));
  $("model").textContent = state.shared ? t("Umumiy bepul limit (kalitsiz)") : state.model || t("Hali sozlanmagan");
  $("shared-note").hidden = !state.shared;
  renderModels();
  renderConnections();
  renderSocial();
  renderSettings();
  $("autostart").checked = state.autostart;
  $("quit").hidden = !state.installed;
  if (state.installed) $("autostart-hint").textContent = t("Oynani yopsangiz ham Zukkobek orqada ishlab turadi va eslatadi.");
  $("backup").textContent = state.backup ? t("Oxirgi nusxa: {0}", niceDate(state.backup)) : t("Hali nusxa olinmagan");
  $("now").textContent = niceDate(state.today);
}

// ---------- Model va limit ----------

const EFFORT_NAMES = { low: "past", medium: "o'rta", high: "yuqori" };

function usageText(model) {
  if (model.finished) return t("Bugungi limit tugadi");
  if (model.daily) return t("Bugun: {0} / {1} so'rov", model.requests, model.daily);
  return model.requests ? t("Bugun: {0} so'rov", model.requests) : t("Bugun ishlatilmagan");
}

function renderModels() {
  const { choices, current, effort, resets } = state.models;
  const chosen = choices.find((model) => model.id === current);
  $("model-open").hidden = !chosen && !state.shared;
  $("model-open").textContent = state.shared ? t("Bepul") : chosen
    ? t(chosen.name) + (effort ? `, ${t(EFFORT_NAMES[effort])}` : "") : "";
  $("models-shared").hidden = !state.shared;
  $("models-list").hidden = $("efforts").hidden = !choices.length;
  const focused = document.activeElement?.name === "model" ? document.activeElement.value : "";
  $("models-list").replaceChildren($("models-list").firstElementChild, ...choices.map((model) => {
    const row = make("label", "", "model");
    const input = make("input");
    input.type = "radio";
    input.name = "model";
    input.value = model.id;
    input.checked = model.id === current;
    input.onchange = () => chooseModel(model.id, effort);
    const text = make("span", "", "model-text");
    const title = make("b", t(model.name));
    if (model.name !== model.id) title.append(make("small", model.id));
    text.append(title);
    if (model.about) text.append(make("span", t(model.about)));
    text.append(make("small", usageText(model)));
    if (model.daily) {
      const bar = make("progress");
      bar.max = model.daily;
      bar.value = model.finished ? model.daily : model.requests;
      bar.setAttribute("aria-label", usageText(model));
      text.append(bar);
    }
    row.append(input, text);
    return row;
  }));
  if (focused) $("models-list").querySelector(`input[value="${CSS.escape(focused)}"]`)?.focus();
  for (const input of $("efforts").querySelectorAll("input")) {
    input.checked = input.value === effort;
    input.onchange = () => chooseModel(current, input.value);
  }
  $("models-note").hidden = !choices.length;
  $("models-note").textContent = (resets
    ? t("Bepul limit har kuni soat {0} da yangilanadi. Google limit sonini oldindan aytmaydi: u tugaganda shu yerda ko'rinadi.", resets) + " " : "")
    + t("So'rovlarni Zukkobek o'zi sanaydi. Bitta savolga bir nechta so'rov ketishi mumkin.");
}

async function chooseModel(model, effort) {
  await act("model", { model, effort });
  renderModels(); // saqlanmagan bo'lsa, belgi eski joyiga qaytadi
}

const openModels = () => $("models").showModal();
$("model-open").onclick = openModels;
$("model-settings").onclick = openModels;
$("models-close").onclick = () => $("models").close();

const CONNECTION_NAMES = [
  ["ai", t("AI hisobi")],
  ["voice", t("Gemini ovozi")],
  ["telegram", t("Telegram bot")],
  ["account", t("Telegram akkaunt (xabar yozish)")],
];

function renderConnections() {
  const list = $("connections");
  list.replaceChildren();
  for (const [key, label] of CONNECTION_NAMES) {
    const on = Boolean(state.connections && state.connections[key]);
    const row = make("li");
    row.append(make("span", label), make("span", t(on ? t("ulangan") : t("ulanmagan")), on ? "on" : "off"));
    list.append(row);
  }
}

// ---------- Ijtimoiy tarmoqlar ----------

function renderSocial() {
  for (const box of document.querySelectorAll(".social")) {
    const on = Boolean(state.social && state.social[box.dataset.service]);
    const mark = box.querySelector(".state");
    mark.textContent = on ? t("ulangan") : t("ulanmagan");
    mark.className = on ? "state on" : "state off";
    box.querySelector("[data-off]").hidden = !on;
  }
}

for (const form of document.querySelectorAll("form[data-social]")) {
  form.onsubmit = async (event) => {
    event.preventDefault();
    const button = form.querySelector(".main");
    button.disabled = true;
    const owner = form.elements.owner ? form.elements.owner.value : "";
    const body = { service: form.dataset.social, token: form.elements.token.value, owner };
    if (await act("social/connect", body)) form.reset();  // token sahifada qolmaydi
    button.disabled = false;
  };
}
for (const button of document.querySelectorAll("[data-off]")) {
  button.onclick = () => act("social/disconnect", { service: button.dataset.off });
}

// Google skripti faqat YouTube bo'limi ochilganda yuklanadi. Kirish oynasi tugma bosilgan
// zahoti ochilishi kerak, shuning uchun u oldindan tayyorlanadi.
let googleClient = null;

function prepareYoutube() {
  if (document.getElementById("gsi")) return;
  const script = document.createElement("script");
  script.id = "gsi";
  script.src = "https://accounts.google.com/gsi/client";
  script.onload = () => {
    googleClient = google.accounts.oauth2.initTokenClient({
      client_id: state.youtube_client,
      scope: "https://www.googleapis.com/auth/youtube.force-ssl",
      callback: (answer) => {
        if (!answer.access_token) return;
        act("social/youtube", { token: answer.access_token, seconds: Number(answer.expires_in) });
      },
    });
    $("youtube-connect").disabled = false;
  };
  script.onerror = () => script.remove();
  document.head.append(script);
}
document.querySelector('.social[data-service="youtube"]').ontoggle = prepareYoutube;
$("youtube-connect").onclick = () => {
  if (googleClient) googleClient.requestAccessToken();
  else prepareYoutube();
};

let settingsChanged = false; // tanlangan, lekin hali saqlanmagan sozlama bormi

function renderSettings() {
  const form = $("settings-form");
  if (!state.voices || !state.settings) return;
  if (!form.elements.voice.options.length) {
    for (const name of state.voices) form.elements.voice.append(new Option(name, name));
  }
  if (settingsChanged) return; // sahifa yangilanganda tanlov eskisiga qaytmasin
  form.elements.voice.value = state.settings.voice;
  form.elements.style.value = state.settings.style;
  form.elements.name.value = state.settings.name;
}

function editTaskForm(task, item) {
  const form = make("form", "", "task-edit");
  const text = make("input");
  text.value = task.text;
  text.maxLength = 2000;
  text.required = true;
  text.setAttribute("aria-label", t("Vazifa matni"));
  const due = make("input");
  due.type = "date";
  due.value = task.due || "";
  due.setAttribute("aria-label", t("Muddat"));
  const save = make("button", t("Saqlash"), "main");
  save.type = "submit";
  const cancel = make("button", t("Bekor"), "quiet");
  cancel.type = "button";
  const finish = () => {
    delete item.dataset.editing;
    showTasks();
    showToday();
  };
  cancel.onclick = finish;
  form.append(text, due, save, cancel);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const args = { task_id: task.id, text: text.value };
    if (due.value) args.due_date = due.value;
    else if (task.due) args.clear_due = true;
    if (await useTool("update_task", args)) finish();
  };
  item.dataset.editing = task.id;
  item.replaceChildren(form);
  text.focus();
}

function taskItem(task) {
  const item = make("li", "", task.done ? "done" : "");
  const box = make("input");
  box.type = "checkbox";
  box.checked = Boolean(task.done);
  box.disabled = box.checked;
  box.setAttribute("aria-label", t("Bajarildi: {0}", task.text));
  if (task.takror && !task.done) box.title = t("Bajarilganda vazifa o'chmaydi, keyingi muddatga o'tadi");
  box.onchange = async () => {
    if (!await useTool("complete_task", { task_id: task.id })) box.checked = false;
  };
  const text = make("span", task.text);
  if (task.muhim) text.append(make("small", t("Muhim"), "important"));
  if (task.takror) text.append(make("small", task.takror === "kunlik" ? t("Har kuni") : t("Har hafta"), "repeat"));
  if (task.due) {
    const late = !task.done && task.due < state.today;
    text.append(make("small", late ? t("Muddati o'tgan: {0}", niceDate(task.due)) : t("Muddat: {0}", niceDate(task.due)), late ? "late" : ""));
  }
  const edit = make("button", t("Tahrirlash"), "quiet small-btn");
  edit.type = "button";
  edit.setAttribute("aria-label", t("Tahrirlash: {0}", task.text));
  edit.onclick = () => editTaskForm(task, item);
  item.append(box, text, edit, removeButton(t("O'chirish: {0}", task.text), async () => {
    if (await confirmDialog(t("\"{0}\" vazifasi o'chirilsinmi?", task.text), t("Ha, o'chirilsin"))) {
      useTool("delete_task", { task_id: task.id });
    }
  }));
  return item;
}

function fillTasks(id, tasks, emptyText) {
  const list = $(id);
  // Tahrirlanayotgan qatorga tegmaymiz: sahifa yangilanganda yozilgan matn yo'qolmasin.
  const editing = new Map([...list.children].filter((item) => item.dataset.editing)
    .map((item) => [item.dataset.editing, item]));
  for (const item of [...list.children]) {
    if (!tasks.some((task) => String(task.id) === item.dataset.editing)) item.remove();
  }
  let last = null;
  for (const task of tasks) {
    let item = editing.get(String(task.id));
    if (!item) {
      item = taskItem(task);
      if (last) last.after(item);
      else list.prepend(item);
    }
    last = item;
  }
  if (!tasks.length) list.append(emptyRow(emptyText));
}

const TASK_FILTERS = {
  hammasi: () => true,
  muhim: (task) => Boolean(task.muhim),
  muddati_otgan: (task) => Boolean(task.due) && task.due < state.today,
};
let taskFilter = "hammasi";

function showTasks() {
  const keep = TASK_FILTERS[taskFilter];
  document.querySelectorAll("[data-task-filter]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.taskFilter === taskFilter));
  });
  const open = state.tasks.filter((task) => !task.done && keep(task));
  fillTasks("tasks", open, taskFilter === "hammasi" ? t("Birinchi vazifangizni yuqoriga yozing.") : t("Bu filtrga mos vazifa yo'q."));
  fillTasks("done-tasks", state.tasks.filter((task) => task.done && keep(task)), t("Hali bajarilgan vazifa yo'q."));
  $("task-count").textContent = state.tasks.filter((task) => !task.done).length || "";
}

document.querySelectorAll("[data-task-filter]").forEach((button) => {
  button.onclick = () => {
    taskFilter = button.dataset.taskFilter;
    showTasks();
  };
});

// Bosh sahifaning o'ng tomoni: muddati kelgan ishlar va eng yaqin eslatmalar.
function showToday() {
  fillTasks("today-tasks", state.tasks.filter((task) => !task.done && task.due && task.due <= state.today),
    t("Bugunga muddatli vazifa yo'q."));
  $("today-reminders").replaceChildren(...state.reminders.slice(0, 4).map((reminder) => {
    const row = make("li");
    const text = make("span", reminder.text);
    text.append(make("small", niceDate(reminder.at)));
    row.append(text);
    return row;
  }));
  if (!state.reminders.length) $("today-reminders").append(emptyRow(t("Kutilayotgan eslatma yo'q.")));
}

function emptyRow(text) {
  return make("li", text, "empty");
}

function showDocuments() {
  $("documents").replaceChildren(...state.documents.map((doc) => {
    const row = make("li");
    const name = make("span", doc.name);
    name.append(make("small", t("Yuklangan: {0}", niceDate(doc.added))));
    row.append(name, removeButton(t("O'chirish: {0}", doc.name), async () => {
      if (await confirmDialog(t("\"{0}\" hujjati o'chirilsinmi?", doc.name), t("Ha, o'chirilsin"))) {
        act("document/delete", { id: doc.id });
      }
    }));
    return row;
  }));
  if (!state.documents.length) $("documents").append(emptyRow(t("Hali hujjat yuklanmagan.")));

  $("notes").replaceChildren(...state.notes.map((note) => {
    const row = make("li");
    const text = make("span", note.text);
    text.append(make("small", niceDate(note.created)));
    row.append(text, removeButton(t("O'chirish: {0}", note.text), async () => {
      if (await confirmDialog(t("\"{0}\" eslatmasi o'chirilsinmi?", note.text), t("Ha, o'chirilsin"))) act("note/delete", { id: note.id });
    }));
    return row;
  }));
  if (!state.notes.length) {
    $("notes").append(emptyRow(t("Hali eslatma yo'q.")));
  }

  $("corrections").replaceChildren(...state.corrections.map((item) => {
    const row = make("li");
    const text = make("span", item.right);
    text.append(make("small", item.kind === "talaffuz" ? t("{0} so'zining o'qilishi", item.wrong) : item.kind === "qoida" ? t("Qoida, oldingi odat: {0}", item.wrong) : t("Xatosi: {0}", item.wrong)));
    row.append(text, removeButton(t("Unutish: {0}", item.right), () => act("correction/delete", { id: item.id })));
    return row;
  }));
  if (!state.corrections.length) $("corrections").append(emptyRow(t("Hali tuzatish yo'q.")));
}

function showAlerts() {
  document.querySelectorAll(".alert.reminder, .alert.fixed").forEach((node) => node.remove());
  if (state.llm_problem) {
    $("alerts").prepend(make("div", t("Suhbat hali ishlamaydi: AI kaliti ulanmagan. Sozlamalar sahifasida \"O'z kalitimni qo'shish\" tugmasini bosing."), "alert problem fixed"));
  }
  for (const reminder of state.reminders.filter((r) => state.due.includes(r.id))) {
    const box = make("div", "", "alert reminder");
    const done = make("button", t("Ko'rdim"));
    done.onclick = () => act("reminder/close", { id: reminder.id });
    box.append(make("span", t("{0} eslatmasi: {1}", reminder.at.slice(11), reminder.text)), done);
    $("alerts").prepend(box);
    if (!announced.has(reminder.id)) {
      announced.add(reminder.id);
      if ("Notification" in window && Notification.permission === "granted") {
        new Notification(t("Zukkobek eslatmasi"), { body: reminder.text, icon: "/icon.svg" });
      }
    }
  }
}

// ---------- Kalendar ----------

const REPEATS = { kunlik: "Har kuni", ish_kunlari: "Ish kunlari", haftalik: "Har hafta" };
const iso = (year, month, day) =>
  `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

function eventsOn(day) {
  return [
    ...state.dates.filter((d) => d.date === day).map((d) => ({ text: d.name, kind: t("Muhim sana"), major: true })),
    ...state.reminders.filter((r) => r.at.startsWith(day)).map((r) => ({ text: r.text, kind: t("Eslatma, {0}", r.at.slice(11)) + (r.takror ? `, ${t(REPEATS[r.takror])}` : ""), reminder: r })),
    ...state.tasks.filter((task) => task.due === day && !task.done).map((task) => ({ text: task.text, kind: task.muhim ? t("Vazifa muddati, muhim") : t("Vazifa muddati") })),
  ];
}

function showCalendar() {
  const [year, month] = shown;
  $("month").textContent = `${MONTHS[month]} ${year}`;
  const cells = WEEKDAYS.map((name) => make("span", name));
  const offset = (new Date(year, month, 1).getDay() + 6) % 7; // hafta dushanbadan
  for (let i = 0; i < offset; i++) cells.push(make("span"));
  const length = new Date(year, month + 1, 0).getDate();
  for (let number = 1; number <= length; number++) {
    const day = iso(year, month, number);
    const events = eventsOn(day);
    const button = make("button", number);
    button.type = "button";
    button.classList.toggle("today", day === state.today);
    button.classList.toggle("busy", events.length > 0);
    button.classList.toggle("major", events.some((e) => e.major));
    button.setAttribute("aria-pressed", day === selected);
    button.setAttribute("aria-label", events.length ? t("{0}, {1} ta reja", niceDate(day), events.length) : niceDate(day));
    button.onclick = () => { selected = day; showCalendar(); };
    cells.push(button);
  }
  const focused = document.activeElement?.closest("#days") ? document.activeElement.textContent : null;
  $("days").replaceChildren(...cells);
  if (focused) cells.find((c) => c.tagName === "BUTTON" && c.textContent === focused)?.focus();

  $("day-title").textContent = niceDate(selected);
  $("day-list").replaceChildren(...eventsOn(selected).map((event) => {
    const row = make("li");
    const text = make("span", event.text);
    text.append(make("small", event.kind));
    row.append(text);
    if (event.reminder) {
      row.append(removeButton(t("Eslatmani bekor qilish: {0}", event.text), () =>
        act("reminder/close", { id: event.reminder.id })));
    }
    return row;
  }));
  if (!$("day-list").children.length) $("day-list").append(emptyRow(t("Bu kunga reja yo'q.")));
}

function moveMonth(step) {
  const date = new Date(shown[0], shown[1] + step, 1);
  shown = [date.getFullYear(), date.getMonth()];
  showCalendar();
}
$("prev").onclick = () => moveMonth(-1);
$("next").onclick = () => moveMonth(1);

// ---------- Suhbat ----------

// Javobdagi ``` kod ```, **qalin**, *qiya* va `kod` belgilarini chiroyli ko'rsatadi.
function formatAnswer(text) {
  return text.split("```").map((part, index) => {
    if (index % 2) {
      const block = make("pre");
      const code = part.replace(/^[\w+-]*\n/, "").replace(/\n$/, "");
      block.append(make("code", code), smallButton(t("Nusxalash"), (button) => copyText(code, button)));
      return block;
    }
    return formatText(part);
  }).flat().filter((node) => node.textContent);
}

const ITEM = /^\s*(?:[*•-]|\d+[.)])\s+/;
const ROW = /^\s*\|.*\|\s*$/;

// Sarlavha, ro'yxat, jadval va oddiy matn. Boshqa hamma narsa qanday bo'lsa, shunday qoladi.
function formatText(text) {
  const nodes = [];
  let plain = [];
  const flush = () => {
    if (plain.join("").trim()) nodes.push(inline("p", plain.join("\n").trim()));
    plain = [];
  };
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const heading = lines[i].match(/^#{1,4}\s+(.+)/);
    if (heading) {
      flush();
      nodes.push(inline("h3", heading[1]));
    } else if (ROW.test(lines[i]) && /^[\s|:-]+$/.test(lines[i + 1] || "")) {
      flush();
      const table = make("table");
      for (let head = true; i < lines.length && ROW.test(lines[i]); i++, head = false) {
        if (/^[\s|:-]+$/.test(lines[i])) continue;
        const row = make("tr");
        row.append(...lines[i].trim().slice(1, -1).split("|").map((cell) => inline(head ? "th" : "td", cell.trim())));
        table.append(row);
      }
      i--;
      const wrap = make("div", "", "table");
      wrap.append(table);
      nodes.push(wrap);
    } else if (ITEM.test(lines[i])) {
      flush();
      const first = lines[i].match(/^\s*(\d+)/);
      const list = make(first ? "ol" : "ul");
      if (first) list.start = Number(first[1]);
      for (; i < lines.length && ITEM.test(lines[i]) && Boolean(lines[i].match(/^\s*\d/)) === Boolean(first); i++) {
        list.append(inline("li", lines[i].replace(ITEM, "")));
      }
      i--;
      nodes.push(list);
    } else if (/^\s*-{3,}\s*$/.test(lines[i])) flush(); // ajratuvchi chiziq
    else plain.push(lines[i]);
  }
  flush();
  return nodes;
}

function link(url, text = url) {
  const node = make("a", text);
  node.title = url; // matn boshqacha bo'lsa ham, qayerga olib borishi ko'rinadi
  node.href = url;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}

function inline(tag, text) {
  const paragraph = make(tag);
  for (const piece of text.split(/(\[[^\]\n]+\]\(https?:\/\/[^\s)]+(?:\([^\s)]*\)[^\s)]*)?\)|https?:\/\/[^\s<>"'`*]*[^\s<>"'`*.,;:!?]|\*\*[^*]+\*\*|`[^`]+`|(?<![\w*])\*[^*\s](?:[^*\n]*[^*\s])?\*(?![\w*]))/)) {
    if (/^https?:\/\//.test(piece)) paragraph.append(link(piece));
    else if (/^\[[^\]]+\]\(https?:/.test(piece)) paragraph.append(link(piece.slice(piece.indexOf("](") + 2, -1), piece.slice(1, piece.indexOf("]("))));
    else if (piece.length > 4 && piece.startsWith("**")) paragraph.append(make("strong", piece.slice(2, -2)));
    else if (piece.length > 2 && piece.startsWith("`")) paragraph.append(make("code", piece.slice(1, -1)));
    else if (/^\*[^*]+\*$/.test(piece)) paragraph.append(make("em", piece.slice(1, -1)));
    else paragraph.append(piece);
  }
  return paragraph;
}

async function copyText(text, button) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    return showProblem(t("Nusxalab bo'lmadi. Matnni belgilab, Ctrl+C ni bosing."));
  }
  const label = button.textContent;
  button.textContent = t("Nusxalandi");
  setTimeout(() => { button.textContent = label; }, 1500);
}

function smallButton(text, action) {
  const button = make("button", text, "link");
  button.type = "button";
  button.onclick = () => action(button);
  return button;
}

function addMessage(kind, text, steps = [], picture = "") {
  $("messages").querySelector(".start")?.remove();
  $("messages").querySelectorAll(".again").forEach((node) => node.remove()); // faqat oxirgi javob qayta so'raladi
  const box = make("div", kind === "user" ? text : "", `message ${kind}`);
  if (picture) {
    const image = make("img");
    image.src = picture;
    image.alt = t("Biriktirilgan rasm");
    box.prepend(image);
  }
  if (kind !== "user") box.append(...formatAnswer(text));
  if (steps.length) {
    const details = make("details");
    const list = make("ul");
    details.append(make("summary", t("Qanday bajardim: {0} qadam", steps.length)), list);
    for (const step of steps) {
      list.append(make("li", t("Amal: {0}\nNatija: {1}", `${step.tool}(${JSON.stringify(step.arguments)})`, step.result),
        step.failed ? "failed" : ""));
    }
    box.append(details);
  }
  if (kind === "agent") {
    const actions = make("div", "", "actions");
    actions.append(smallButton(t("Nusxalash"), (button) => copyText(text, button)));
    if (!steps.length) { // amal bajargan javob takrorlanmaydi: vazifa ikki marta yozilardi
      const again = smallButton(t("Qayta javob"), () => askAgain(box));
      again.classList.add("again");
      actions.append(again);
    }
    box.append(actions);
  }
  $("messages").append(box);
  box.scrollIntoView({ block: "end" });
}

function showStart() {
  const box = make("div", "", "start");
  const examples = make("div", "", "examples");
  box.append(make("h2", t("Bugun nimadan boshlaymiz?")),
    make("p", t("Savol bering, vazifa qo'shing yoki konspektingizdan so'rang.")), examples);
  for (const text of [t("Bugun qanday vazifalarim bor?"), t("Imtihongacha necha kun qoldi?"), t("Python'da list va tuple farqi nimada?")]) {
    const button = make("button", text, "quiet");
    button.type = "button";
    button.onclick = () => ask(text);
    examples.append(button);
  }
  $("messages").replaceChildren(box);
}

// Javob kutilayotganda o'chirish uchun ruxsat so'ralishi mumkin.
async function watchQuestion() {
  while (busy) {
    try {
      const { question } = await api("state");
      if (question && question.id !== askedId && !$("dialog").open) {
        askedId = question.id;
        setMood("asking");
        const allow = await confirmDialog(question.text, t("Ha, davom etsin"));
        setMood("thinking");
        await api("confirm", { id: question.id, allow });
      }
    } catch (error) {
      showProblem(error.message);
    }
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
}

function setBusy(value) {
  busy = value;
  $("send").textContent = value ? t("To'xtatish") : t("Yuborish");
}

// Oxirgi javobni yangisiga almashtiradi.
function askAgain(box) {
  if (busy) return;
  box.remove();
  getAnswer("retry");
}

async function ask(text, file = null) {
  if (busy || !text.trim()) return;
  text = text.trim();
  if (file && !file.picture) { // hujjat Xotiraga saqlanadi, javob undan qidiriladi
    if (!await act("document/add", { name: file.name, content: file.content })) return false;
    text = `${text}\n[${t("Hujjat")}: ${file.name}]`;
  }
  addMessage("user", text, [], file?.address);
  await getAnswer("chat", { text, picture: file?.picture ? file.content : "" });
}

async function getAnswer(path, body) {
  let speaking = null;
  setBusy(true);
  stopSpeaking();
  setMood("thinking");
  watchQuestion();
  try {
    const { answer, steps, backup } = await api(path, body);
    addMessage("agent", answer, steps);
    if (backup) {
      $("messages").lastElementChild.querySelector(".actions")
        .before(make("p", t("Tanlangan model band edi, bu savolga \"Tez\" model javob berdi."), "hint"));
    }
    setMood("idle");
    if (steps.some((step) => step.tool === "open_video" && !step.failed)) {
      stopLive(); // video ovozini savol deb eshitmasin, ustidan gapirmasin ham
    } else {
      speaking = speak(answer, live);
    }
  } catch (error) {
    stopLive();
    addMessage("error", error.message);
    setMood("idle");
  }
  setBusy(false);
  refresh().catch((error) => showProblem(error.message));
  if (live) {
    await speaking; // agent gapirib bo'lgach, yana tinglaydi
    if (live && !busy) listen();
  }
}

$("chat-form").onsubmit = async (event) => {
  event.preventDefault();
  if (busy) return;
  const file = attached;
  const text = $("text").value.trim() ? $("text").value
    : !file ? "" : file.picture ? t("Bu rasmda nima bor?") : t("Shu hujjatning qisqacha mazmunini ayt");
  if (!text) return;
  $("text").value = "";
  resize();
  attach(null);
  if (await ask(text, file) === false) { // hujjat saqlanmadi: yozilgani yo'qolmasin
    $("text").value = text;
    resize();
  }
};
// Javob kutilayotganda shu tugma to'xtatadi. Enter esa hech narsani to'xtatmaydi.
$("send").onclick = (event) => {
  if (!busy) return;
  event.preventDefault();
  $("dialog").open && $("no").click();
  api("stop").catch((error) => showProblem(error.message));
};

// ---------- Rasm va hujjat biriktirish ----------

let attached = null; // {name, content, picture, address}

function attach(file) {
  attached = file;
  $("attached").hidden = !file;
  $("attached-image").hidden = !file?.picture;
  if (file?.picture) $("attached-image").src = file.address;
  $("attached-name").textContent = file?.name || "";
}

const toBase64 = (blob) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result.split(",")[1] || "");
  reader.onerror = reject;
  reader.readAsDataURL(blob);
});

// Katta rasm kichraytiriladi: javob tezlashadi. Ichidagi joylashuv ma'lumoti ham o'chadi.
async function shrink(file) {
  const image = await createImageBitmap(file);
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
  const canvas = make("canvas");
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  const pen = canvas.getContext("2d");
  pen.fillStyle = "#fff";
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.88));
}

async function chooseFile(file) {
  if (!file) return;
  if (file.size > 10 * 1024 * 1024) return showProblem(t("Fayl juda katta. 10 MB dan kichik fayl tanlang."));
  const picture = file.type.startsWith("image/");
  if (picture && !state.pictures) {
    return showProblem(t("Rasmni tushunish uchun o'z bepul kalitingiz kerak. Uni Sozlamalar sahifasida qo'shing."));
  }
  try {
    const data = picture ? await shrink(file) : file;
    attach({ name: file.name, picture, content: await toBase64(data), address: picture ? URL.createObjectURL(data) : "" });
    $("text").focus();
  } catch {
    showProblem(t("Faylni o'qib bo'lmadi."));
  }
}
$("attach").onchange = () => {
  chooseFile($("attach").files[0]);
  $("attach").value = "";
};
$("detach").onclick = () => attach(null);
$("text").onpaste = (event) => {
  const file = [...event.clipboardData.files].find((item) => item.type.startsWith("image/"));
  if (!file) return;
  event.preventDefault();
  chooseFile(file);
};
$("chat-form").ondragover = (event) => event.preventDefault();
$("chat-form").ondrop = (event) => {
  if (!event.dataTransfer.files.length) return;
  event.preventDefault();
  chooseFile(event.dataTransfer.files[0]);
};
$("text").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("chat-form").requestSubmit();
  }
};
function resize() {
  $("text").style.height = "auto";
  const height = $("text").scrollHeight + 2;
  $("text").style.height = `${height}px`;
  $("text").style.overflowY = height > 160 ? "auto" : "hidden"; // CSS'dagi max-height bilan bir xil
}
$("text").oninput = resize;
$("restart").onclick = async () => {
  if (busy) return;
  stopLive();
  if (await act("restart")) showStart(); // hozirgisi "Eski suhbatlar" ga o'tadi
};

// ---------- Eski suhbatlar ----------

async function showChats() {
  const chats = await api("chats");
  $("chats-list").replaceChildren(...chats.map((chat) => {
    const row = make("li");
    const open = make("button", chat.title, "chat-name");
    open.type = "button";
    open.append(make("small", niceDate(chat.at)));
    open.onclick = async () => {
      $("chats").close();
      if (busy || !await act("chats/open", { id: chat.id })) return;
      stopLive();
      showStart();
      showHistory().catch((error) => showProblem(error.message));
    };
    row.append(open, removeButton(t("Suhbatni o'chirish: {0}", chat.title), async () => {
      if (!await confirmDialog(t("Bu suhbat butunlay o'chirilsinmi? {0}", chat.title), t("Ha, o'chirilsin"))) return;
      if (await act("chats/delete", { id: chat.id })) showChats().catch((error) => showProblem(error.message));
    }));
    return row;
  }));
  if (!chats.length) $("chats-list").append(emptyRow(t("Hali eski suhbat yo'q. \"Yangi suhbat\" bosilganda, hozirgisi shu yerga o'tadi.")));
  if (!$("chats").open) $("chats").showModal();
}
$("chats-open").onclick = () => showChats().catch((error) => showProblem(error.message));
$("chats-close").onclick = () => $("chats").close();

// ---------- Ovoz ----------

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition = null;
let live = false;   // ovozli suhbat: tinglash, javob, yana tinglash
let silences = 0;   // ketma-ket necha marta hech narsa eshitilmadi
if (!Recognition) {
  $("mic").disabled = $("live").disabled = true;
  $("mic").title = $("live").title = t("Bu brauzer ovozni tanimaydi. Chrome yoki Edge'da oching.");
}

function listen() {
  if (recognition) return;
  stopSpeaking(); // agent o'z ovozini eshitib qolmasin
  recognition = new Recognition();
  recognition.lang = SPEECH_LANG;
  recognition.interimResults = true;
  recognition.onresult = (event) => {
    $("text").value = [...event.results].map((r) => r[0].transcript).join("");
    resize();
  };
  recognition.onerror = (event) => {
    if (event.error === "no-speech" || event.error === "aborted") return;
    stopLive();
    showProblem(event.error === "not-allowed"
      ? t("Mikrofonga ruxsat berilmagan. Manzil qatorining chap boshidagi belgini bosing, mikrofonni yoqing va sahifani yangilang.")
      : t("Ovozni tanib bo'lmadi. Yana urinib ko'ring yoki yozing."));
  };
  recognition.onend = () => {
    recognition = null;
    $("mic").setAttribute("aria-pressed", "false");
    $("mic").textContent = t("Gapirish");
    if (!busy) setMood("idle");
    if (live) continueLive();
    else $("text").focus(); // matnni tekshirib, o'zingiz yuborasiz
  };
  recognition.start();
  $("mic").setAttribute("aria-pressed", "true");
  $("mic").textContent = t("To'xtatish");
  setMood("listening");
}
$("mic").onclick = () => (recognition ? recognition.stop() : listen());

// Ovozli suhbatda gap tugashi bilan savol o'zi yuboriladi.
function continueLive() {
  const text = $("text").value.trim();
  if (text) {
    silences = 0;
    $("text").value = "";
    resize();
    ask(text);
  } else if (++silences < 3) {
    listen();
  } else {
    stopLive();
    showProblem(t("Ovozingiz eshitilmadi, suhbatni to'xtatdim. Mikrofonni tekshiring."));
  }
}

function stopLive() {
  live = false;
  $("live").setAttribute("aria-pressed", "false");
  $("live").textContent = t("Ovozli suhbatni boshlash");
  if (Recognition) $("mic").disabled = false;
  recognition?.abort();
}

$("live").onclick = () => {
  if (live) {
    stopLive();
    stopSpeaking();
    return;
  }
  live = true;
  silences = 0;
  $("text").value = "";
  $("live").setAttribute("aria-pressed", "true");
  $("live").textContent = t("Suhbatni to'xtatish");
  $("mic").disabled = true; // tinglashni suhbatning o'zi boshqaradi
  if (!busy && !recognition) listen();
};

let audio = null;    // hozir o'qilayotgan ovoz
let speechDone = null; // ovoz tugaganini kutayotganlarga xabar beradi
let stream = null;   // Gemini'dan kelayotgan ovoz
let speechTurn = 0;  // yangi savol berilsa, eski ovoz kechikib chiqmasligi uchun

function stopSpeaking() {
  speechTurn++;
  if (audio) {
    audio.pause();
    URL.revokeObjectURL(audio.src);
    audio = null;
  }
  stream?.stop();
  stream = null;
  speechDone?.();
  speechDone = null;
  if (!busy) setMood("idle");
}

// Ovoz oxirigacha o'qilgach yoki to'xtatilgach tugaydi.
// always: ovozli suhbatda va namunada belgi yoqilmagan bo'lsa ham gapiradi.
async function speak(text, always = false) {
  if (!always && !$("speak").checked) return;
  stopSpeaking();
  const turn = speechTurn;
  setMood("preparing");
  try {
    if (await playStream(text, turn)) {
      if (turn === speechTurn) stopSpeaking();
      return;
    }
    if (turn !== speechTurn) return;
    const parts = await api("speech/parts", { text }); // zaxira: kompyuterdagi ovozlar
    const sounds = [];
    let ready = Promise.resolve();
    for (const [lang, part] of parts) { // birinchisi o'qilayotganda qolganlari tayyorlanadi
      ready = ready.then(() => (turn === speechTurn ? api("speech", { lang, text: part }) : null));
      ready.catch(() => {}); // xato pastda, navbati kelganda ko'rsatiladi
      sounds.push(ready);
    }
    for (let i = 0; i < parts.length; i++) {
      // Gap bo'laklari orasida jimlik bo'lmasin: butun gap tayyor bo'lgach boshlaymiz.
      let end = i;
      while (end < parts.length - 1 && !/[.!?]$/.test(parts[end][1])) end++;
      setMood("preparing"); // tayyor bo'lsa, darrov t("Gapiryapman")ga o'tadi
      await Promise.all(sounds.slice(i, end + 1));
      if (turn !== speechTurn) return;
      await play(await sounds[i]);
      if (turn !== speechTurn) return;
    }
    if (turn === speechTurn) stopSpeaking();
  } catch (error) {
    if (turn !== speechTurn) return; // o'zimiz to'xtatdik
    stopSpeaking();
    showProblem(error.name === "NotAllowedError"
      ? t("Brauzer ovozni to'xtatib qo'ydi. Sahifani bir marta bosib, qayta so'rang.") : error.message);
  }
}

// Ovozni kelishi bilan o'qiydi, hammasini kutmaydi. Ovoz kelmasa, false.
const RATE = 24000;
async function playStream(text, turn) {
  const abort = new AbortController();
  const context = new AudioContext({ sampleRate: RATE });
  stream = { stop() { abort.abort(); if (context.state !== "closed") context.close(); } };
  let next = 0;    // keyingi bo'lak boshlanadigan vaqt
  let rest = new Uint8Array(0); // 16 bitli nuqtaning yarmi qolib ketsa
  let last = null;
  try {
    const response = await fetch("/api/speech/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Token": TOKEN },
      body: JSON.stringify({ text }),
      signal: abort.signal,
    });
    if (!response.ok) return false;
    const reader = response.body.getReader();
    while (true) {
      const { done, value } = await reader.read();
      if (turn !== speechTurn) return true;
      if (done) break;
      const bytes = new Uint8Array(rest.length + value.length);
      bytes.set(rest);
      bytes.set(value, rest.length);
      const count = bytes.length >> 1;
      rest = bytes.slice(count * 2);
      if (!count) continue;
      const buffer = context.createBuffer(1, count, RATE);
      const view = new DataView(bytes.buffer);
      const samples = buffer.getChannelData(0);
      for (let i = 0; i < count; i++) samples[i] = view.getInt16(i * 2, true) / 32768;
      last = context.createBufferSource();
      last.buffer = buffer;
      last.connect(context.destination);
      if (next < context.currentTime) next = context.currentTime + 0.3; // uzilmasin
      last.start(next);
      next += buffer.duration;
      setMood("speaking");
    }
  } catch (error) {
    if (turn !== speechTurn) return true; // o'zimiz to'xtatdik
    if (!last) return false;
  }
  if (!last) return false;
  await new Promise((resolve) => {
    speechDone = resolve;
    setTimeout(resolve, Math.max(0, next - context.currentTime) * 1000);
  });
  return true;
}

// Bitta bo'lakni oxirigacha o'qiydi.
async function play(data) {
  const bytes = Uint8Array.from(atob(data), (char) => char.charCodeAt(0));
  if (audio) URL.revokeObjectURL(audio.src);
  audio = new Audio(URL.createObjectURL(new Blob([bytes], { type: "audio/wav" })));
  const finished = new Promise((resolve) => {
    audio.onended = resolve;
    speechDone = resolve;
  });
  await audio.play();
  setMood("speaking");
  await finished;
}

// Tanlov shu brauzerda eslab qolinadi. Boshida ovoz o'chiq.
$("speak").checked = localStorage.getItem("read-aloud") === "on";
$("speak").onchange = () => {
  localStorage.setItem("read-aloud", $("speak").checked ? "on" : "off");
  if ($("speak").checked) speak(t("Endi javoblarni ovoz chiqarib o'qiyman."));
  else stopSpeaking();
};

// ---------- Formalar va bo'limlar ----------

$("task-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target;
  const args = { text: form.elements.text.value };
  if (form.elements.due.value) args.due_date = form.elements.due.value;
  if (form.elements.repeat.value) args.repeat = form.elements.repeat.value;
  if (form.elements.important.checked) args.important = true;
  if (await useTool("add_task", args)) form.reset();
};

$("date-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target;
  if (await act("date/add", { date: form.elements.date.value, name: form.elements.name.value })) form.reset();
};

$("reminder-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target;
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
  const args = { text: form.elements.text.value, remind_at: `${selected} ${form.elements.time.value}`, repeat: form.elements.repeat.value };
  if (await useTool("add_reminder", args)) form.reset();
};

// Fayl tanlanganda uni base64 matnga aylantirib, "send" ga beradi.
function onFile(id, send) {
  $(id).onchange = () => {
    const file = $(id).files[0];
    if (!file) return;
    $(id).value = "";
    if (file.size > 10 * 1024 * 1024) return showProblem(t("Fayl juda katta. 10 MB dan kichik fayl tanlang."));
    const reader = new FileReader();
    reader.onload = () => send(file.name, reader.result.split(",")[1] || "");
    reader.onerror = () => showProblem(t("Faylni o'qib bo'lmadi."));
    reader.readAsDataURL(file);
  };
}
onFile("file", (name, content) => act("document/add", { name, content }));
onFile("avatar-file", async (name, content) => {
  if (!await act("avatar", { content })) return;
  document.querySelectorAll('img[src^="/avatar"]').forEach((img) => { img.src = `/avatar?${Date.now()}`; });
});

$("avatar-reset").onclick = async () => {
  const question = t("Hozirgi rasm avatar-eski nomi bilan saqlanadi, o'rniga robot yuzi qo'yiladi. Davom etasizmi?");
  if (!await confirmDialog(question, t("Ha, robot qo'yilsin"))) return;
  if (await act("avatar/reset")) {
    document.querySelectorAll('img[src^="/avatar"]').forEach((img) => { img.src = `/avatar?${Date.now()}`; });
  }
};

$("settings-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target.elements;
  if (await act("settings", { voice: form.voice.value, style: form.style.value, name: form.name.value })) {
    settingsChanged = false;
    renderSettings();
  }
};
$("settings-form").oninput = () => { settingsChanged = true; };

$("profile-form").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button");
  if (await act("profile", { text: event.target.elements.text.value })) {
    showStart();
    button.textContent = t("Saqlandi");
    setTimeout(() => { button.textContent = t("Saqlash"); }, 2000);
  }
};

// ---------- AI kalitini kiritish ----------

const KEY_PAGES = {
  gemini: "https://aistudio.google.com/apikey",
  openrouter: "https://openrouter.ai/settings/keys",
  huggingface: "https://huggingface.co/settings/tokens",
  claude: "https://platform.claude.com/settings/keys",
};

function showKeyField() {
  const { provider, key } = $("setup-form").elements;
  const own = provider.value in KEY_PAGES; // umumiy limitga kalit kerak emas
  if (own) $("key-link").href = KEY_PAGES[provider.value];
  $("key-page").hidden = $("key-field").hidden = !own;
  key.required = own;
}

function openSetup() {
  const form = $("setup-form").elements;
  form.name.value = state.settings.name;
  form.key.value = "";
  $("setup-problem").textContent = "";
  showKeyField();
  $("setup").showModal();
}
$("change-key").onclick = openSetup;
$("setup-later").onclick = () => $("setup").close();
$("setup-form").elements.provider.onchange = showKeyField;
$("setup-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target.elements;
  const button = event.target.querySelector(".main");
  button.disabled = true;
  button.textContent = t("Tekshiryapman...");
  $("setup-problem").textContent = "";
  try {
    await api("connect", { provider: form.provider.value, key: form.key.value, name: form.name.value });
    form.key.value = ""; // kalit sahifada qolmasin
    $("setup").close();
    document.querySelectorAll("#alerts .problem").forEach((box) => box.remove());
    await refresh();
  } catch (error) {
    $("setup-problem").textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = t("Ulash");
  }
};

$("quit").onclick = async () => {
  if (!await confirmDialog(t("Zukkobek yopilsinmi? Yopiq paytda eslatmalar kelmaydi."), t("Ha, yopilsin"))) return;
  await api("quit");
  document.body.replaceChildren(make("p", t("Zukkobek yopildi. Bu oynani ham yopishingiz mumkin."), "closed"));
};

// ---------- Foydalanuvchining o'z ovozi ----------

const VOICE_TEST = t("Salom! Endi men sizning ovozingizda gapiraman. Inglizcha: \"Hello, how are you today?\" Ruscha: \"Привет, как дела?\" Koreyscha: \"안녕하세요!\"");
const MAX_RECORDING = 75; // soniya
let recorder = null;
let testing = false; // namuna gap tayyorlanyapti yoki o'qilyapti

function showVoice() {
  if (recorder?.state === "inactive") $("voice-state").textContent = t("Ovozingiz tayyorlanmoqda. Bir daqiqagacha kuting.");
  else if (recorder) $("voice-state").textContent = t("Yozilyapti. Matnni o'qing, bo'lgach \"To'xtatish\"ni bosing.");
  else if (testing) $("voice-state").textContent = t("Namuna gap tayyorlanmoqda. Birinchi marta bir daqiqagacha kuting.");
  else $("voice-state").textContent = state.own_voice
    ? t("Hozir hamma tilda sizning ovozingizda gapiradi.")
    : t("Hozir tayyor ovozlarda gapiradi. O'z ovozingizni yozsangiz, hamma tilda shu ovoz chiqadi.");
  if (!recorder) $("record").textContent = state.own_voice ? t("Qayta yozish") : t("Ovozimni yozish");
  $("voice-test").hidden = $("voice-original").hidden = $("voice-delete").hidden = !state.own_voice || Boolean(recorder);
}

// Brauzer yozuvini oddiy WAV faylga aylantirib, base64 matn qaytaradi.
async function toWav(blob) {
  const context = new AudioContext({ sampleRate: 22050 });
  try {
    const samples = (await context.decodeAudioData(await blob.arrayBuffer())).getChannelData(0);
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
    const word = (at, text) => [...text].forEach((char, i) => view.setUint8(at + i, char.charCodeAt(0)));
    word(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); word(8, "WAVEfmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, 22050, true); view.setUint32(28, 44100, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    word(36, "data"); view.setUint32(40, samples.length * 2, true);
    samples.forEach((value, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, value)) * 32767, true));
    const bytes = new Uint8Array(view.buffer);
    let text = "";
    for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return btoa(text);
  } finally {
    context.close();
  }
}

async function recordVoice() {
  if (live) stopLive(); // mikrofonni ovozli suhbat band qilib turmasin
  recognition?.abort();
  stopSpeaking();
  const button = $("record");
  button.disabled = true; // ruxsat kutilayotganda ikkinchi yozuv boshlanib ketmasin
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } });
  } catch (error) {
    button.disabled = false;
    return showProblem(error.name === "NotFoundError"
      ? t("Mikrofon topilmadi. Uni ulab, qayta urinib ko'ring.")
      : t("Mikrofonga ruxsat berilmagan. Manzil qatorining chap boshidagi belgini bosing, mikrofonni yoqing va sahifani yangilang."));
  }
  $("alerts").querySelector(".problem:not(.fixed)")?.remove(); // eski xato chalg'itmasin
  const chunks = [];
  const started = Date.now();
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  const timer = setInterval(() => {
    const seconds = Math.round((Date.now() - started) / 1000);
    button.textContent = t("To'xtatish ({0} soniya)", seconds);
    if (seconds >= MAX_RECORDING && recorder?.state === "recording") recorder.stop();
  }, 500);
  recorder.onstop = async () => {
    clearInterval(timer);
    stream.getTracks().forEach((track) => track.stop());
    button.setAttribute("aria-pressed", "false");
    button.disabled = true;
    button.textContent = t("Tayyorlanmoqda");
    showVoice();
    let saved = false;
    try {
      saved = await act("voice/save", { content: await toWav(new Blob(chunks, { type: recorder.mimeType })) });
    } catch {
      showProblem(t("Yozuvni o'qib bo'lmadi. Qayta yozib ko'ring."));
    }
    recorder = null;
    button.disabled = false;
    showVoice();
    if (saved) testVoice();
  };
  recorder.start();
  button.disabled = false;
  button.setAttribute("aria-pressed", "true");
  button.textContent = t("To'xtatish");
  showVoice();
}

function testVoice() {
  testing = true;
  showVoice();
  speak(VOICE_TEST, true).finally(() => { testing = false; showVoice(); });
}

$("record").onclick = () => (recorder ? recorder.state === "recording" && recorder.stop() : recordVoice());
$("voice-test").onclick = testVoice;
// Yozuvning o'zini eshittiradi: agent ovozi shunga o'xshashi kerak.
$("voice-original").onclick = async () => {
  stopSpeaking();
  const turn = speechTurn;
  setMood("preparing");
  try {
    const data = await api("voice/original");
    if (turn === speechTurn) await play(data);
  } catch (error) {
    if (turn === speechTurn) showProblem(error.message);
  }
  if (turn === speechTurn) stopSpeaking();
};
$("voice-delete").onclick = async () => {
  if (await confirmDialog(t("Ovozingiz o'chirilsinmi? Zukkobek yana tayyor ovozda gapiradi."), t("Ha, o'chirilsin"))) act("voice/delete");
};

async function loadNews() {
  $("articles").replaceChildren(emptyRow(t("Yuklanmoqda.")));
  try {
    const articles = await api("news");
    $("articles").replaceChildren(...articles.map((article) => {
      const row = make("li");
      const box = make("span");
      const link = make("a", article.title);
      link.href = article.link; // server faqat http va https havolalarni beradi
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      box.append(link, make("small", `${article.source}, ${article.time}`));
      row.append(box);
      return row;
    }));
  } catch (error) {
    $("articles").replaceChildren(emptyRow(error.message));
  }
}

// Manzildagi #vazifalar kabi belgi qaysi sahifa ochiqligini bildiradi.
function openPage() {
  const pages = [...document.querySelectorAll("[data-page]")];
  const page = pages.find((p) => `#${p.dataset.page}` === location.hash) || pages[0];
  pages.forEach((p) => { p.hidden = p !== page; });
  document.querySelectorAll(".nav a:not(.brand)").forEach((link) => {
    if (link.hash === `#${page.dataset.page}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  $("title").textContent = page.dataset.title;
  document.title = page === pages[0] ? "Zukkobek" : `${page.dataset.title} - Zukkobek`;
  if (page.dataset.page === "yangiliklar") loadNews();
}
window.onhashchange = openPage;

document.querySelectorAll("[data-lang]").forEach((button) => {
  button.setAttribute("aria-pressed", String(button.dataset.lang === LANG));
  button.onclick = async () => {
    if (button.dataset.lang === LANG) return;
    try {
      await api("language", { lang: button.dataset.lang });
      location.reload(); // suhbat serverda saqlangan, qayta chiqadi
    } catch (error) {
      if ($("setup").open) $("setup-problem").textContent = error.message;
      else showProblem(error.message);
    }
  };
});

// ---------- Ko'rinish: tun yoki kun ----------

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("theme", theme);
  document.querySelectorAll("[data-theme-choice]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.themeChoice === theme));
  });
}
document.querySelectorAll("[data-theme-choice]").forEach((button) => {
  button.onclick = () => setTheme(button.dataset.themeChoice);
});
setTheme(localStorage.getItem("theme") === "light" ? "light" : "dark");

// ---------- Boshlash ----------

$("autostart").onchange = async () => {
  if (!await act("autostart", { on: $("autostart").checked })) $("autostart").checked = state.autostart;
};

async function showHistory() {
  const turns = await api("history");
  if (busy || $("messages").querySelector(".message")) return; // foydalanuvchi yozib ulgurdi
  for (const { question, answer, steps } of turns) {
    addMessage("user", question);
    addMessage("agent", answer, steps);
  }
}

openPage();
showStart();
showHistory().catch((error) => showProblem(error.message));
refresh()
  .then(() => {
    $("profile-form").elements.text.value = state.profile;
    if (state.llm_problem && !state.model) openSetup(); // birinchi ochilish
  })
  .catch((error) => showProblem(error.message));
setInterval(() => { if (!busy) refresh().catch(() => {}); }, 15000); // eslatmalar uchun
