import test from "node:test";
import assert from "node:assert/strict";
import { runTool } from "../docs/app/core.js";
import { youtubeTools } from "../docs/app/youtube.js";

function setup(allow) {
  const posts = [];
  const call = async (path, body) => {
    if (body) {
      posts.push(body);
      return { id: "PL1" };
    }
    return { items: [{ id: "c1", snippet: { title: "T", authorDisplayName: "Ali", textDisplay: "Zo'r" } }] };
  };
  const tools = new Map(youtubeTools(call, async () => allow).map((tool) => [tool.name, tool]));
  return { posts, run: (name, input) => runTool(tools, name, JSON.stringify(input)) };
}

const writes = [
  ["youtube_reply", { comment_id: "c1", text: "Rahmat" }],
  ["youtube_create_playlist", { title: "Darslar" }],
  ["youtube_add_to_playlist", { playlist_id: "PL1", video_id: "abc" }],
];

test("ruxsatsiz YouTube'ga hech narsa yozilmaydi", async () => {
  const { posts, run } = setup(false);
  for (const [name, input] of writes) assert.match(await run(name, input), /ruxsat bermadi/);
  assert.equal(posts.length, 0);
});

test("ruxsat berilsa, so'rov yuboriladi", async () => {
  const { posts, run } = setup(true);
  for (const [name, input] of writes) await run(name, input);
  assert.equal(posts.length, 3);
  assert.deepEqual(posts[0], { snippet: { parentId: "c1", textOriginal: "Rahmat" } });
});
