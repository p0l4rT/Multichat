#!/usr/bin/env python3
"""
Multichat — chat unificado para multistream (Twitch, YouTube, Kick y TikTok).

Abre una ventana propia con el chat y, al mismo tiempo, sirve el chat en
http://127.0.0.1:21213 para usarlo en OBS como fuente de navegador.

Uso:  python multichat.py
"""
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import quote

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

PORT = 21213
URL = f"http://127.0.0.1:{PORT}"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
PAGE = (HERE / "multichat.html").read_bytes()
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


_LOG = None


def log(*a):
    """Escribe en la terminal (si hay) y en multichat.log junto a la configuración."""
    global _LOG
    line = " ".join(str(x) for x in a)
    if sys.stdout:
        try:
            print(line, flush=True)
        except Exception:
            pass
    try:
        if _LOG is None:
            config_file().parent.mkdir(parents=True, exist_ok=True)
            _LOG = open(config_file().parent / "multichat.log", "w", encoding="utf-8")
        _LOG.write(line + "\n")
        _LOG.flush()
    except Exception:
        pass


# ---------------------------------------------------------------- configuración
def config_file() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "Multichat" / "config.json"


CONFIG = config_file()

# ---------------------------------------------------------------- clientes de la página
clients: set = set()


async def send(event: str, data):
    msg = json.dumps({"event": event, "data": data}, default=str)
    for ws in list(clients):
        try:
            await ws.send_str(msg)
        except Exception:
            clients.discard(ws)


# ---------------------------------------------------------------- Kick
# Kick cambió su clave de Pusher en octubre de 2026. Se pide la vigente a Kick
# y, si no responde, se usa la última conocida.
FALLBACK_PUSHER = ("34bf7a0ff419a2a775b9", "us2")

try:
    from curl_cffi import requests as creq  # pasa el filtro de Cloudflare de Kick
except Exception:
    creq = None


def _http(method, url, body=None):
    if creq:
        r = creq.request(method, url, json=body, impersonate="chrome", timeout=15,
                         headers={"Accept": "application/json"})
        return r.json() if r.status_code == 200 else None
    import urllib.request
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept": "application/json",
                                                              "Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def kick_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9-]", "", (s or "").strip().lstrip("@").lower().replace("_", "-"))


_kick_cache: dict = {}


def kick_info(slug):
    if slug in _kick_cache:
        return _kick_cache[slug]
    for url in (f"https://kick.com/api/v2/channels/{slug}", f"https://kick.com/api/v1/channels/{slug}"):
        try:
            d = _http("GET", url)
            room = (d or {}).get("chatroom", {}).get("id")
            if room:
                _kick_cache[slug] = (str(room), str(d.get("id") or ""))
                return _kick_cache[slug]
        except Exception as e:
            log(f"Kick: error al buscar @{slug}: {e}")
    return None


_pusher_cache = None


def pusher_url():
    global _pusher_cache
    if not _pusher_cache:
        key, cluster = FALLBACK_PUSHER
        try:
            d = _http("POST", "https://web.kick.com/api/v1/realtime/connection", {"accepted_providers": ["pusher"]})
            found = {}

            def walk(o):
                if isinstance(o, dict):
                    for k, v in o.items():
                        if isinstance(v, str):
                            if k in ("app_key", "key", "appKey") and re.fullmatch(r"[a-f0-9]{20}", v):
                                found.setdefault("key", v)
                            elif k == "cluster" and re.fullmatch(r"[a-z0-9-]{2,12}", v):
                                found.setdefault("cluster", v)
                        else:
                            walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)

            walk(d)
            key, cluster = found.get("key", key), found.get("cluster", cluster)
        except Exception as e:
            log(f"Kick: no pude pedir la clave actual, uso la conocida ({e})")
        _pusher_cache = (key, cluster)
    key, cluster = _pusher_cache
    return f"wss://ws-{cluster}.pusher.com/app/{key}?protocol=7&client=js&version=8.4.0&flash=false"


kick = {"slug": "", "task": None, "status": {"state": "off", "message": ""}}


async def kstatus(state, message=""):
    kick["status"] = {"state": state, "message": message}
    await send("kickStatus", kick["status"])


async def kick_start(slug, room=""):
    slug = kick_slug(slug)
    t = kick["task"]
    if slug and slug == kick["slug"] and t and not t.done():
        return await send("kickStatus", kick["status"])
    if t:
        t.cancel()
    kick["slug"] = slug
    if not slug:
        kick["task"] = None
        return await kstatus("off")
    kick["task"] = asyncio.create_task(kick_loop(slug, str(room or "").strip()))


async def kick_loop(slug, room):
    global _pusher_cache
    fails = 0
    while kick["slug"] == slug:
        chan = ""
        if not room:
            await kstatus("connecting", "buscando tu canal")
            info = await asyncio.to_thread(kick_info, slug)
            if not info:
                await kstatus("error", f'no encontré el canal "{slug}" · reintento en 30 s')
                await asyncio.sleep(30)
                continue
            room, chan = info
        await kstatus("connecting", "entrando al chat")
        url = await asyncio.to_thread(pusher_url)
        try:
            async with ClientSession() as s:
                async with s.ws_connect(url, headers={"Origin": "https://kick.com", "User-Agent": UA}) as ws:
                    for c in [f"chatrooms.{room}.v2", f"chatroom_{room}"] + ([f"channel.{chan}", f"channel_{chan}"] if chan else []):
                        await ws.send_str(json.dumps({"event": "pusher:subscribe", "data": {"auth": "", "channel": c}}))
                    async for msg in ws:
                        if msg.type != WSMsgType.TEXT:
                            break
                        m = json.loads(msg.data)
                        ev = m.get("event", "")
                        d = m.get("data")
                        if isinstance(d, str):
                            try:
                                d = json.loads(d)
                            except Exception:
                                pass
                        if ev == "pusher:ping":
                            await ws.send_str('{"event":"pusher:pong","data":{}}')
                        elif ev == "pusher_internal:subscription_succeeded":
                            fails = 0
                            if kick["status"]["state"] != "on":
                                log(f"Kick: conectado al chat de @{slug}")
                                await kstatus("on", slug)
                        elif ev == "pusher:error":
                            code = (d or {}).get("code") if isinstance(d, dict) else None
                            log(f"Kick: Pusher respondió error {code}: {d}")
                            if code == 4001:
                                _pusher_cache = None  # la clave cambió: pedirla otra vez
                            await kstatus("error", f"Kick rechazó la conexión ({code})")
                            break
                        elif not ev.startswith("pusher"):
                            await send("kick", {"event": ev, "data": d})
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"Kick: {e}")
        if kick["slug"] != slug:
            return
        wait = min(30, 2 ** fails)
        fails += 1
        await kstatus("error", f"desconectado · reconecto en {wait} s")
        await asyncio.sleep(wait)


# ---------------------------------------------------------------- TikTok
try:
    from TikTokLive import TikTokLiveClient
    from TikTokLive.client.errors import UserNotFoundError, UserOfflineError
    from TikTokLive.events import (CommentEvent, ConnectEvent, DisconnectEvent, GiftEvent,
                                   LiveEndEvent, SubNotifyEvent)
except Exception as _e:  # la app sigue funcionando sin TikTok
    TikTokLiveClient = None
    log(f"Aviso: TikTok no disponible ({_e}). Instala: pip install TikTokLive")

tt = {"user": "", "task": None, "client": None, "status": None}


async def tstatus(state, message=""):
    tt["status"] = {"state": state, "message": message, "uniqueId": tt["user"]}
    await send("status", tt["status"])


def _user(u):
    if not u:
        return "", "?"
    uid = getattr(u, "unique_id", "") or getattr(u, "username", "") or ""
    nick = getattr(u, "nickname", "") or getattr(u, "nick_name", "") or uid or "?"
    return uid, nick


def _img(o):
    """Primera URL de una imagen de TikTokLive (el nombre del campo cambia entre versiones)."""
    for attr in ("url_list", "m_urls", "urls"):
        try:
            v = getattr(o, attr, None)
            if v:
                return str(v[0])
        except Exception:
            pass
    return ""


async def tt_start(user):
    user = (user or "").strip().lstrip("@")
    t = tt["task"]
    if user and user == tt["user"] and t and not t.done():
        if tt["status"]:
            await send("status", tt["status"])
        return
    if t:
        t.cancel()
    tt["user"] = user
    tt["task"] = asyncio.create_task(tt_loop(user)) if user and TikTokLiveClient else None
    if user and not TikTokLiveClient:
        await tstatus("error", "falta el paquete TikTokLive")


async def tt_loop(user):
    while tt["user"] == user:
        client = TikTokLiveClient(unique_id="@" + user)
        tt["client"] = client

        async def on_comment(e):
            uid, nick = _user(e.user)
            ident = getattr(e, "user_identity", None)
            await send("chat", {
                "uniqueId": uid, "nickname": nick,
                "comment": getattr(e, "comment", None) or getattr(e, "content", ""),
                "msgId": str(getattr(getattr(e, "common", None), "msg_id", "") or ""),
                "isModerator": bool(ident and ident.is_moderator_of_anchor),
                "isSubscriber": bool(ident and ident.is_subscriber_of_anchor),
            })

        async def on_gift(e):
            if e.streaking:  # los combos se cuentan una vez, al terminar
                return
            uid, nick = _user(e.user)
            g = e.gift
            await send("gift", {"uniqueId": uid, "nickname": nick, "giftName": getattr(g, "name", "regalo"),
                                "repeatCount": e.repeat_count or 1, "repeatEnd": True, "giftType": 0,
                                "diamondCount": getattr(g, "diamond_count", 0),
                                "giftPictureUrl": _img(getattr(g, "image", None)),
                                "profilePictureUrl": _img(getattr(e.user, "avatar_thumb", None))})

        async def on_sub(e):
            uid, nick = _user(e.user)
            await send("subscribe", {"uniqueId": uid, "nickname": nick})

        async def on_connect(_):
            log(f"TikTok: conectado al LIVE de @{user}")
            await tstatus("connected")

        async def on_end(_):
            await tstatus("waiting", "el LIVE terminó")

        client.add_listener(CommentEvent, on_comment)
        client.add_listener(GiftEvent, on_gift)
        client.add_listener(SubNotifyEvent, on_sub)
        client.add_listener(ConnectEvent, on_connect)
        client.add_listener(LiveEndEvent, on_end)
        client.add_listener(DisconnectEvent, lambda _: None)

        wait = 20
        try:
            await tstatus("waiting", "buscando tu LIVE")
            await client.connect()
        except asyncio.CancelledError:
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        except UserOfflineError:
            await tstatus("waiting", "no estás en vivo · reintento en 30 s")
            wait = 30
        except UserNotFoundError:
            await tstatus("error", f'no existe el usuario "{user}"')
            wait = 60
        except Exception as e:
            log(f"TikTok: {e}")
            await tstatus("error", str(e)[:90])
        try:
            await client.disconnect()
        except Exception:
            pass
        await asyncio.sleep(wait)


# ---------------------------------------------------------------- YouTube
# Se lee el chat como lo hace la página de YouTube (sin API key): con el @canal se busca el
# directo en /@canal/live y luego se piden los mensajes nuevos a /youtubei/v1/live_chat.
YT_HEADERS = {"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
              "Cookie": "CONSENT=YES+cb; SOCS=CAI"}  # evita la pantalla de cookies en Europa
YT_VERSION = "2.20241201.01.00"
yt = {"src": "", "task": None, "status": {"state": "off", "message": ""}, "vid": ""}


async def ystatus(state, message=""):
    yt["status"] = {"state": state, "message": message}
    await send("ytStatus", yt["status"])


async def yt_start(src):
    src = str(src or "").strip()
    t = yt["task"]
    if src and src == yt["src"] and t and not t.done():
        return await send("ytStatus", yt["status"])
    if t:
        t.cancel()
    yt.update(src=src, vid="")
    if not src:
        yt["task"] = None
        return await ystatus("off")
    yt["task"] = asyncio.create_task(yt_loop(src))


async def yt_get(url):
    async with ClientSession(headers=YT_HEADERS, timeout=ClientTimeout(total=15)) as s:
        async with s.get(url) as r:
            return r.status, await r.text()


async def yt_find_video(src):
    """Devuelve (id del video en vivo, mensaje de error)."""
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/|/embed/)([\w-]{11})", src)
    if m:
        return m.group(1), ""
    if re.fullmatch(r"[\w-]{11}", src) and not src.startswith("@"):
        return src, ""
    path = re.sub(r"^.*youtube\.com/", "", src).split("?")[0].strip("/")
    if re.fullmatch(r"UC[\w-]{22}", path):
        path = "channel/" + path
    elif not path.startswith(("@", "channel/", "c/", "user/")):
        path = "@" + path.split("/")[0]
    else:
        path = "/".join(path.split("/")[:2]) if not path.startswith("@") else path.split("/")[0]
    st, html = await yt_get(f"https://www.youtube.com/{quote(path, safe='@/')}/live")
    if st == 404:
        return "", f'no encontré el canal "{path}"'
    m = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', html)
    if not m:
        return "", "no estás en vivo · reintento en 30 s"
    return m.group(1), ""


def _json_after(html, marker):
    i = html.find(marker)
    if i < 0:
        return None
    i = html.find("{", i)
    try:
        return json.JSONDecoder().raw_decode(html, i)[0]
    except Exception:
        return None


def _cont(conts):
    for c in conts or []:
        for k in ("invalidationContinuationData", "timedContinuationData", "reloadContinuationData"):
            if k in c:
                return c[k].get("continuation"), c[k].get("timeoutMs", 5000)
    return None, 5000


def _txt(o):
    if not o:
        return ""
    if "simpleText" in o:
        return o["simpleText"]
    return "".join(r.get("text") or (r.get("emoji") or {}).get("emojiId", "") for r in o.get("runs", []))


def _thumb(o):
    try:
        u = (o.get("thumbnails") or [])[-1]["url"]
        return "https:" + u if u.startswith("//") else u
    except Exception:
        return ""


def _runs(o):
    out = []
    for r in (o or {}).get("runs", []):
        e = r.get("emoji")
        if e and e.get("isCustomEmoji"):
            out.append({"e": _thumb(e.get("image") or {}), "n": (e.get("shortcuts") or [e.get("emojiId", "")])[0]})
        else:
            out.append({"t": r.get("text") or (e or {}).get("emojiId", "")})
    return out


def _author(r):
    badges = []
    for b in r.get("authorBadges") or []:
        b = b.get("liveChatAuthorBadgeRenderer") or {}
        kind = (b.get("icon") or {}).get("iconType", "")
        badges.append({"OWNER": "broadcaster", "MODERATOR": "moderator", "VERIFIED": "verified"}.get(kind) or
                      ("member" if b.get("customThumbnail") else ""))
    return {"user": _txt(r.get("authorName")) or "?", "uid": r.get("authorExternalChannelId", ""),
            "av": _thumb(r.get("authorPhoto") or {}), "badges": [b for b in badges if b],
            "ts": int(r.get("timestampUsec") or 0) // 1000, "id": r.get("id", "")}


def yt_event(a):
    """Convierte una acción del chat de YouTube en un evento sencillo para la página."""
    if "removeChatItemAction" in a or "markChatItemAsDeletedAction" in a:
        d = a.get("removeChatItemAction") or a.get("markChatItemAsDeletedAction")
        return {"kind": "del", "id": d.get("targetItemId", "")}
    item = (a.get("addChatItemAction") or {}).get("item") or {}
    if not item:
        return None
    name, r = next(iter(item.items()))
    if name == "liveChatTextMessageRenderer":
        return {"kind": "msg", **_author(r), "runs": _runs(r.get("message"))}
    if name == "liveChatPaidMessageRenderer":
        return {"kind": "superchat", **_author(r), "runs": _runs(r.get("message")), "amount": _txt(r.get("purchaseAmountText"))}
    if name == "liveChatPaidStickerRenderer":
        st = r.get("sticker") or {}
        label = ((st.get("accessibility") or {}).get("accessibilityData") or {}).get("label", "")
        return {"kind": "sticker", **_author(r), "amount": _txt(r.get("purchaseAmountText")), "img": _thumb(st), "label": label}
    if name == "liveChatMembershipItemRenderer":
        head = _txt(r.get("headerPrimaryText"))
        return {"kind": "milestone" if head else "member", **_author(r), "title": head or _txt(r.get("headerSubtext")),
                "runs": _runs(r.get("message"))}
    if name == "liveChatSponsorshipsGiftPurchaseAnnouncementRenderer":
        h = ((r.get("header") or {}).get("liveChatSponsorshipsHeaderRenderer")) or {}
        n = re.search(r"\d+", _txt(h.get("primaryText")))
        return {"kind": "gifting", **_author(h), "id": r.get("id", ""), "n": int(n.group()) if n else 1}
    return None


async def yt_chat(vid):
    """Lee el chat del video hasta que termine. Devuelve un motivo para reintentar."""
    st, html = await yt_get(f"https://www.youtube.com/live_chat?is_popout=1&v={vid}")
    data = _json_after(html, 'window["ytInitialData"]') or _json_after(html, "var ytInitialData")
    lcr = ((data or {}).get("contents") or {}).get("liveChatRenderer")
    if not lcr:
        return "ese directo no tiene chat (¿terminó?)"
    key = (re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html) or [None, ""])[1]
    ver = (re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html) or [None, YT_VERSION])[1]
    cont, wait = _cont(lcr.get("continuations"))
    for a in (lcr.get("actions") or [])[-20:]:  # los últimos mensajes, para no empezar en blanco
        ev = yt_event(a)
        if ev and ev["kind"] == "msg":
            await send("yt", ev)
    log(f"YouTube: conectado al chat del video {vid}")
    await ystatus("on", "en vivo")
    url = "https://www.youtube.com/youtubei/v1/live_chat/get_live_chat?prettyPrint=false" + (f"&key={key}" if key else "")
    fails = 0
    async with ClientSession(headers=YT_HEADERS, timeout=ClientTimeout(total=15)) as s:
        while cont and yt["vid"] == vid:
            await asyncio.sleep(min(max(wait / 1000, 1), 5))
            try:
                async with s.post(url, json={"context": {"client": {"clientName": "WEB", "clientVersion": ver, "hl": "es"}},
                                             "continuation": cont}) as r:
                    d = await r.json(content_type=None) if r.status == 200 else None
            except asyncio.CancelledError:
                raise
            except Exception as e:
                d = None
                log(f"YouTube: {e!r}")
            if d is None:
                fails += 1
                if fails >= 5:
                    return "se perdió la conexión · reconectando"
                continue
            fails = 0
            lcc = (d.get("continuationContents") or {}).get("liveChatContinuation")
            if not lcc:
                return "el directo terminó · reintento en 30 s"
            for a in lcc.get("actions") or []:
                ev = yt_event(a)
                if ev:
                    await send("yt", ev)
            cont, wait = _cont(lcc.get("continuations"))
    return "el directo terminó · reintento en 30 s"


async def yt_loop(src):
    while yt["src"] == src:
        wait = 30
        try:
            await ystatus("connecting", "buscando tu directo")
            vid, err = await yt_find_video(src)
            if vid:
                yt["vid"] = vid
                why = await yt_chat(vid)
                await ystatus("connecting" if "terminó" in why else "error", why)
                wait = 30 if "terminó" in why else 5
            else:
                await ystatus("error" if "no encontré" in err else "connecting", err)
                wait = 60 if "no encontré" in err else 30
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"YouTube: {e!r}")
            await ystatus("error", "no pude leer YouTube · reintento en 30 s")
        if yt["src"] != src:
            return
        await asyncio.sleep(wait)


# ---------------------------------------------------------------- servidor web
last_relay = None  # último estado del sorteo, para que OBS lo vea al conectarse


async def root(req):
    if req.headers.get("Upgrade", "").lower() == "websocket":
        return await ws_handler(req)
    return web.Response(body=PAGE, headers={"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"})


async def ws_handler(req):
    global last_relay
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(req)
    clients.add(ws)
    if tt["user"] and tt["status"]:
        await ws.send_str(json.dumps({"event": "status", "data": tt["status"]}))
    if kick["slug"]:
        await ws.send_str(json.dumps({"event": "kickStatus", "data": kick["status"]}))
    if yt["src"]:
        await ws.send_str(json.dumps({"event": "ytStatus", "data": yt["status"]}))
    if last_relay:
        await ws.send_str(last_relay)
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                m = json.loads(msg.data)
            except Exception:
                continue
            if m.get("action") == "connect":
                await tt_start(m.get("uniqueId"))
            elif m.get("action") == "kick":
                await kick_start(m.get("slug"), m.get("room"))
            elif m.get("action") == "yt":
                await yt_start(m.get("src"))
            elif m.get("action") == "relay":  # la ventana manda el sorteo a OBS y otras pestañas
                out = json.dumps({"event": "relay", "data": m.get("data")})
                last_relay = out
                for c in list(clients):
                    if c is not ws:
                        try:
                            await c.send_str(out)
                        except Exception:
                            clients.discard(c)
    finally:
        clients.discard(ws)
    return ws


async def get_config(_):
    try:
        return web.Response(body=CONFIG.read_bytes(), content_type="application/json")
    except Exception:
        return web.json_response({})


async def post_config(req):
    try:
        data = await req.json()
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(data), encoding="utf-8")
        return web.json_response({"ok": True})
    except Exception:
        return web.json_response({}, status=400)


def run_server(ready: threading.Event):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = web.Application()
    app.router.add_get("/", root)
    app.router.add_get("/config", get_config)
    app.router.add_post("/config", post_config)
    runner = web.AppRunner(app, access_log=None)
    loop.run_until_complete(runner.setup())
    loop.run_until_complete(web.TCPSite(runner, "127.0.0.1", PORT).start())
    ready.set()
    loop.run_forever()


def port_in_use() -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


# ---------------------------------------------------------------- ventana
def self_cmd(*args):
    """Comando para relanzar este mismo programa (empaquetado o como script)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, str(Path(__file__).resolve()), *args]


def window_only():
    """Proceso hijo: solo la ventana. Si Qt/GTK falla aquí, el principal no se cae."""
    import webview  # pywebview
    webview.create_window("Multichat", URL, width=1100, height=720, min_size=(360, 420),
                          background_color="#07080B")
    icon = HERE / "icon.png"
    try:
        webview.start(icon=str(icon) if icon.exists() else None)
    except TypeError:
        webview.start()


def main():
    if "--solo-ventana" in sys.argv:
        return window_only()

    if port_in_use():
        log("Multichat ya estaba abierto; abro otra ventana.")
    else:
        ready = threading.Event()
        threading.Thread(target=run_server, args=(ready,), daemon=True).start()
        ready.wait(10)

    log("")
    log("  MULTICHAT listo")
    log(f"  OBS: fuente de navegador con {URL}")
    log(f"  Configuración: {CONFIG}")
    log("  Mientras esta ventana esté abierta, el chat funciona también en OBS.")
    log("")

    if "--sin-ventana" in sys.argv:
        log(f"Modo sin ventana: abre {URL} donde quieras. Ctrl+C para cerrar.")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return

    import time
    t0 = time.time()
    child = subprocess.Popen(self_cmd("--solo-ventana"))
    code = child.wait()
    if code == 0 or time.time() - t0 > 15:
        return  # el usuario cerró la ventana: se cierra todo
    log(f"La ventana de Multichat no pudo abrir (código {code}). Revisa {CONFIG.parent / 'multichat.log'}")


if __name__ == "__main__":
    main()
