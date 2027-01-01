// Telefon versiyasi testlari: soxta LLM bilan, internet va kalit kerak emas.
// Ishga tushirish: node --test tests/phone.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { ask, calculate, checkKey, makeTools, runTool, systemPrompt } from "../docs/app/core.js";

const NOW = () => new Date(2030, 0, 1, 9, 5);
const makeStore = () => ({ tasks: [], notes: [], saved: 0, save() { this.saved++; } });
const call = (id, name, input) => ({ id, type: "function", function: { name, arguments: JSON.stringify(input) }, extra_content: { sign: id } });
const reply = (message, reason = "stop", status = 200) => ({ ok: status === 200, status, json: async () => ({ choices: [{ message, finish_reason: reason }] }), text: async () => JSON.stringify(message) });

function setup(replies, allow = true) {
  const store = makeStore();
  const sent = [];
  const tools = makeTools(store, async () => allow, NOW);
  const send = async (url, options) => {
    sent.push(JSON.parse(options.body));
    return typeof replies === "function" ? replies() : replies.shift();
  };
  const run = (question = "salom", history = []) => ask(question, { key: "x", history, tools, system: () => "s", send, pause: async () => {} });
  return { store, sent, tools, run };
}

test("tool chaqiruvi, keyin javob", async () => {
  const { run, sent } = setup([reply({ role: "assistant", tool_calls: [call("a", "days_until", { target_date: "2030-02-02" })] }, "tool_calls"), reply({ content: "32 kun" })]);
  assert.equal(await run(), "32 kun");
  const [assistant, result] = sent[1].messages.slice(-2);
  assert.equal(assistant.tool_calls[0].extra_content.sign, "a");
  assert.match(result.content, /32 kun qoldi/);
});

test("ikki tool, biri xato: ikkalasiga ham natija qaytadi", async () => {
  const { run, sent, store } = setup([reply({ tool_calls: [call("a", "yoq_tool", {}), call("b", "add_task", { text: "Dars" })] }, "tool_calls"), reply({ content: "tayyor" })]);
  await run();
  const results = sent[1].messages.slice(-2);
  assert.deepEqual(results.map((m) => m.tool_call_id), ["a", "b"]);
  assert.match(results[0].content, /^Xato/);
  assert.equal(store.tasks[0].text, "Dars");
});

test("10 qadam chegarasi va kutilmagan to'xtash sababi", async () => {
  const loop = setup(() => reply({ tool_calls: [call("a", "list_tasks", {})] }, "tool_calls"));
  await assert.rejects(loop.run(), { code: "steps" });
  assert.equal(loop.sent.length, 10);
  for (const [reason, code] of [["length", "length"], ["content_filter", "blocked"], ["boshqa", "reason"]]) {
    await assert.rejects(setup([reply({ content: "yarim" }, reason)]).run(), { code });
  }
});

test("server xatolari", async () => {
  const retry = setup([reply({}, "", 503), reply({ content: "ok" })]);
  assert.equal(await retry.run(), "ok");
  for (const [status, message, code] of [[400, "API key not valid", "key"], [401, "", "key"], [429, "PerDay", "day"], [429, "", "busy"], [500, "", "server"], [404, "", "request"]]) {
    await assert.rejects(setup(() => reply(message, "", status)).run(), { code });
  }
  await assert.rejects(checkKey("x", async () => { throw new TypeError("fetch failed"); }), { code: "offline" });
});

test("ruxsatsiz hech narsa o'chirilmaydi", async () => {
  for (const [allow, left] of [[false, 1], [true, 0]]) {
    const { tools, store } = setup([], allow);
    await runTool(tools, "add_task", '{"text":"Dars"}');
    await runTool(tools, "save_note", '{"text":"Kod javonda"}');
    await runTool(tools, "delete_task", '{"task_id":1}');
    await runTool(tools, "delete_note", '{"note_id":1}');
    assert.deepEqual([store.tasks.length, store.notes.length], [left, left]);
  }
});

test("noto'g'ri qiymatlar rad etiladi", async () => {
  const { tools, store } = setup([]);
  for (const [name, input] of [["add_task", "{}"], ["add_task", '{"text":"  "}'], ["add_task", '{"text":"a","due_date":"2030-02-30"}'], ["add_task", '{"text":"a","due_date":"ertaga"}'], ["complete_task", '{"task_id":"1"}'], ["complete_task", '{"task_id":9}'], ["save_note", "[]"], ["save_note", "{"], ["save_note", JSON.stringify({ text: "a".repeat(1001) })]]) {
    assert.match(await runTool(tools, name, input), /^Xato/, `${name} ${input}`);
  }
  assert.equal(store.saved, 0);
});

test("eslatma qo'shimchasi boshqa bo'lsa ham topiladi", async () => {
  const { tools } = setup([]);
  await runTool(tools, "save_note", JSON.stringify({ text: "Kutubxona 18:00 da yopiladi, bo‘lim 2" }));
  assert.match(await runTool(tools, "search_notes", '{"query":"kutubxonaning vaqti"}'), /18:00/);
  assert.match(await runTool(tools, "search_notes", '{"query":"bo\'lim"}'), /18:00/);
  assert.match(await runTool(tools, "search_notes", '{"query":"kosmos"}'), /topilmadi/);
});

test("hisoblagich", () => {
  for (const [input, answer] of [["(12 + 8) * 3.5", "70"], ["2 ** 3 ** 2", "512"], ["-2 ** 2", "-4"], ["7 // 2", "3"], ["-7 % 3", "2"], ["0.1 + 0.2", "0.3"], ["250 * 15 / 100", "37.5"]]) {
    assert.equal(calculate(input), answer, input);
  }
  for (const bad of ["", "1/0", "alert(1)", "(1", "1 2", "9**9**9", "a.b", "(".repeat(300)]) assert.throws(() => calculate(bad), bad);
});

test("yo'riqnomada vaqt, til va ochiq vazifalar bor", () => {
  const tasks = [{ id: 1, text: "Dars", due: "2030-01-05", done: false }, { id: 2, text: "Eski", done: true }];
  const prompt = systemPrompt({ name: "Ali", lang: "ru", tasks }, NOW());
  assert.match(prompt, /Alining[^]*rus tilida[^]*2030-01-01, seshanba, soat 09:05[^]*#1 Dars \(muddat: 2030-01-05\)/);
  assert.doesNotMatch(prompt, /Eski/);
});

// ---------- Umumiy kalit (docs/api/chat.mjs) ----------

const { POST } = await import("../docs/api/chat.mjs");
const SITE = "https://sayt.test";
const post = (body = { messages: [], tools: [] }, headers = {}) =>
  POST(new Request(`${SITE}/api/chat`, { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body), headers: { host: "sayt.test", origin: SITE, "x-real-ip": "1.1.1.1", ...headers } }));

async function withServer(google, run) {
  const real = globalThis.fetch;
  process.env.GEMINI_API_KEY = "server-kaliti";
  globalThis.fetch = google;
  try {
    await run();
  } finally {
    globalThis.fetch = real;
    delete process.env.GEMINI_API_KEY;
  }
}

test("kalitsiz savol serverdan o'tadi, kalit va model o'sha yerda qo'shiladi", async () => {
  let sent;
  const google = async (url, options) => { sent = { url, ...options }; return Response.json({ choices: [{ message: { content: "Salom!" }, finish_reason: "stop" }] }); };
  await withServer(google, async () => {
    const send = async (url, options) => {
      assert.equal(url, "/api/chat");
      assert.equal(options.headers.Authorization, undefined);
      return post({ ...JSON.parse(options.body), model: "qimmat-model" });
    };
    const tools = makeTools(makeStore(), async () => true, NOW);
    assert.equal(await ask("salom", { key: "", history: [], tools, system: () => "s", send }), "Salom!");
  });
  assert.equal(sent.headers.Authorization, "Bearer server-kaliti");
  assert.equal(JSON.parse(sent.body).model, "gemini-3.5-flash-lite");
});

test("server begona va buzuq so'rovni Google'ga yubormaydi, kalitni ko'rsatmaydi", async () => {
  assert.equal((await post()).status, 501); // kalit sozlanmagan
  let asked = 0;
  await withServer(async () => { asked++; return new Response("server-kaliti PerDay", { status: 429 }); }, async () => {
    for (const [status, ...input] of [[403, {}, { origin: "https://begona.test" }], [403, {}, { origin: "" }], [413, "x".repeat(100_001)], [400, "{"], [400, {}], [400, "null"]]) {
      assert.equal((await post(...input)).status, status);
    }
    assert.equal(asked, 0);
    assert.deepEqual(await (await post()).json(), { error: "day" });
    for (let i = 0; i < 60; i++) await post(undefined, { "x-real-ip": "2.2.2.2" });
    const before = asked;
    assert.deepEqual(await (await post(undefined, { "x-real-ip": "2.2.2.2" })).json(), { error: "busy" });
    assert.equal(asked, before);
  });
});

test("umumiy limit tugasa yoki server bo'lmasa, alohida xabar", async () => {
  for (const [status, details, code] of [[429, "day", "shared"], [429, "busy", "busy"], [501, "", "nokey"], [404, "", "nokey"]]) {
    await assert.rejects(ask("a", { key: "", history: [], tools: new Map(), system: () => "", send: async () => new Response(details, { status }) }), { code });
  }
});

test("asosiy model band, sekin yoki limiti tugagan bo'lsa, zaxirasi javob beradi", async () => {
  const slow = () => { throw Object.assign(new Error(), { name: "TimeoutError" }); };
  const answer = { choices: [{ message: { content: "ok" }, finish_reason: "stop" }] };
  for (const first of [() => new Response("", { status: 503 }), () => new Response("PerDay", { status: 429 }), slow]) {
    // o'z kaliti bilan
    const own = [];
    const send = async (url, { body }) => (own.push(JSON.parse(body).model), own.length === 1 ? first() : Response.json(answer));
    const options = { history: [], tools: new Map(), system: () => "", send, pause: async () => {} };
    assert.equal(await ask("a", { ...options, key: "x" }), "ok");
    // umumiy kalit bilan
    const shared = [];
    await withServer(async (url, { body }) => (shared.push(JSON.parse(body).model), shared.length === 1 ? first() : Response.json(answer)), async () => {
      assert.deepEqual(await (await post()).json(), answer);
    });
    for (const models of [own, shared]) assert.deepEqual(models, ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]);
  }
});

test("o'zbekcha matn turk ovoziga moslanadi", async () => {
  const { forSpeech, forTurkishVoice } = await import("../docs/app/core.js");
  assert.equal(forTurkishVoice(forSpeech("Yaxshi, o‘g'il bola! 😊 https://t.me/x Choy ichamiz")), "yahşi, oğil bola! çoy içamiz");
  assert.equal(forTurkishVoice("Juda QIZIQ"), "cuda kizik");
});
