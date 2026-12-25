#!/usr/bin/env python3
"""«Мой путь в TUMO»: веб-сервер на стандартной библиотеке Python 3.8+.

Запуск: python3 server.py    Полный сброс к начальным данным: python3 server.py --reset
На Vercel этот же код запускает api/index.py, а базу хранит cloud.py.
"""
import sys

if sys.version_info < (3, 8):
    sys.exit("Нужен Python 3.8 или новее, а сейчас " + sys.version.split()[0])

import argparse
import json
import os
import random
import re
import secrets
import socket
import socketserver
import threading
import time
import webbrowser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import cloud
import core
import store

WEB = Path(__file__).resolve().parent / "web"
JS, SVG, PNG = "text/javascript; charset=utf-8", "image/svg+xml; charset=utf-8", "image/png"
PAGE = (WEB / "index.html", "text/html; charset=utf-8")

# Отдаются только перечисленные файлы, поэтому data/, var/ и код сервера снаружи недоступны
PUBLIC = {"/": PAGE, "/parent": PAGE, "/center": PAGE,
          "/app.js": (WEB / "app.js", JS), "/i18n.js": (WEB / "i18n.js", JS),
          "/style.css": (WEB / "style.css", "text/css; charset=utf-8")}
FONTS = {"/fonts/%s-%d.woff2" % (part, weight): WEB / "fonts" / ("%s-%d.woff2" % (part, weight))
         for part in ("latin", "cyrillic", "cyrillic-ext") for weight in (400, 500, 700)}
MAPS = {"/api/map/%d.%s" % (n, ext): (core.DATA_DIR / ("map_floor%d.%s" % (n, ext)), kind)
        for n in (2, 3) for ext, kind in (("svg", SVG), ("png", PNG))}

HOUR, DAY = 3600, 86400
IDLE = {"learner": 2 * HOUR, "parent": 30 * DAY, "center": 2 * HOUR}
MAX_AGE = {"learner": 12 * HOUR, "parent": 30 * DAY, "center": 8 * HOUR}
LINK_DAYS, MAX_LINKS, MAX_BODY = (7, 30, 90), 5, 10_000
# Код кабинета центра: для сайта его задают в настройках Vercel, иначе он новый при каждом запуске
OWN_CENTER_CODE = os.environ.get("CENTER_CODE", "").strip().lower()
CENTER_CODE = OWN_CENTER_CODE if 8 <= len(OWN_CENTER_CODE) <= 40 else "-".join(secrets.token_hex(2) for _ in range(3))


class ApiError(Exception):
    def __init__(self, status, code, **extra):
        super().__init__(code)
        self.status, self.body = status, dict(error=code, **extra)


class Limiter:
    """Защита от перебора: после limit неудач за window секунд ключ ждёт окончания окна. Счётчик лежит в базе."""

    def __init__(self, name, limit, window):
        self.name, self.limit, self.window = name, limit, window

    def take(self, con, key):
        """Попытка записывается заранее и сразу, поэтому её не отменит ни отказ, ни параллельный запрос."""
        key, now = "%s:%s" % (self.name, key), time.time()
        con.commit()
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM attempt WHERE at < ?", (now - 900,))
        recent = [r["at"] for r in con.execute("SELECT at FROM attempt WHERE key=? AND at>? ORDER BY at", (key, now - self.window))]
        if len(recent) < self.limit:
            con.execute("INSERT INTO attempt VALUES (?,?)", (key, now))
        con.commit()
        if len(recent) >= self.limit:
            raise ApiError(429, "too_many", wait=int(self.window - (now - recent[0])) + 1)

    def clear(self, con, key):
        con.execute("DELETE FROM attempt WHERE key=?", ("%s:%s" % (self.name, key),))


LOGIN_USER, LOGIN_IP = Limiter("login", 5, 120), Limiter("ip", 40, 300)
PIN_TRIES, CODE_TRIES, CENTER_TRIES = Limiter("pin", 5, 900), Limiter("code", 10, 600), Limiter("center", 5, 120)


def text(body, key, limit=200):
    value = body.get(key)
    if not isinstance(value, str) or len(value) > limit:
        raise ApiError(400, "bad_request")
    return value.strip()


def number(body, key):
    value = body.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApiError(400, "bad_request")
    return value


def flag(body, key):
    value = body.get(key)
    if not isinstance(value, bool):
        raise ApiError(400, "bad_request")
    return value


def sections_of(body):
    value = body.get("sections")
    if not isinstance(value, list) or any(s not in core.SECTIONS for s in value):
        raise ApiError(400, "bad_request")
    return ",".join(s for s in core.SECTIONS if s in value)


def device_name(agent):
    """Только тип устройства и браузер, без лишних данных."""
    system = next((label for mark, label in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                              ("Mac OS", "Mac"), ("Windows", "Windows"), ("Linux", "Linux"))
                   if mark in agent), "?")
    browser = next((label for mark, label in (("Edg", "Edge"), ("OPR", "Opera"), ("Firefox", "Firefox"),
                                               ("Chrome", "Chrome"), ("Safari", "Safari")) if mark in agent), "?")
    return system + ", " + browser


# ---------- сессии ----------

def open_session(con, kind, learner_id=None, device=""):
    token, now = secrets.token_urlsafe(32), store.now()
    con.execute("DELETE FROM session WHERE created < ?", (now - 31 * DAY,))
    con.execute("DELETE FROM parent_access WHERE session_hash NOT IN (SELECT token_hash FROM session)")
    con.execute("INSERT INTO session VALUES (?,?,?,?,?,?)", (store.sha(token), kind, learner_id, device, now, now))
    return token


def find_session(con, kind, token):
    if not token:
        return None
    row = con.execute("SELECT * FROM session WHERE token_hash=? AND kind=?", (store.sha(token), kind)).fetchone()
    now = store.now()
    if not row:
        return None
    if now - row["seen"] > IDLE[kind] or now - row["created"] > MAX_AGE[kind]:
        con.execute("DELETE FROM session WHERE token_hash=?", (row["token_hash"],))
        return None
    if now - row["seen"] > 300:                 # не пишем в базу на каждый запрос
        con.execute("UPDATE session SET seen=? WHERE token_hash=?", (now, row["token_hash"]))
    return row


# ---------- кабинет ученика ----------

def friends_view(con, d, lid):
    mine = set(core.learner_skills(d, lid))
    out = {"accepted": [], "incoming": [], "outgoing": [], "blocked": []}
    today = core.DAY_NAMES[core.TODAY.weekday()]
    for f in con.execute("SELECT * FROM friendship WHERE from_id=? OR to_id=? ORDER BY since DESC", (lid, lid)):
        other = f["to_id"] if f["from_id"] == lid else f["from_id"]
        who = d.learners[other]
        item = {"id": f["id"], "name": who["first_name"] + " " + who["last_name"], "since": f["since"]}
        if f["status"] == "accepted":
            item["common"] = [s for s in core.learner_skills(d, other) if s in mine]
            shows = con.execute("SELECT show_presence FROM account WHERE learner_id=?", (other,)).fetchone()[0]
            if shows and who["status"] == "Active":
                days = who["pair_days"].split(", ")
                item.update(days=who["pair_days"], time=who["pair_time"], today=today in days)
            out["accepted"].append(item)
        else:
            out["outgoing" if f["from_id"] == lid else "incoming"].append(item)
    for b in con.execute("SELECT rowid, target FROM block WHERE owner=?", (lid,)):
        who = d.learners[b["target"]]
        out["blocked"].append({"id": b["rowid"], "name": who["first_name"] + " " + who["last_name"]})
    out["accepted"].sort(key=lambda f: (not f.get("today", False), f.get("time", ""), f["name"]))
    return out


def link_state(row):
    if row["revoked"]:
        return "revoked"
    return "expired" if row["expires"] <= store.now() else "active"


def me_view(con, session):
    d, lid = core.data(), session["learner_id"]
    acc = con.execute("SELECT * FROM account WHERE learner_id=?", (lid,)).fetchone()
    view = core.learner_bundle(d, lid)
    view["friends"] = friends_view(con, d, lid)
    view["links"] = [{"id": r["id"], "label": r["label"], "sections": [s for s in r["sections"].split(",") if s],
                      "expires": r["expires"], "state": link_state(r), "opens": r["opens"], "last_open": r["last_open"]}
                     for r in con.execute("SELECT * FROM link WHERE learner_id=? ORDER BY id DESC LIMIT 20", (lid,))]
    view["account"] = {
        "username": acc["username"], "password_changed": bool(acc["changed"]), "friend_code": acc["friend_code"],
        "show_presence": bool(acc["show_presence"]),
        "sessions": con.execute("SELECT COUNT(*) FROM session WHERE learner_id=? AND kind='learner' AND seen>?",
                                (lid, store.now() - IDLE["learner"])).fetchone()[0],
        "log": [dict(r) for r in con.execute(
            "SELECT at, ok, device FROM login_log WHERE learner_id=? ORDER BY at DESC, rowid DESC LIMIT 8", (lid,))]}
    return view


def pair_filter(lid, other):
    return "((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))", (lid, other, other, lid)


def friend_add(con, session, body):
    lid = session["learner_id"]
    CODE_TRIES.take(con, lid)
    code = text(body, "code", 20).upper().replace(" ", "")
    if len(code) == 8:
        code = code[:4] + "-" + code[4:]
    row = con.execute("SELECT learner_id FROM account WHERE friend_code=?", (code,)).fetchone()
    other = row["learner_id"] if row else None
    blocked = other and con.execute("SELECT 1 FROM block WHERE (owner=? AND target=?) OR (owner=? AND target=?)",
                                    (lid, other, other, lid)).fetchone()
    if not other or blocked or other == lid:       # о блокировке не сообщаем
        raise ApiError(404, "code_unknown")
    CODE_TRIES.clear(con, lid)
    where, args = pair_filter(lid, other)
    old = con.execute("SELECT * FROM friendship WHERE " + where, args).fetchone()
    if old and old["status"] == "pending" and old["to_id"] == lid:      # встречная заявка
        con.execute("UPDATE friendship SET status='accepted', since=? WHERE id=?", (core.TODAY.isoformat(), old["id"]))
    elif old:
        raise ApiError(409, "already")
    else:
        con.execute("INSERT INTO friendship (from_id,to_id,status,since) VALUES (?,?,'pending',?)",
                    (lid, other, core.TODAY.isoformat()))


def friend_action(con, session, body):
    """accept, decline, remove, cancel, block, unblock. Чужие записи не находятся."""
    lid, action, rid = session["learner_id"], text(body, "action"), number(body, "id")
    if action == "unblock":
        if not con.execute("DELETE FROM block WHERE rowid=? AND owner=?", (rid, lid)).rowcount:
            raise ApiError(404, "not_found")
        return
    row = con.execute("SELECT * FROM friendship WHERE id=? AND (from_id=? OR to_id=?)", (rid, lid, lid)).fetchone()
    if not row:
        raise ApiError(404, "not_found")
    if action == "accept":
        if row["to_id"] != lid or row["status"] != "pending":
            raise ApiError(403, "forbidden")
        con.execute("UPDATE friendship SET status='accepted', since=? WHERE id=?", (core.TODAY.isoformat(), rid))
    elif action in ("decline", "remove", "cancel", "block"):
        con.execute("DELETE FROM friendship WHERE id=?", (rid,))
        if action == "block":
            other = row["to_id"] if row["from_id"] == lid else row["from_id"]
            con.execute("INSERT OR IGNORE INTO block VALUES (?,?)", (lid, other))
    else:
        raise ApiError(400, "bad_request")


def settings(con, session, body):
    lid = session["learner_id"]
    if "show_presence" in body:
        con.execute("UPDATE account SET show_presence=? WHERE learner_id=?", (int(flag(body, "show_presence")), lid))
    if body.get("new_code") is True:
        con.execute("UPDATE account SET friend_code=? WHERE learner_id=?", (store.new_friend_code(), lid))


# Слова и ряды клавиш, с которых начинают подбор
EASY_WORDS = ("password", "parol", "пароль", "qwerty", "йцукен", "qazwsx", "iloveyou", "letmein", "welcome", "admin", "tumo")
EASY_ROWS = ("abcdefghijklmnopqrstuvwxyz", "qwertyuiop", "asdfghjkl", "йцукенгшщзхъ", "фывапролджэ")


def weak_password(new, names):
    """Короткий, из одних цифр или весь состоит из имени, логина и частых слов."""
    low = new.lower()
    if len(new) < 10 or len(set(low)) < 5 or any(low in row or low[::-1] in row for row in EASY_ROWS):
        return True
    for word in sorted((*names, *EASY_WORDS), key=len, reverse=True):
        low = low.replace(word, "")
    return len(low) < 6 or not re.search(r"[^\W\d_]", low)


def change_password(con, session, body):
    lid = session["learner_id"]
    old, new = body.get("old"), body.get("new")
    if not isinstance(old, str) or not isinstance(new, str) or len(old) > 200 or len(new) > 200:
        raise ApiError(400, "bad_request")
    acc = con.execute("SELECT * FROM account WHERE learner_id=?", (lid,)).fetchone()
    LOGIN_USER.take(con, "change:" + lid)
    if not store.check_hash(old, acc["pass_hash"]):
        raise ApiError(403, "wrong_password")
    LOGIN_USER.clear(con, "change:" + lid)
    con.commit()                                # пароль верный: счётчик обнуляем, даже если новый не подойдёт
    me = core.data().learners[lid]
    names = [me["first_name"].lower(), me["last_name"].lower(), *acc["username"].split(".")]
    if new == old or weak_password(new, names):
        raise ApiError(400, "weak_password")
    con.execute("UPDATE account SET pass_hash=?, changed=1 WHERE learner_id=?", (store.make_hash(new), lid))
    end_other_sessions(con, session, body)


def end_other_sessions(con, session, body):
    con.execute("DELETE FROM session WHERE learner_id=? AND token_hash<>?",
                (session["learner_id"], session["token_hash"]))


def link_create(con, session, body):
    lid, days, label = session["learner_id"], number(body, "days"), text(body, "label", 30)
    if days not in LINK_DAYS or not label:
        raise ApiError(400, "bad_request")
    active = con.execute("SELECT COUNT(*) FROM link WHERE learner_id=? AND revoked=0 AND expires>?",
                         (lid, store.now())).fetchone()[0]
    if active >= MAX_LINKS:
        raise ApiError(409, "too_many_links")
    token, pin = secrets.token_urlsafe(24), "%06d" % secrets.randbelow(1_000_000)
    con.execute("INSERT INTO link (learner_id,label,token_hash,pin_hash,sections,created,expires) VALUES (?,?,?,?,?,?,?)",
                (lid, label, store.sha(token), store.make_hash(pin), sections_of(body), store.now(),
                 store.now() + days * DAY))
    return {"created": {"token": token, "pin": pin, "label": label}}     # показываем один раз


def link_update(con, session, body):
    if not con.execute("UPDATE link SET sections=? WHERE id=? AND learner_id=? AND revoked=0",
                       (sections_of(body), number(body, "id"), session["learner_id"])).rowcount:
        raise ApiError(404, "not_found")


def link_revoke(con, session, body):
    rid = number(body, "id")
    if not con.execute("UPDATE link SET revoked=1 WHERE id=? AND learner_id=?", (rid, session["learner_id"])).rowcount:
        raise ApiError(404, "not_found")
    con.execute("DELETE FROM parent_access WHERE link_id=?", (rid,))


LEARNER_ACTIONS = {
    "/api/password": change_password, "/api/settings": settings, "/api/sessions/end": end_other_sessions,
    "/api/friends/add": friend_add, "/api/friends/action": friend_action,
    "/api/links/create": link_create, "/api/links/update": link_update, "/api/links/revoke": link_revoke}


# ---------- родитель ----------

def link_by_token(con, body):
    row = con.execute("SELECT * FROM link WHERE token_hash=?", (store.sha(text(body, "token", 100)),)).fetchone()
    if not row:
        raise ApiError(404, "link_unknown")
    state = link_state(row)
    if state != "active":
        raise ApiError(410, "link_" + state)
    return row


def parent_children(con, session):
    d, children = core.data(), []
    rows = con.execute("SELECT link.* FROM link JOIN parent_access ON link.id=link_id WHERE session_hash=? ORDER BY link.id",
                       (session["token_hash"],))
    for r in rows:
        if link_state(r) == "active":           # отключённая или истёкшая ссылка пропадает сразу
            children.append(dict(core.parent_view(d, r["learner_id"], r["sections"].split(",")),
                                 id=r["id"], expires=r["expires"]))
    return {"children": children}


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "TUMO", ""
    timeout = 20
    https, ip_header = False, None              # на сайте их меняет api/index.py

    def log_message(self, *args):
        pass                                    # адреса и пути в журнал не пишем

    def client_ip(self):
        """На сайте соединение приходит от Vercel, адрес посетителя он пишет в заголовок. Локально заголовкам не верим."""
        return self.ip_header and self.headers.get(self.ip_header) or self.client_address[0]

    def cookie(self, name):
        try:
            jar = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        return jar[name].value if name in jar else None

    def send(self, status, kind, payload, cookies=()):
        self.reply = status, kind, payload, cookies         # уйдёт, когда изменения уже записаны в базу

    def write_reply(self, status, kind, payload, cookies):
        self.send_response(status)
        headers = {
            "Content-Type": kind, "Content-Length": str(len(payload)),
            "Cache-Control": "public, max-age=604800" if kind == "font/woff2" else "no-store",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                                       "img-src 'self' data:; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin"}
        if self.https:
            headers["Strict-Transport-Security"] = "max-age=31536000"
        for key, value in headers.items():
            self.send_header(key, value)
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def json(self, body, status=200, cookies=()):
        self.send(status, "application/json; charset=utf-8", json.dumps(body, ensure_ascii=False).encode(), cookies)

    def set_cookie(self, kind, token):
        secure = "; Secure" if self.https else ""
        age = MAX_AGE[kind] if token else 0
        return "tumo_%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s" % (kind, token, age, secure)

    def session(self, con, kind):
        found = find_session(con, kind, self.cookie("tumo_" + kind))
        if not found:
            raise ApiError(401, "login_required")
        return found

    def run(self, action):
        self.body = None
        for attempt in range(12):
            self.reply = None
            try:
                action()
            except ApiError as e:
                self.json(e.body, e.status)
            except cloud.Conflict:                  # другой запрос записал раньше: повторяем на свежих данных
                self.json({"error": "server"}, 503)
                time.sleep(random.uniform(0.05, 0.2) * (attempt + 1))        # всего до 10 секунд
                continue
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return
            except Exception as e:                  # подробности остаются в терминале
                print("Ошибка:", type(e).__name__, e, file=sys.stderr)
                self.json({"error": "server"}, 500)
            break
        try:
            self.write_reply(*self.reply)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def do_GET(self):
        self.run(self.get)

    do_HEAD = do_GET

    def do_POST(self):
        if not cloud.ON:
            return self.run(self.post)
        with cloud.QUEUE:                       # изменения идут по одному, чтобы реже мешать друг другу
            self.run(self.post)

    def get(self):
        url = urlsplit(self.path).path
        if url in PUBLIC:
            file, kind = PUBLIC[url]
            return self.send(200, kind, file.read_bytes())
        if url in FONTS:
            return self.send(200, "font/woff2", FONTS[url].read_bytes())
        with store.db() as con:
            if url == "/api/me":
                return self.json(me_view(con, self.session(con, "learner")))
            if url == "/api/parent":
                return self.json(parent_children(con, self.session(con, "parent")))
            if url == "/api/center":
                self.session(con, "center")
                return self.json(core.center_view(core.data()))
            if url in MAPS:
                if not any(find_session(con, k, self.cookie("tumo_" + k)) for k in ("learner", "parent")):
                    raise ApiError(401, "login_required")
                file, kind = MAPS[url]
                return self.send(200, kind, file.read_bytes())
        raise ApiError(404, "not_found")

    def read_body(self):
        if self.body is not None:               # повтор запроса: тело уже прочитано
            return self.body
        # Чужой сайт не сможет отправить запрос от имени ученика (CSRF)
        origin = self.headers.get("Origin")
        if (origin and urlsplit(origin).netloc != self.headers.get("Host")) or \
                self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise ApiError(403, "forbidden")
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 <= size <= MAX_BODY:
                raise ValueError
            body = json.loads(self.rfile.read(size).decode("utf-8"))
            json.dumps(body, ensure_ascii=False).encode("utf-8")     # «половинку» символа база не сохранит
        except (ValueError, RecursionError):
            raise ApiError(400, "bad_request")
        if not isinstance(body, dict):
            raise ApiError(400, "bad_request")
        self.body = body
        return body

    def post(self):
        url, body, ip = urlsplit(self.path).path, self.read_body(), self.client_ip()
        if url == "/api/login":
            return self.login(body, ip)
        if url == "/api/center/login":
            with store.db() as con:
                CENTER_TRIES.take(con, ip)
                if not secrets.compare_digest(text(body, "code", 40).lower().encode(), CENTER_CODE.encode()):
                    raise ApiError(401, "wrong_code")
                CENTER_TRIES.clear(con, ip)
                token = open_session(con, "center")
            return self.json({"ok": True}, cookies=[self.set_cookie("center", token)])
        with store.db() as con:
            if url == "/api/logout":
                kind = text(body, "kind")
                if kind not in IDLE:
                    raise ApiError(400, "bad_request")
                con.execute("DELETE FROM session WHERE token_hash=? AND kind=?",
                            (store.sha(self.cookie("tumo_" + kind) or ""), kind))
                return self.json({"ok": True}, cookies=[self.set_cookie(kind, "")])
            if url == "/api/parent/open":
                return self.parent_open(con, body)
            if url == "/api/parent/check":          # узнать до ввода PIN, что ссылка ещё работает
                link_by_token(con, body)
                return self.json({"ok": True})
            if url == "/api/parent/forget":
                session = self.session(con, "parent")
                con.execute("DELETE FROM parent_access WHERE session_hash=? AND link_id=?",
                            (session["token_hash"], number(body, "id")))
                return self.json(parent_children(con, session))
            if url in LEARNER_ACTIONS:
                session = self.session(con, "learner")   # кто ученик, решает сессия, а не запрос
                extra = LEARNER_ACTIONS[url](con, session, body) or {}
                return self.json(dict(me_view(con, session), **extra))
        raise ApiError(404, "not_found")

    def login(self, body, ip):
        username, password = text(body, "username", 80).lower(), body.get("password")
        if not isinstance(password, str) or len(password) > 200:
            raise ApiError(400, "bad_request")
        device = device_name(self.headers.get("User-Agent", ""))
        with store.db() as con:
            LOGIN_IP.take(con, ip)
            LOGIN_USER.take(con, username)
            acc = con.execute("SELECT * FROM account WHERE username=?", (username,)).fetchone()
            ok = store.check_hash(password, acc["pass_hash"] if acc else store.DUMMY_HASH) and acc is not None
            if acc:
                con.execute("INSERT INTO login_log VALUES (?,?,?,?)", (acc["learner_id"], store.now(), int(ok), device))
                con.commit()                    # запись остаётся в журнале и при неверном пароле
            if not ok:
                raise ApiError(401, "wrong_login")      # одинаково для неверного логина и пароля
            LOGIN_USER.clear(con, username)
            LOGIN_IP.clear(con, ip)
            token = open_session(con, "learner", acc["learner_id"], device)
        self.json({"ok": True}, cookies=[self.set_cookie("learner", token)])

    def parent_open(self, con, body):
        row = link_by_token(con, body)
        PIN_TRIES.take(con, row["id"])
        if not store.check_hash(text(body, "pin", 10), row["pin_hash"]):
            raise ApiError(401, "wrong_pin")
        PIN_TRIES.clear(con, row["id"])
        con.execute("UPDATE link SET opens=opens+1, last_open=? WHERE id=?", (store.now(), row["id"]))
        old = find_session(con, "parent", self.cookie("tumo_parent"))
        token = open_session(con, "parent")
        new_hash = store.sha(token)
        if old:                                     # второй ребёнок добавляется к первому
            con.execute("UPDATE parent_access SET session_hash=? WHERE session_hash=?", (new_hash, old["token_hash"]))
            con.execute("DELETE FROM session WHERE token_hash=?", (old["token_hash"],))
        con.execute("DELETE FROM parent_access WHERE session_hash=? AND link_id IN (SELECT id FROM link WHERE learner_id=?)",
                    (new_hash, row["learner_id"]))
        con.execute("INSERT INTO parent_access VALUES (?,?)", (new_hash, row["id"]))
        self.json(parent_children(con, {"token_hash": new_hash}), cookies=[self.set_cookie("parent", token)])


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"       # в Windows иначе не заметить, что порт занят

    def server_bind(self):
        # Без поиска имени компьютера в сети: на macOS он может занять много секунд
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def lan_address():
    """Адрес компьютера в сети Wi-Fi. UDP connect ничего не отправляет, только выбирает адрес."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.168.1.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


def main():
    p = argparse.ArgumentParser(description="Мой путь в TUMO")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 откроет доступ с телефона в той же сети Wi-Fi")
    p.add_argument("--https", action="store_true", help="указать, если сервер стоит за HTTPS")
    p.add_argument("--reset", action="store_true", help="вернуть начальные пароли, друзей и ссылки")
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    for stream in (sys.stdout, sys.stderr):             # консоль Windows может не знать кириллицу
        stream.reconfigure(errors="replace")
    print("Готовлю базу...", flush=True)
    store.init(core.data(), args.reset)
    for port in range(args.port, args.port + 20):       # порт занят: берём следующий
        try:
            httpd = Server((args.host, port), Handler)
            break
        except OSError:
            continue
    else:
        sys.exit("Нет свободного порта, укажите другой: python3 server.py --port 9000")
    Handler.https = args.https
    address = "http://localhost:%d" % port
    print("\n  Кабинет ученика:  %s\n  Кабинет центра:   %s/center   код: %s\n\n  Остановить: Ctrl+C\n"
          % (address, address, CENTER_CODE), flush=True)
    phone = lan_address() if args.host == "0.0.0.0" else None
    if phone:
        print("  С телефона в той же сети Wi-Fi:  http://%s:%d\n" % (phone, port), flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, (address,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nСервер остановлен.")


if __name__ == "__main__":
    main()
