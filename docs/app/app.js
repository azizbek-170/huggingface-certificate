// Telefon ilovasining ekrani. Fikrlash va tool'lar core.js da.
import { ask, checkKey, daysBetween, isoDate, makeTools, mergeBackup, systemPrompt, forSpeech, forTurkishVoice } from "./core.js";
import * as charon from "./speech.js";
import { LANGS, WORDS } from "./words.js";
import * as youtube from "./youtube.js";
import * as instagram from "./instagram.js";
import { SERVICES } from "./social.js";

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
let saved = read("history", []); // oldingi suhbatlar, eng yangisi birinchi
const SAVED = 20;
let key = read("key", "");
let name = read("name", "");
let lang = read("lang", localStorage.lang); // yuklab olish sahifasida tanlangan til
let voice = read("voice", false);
let links = []; // shu javobga qo'shiladigan ochish tugmalari
const tools = makeTools(store, (kind, text) => confirmDelete(kind === "task" ? "askTask" : "askNote", text), undefined, {
  open: (label, url) => links.push({ label, url }),
  voice(on) {
    if (!window.speechSynthesis) return false;
    voice = on;
    write("voice", on);
    if (!on) stopSpeaking();
    paintSound();
    return true;
  },
});

function stopSpeaking() {
  charon.stop();
  window.speechSynthesis?.cancel();
}
document.addEventListener("pointerdown", charon.unlock);
document.addEventListener("keydown", charon.unlock);

/** Kompyuterdagi ovoz (Gemini) bilan o'qiydi, olinmasa telefonning o'z ovozi bilan. */
function speak(text) {
  if (!voice) return;
  stopSpeaking();
  const clean = forSpeech(text);
  if (clean) charon.say(clean).catch(() => systemSpeak(clean));
}

/** O'zbek ovozi ko'p telefonda yo'q: unda lotin yozuvini yaqin o'qiydigan turk ovozi olinadi. */
function systemSpeak(clean) {
  if (!voice || !window.speechSynthesis) return;
  const wanted = /[а-яё]/i.test(clean) ? ["ru"] : lang === "en" ? ["en"] : ["uz", "tr"];
  const voices = speechSynthesis.getVoices();
  const found = wanted.map((code) => voices.find((item) => item.lang.startsWith(code))).find(Boolean);
  const code = found?.lang ?? { uz: "tr-TR", ru: "ru-RU", en: "en-US" }[wanted[0]];
  const speech = new SpeechSynthesisUtterance(code.startsWith("tr") ? forTurkishVoice(clean) : clean);
  if (found) speech.voice = found;
  speech.lang = code;
  speech.rate = 0.95;
  speech.onerror = (event) => {
    if (!["canceled", "interrupted"].includes(event.error)) addMessage(t("noVoice"), "error");
  };
  speechSynthesis.cancel();
  speechSynthesis.speak(speech);
}

function paintSound() {
  $("sound").textContent = voice ? "🔊" : "🔇";
  $("sound").setAttribute("aria-pressed", String(voice));
}
if (window.AudioContext || window.speechSynthesis) {
  $("sound").hidden = false;
  paintSound();
  $("sound").onclick = () => {
    voice = !voice;
    write("voice", voice);
    paintSound();
    charon.unlock();
    if (voice) speak(t("soundOn"));
    else stopSpeaking();
  };
}

// Gapirib yozish: ovozni brauzerning o'z xizmati matnga aylantiradi
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (Recognition) {
  let listening = null;
  $("mic").hidden = false;
  $("mic").onclick = () => {
    if (listening) return listening.stop();
    if (busy) return;
    stopSpeaking();
    const recognition = new Recognition();
    recognition.lang = { uz: "uz-UZ", ru: "ru-RU", en: "en-US" }[lang] ?? "uz-UZ";
    recognition.onresult = (event) => {
      const heard = event.results[0][0].transcript.trim();
      if (!heard) return;
      $("question").value = "";
      fitQuestion();
      sendQuestion(heard);
    };
    recognition.onerror = (event) => {
      if (["aborted", "no-speech"].includes(event.error)) return;
      addMessage(t(event.error === "not-allowed" ? "micDenied" : "micFailed"), "error");
      scrollDown();
    };
    recognition.onend = () => {
      listening = null;
      $("mic").classList.remove("on");
    };
    listening = recognition;
    $("mic").classList.add("on");
    recognition.start();
  };
}
window.speechSynthesis?.getVoices(); // ro'yxat oldindan yuklansin

if (youtube.CLIENT_ID) {
  const ask_ = (question, text) => confirmAction(question, text, "yes");
  for (const tool of youtube.youtubeTools(youtube.api, ask_)) tools.set(tool.name, tool);
  youtube.prepare(showYoutube);
}

function showYoutube() {
  $("youtube").hidden = !youtube.CLIENT_ID;
  $("youtube-connect").textContent = t(youtube.connected() ? "youtubeOff" : "youtubeOn");
  $("youtube-state").textContent = youtube.connected() ? t("youtubeReady") : "";
}
$("youtube-connect").onclick = () => {
  if (!youtube.connected()) return youtube.connect();
  youtube.disconnect();
  showYoutube();
};

let instagramToken = read("instagram", "");
const instagramCall = (token) => (path, params, post) => instagram.request(token, path, params, post);

function useInstagram() {
  const call = (...args) => instagramCall(instagramToken)(...args);
  for (const tool of instagram.instagramTools(call, (question, text) => confirmAction(question, text, "yes"))) {
    if (instagramToken) tools.set(tool.name, tool);
    else tools.delete(tool.name);
  }
}
useInstagram();

$("instagram-form").onsubmit = async (event) => {
  event.preventDefault();
  const typed = $("instagram-token").value.trim();
  if (!typed) return;
  $("instagram-save").disabled = true;
  $("instagram-state").textContent = t("keyChecking");
  try {
    const { username } = await instagram.account(instagramCall(typed));
    instagramToken = typed;
    write("instagram", typed);
    useInstagram();
    $("instagram-token").value = "";
    $("instagram-state").textContent = `@${username} ✓`;
  } catch (error) {
    console.warn(error);
    $("instagram-state").textContent = t("instagramFailed");
  } finally {
    $("instagram-save").disabled = false;
  }
};
$("instagram-off").onclick = () => {
  instagramToken = "";
  localStorage.removeItem("zukkobek.instagram");
  useInstagram();
  $("instagram-state").textContent = "";
};

// Facebook, Telegram, LinkedIn: bir xil sozlama bloki
const socials = Object.entries(SERVICES).map(([id, service]) => {
  let token = read(id, "");
  const ask_ = (question, text) => confirmAction(question, text, "yes");
  const use = () => {
    for (const tool of service.tools(token, ask_)) {
      if (token) tools.set(tool.name, tool);
      else tools.delete(tool.name);
    }
  };
  use();

  const box = document.createElement("details");
  box.className = "block";
  const form = document.createElement("form");
  const input = document.createElement("input");
  Object.assign(input, { type: "password", autocomplete: "off", spellcheck: false, required: true });
  input.setAttribute("aria-label", `${service.title} token`);
  input.placeholder = "Token";
  const help = document.createElement("p");
  const save = document.createElement("button");
  save.className = "main";
  const off = document.createElement("button");
  off.type = "button";
  const state = document.createElement("p");
  state.setAttribute("role", "status");
  const title = document.createElement("summary");
  title.textContent = service.title;
  form.append(input, save, state);
  box.append(title, help, form, off);
  $("key-box").before(box);

  form.onsubmit = async (event) => {
    event.preventDefault();
    const typed = input.value.trim();
    if (!typed) return;
    save.disabled = true;
    state.textContent = t("keyChecking");
    try {
      const label = await service.check(typed);
      token = typed;
      write(id, typed);
      use();
      input.value = "";
      state.textContent = `${label} ✓`;
    } catch (error) {
      console.warn(error.message);
      state.textContent = t("instagramFailed");
    } finally {
      save.disabled = false;
    }
  };
  off.onclick = () => {
    token = "";
    localStorage.removeItem(`zukkobek.${id}`);
    use();
    state.textContent = "";
  };

  return () => {
    help.textContent = t(`${id}Help`);
    save.textContent = t("connect");
    off.textContent = t("unlink");
    state.textContent = token ? t("instagramReady") : "";
  };
});

// ---------- Til ----------

const t = (word, n) => WORDS[word][LANGS.indexOf(lang)].replace("{n}", n);

function setLanguage(code) {
  lang = code;
  document.documentElement.lang = code;
  document.querySelectorAll("[data-t]").forEach((node) => { node.textContent = t(node.dataset.t); });
  document.querySelectorAll("[data-label]").forEach((node) => { node.setAttribute("aria-label", t(node.dataset.label)); });
  document.querySelectorAll("[data-hint]").forEach((node) => {
    node.placeholder = t(node.dataset.hint);
    node.setAttribute("aria-label", t(node.dataset.hint));
  });
  document.querySelectorAll("[data-lang]").forEach((button) => button.setAttribute("aria-pressed", button.dataset.lang === code));
  $("key-state").textContent = key ? t("keyHere") : "";
  $("name-state").textContent = "";
  $("backup-state").textContent = "";
  socials.forEach((show) => show());
  $("instagram-state").textContent = instagramToken ? t("instagramReady") : "";
  showInstall();
  showYoutube();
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

const confirmDelete = (question, text) => confirmAction(question, text, "remove");

function confirmAction(question, text, yes) {
  $("confirm-yes").textContent = t(yes);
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

function openKey() {
  open("settings");
  $("key-box").open = true;
  $("key-box").scrollIntoView();
}

function showError(code) {
  const known = `error_${code}` in WORDS ? code : "other";
  const node = addMessage(t(`error_${known}`), "error");
  if (["key", "shared", "nokey"].includes(known)) node.append(makeButton(t("openSettings"), openKey));
  scrollDown();
}

/** Hozirgi suhbatni ro'yxatga qo'yib, berilganini (yoki bo'sh suhbatni) ochadi. */
function switchChat(next) {
  if (busy) return;
  stopSpeaking();
  saved = saved.filter((item) => item !== next);
  if (chat.length) saved = [chat, ...saved].slice(0, SAVED);
  chat = next;
  write("history", saved);
  write("chat", chat);
  showChat();
  scrollDown();
}

function showOldChats() {
  if (busy) return;
  $("old-chats").setAttribute("aria-pressed", "true");
  const box = make("div", "", "welcome");
  if (!saved.length) box.append(make("p", t("noChats")));
  box.append(...saved.map((item) => makeButton(item[0].content.slice(0, 60), () => switchChat(item))));
  $("messages").replaceChildren(box);
}
$("new-chat").onclick = () => switchChat([]);
$("old-chats").onclick = () => ($("old-chats").getAttribute("aria-pressed") === "true" ? showChat() : showOldChats());

function showChat() {
  if (busy) return;
  $("old-chats").setAttribute("aria-pressed", "false");
  $("messages").replaceChildren();
  if (!chat.length) {
    const box = make("div", "", "welcome");
    box.append(make("h2", t("hello")), make("p", t("helloHelp")));
    box.append(...["try1", "try2", "try3"].map((word) => makeButton(t(word), () => sendQuestion(t(word)))));
    box.append(make("p", t("privacy")));
    $("messages").append(box);
    return;
  }
  chat.forEach(({ role, content }) => addMessage(content, role));
}

async function sendQuestion(question) {
  if (busy || !question) return;
  busy = true;
  links = [];
  stopSpeaking();
  $("send").disabled = true;
  if ($("old-chats").getAttribute("aria-pressed") === "true") {
    $("old-chats").setAttribute("aria-pressed", "false");
    $("messages").replaceChildren();
    chat.forEach(({ role, content }) => addMessage(content, role));
  }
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
    const node = addMessage(answer, "assistant");
    for (const { label, url } of links) {
      const link = make("a", `${label} ↗`, "open-app");
      link.href = url;
      if (url.startsWith("https:")) link.target = "_blank";
      link.rel = "noopener noreferrer";
      node.append(link);
    }
    scrollDown();
    speak(answer);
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
};

// ---------- Zaxira nusxa ----------

$("backup").onclick = () => {
  const link = make("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify({ tasks: store.tasks, notes: store.notes })], { type: "application/json" }));
  link.download = `zukkobek-${isoDate(new Date())}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
$("restore").onchange = async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    const saved = JSON.parse(await file.text());
    if (!Array.isArray(saved.tasks) || !Array.isArray(saved.notes)) throw new Error("format");
    mergeBackup(store, saved);
    store.save();
    $("backup-state").textContent = t("restored");
  } catch {
    $("backup-state").textContent = t("restoreFailed");
  }
  event.target.value = "";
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

navigator.storage?.persist?.(); // telefon joy bo'shatganda ma'lumotni o'chirmasin
setLanguage(LANGS.includes(lang) ? lang : "uz");
open(location.hash === "#ornatish" ? "settings" : "chat");
navigator.serviceWorker?.register("sw.js").catch(console.warn);
