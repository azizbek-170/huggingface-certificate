// Telefon ilovasining ekrani. Fikrlash va tool'lar core.js da.
import { ask, checkKey, daysBetween, isoDate, makeTools, systemPrompt } from "./core.js";
import { LANGS, WORDS } from "./words.js";

const $ = (id) => document.getElementById(id);
const KEEP = 60; // ekranda qoladigan oxirgi xabarlar

// ---------- Xotira: hammasi shu telefonda ----------

const read = (name, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(`zukkobek.${name}`)) ?? fallback;
  } catch {
    return fallback;
  }
};
function write(name, value) {
  try {
    localStorage.setItem(`zukkobek.${name}`, JSON.stringify(value));
  } catch {
    showError("storage");
  }
}

const store = {
  tasks: read("tasks", []),
  notes: read("notes", []),
  save() {
    write("tasks", this.tasks);
    write("notes", this.notes);
    showTasks();
    showNotes();
  },
};
let chat = read("chat", []);
let key = read("key", "");
let name = read("name", "");
let lang = read("lang", localStorage.lang); // yuklab olish sahifasida tanlangan til
const tools = makeTools(store, (kind, text) => confirmDelete(kind === "task" ? "askTask" : "askNote", text));

// ---------- Til ----------

const t = (word, n) => WORDS[word][LANGS.indexOf(lang)].replace("{n}", n);

function setLanguage(code) {
  lang = code;
  document.documentElement.lang = code;
  document.querySelectorAll("[data-t]").forEach((node) => { node.textContent = t(node.dataset.t); });
  document.querySelectorAll("[data-hint]").forEach((node) => {
    node.placeholder = t(node.dataset.hint);
    node.setAttribute("aria-label", t(node.dataset.hint));
  });
  document.querySelectorAll("[data-lang]").forEach((button) => button.setAttribute("aria-pressed", button.dataset.lang === code));
  $("key-state").textContent = key ? t("keyHere") : "";
  $("name-state").textContent = "";
  showInstall();
  showChat();
  showTasks();
  showNotes();
}

document.querySelectorAll("[data-lang]").forEach((button) => {
  button.onclick = () => { write("lang", button.dataset.lang); setLanguage(button.dataset.lang); };
});

// ---------- Sahifalar ----------

function open(tab) {
  document.querySelectorAll("main > section").forEach((section) => { section.hidden = section.id !== tab; });
  document.querySelectorAll("[data-tab]").forEach((button) => {
    if (button.dataset.tab === tab) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  if (tab === "chat") scrollDown();
}
document.querySelectorAll("[data-tab]").forEach((button) => { button.onclick = () => open(button.dataset.tab); });

function make(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}
function makeButton(text, onclick, className = "") {
  const button = make("button", text, className);
  button.type = "button";
  button.onclick = onclick;
  return button;
}

function confirmDelete(question, text) {
  $("confirm-question").textContent = t(question);
  $("confirm-text").textContent = text;
  const dialog = $("confirm");
  dialog.returnValue = "no";
  dialog.showModal();
  return new Promise((done) => { dialog.onclose = () => done(dialog.returnValue === "yes"); });
}

// ---------- Suhbat ----------

let busy = false;
const scrollDown = () => { $("messages").scrollTop = $("messages").scrollHeight; };

function addMessage(text, className) {
  const node = make("div", text, `message ${className}`);
  $("messages").append(node);
  scrollDown();
  return node;
}

function showError(code) {
  const known = `error_${code}` in WORDS ? code : "other";
  const node = addMessage(t(`error_${known}`), "error");
  if (known === "key") node.append(makeButton(t("openSettings"), () => open("settings")));
  scrollDown();
}

function showChat() {
  if (busy) return;
  $("messages").replaceChildren();
  $("ask").hidden = !key;
  if (!key || !chat.length) {
    const box = make("div", "", "welcome");
    box.append(make("h2", t(key ? "hello" : "needKey")), make("p", t(key ? "helloHelp" : "needKeyHelp")));
    if (key) box.append(...["try1", "try2", "try3"].map((word) => makeButton(t(word), () => sendQuestion(t(word)))));
    else box.append(makeButton(t("openSettings"), () => { open("settings"); $("key-form").scrollIntoView(); }, "main"));
    $("messages").append(box);
    return;
  }
  chat.forEach(({ role, content }) => addMessage(content, role));
}

async function sendQuestion(question) {
  if (busy || !question) return;
  busy = true;
  $("send").disabled = true;
  $("messages").querySelector(".welcome")?.remove();
  addMessage(question, "user");
  const status = addMessage(t("thinking"), "status");
  try {
    const answer = await ask(question, {
      key, history: chat, tools,
      system: () => systemPrompt({ name, lang, tasks: store.tasks }),
      onStep: () => { status.textContent = t("working"); },
    });
    status.remove();
    addMessage(answer, "assistant");
    chat = [...chat, { role: "user", content: question }, { role: "assistant", content: answer }].slice(-KEEP);
    write("chat", chat);
  } catch (error) {
    console.warn(error);
    status.remove();
    showError(error.code);
    // Savol yo'qolmasin: qayta yuborish oson bo'ladi
    if (!$("question").value) $("question").value = question;
    fitQuestion();
  } finally {
    busy = false;
    $("send").disabled = false;
  }
}

function fitQuestion() {
  const box = $("question");
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight + 2}px`;
}
$("question").oninput = fitQuestion;
$("question").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("ask").requestSubmit();
  }
};
$("ask").onsubmit = (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (busy || !question) return;
  $("question").value = "";
  fitQuestion();
  sendQuestion(question);
};

// ---------- Vazifa va eslatmalar ----------

function dueText(due) {
  const days = daysBetween(isoDate(new Date()), due);
  if (!days) return t("today");
  return t(days > 0 ? "daysLeft" : "daysLate", Math.abs(days));
}

function showTasks() {
  const rows = [...store.tasks].sort((a, b) => a.done - b.done || (a.due ?? "9").localeCompare(b.due ?? "9") || a.id - b.id);
  $("task-list").replaceChildren(...rows.map((task) => {
    const row = make("li", "", task.done ? "done" : "");
    const label = make("label");
    const box = make("input");
    box.type = "checkbox";
    box.checked = task.done;
    box.onchange = () => { task.done = box.checked; store.save(); };
    const text = make("span", task.text, "text");
    if (task.due && !task.done) {
      const late = task.due < isoDate(new Date());
      text.append(make("small", `${task.due.split("-").reverse().join(".")}, ${dueText(task.due).toLowerCase()}`, late ? "late" : ""));
    }
    label.append(box, text);
    row.append(label, removeButton("tasks", task, "askTask"));
    return row;
  }));
  if (!rows.length) $("task-list").append(make("li", t("noTasks"), "empty"));
}

function showNotes() {
  $("note-list").replaceChildren(...[...store.notes].reverse().map((note) => {
    const row = make("li");
    const text = make("span", note.text, "text");
    text.append(make("small", note.date.split("-").reverse().join(".")));
    row.append(text, removeButton("notes", note, "askNote"));
    return row;
  }));
  if (!store.notes.length) $("note-list").append(make("li", t("noNotes"), "empty"));
}

function removeButton(list, item, question) {
  const button = makeButton(t("remove"), async () => {
    if (!(await confirmDelete(question, item.text))) return;
    store[list] = store[list].filter((row) => row.id !== item.id);
    store.save();
  });
  button.setAttribute("aria-label", `${t("remove")}: ${item.text}`);
  return button;
}

const nextId = (rows) => Math.max(0, ...rows.map((row) => row.id)) + 1;
$("add-task").onsubmit = (event) => {
  event.preventDefault();
  const text = $("task-text").value.trim();
  if (!text) return;
  store.tasks.push({ id: nextId(store.tasks), text, due: $("task-due").value || null, done: false });
  store.save();
  event.target.reset();
};
$("add-note").onsubmit = (event) => {
  event.preventDefault();
  const text = $("note-text").value.trim();
  if (!text) return;
  store.notes.push({ id: nextId(store.notes), text, date: isoDate(new Date()) });
  store.save();
  event.target.reset();
};

// ---------- Sozlamalar ----------

$("name").value = name;
$("name-form").onsubmit = (event) => {
  event.preventDefault();
  name = $("name").value.trim();
  write("name", name);
  $("name-state").textContent = t("saved");
};

$("key-form").onsubmit = async (event) => {
  event.preventDefault();
  const typed = $("key").value.trim();
  if (!typed) return;
  $("key-save").disabled = true;
  $("key-state").textContent = t("keyChecking");
  try {
    await checkKey(typed);
    key = typed;
    write("key", key);
    $("key").value = "";
    $("key-state").textContent = t("keyReady");
    navigator.storage?.persist?.(); // telefon joy bo'shatganda ma'lumotni o'chirmasin
    showChat();
  } catch (error) {
    $("key-state").textContent = t(`error_${error.code}` in WORDS ? `error_${error.code}` : "error_other");
  } finally {
    $("key-save").disabled = false;
  }
};

$("clear-chat").onclick = async () => {
  if (busy || !(await confirmDelete("askChat", t("askChatHelp")))) return;
  chat = [];
  write("chat", chat);
  showChat();
};
$("clear-key").onclick = async () => {
  if (busy || !key || !(await confirmDelete("askKey", t("askKeyHelp")))) return;
  key = "";
  localStorage.removeItem("zukkobek.key");
  $("key-state").textContent = "";
  showChat();
};

// ---------- O'rnatish ----------

let installer = null;
function showInstall() {
  const installed = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const iphone = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  $("install").hidden = installed;
  $("install-button").hidden = !installer;
  $("install-help").textContent = t(installer ? "installReady" : iphone ? "installIphone" : "installAndroid");
}
addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installer = event;
  showInstall();
});
addEventListener("appinstalled", () => { $("install").hidden = true; });
$("install-button").onclick = async () => {
  await installer.prompt();
  installer = null; // Chrome bitta taklifni faqat bir marta ko'rsatadi
  showInstall();
};

setLanguage(LANGS.includes(lang) ? lang : "uz");
open(location.hash === "#ornatish" ? "settings" : "chat");
navigator.serviceWorker?.register("sw.js").catch(console.warn);
