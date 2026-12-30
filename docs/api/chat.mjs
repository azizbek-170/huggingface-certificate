// Umumiy kalit bilan ishlash: telefon ilovasida kalit kiritilmagan bo'lsa, savol shu yerdan
// o'tadi. Kalit Vercel sozlamalarida (GEMINI_API_KEY) turadi va brauzerga hech qachon chiqmaydi.
// Savollar bu yerda saqlanmaydi va log'ga yozilmaydi.

const URL_CHAT = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions";
// Model shu yerda tanlanadi, so'rovdagisi e'tiborga olinmaydi: boshqa (qimmat) modelni so'rab bo'lmaydi
const MODELS = [
  { model: "gemini-3.5-flash-lite", wait: 20_000 },
  { model: "gemini-3.1-flash-lite", wait: 30_000 },
];
const MAX_BODY = 100_000; // belgi
const MAX_ANSWER = 4096; // token
const WINDOW = 10 * 60_000;
const PER_ADDRESS = 60; // 10 daqiqada bitta manzildan. Mobil internetda manzil umumiy bo'ladi

// Har server nusxasi o'zicha sanaydi, ya'ni bu taxminiy himoya. Qat'iy chegara Google'ning
// bepul limiti: kalit to'lov ulanmagan loyihadan olinsa, pul yechilmaydi.
const visits = new Map();

function tooMany(address, now) {
  if (visits.size > 5000) visits.clear();
  const recent = (visits.get(address) ?? []).filter((time) => now - time < WINDOW);
  recent.push(now);
  visits.set(address, recent);
  return recent.length > PER_ADDRESS;
}

const refuse = (status, error) => Response.json({ error }, { status });

export async function POST(request) {
  const key = process.env.GEMINI_API_KEY;
  if (!key) return refuse(501, "nokey");
  // Boshqa saytlar o'z sahifasidan bizning limitni ishlatmasin
  const origin = request.headers.get("origin");
  if (!origin || new URL(origin).host !== request.headers.get("host")) return refuse(403, "origin");
  if (tooMany(request.headers.get("x-real-ip") ?? "", Date.now())) return refuse(429, "busy");

  let body;
  try {
    const text = await request.text();
    if (text.length > MAX_BODY) return refuse(413, "size");
    body = JSON.parse(text);
  } catch {
    return refuse(400, "json");
  }
  if (!Array.isArray(body?.messages) || !Array.isArray(body.tools)) return refuse(400, "json");

  // Asosiy model band bo'lsa yoki kunlik limiti tugasa, zaxirasi javob beradi
  let problem;
  for (const { model, wait } of MODELS) {
    let answer;
    try {
      answer = await fetch(URL_CHAT, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
        body: JSON.stringify({ model, max_tokens: MAX_ANSWER, messages: body.messages, tools: body.tools }),
        signal: AbortSignal.timeout(wait),
      });
      if (answer.ok) return new Response(await answer.text(), { headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
    } catch {
      problem = [500, "timeout"];
      continue;
    }
    const details = await answer.text().catch(() => "");
    if ([401, 403].includes(answer.status) || /api key/i.test(details)) return refuse(501, "nokey");
    if (answer.status === 429) problem = [429, details.includes("PerDay") ? "day" : "busy"];
    else if (answer.status >= 500) problem = [503, "upstream"];
    else return refuse(400, "upstream");
  }
  return refuse(...problem);
}
