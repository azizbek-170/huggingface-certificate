// LinkedIn API brauzerdan so'rovni qabul qilmaydi, shuning uchun u shu yerdan o'tadi.
// Foydalanuvchining token'i saqlanmaydi va log'ga yozilmaydi. text bo'lmasa, faqat tekshiriladi.

const API = "https://api.linkedin.com/v2/";
const refuse = (status, error) => Response.json({ error }, { status });

export async function POST(request) {
  const origin = request.headers.get("origin");
  if (!origin || new URL(origin).host !== request.headers.get("host")) return refuse(403, "origin");
  let body;
  try {
    const raw = await request.text();
    if (raw.length > 20_000) return refuse(413, "size");
    body = JSON.parse(raw);
  } catch {
    return refuse(400, "json");
  }
  const { token, text } = body ?? {};
  if (typeof token !== "string" || !/^[\w.-]{10,2000}$/.test(token)) return refuse(400, "token");
  if (text !== undefined && (typeof text !== "string" || !text || text.length > 3000)) return refuse(400, "text");

  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json", "X-Restli-Protocol-Version": "2.0.0" };
  try {
    const me = await fetch(`${API}userinfo`, { headers, signal: AbortSignal.timeout(10_000) });
    if (!me.ok) return refuse(me.status, "token");
    const { sub, name } = await me.json();
    if (text) {
      const made = await fetch(`${API}ugcPosts`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          author: `urn:li:person:${sub}`,
          lifecycleState: "PUBLISHED",
          specificContent: { "com.linkedin.ugc.ShareContent": { shareCommentary: { text }, shareMediaCategory: "NONE" } },
          visibility: { "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC" },
        }),
        signal: AbortSignal.timeout(15_000),
      });
      if (!made.ok) return refuse(made.status, "post");
    }
    return Response.json({ name }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return refuse(502, "upstream");
  }
}
