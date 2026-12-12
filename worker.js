// Greeny 가격 기록 API: GET /api/prices (누구나), POST /api/price (관리자 비밀번호 필요)
import { DurableObject } from "cloudflare:workers";

export class PriceStore extends DurableObject {
  async all() { return (await this.ctx.storage.get("p")) || {}; }
  async put(id, date, price) {
    const p = (await this.ctx.storage.get("p")) || {};
    const h = (p[id] || []).filter(x => x[0] !== date);
    if (price > 0) h.push([date, price]);
    h.sort((a, b) => a[0] < b[0] ? -1 : 1);
    if (h.length) p[id] = h.slice(-400); else delete p[id];
    await this.ctx.storage.put("p", p);
    return p[id] || [];
  }
}

const J = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);

export default {
  async fetch(req, env) {
    const u = new URL(req.url);
    if (!u.pathname.startsWith("/api/")) return env.ASSETS.fetch(req);
    const st = env.PRICES.get(env.PRICES.idFromName("main"));
    if (u.pathname === "/api/prices" && req.method === "GET") return J(await st.all());
    if (u.pathname === "/api/price" && req.method === "POST") {
      const key = req.headers.get("x-admin-key") || "";
      if (!env.ADMIN_KEY) return J({ error: "관리자 비밀번호가 아직 설정되지 않았어요" }, 503);
      if (key !== env.ADMIN_KEY) return J({ error: "비밀번호가 맞지 않아요" }, 401);
      let b; try { b = await req.json(); } catch { return J({ error: "잘못된 요청" }, 400); }
      const list = Array.isArray(b) ? b : [b], out = {};
      for (const x of list.slice(0, 100)) {
        const id = String(x.id || "").slice(0, 40), price = Math.round(+x.price || 0);
        const date = /^\d{4}-\d{2}-\d{2}$/.test(x.date || "") ? x.date : today();
        if (!/^[\w-]+$/.test(id) || price < 0 || price > 1e8) continue;
        out[id] = await st.put(id, date, price);
      }
      return J({ ok: true, saved: out });
    }
    return J({ error: "없는 주소" }, 404);
  }
};
