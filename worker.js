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
  // 익명 반응 숫자: 누가 했는지는 저장하지 않고, 날짜별·상품별 횟수만 셉니다
  async ev(id, t, date) {
    const k = "e:" + date, d = (await this.ctx.storage.get(k)) || {};
    const r = d[id] || (d[id] = {});
    r[t] = (r[t] || 0) + 1;
    await this.ctx.storage.put(k, d);
    const old = new Date(Date.parse(date) - 90 * 864e5).toISOString().slice(0, 10);
    await this.ctx.storage.delete("e:" + old);
  }
  async pop(days) {
    const out = {}, now = Date.parse(today());
    for (let i = 0; i < days; i++) {
      const d = (await this.ctx.storage.get("e:" + new Date(now - i * 864e5).toISOString().slice(0, 10))) || {};
      for (const [id, r] of Object.entries(d)) { const o = out[id] || (out[id] = {}); for (const [t, n] of Object.entries(r)) o[t] = (o[t] || 0) + n; }
    }
    return out;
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
    if (u.pathname === "/api/ev" && req.method === "POST") {
      let b; try { b = JSON.parse((await req.text()).slice(0, 500)); } catch { return J({ ok: false }, 400); }
      const id = String(b.id || ""), t = String(b.t || "");
      if (!/^[\w-]{1,40}$/.test(id) || !["view", "fav", "go"].includes(t)) return J({ ok: false }, 400);
      await st.ev(id, t, today());
      return J({ ok: true });
    }
    if (u.pathname === "/api/pop" && req.method === "GET") {
      const days = Math.min(90, Math.max(1, parseInt(u.searchParams.get("days") || "7", 10) || 7));
      return J({ days, items: await st.pop(days) });
    }
    return J({ error: "없는 주소" }, 404);
  }
};
