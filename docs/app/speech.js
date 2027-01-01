// Serverdan kelayotgan ovozni (16 bitli PCM) bo'lak-bo'lak chaladi.

const RATE = 24000;
const MAX_TEXT = 1500;
let context, controller;
let playing = [];

/** Brauzer ovozni faqat foydalanuvchi ekranga tekkandan keyin chalishga ruxsat beradi. */
export function unlock() {
  const Context = window.AudioContext || window.webkitAudioContext;
  if (!Context) return;
  context ??= new Context();
  if (context.state === "suspended") context.resume();
}

export function stop() {
  controller?.abort();
  playing.forEach((source) => source.stop());
  playing = [];
}

/** Ovoz olinmasa xato tashlaydi, shunda telefonning o'z ovozi o'qiydi. */
export async function say(text) {
  stop();
  if (context?.state !== "running") throw new Error("audio locked");
  const own = (controller = new AbortController());
  let heard = false;
  try {
    const response = await fetch("/api/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: text.slice(0, MAX_TEXT) }),
      signal: AbortSignal.any([own.signal, AbortSignal.timeout(60_000)]),
    });
    if (!response.ok) throw new Error(String(response.status));
    const reader = response.body.getReader();
    let rest = new Uint8Array(0);
    let time = 0;
    for (;;) {
      const { value, done } = await reader.read();
      if (done || own.signal.aborted) break;
      const bytes = new Uint8Array(rest.length + value.length);
      bytes.set(rest);
      bytes.set(value, rest.length);
      const even = bytes.length - (bytes.length % 2);
      rest = bytes.slice(even);
      if (!even) continue;
      const view = new DataView(bytes.buffer, 0, even);
      const buffer = context.createBuffer(1, even / 2, RATE);
      const samples = buffer.getChannelData(0);
      for (let i = 0; i < samples.length; i++) samples[i] = view.getInt16(i * 2, true) / 32768;
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      time = Math.max(time, context.currentTime + 0.1);
      source.start(time);
      time += buffer.duration;
      playing.push(source);
      heard = true;
    }
  } catch (error) {
    if (!own.signal.aborted && !heard) throw error;
  }
}
