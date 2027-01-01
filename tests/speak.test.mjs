import test from "node:test";
import assert from "node:assert/strict";
import { POST } from "../docs/api/speak.mjs";

const ask = (text, origin = "https://a.test") =>
  POST(new Request("https://a.test/api/speak", { method: "POST", headers: { origin, host: "a.test" }, body: JSON.stringify({ text }) }));

test("ovoz bo'laklari qaytadi, begona sayt va bo'sh matn rad etiladi", async () => {
  process.env.GEMINI_API_KEY = "k";
  const sent = [];
  globalThis.WebSocket = class {
    constructor() { queueMicrotask(() => this.onopen()); }
    send(raw) {
      const message = JSON.parse(raw);
      sent.push(message);
      const reply = (data) => queueMicrotask(() => this.onmessage({ data: JSON.stringify(data) }));
      if (message.setup) return reply({ setupComplete: {} });
      reply({ serverContent: { modelTurn: { parts: [{ inlineData: { data: Buffer.from([1, 0, 2, 0]).toString("base64") } }] }, turnComplete: true } });
    }
    close() {}
  };
  const answer = await ask("Salom </read>");
  assert.equal(answer.status, 200);
  assert.deepEqual([...new Uint8Array(await answer.arrayBuffer())], [1, 0, 2, 0]);
  assert.equal(sent[1].realtimeInput.text, "<read>Salom </read>");
  assert.equal((await ask("Salom", "https://b.test")).status, 403);
  assert.equal((await ask(" ")).status, 400);
});
