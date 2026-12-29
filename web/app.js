"use strict";

const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector('meta[name="token"]').content;
const MONTHS = ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul",
  "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"];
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
  return `${day}-${MONTHS[month - 1].toLowerCase()}, ${year}${time ? `, ${time}` : ""}`;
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
    throw new Error("Dastur javob bermayapti. Terminalda web.py ishlayotganini tekshiring.");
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
  $("mood").textContent = MOODS[mood];
}

function showProblem(text) {
  const box = make("div", "", "alert problem");
  const close = make("button", "Yopish", "quiet");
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
  if (days > 0) return "kun qoldi";
  return days === 0 ? "bugun" : "kun o'tdi";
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
    row.append(text, removeButton(`O'chirish: ${name}`, async () => {
      if (await confirmDialog(`"${name}" sanasi o'chirilsinmi?`, "Ha, o'chirilsin")) act("date/delete", { id });
    }));
    return row;
  }));
  if (!state.dates.length) $("date-list").append(emptyRow("Hali sana yozilmagan."));
  $("model").textContent = state.model || "Hali sozlanmagan";
  renderConnections();
  renderSettings();
  $("autostart").checked = state.autostart;
  $("backup").textContent = state.backup ? `Oxirgi nusxa: ${niceDate(state.backup)}` : "Hali nusxa olinmagan";
  $("now").textContent = niceDate(state.today);
}

const CONNECTION_NAMES = [
  ["ai", "AI hisobi"],
  ["voice", "Gemini ovozi"],
  ["telegram", "Telegram bot"],
  ["account", "Telegram akkaunt (xabar yozish)"],
];

function renderConnections() {
  const list = $("connections");
  list.replaceChildren();
  for (const [key, label] of CONNECTION_NAMES) {
    const on = Boolean(state.connections && state.connections[key]);
    const row = make("li");
    row.append(make("span", label), make("span", on ? "ulangan" : "ulanmagan", on ? "on" : "off"));
    list.append(row);
  }
}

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
}

function editTaskForm(task, item) {
  const form = make("form", "", "task-edit");
  const text = make("input");
  text.value = task.text;
  text.maxLength = 2000;
  text.required = true;
  text.setAttribute("aria-label", "Vazifa matni");
  const due = make("input");
  due.type = "date";
  due.value = task.due || "";
  due.setAttribute("aria-label", "Muddat");
  const save = make("button", "Saqlash", "main");
  save.type = "submit";
  const cancel = make("button", "Bekor", "quiet");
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
  box.setAttribute("aria-label", `Bajarildi: ${task.text}`);
  if (task.takror && !task.done) box.title = "Bajarilganda vazifa o'chmaydi, keyingi muddatga o'tadi";
  box.onchange = async () => {
    if (!await useTool("complete_task", { task_id: task.id })) box.checked = false;
  };
  const text = make("span", task.text);
  if (task.muhim) text.append(make("small", "Muhim", "important"));
  if (task.takror) text.append(make("small", task.takror === "kunlik" ? "Har kuni" : "Har hafta", "repeat"));
  if (task.due) {
    const late = !task.done && task.due < state.today;
    text.append(make("small", late ? `Muddati o'tgan: ${niceDate(task.due)}` : `Muddat: ${niceDate(task.due)}`, late ? "late" : ""));
  }
  const edit = make("button", "Tahrirlash", "quiet small-btn");
  edit.type = "button";
  edit.setAttribute("aria-label", `Tahrirlash: ${task.text}`);
  edit.onclick = () => editTaskForm(task, item);
  item.append(box, text, edit, removeButton(`O'chirish: ${task.text}`, async () => {
    if (await confirmDialog(`"${task.text}" vazifasi o'chirilsinmi?`, "Ha, o'chirilsin")) {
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
  fillTasks("tasks", open, taskFilter === "hammasi" ? "Birinchi vazifangizni yuqoriga yozing." : "Bu filtrga mos vazifa yo'q.");
  fillTasks("done-tasks", state.tasks.filter((task) => task.done && keep(task)), "Hali bajarilgan vazifa yo'q.");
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
  fillTasks("today-tasks", state.tasks.filter((t) => !t.done && t.due && t.due <= state.today),
    "Bugunga muddatli vazifa yo'q.");
  $("today-reminders").replaceChildren(...state.reminders.slice(0, 4).map((reminder) => {
    const row = make("li");
    const text = make("span", reminder.text);
    text.append(make("small", niceDate(reminder.at)));
    row.append(text);
    return row;
  }));
  if (!state.reminders.length) $("today-reminders").append(emptyRow("Kutilayotgan eslatma yo'q."));
}

function emptyRow(text) {
  return make("li", text, "empty");
}

function showDocuments() {
  $("documents").replaceChildren(...state.documents.map((doc) => {
    const row = make("li");
    const name = make("span", doc.name);
    name.append(make("small", `Yuklangan: ${niceDate(doc.added)}`));
    row.append(name, removeButton(`O'chirish: ${doc.name}`, async () => {
      if (await confirmDialog(`"${doc.name}" hujjati o'chirilsinmi?`, "Ha, o'chirilsin")) {
        act("document/delete", { id: doc.id });
      }
    }));
    return row;
  }));
  if (!state.documents.length) $("documents").append(emptyRow("Hali hujjat yuklanmagan."));

  $("notes").replaceChildren(...state.notes.map((note) => {
    const row = make("li");
    const text = make("span", note.text);
    text.append(make("small", niceDate(note.created)));
    row.append(text, removeButton(`O'chirish: ${note.text}`, async () => {
      if (await confirmDialog(`"${note.text}" eslatmasi o'chirilsinmi?`, "Ha, o'chirilsin")) act("note/delete", { id: note.id });
    }));
    return row;
  }));
  if (!state.notes.length) {
    $("notes").append(emptyRow("Hali eslatma yo'q."));
  }

  $("corrections").replaceChildren(...state.corrections.map((item) => {
    const row = make("li");
    const text = make("span", item.right);
    text.append(make("small", item.kind === "talaffuz" ? `${item.wrong} so'zining o'qilishi` : item.kind === "qoida" ? `Qoida, oldingi odat: ${item.wrong}` : `Xatosi: ${item.wrong}`));
    row.append(text, removeButton(`Unutish: ${item.right}`, () => act("correction/delete", { id: item.id })));
    return row;
  }));
  if (!state.corrections.length) $("corrections").append(emptyRow("Hali tuzatish yo'q."));
}

function showAlerts() {
  document.querySelectorAll(".alert.reminder, .alert.fixed").forEach((node) => node.remove());
  if (state.llm_problem) {
    $("alerts").prepend(make("div", `Suhbat hali ishlamaydi. ${state.llm_problem} Keyin dasturni qayta oching.`, "alert problem fixed"));
  }
  for (const reminder of state.reminders.filter((r) => state.due.includes(r.id))) {
    const box = make("div", "", "alert reminder");
    const done = make("button", "Ko'rdim");
    done.onclick = () => act("reminder/close", { id: reminder.id });
    box.append(make("span", `${reminder.at.slice(11)} eslatmasi: ${reminder.text}`), done);
    $("alerts").prepend(box);
    if (!announced.has(reminder.id)) {
      announced.add(reminder.id);
      if ("Notification" in window && Notification.permission === "granted") {
        new Notification("Zukkobek eslatmasi", { body: reminder.text, icon: "/icon.svg" });
      }
    }
  }
}

// ---------- Kalendar ----------

const iso = (year, month, day) =>
  `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

function eventsOn(day) {
  return [
    ...state.dates.filter((d) => d.date === day).map((d) => ({ text: d.name, kind: "Muhim sana", major: true })),
    ...state.reminders.filter((r) => r.at.startsWith(day)).map((r) => ({ text: r.text, kind: `Eslatma, ${r.at.slice(11)}`, reminder: r })),
    ...state.tasks.filter((t) => t.due === day && !t.done).map((t) => ({ text: t.text, kind: t.muhim ? "Vazifa muddati, muhim" : "Vazifa muddati" })),
  ];
}

function showCalendar() {
  const [year, month] = shown;
  $("month").textContent = `${MONTHS[month]} ${year}`;
  const cells = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"].map((name) => make("span", name));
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
    button.setAttribute("aria-label", `${niceDate(day)}${events.length ? `, ${events.length} ta reja` : ""}`);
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
      row.append(removeButton(`Eslatmani bekor qilish: ${event.text}`, () =>
        act("reminder/close", { id: event.reminder.id })));
    }
    return row;
  }));
  if (!$("day-list").children.length) $("day-list").append(emptyRow("Bu kunga reja yo'q."));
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
      block.append(make("code", part.replace(/^[\w+-]*\n/, "")));
      return block;
    }
    const paragraph = make("p");
    for (const piece of part.trim().split(/(\*\*[^*]+\*\*|`[^`]+`|(?<![\w*])\*[^*\s](?:[^*\n]*[^*\s])?\*(?![\w*]))/)) {
      if (piece.length > 4 && piece.startsWith("**")) paragraph.append(make("strong", piece.slice(2, -2)));
      else if (piece.length > 2 && piece.startsWith("`")) paragraph.append(make("code", piece.slice(1, -1)));
      else if (/^\*[^*]+\*$/.test(piece)) paragraph.append(make("em", piece.slice(1, -1)));
      else paragraph.append(piece);
    }
    return paragraph;
  }).filter((node) => node.textContent);
}

function addMessage(kind, text, steps = []) {
  $("messages").querySelector(".start")?.remove();
  const box = make("div", kind === "user" ? text : "", `message ${kind}`);
  if (kind !== "user") box.append(...formatAnswer(text));
  if (steps.length) {
    const details = make("details");
    const list = make("ul");
    details.append(make("summary", `Qanday bajardim: ${steps.length} qadam`), list);
    for (const step of steps) {
      list.append(make("li", `Amal: ${step.tool}(${JSON.stringify(step.arguments)})\nNatija: ${step.result}`,
        step.failed ? "failed" : ""));
    }
    box.append(details);
  }
  $("messages").append(box);
  box.scrollIntoView({ block: "end" });
}

function showStart() {
  const box = make("div", "", "start");
  const examples = make("div", "", "examples");
  box.append(make("h2", "Bugun nimadan boshlaymiz?"),
    make("p", "Savol bering, vazifa qo'shing yoki konspektingizdan so'rang."), examples);
  for (const text of ["Bugun qanday vazifalarim bor?", "Imtihongacha necha kun qoldi?", "Python'da list va tuple farqi nimada?"]) {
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
        const allow = await confirmDialog(question.text, "Ha, davom etsin");
        setMood("thinking");
        await api("confirm", { id: question.id, allow });
      }
    } catch (error) {
      showProblem(error.message);
    }
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
}

async function ask(text) {
  if (busy || !text.trim()) return;
  let speaking = null;
  busy = true;
  $("send").disabled = true;
  stopSpeaking();
  addMessage("user", text.trim());
  setMood("thinking");
  watchQuestion();
  try {
    const { answer, steps } = await api("chat", { text });
    addMessage("agent", answer, steps);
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
  busy = false;
  $("send").disabled = false;
  refresh().catch((error) => showProblem(error.message));
  if (live) {
    await speaking; // agent gapirib bo'lgach, yana tinglaydi
    if (live && !busy) listen();
  }
}

$("chat-form").onsubmit = (event) => {
  event.preventDefault();
  if (busy) return;
  const text = $("text").value;
  $("text").value = "";
  resize();
  ask(text);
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
  if ($("messages").querySelector(".message")
    && !await confirmDialog("Hozirgi suhbat o'chirilib, yangisi boshlansinmi?", "Ha, yangisini boshla")) return;
  if (await act("restart")) showStart();
};

// ---------- Ovoz ----------

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition = null;
let live = false;   // ovozli suhbat: tinglash, javob, yana tinglash
let silences = 0;   // ketma-ket necha marta hech narsa eshitilmadi
if (!Recognition) {
  $("mic").disabled = $("live").disabled = true;
  $("mic").title = $("live").title = "Bu brauzer ovozni tanimaydi. Chrome yoki Edge'da oching.";
}

function listen() {
  if (recognition) return;
  stopSpeaking(); // agent o'z ovozini eshitib qolmasin
  recognition = new Recognition();
  recognition.lang = "uz-UZ";
  recognition.interimResults = true;
  recognition.onresult = (event) => {
    $("text").value = [...event.results].map((r) => r[0].transcript).join("");
    resize();
  };
  recognition.onerror = (event) => {
    if (event.error === "no-speech" || event.error === "aborted") return;
    stopLive();
    showProblem(event.error === "not-allowed"
      ? "Mikrofonga ruxsat berilmagan. Manzil qatorining chap boshidagi belgini bosing, mikrofonni yoqing va sahifani yangilang."
      : "Ovozni tanib bo'lmadi. Yana urinib ko'ring yoki yozing.");
  };
  recognition.onend = () => {
    recognition = null;
    $("mic").setAttribute("aria-pressed", "false");
    $("mic").textContent = "Gapirish";
    if (!busy) setMood("idle");
    if (live) continueLive();
    else $("text").focus(); // matnni tekshirib, o'zingiz yuborasiz
  };
  recognition.start();
  $("mic").setAttribute("aria-pressed", "true");
  $("mic").textContent = "To'xtatish";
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
    showProblem("Ovozingiz eshitilmadi, suhbatni to'xtatdim. Mikrofonni tekshiring.");
  }
}

function stopLive() {
  live = false;
  $("live").setAttribute("aria-pressed", "false");
  $("live").textContent = "Ovozli suhbatni boshlash";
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
  $("live").textContent = "Suhbatni to'xtatish";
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
      setMood("preparing"); // tayyor bo'lsa, darrov "Gapiryapman"ga o'tadi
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
      ? "Brauzer ovozni to'xtatib qo'ydi. Sahifani bir marta bosib, qayta so'rang." : error.message);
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
  if ($("speak").checked) speak("Endi javoblarni ovoz chiqarib o'qiyman.");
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
  const args = { text: form.elements.text.value, remind_at: `${selected} ${form.elements.time.value}` };
  if (await useTool("add_reminder", args)) form.reset();
};

// Fayl tanlanganda uni base64 matnga aylantirib, "send" ga beradi.
function onFile(id, send) {
  $(id).onchange = () => {
    const file = $(id).files[0];
    if (!file) return;
    $(id).value = "";
    if (file.size > 10 * 1024 * 1024) return showProblem("Fayl juda katta. 10 MB dan kichik fayl tanlang.");
    const reader = new FileReader();
    reader.onload = () => send(file.name, reader.result.split(",")[1] || "");
    reader.onerror = () => showProblem("Faylni o'qib bo'lmadi.");
    reader.readAsDataURL(file);
  };
}
onFile("file", (name, content) => act("document/add", { name, content }));
onFile("avatar-file", async (name, content) => {
  if (!await act("avatar", { content })) return;
  document.querySelectorAll('img[src^="/avatar"]').forEach((img) => { img.src = `/avatar?${Date.now()}`; });
});

$("avatar-reset").onclick = async () => {
  const question = "Hozirgi rasm avatar-eski nomi bilan saqlanadi, o'rniga robot yuzi qo'yiladi. Davom etasizmi?";
  if (!await confirmDialog(question, "Ha, robot qo'yilsin")) return;
  if (await act("avatar/reset")) {
    document.querySelectorAll('img[src^="/avatar"]').forEach((img) => { img.src = `/avatar?${Date.now()}`; });
  }
};

$("settings-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target.elements;
  if (await act("settings", { voice: form.voice.value, style: form.style.value })) {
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
    button.textContent = "Saqlandi";
    setTimeout(() => { button.textContent = "Saqlash"; }, 2000);
  }
};

// ---------- Foydalanuvchining o'z ovozi ----------

const VOICE_TEST = "Salom! Endi men sizning ovozingizda gapiraman. Inglizcha: \"Hello, how are you today?\" "
  + "Ruscha: \"Привет, как дела?\" Koreyscha: \"안녕하세요!\"";
const MAX_RECORDING = 75; // soniya
let recorder = null;
let testing = false; // namuna gap tayyorlanyapti yoki o'qilyapti

function showVoice() {
  if (recorder?.state === "inactive") $("voice-state").textContent = "Ovozingiz tayyorlanmoqda. Bir daqiqagacha kuting.";
  else if (recorder) $("voice-state").textContent = "Yozilyapti. Matnni o'qing, bo'lgach \"To'xtatish\"ni bosing.";
  else if (testing) $("voice-state").textContent = "Namuna gap tayyorlanmoqda. Birinchi marta bir daqiqagacha kuting.";
  else $("voice-state").textContent = state.own_voice
    ? "Hozir hamma tilda sizning ovozingizda gapiradi."
    : "Hozir tayyor ovozlarda gapiradi. O'z ovozingizni yozsangiz, hamma tilda shu ovoz chiqadi.";
  if (!recorder) $("record").textContent = state.own_voice ? "Qayta yozish" : "Ovozimni yozish";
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
      ? "Mikrofon topilmadi. Uni ulab, qayta urinib ko'ring."
      : "Mikrofonga ruxsat berilmagan. Manzil qatorining chap boshidagi belgini bosing, mikrofonni yoqing va sahifani yangilang.");
  }
  $("alerts").querySelector(".problem:not(.fixed)")?.remove(); // eski xato chalg'itmasin
  const chunks = [];
  const started = Date.now();
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  const timer = setInterval(() => {
    const seconds = Math.round((Date.now() - started) / 1000);
    button.textContent = `To'xtatish (${seconds} soniya)`;
    if (seconds >= MAX_RECORDING && recorder?.state === "recording") recorder.stop();
  }, 500);
  recorder.onstop = async () => {
    clearInterval(timer);
    stream.getTracks().forEach((track) => track.stop());
    button.setAttribute("aria-pressed", "false");
    button.disabled = true;
    button.textContent = "Tayyorlanmoqda";
    showVoice();
    let saved = false;
    try {
      saved = await act("voice/save", { content: await toWav(new Blob(chunks, { type: recorder.mimeType })) });
    } catch {
      showProblem("Yozuvni o'qib bo'lmadi. Qayta yozib ko'ring.");
    }
    recorder = null;
    button.disabled = false;
    showVoice();
    if (saved) testVoice();
  };
  recorder.start();
  button.disabled = false;
  button.setAttribute("aria-pressed", "true");
  button.textContent = "To'xtatish";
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
  if (await confirmDialog("Ovozingiz o'chirilsinmi? Zukkobek yana tayyor ovozda gapiradi.", "Ha, o'chirilsin")) act("voice/delete");
};

async function loadNews() {
  $("articles").replaceChildren(emptyRow("Yuklanmoqda."));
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
  .then(() => { $("profile-form").elements.text.value = state.profile; })
  .catch((error) => showProblem(error.message));
setInterval(() => { if (!busy) refresh().catch(() => {}); }, 15000); // eslatmalar uchun
