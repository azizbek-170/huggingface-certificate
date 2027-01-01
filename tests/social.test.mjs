import test from "node:test";
import assert from "node:assert/strict";
import { runTool } from "../docs/app/core.js";
import { SERVICES } from "../docs/app/social.js";
import { POST } from "../docs/api/linkedin.mjs";

const writes = [
  ["facebook", "facebook_reply", { comment_id: "1_2", text: "a" }],
  ["facebook", "facebook_post", { text: "a" }],
  ["telegram", "telegram_send", { chat: "@kanal", text: "a" }],
  ["linkedin", "linkedin_post", { text: "a" }],
];

test("ruxsatsiz hech narsa joylanmaydi, ruxsat bilan joylanadi", async () => {
  for (const allow of [false, true]) {
    for (const [service, name, input] of writes) {
      const sent = [];
      const send = async (url, options = {}) => {
        if (/\/feed$|_2\/comments$|sendMessage$|api\/linkedin$/.test(url) && options.method === "POST") sent.push(url);
        return Response.json({ ok: true, result: { id: 1 }, data: [{ id: "9", name: "P", access_token: "t" }] });
      };
      const token = service === "telegram" ? "1:abc" : "token";
      const tools = new Map(SERVICES[service].tools(token, async () => allow, send).map((tool) => [tool.name, tool]));
      await runTool(tools, name, JSON.stringify(input));
      assert.equal(sent.length, allow ? 1 : 0, name);
    }
  }
});

test("LinkedIn serveri begona saytdan va buzuq so'rovni o'tkazmaydi", async () => {
  const ask = (origin, body) => POST(new Request("https://z.app/api/linkedin", { method: "POST", headers: { origin, host: "z.app" }, body }));
  assert.equal((await ask("https://yomon.app", "{}")).status, 403);
  assert.equal((await ask("https://z.app", "{")).status, 400);
  assert.equal((await ask("https://z.app", JSON.stringify({ token: "a b" }))).status, 400);
});

test("Telegram'da ism bo'yicha chat ID topiladi", async () => {
  let sentTo;
  const send = async (url, options) => {
    const method = url.split("/").pop();
    if (method === "getUpdates") return Response.json({ ok: true, result: [{ message: { chat: { id: 55 }, from: { first_name: "Ali" }, text: "salom" } }] });
    if (method === "sendMessage") sentTo = options.body.get("chat_id");
    return Response.json({ ok: true, result: { id: Number(options.body.get("chat_id")), first_name: "Ali" } });
  };
  const tools = new Map(SERVICES.telegram.tools("1:abc", async () => true, send).map((tool) => [tool.name, tool]));
  assert.equal(await runTool(tools, "telegram_send", JSON.stringify({ chat: "ali", text: "a" })), "Yuborildi.");
  assert.equal(sentTo, "55");
});
