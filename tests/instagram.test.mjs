import test from "node:test";
import assert from "node:assert/strict";
import { runTool } from "../docs/app/core.js";
import { instagramTools, request } from "../docs/app/instagram.js";

function setup(allow) {
  const posts = [];
  const call = async (path, params, post) => {
    if (post) posts.push([path, params]);
    return { text: "Zo'r", username: "ali" };
  };
  const tools = new Map(instagramTools(call, async () => allow).map((tool) => [tool.name, tool]));
  return { posts, run: (input) => runTool(tools, "instagram_reply", JSON.stringify(input)) };
}

test("ruxsatsiz Instagram'ga javob yozilmaydi", async () => {
  const { posts, run } = setup(false);
  assert.match(await run({ comment_id: "17", text: "Rahmat" }), /ruxsat bermadi/);
  assert.equal(posts.length, 0);
});

test("ruxsat berilsa, javob yuboriladi; raqam bo'lmagan ID rad etiladi", async () => {
  const { posts, run } = setup(true);
  await run({ comment_id: "17", text: "Rahmat" });
  assert.deepEqual(posts, [["17/replies", { message: "Rahmat" }]]);
  assert.match(await run({ comment_id: "me/x", text: "a" }), /^Xato/);
  assert.equal(posts.length, 1);
});

test("yozish so'rovida token manzilda ko'rinmaydi", async () => {
  let seen;
  await request("sir", "17/replies", { message: "a" }, true, async (url, options) => {
    seen = { url, options };
    return Response.json({ id: "1" });
  });
  assert.ok(!seen.url.includes("sir"));
  assert.equal(seen.options.body.get("access_token"), "sir");
});
