import asyncio
import hashlib
import hmac
import json
import os
from urllib.parse import urlencode

import aiohttp
from aiohttp import web

TOKEN = os.environ["BOT_TOKEN"]
GAME_NAME = os.environ.get("GAME_NAME", "poygagame")
PUBLIC_URL = (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/")
GAME_URL = os.environ.get("GAME_URL") or f"{PUBLIC_URL}/game"
HERE = os.path.dirname(os.path.abspath(__file__))
MAX_SCORE = 100000

API = f"https://api.telegram.org/bot{TOKEN}"
WH_SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:32]


def sign(u, c, m, i):
    msg = f"{u}|{c}|{m}|{i}".encode()
    return hmac.new(TOKEN.encode(), msg, hashlib.sha256).hexdigest()[:20]


async def tg(session, method, **params):
    async with session.post(f"{API}/{method}", json=params) as r:
        return await r.json()


async def handle_update(session, upd):
    try:
        if "inline_query" in upd:
            q = upd["inline_query"]
            await tg(
                session, "answerInlineQuery",
                inline_query_id=q["id"], cache_time=0,
                results=[{"type": "game", "id": "1", "game_short_name": GAME_NAME}],
            )

        elif "callback_query" in upd:
            cq = upd["callback_query"]
            if cq.get("game_short_name") != GAME_NAME:
                await tg(session, "answerCallbackQuery", callback_query_id=cq["id"])
                return
            user = cq["from"]
            u = str(user["id"])
            name = user.get("first_name", "")
            if cq.get("inline_message_id"):
                c, m, i = "", "", cq["inline_message_id"]
            else:
                msg = cq["message"]
                c, m, i = str(msg["chat"]["id"]), str(msg["message_id"]), ""
            query = urlencode({
                "u": u, "n": name, "c": c, "m": m, "i": i,
                "api": PUBLIC_URL, "s": sign(u, c, m, i),
            })
            await tg(session, "answerCallbackQuery",
                     callback_query_id=cq["id"], url=f"{GAME_URL}?{query}")

        elif "message" in upd:
            msg = upd["message"]
            text = msg.get("text", "")
            if text.startswith("/start") or text.startswith("/play"):
                await tg(session, "sendGame",
                         chat_id=msg["chat"]["id"], game_short_name=GAME_NAME)
    except Exception as e:
        print("update error:", e, flush=True)


async def webhook_handler(request):
    upd = await request.json()
    asyncio.create_task(handle_update(request.app["session"], upd))
    return web.Response(text="ok")


async def score_handler(request):
    try:
        data = json.loads(await request.text())
        u, c, m, i, s = (str(data.get(k, "")) for k in "ucmis")
        if not hmac.compare_digest(s, sign(u, c, m, i)):
            return web.json_response({"ok": False, "error": "bad signature"}, status=403)

        score = max(0, min(int(float(data.get("score", 0))), MAX_SCORE))
        params = {"user_id": int(u), "score": score}
        if i:
            params["inline_message_id"] = i
        else:
            params["chat_id"] = int(c)
            params["message_id"] = int(m)

        res = await tg(request.app["session"], "setGameScore", **params)
        desc = str(res.get("description", "")).lower()
        ok = res.get("ok") or "not modified" in desc  # rekord oshmagan bo'lsa ham xato emas
        return web.json_response({"ok": bool(ok)})
    except Exception as e:
        print("score error:", e, flush=True)
        return web.json_response({"ok": False}, status=400)


async def index_handler(request):
    return web.Response(text="Sinf Poygasi boti ishlayapti")


async def game_handler(request):
    return web.FileResponse(os.path.join(HERE, "index.html"))


@web.middleware
async def cors(request, handler):
    if request.method == "OPTIONS":
        resp = web.Response()
    else:
        resp = await handler(request)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return resp


async def on_startup(app):
    app["session"] = aiohttp.ClientSession()
    if not PUBLIC_URL:
        raise RuntimeError("PUBLIC_URL topilmadi")
    res = await tg(
        app["session"], "setWebhook",
        url=f"{PUBLIC_URL}/wh/{WH_SECRET}",
        allowed_updates=["message", "inline_query", "callback_query"],
    )
    print("setWebhook:", res, flush=True)


async def on_cleanup(app):
    await app["session"].close()


app = web.Application(middlewares=[cors])
app.router.add_get("/", index_handler)
app.router.add_get("/game", game_handler)
app.router.add_post(f"/wh/{WH_SECRET}", webhook_handler)
app.router.add_post("/score", score_handler)
app.router.add_route("OPTIONS", "/score", score_handler)
app.on_startup.append(on_startup)
app.on_cleanup.append(on_cleanup)

if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
