"""Проверка: python3 tests.py

1. Цифры всех 60 учеников пересчитываются отдельно из tumo_demo_data.json и сверяются с core.py (он читает CSV).
2. Настоящий сервер запускается на свободном порту с временной базой и проверяется на безопасность.
"""
import http.client
import json
import secrets
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cloud
import core
import server
import store

RAW = json.loads((core.DATA_DIR / "tumo_demo_data.json").read_text(encoding="utf-8"))
PASS = {a["username"]: (a["learner_id"], a["password"]) for a in core.data().accounts}


class Numbers(unittest.TestCase):
    def test_all_learners(self):
        d = core.data()
        shops = {w["workshop_id"]: w for w in RAW["workshops"]}
        for me in RAW["learners"]:
            lid = me["learner_id"]
            view = core.learner_bundle(d, lid)
            marks = [(a["date"], a["status"]) for a in RAW["attendance"] if a["learner_id"] == lid]
            came = len([1 for _, s in marks if s in ("present", "late")])
            total = len([1 for _, s in marks if s != "excused"])
            self.assertEqual(view["attendance"]["percent"], int(came / total * 100 + 0.5), lid)
            recent = [1 for day, s in marks if "2026-12-08" <= day <= "2026-12-21" and s in ("present", "late")]
            self.assertEqual(view["freeze"]["risk"], me["status"] == "Freeze" or not recent, lid)
            for key, status in (("current", "Ongoing"), ("next", "Subscribed")):
                want = [s["workshop_id"] for s in RAW["subscriptions"] if s["learner_id"] == lid and s["status"] == status]
                self.assertEqual([view[key]["workshop_id"]] if view[key] else [], want, lid)
            awarded = {a["activity_id"] for a in RAW["activity_attempts"]
                       if a["learner_id"] == lid and a["status"] == "Award"}
            for skill in view["path"]:
                for level in skill["levels"]:
                    need = {a["activity_id"] for a in RAW["activities"] if a["skill"] == skill["skill"]
                            and a["prerequisite_for"] == "Level %d" % level["level"]}
                    self.assertEqual((level["done"], level["total"]), (len(need & awarded), len(need)), lid)
            for c in view["schedule"]:
                if c["kind"] == "workshop":
                    self.assertIn(c["place"]["room"], {w["room"] for w in shops.values() if w["title"] == c["title"]})
                elif c["kind"] == "self":
                    self.assertEqual(c["place"]["room"], "SL")

    def test_known_learner(self):
        lid = PASS["zhasmin.utebaeva"][0]
        view = core.learner_bundle(core.data(), lid)
        self.assertEqual((view["attendance"]["percent"], view["freeze"]["risk"], view["current"]["title"], view["next"]["title"]),
                         (100, False, "Animation Level 1", "Motion Design Level 1"))
        self.assertEqual((view["next_class"]["date"], view["next_class"]["number"], view["next_class"]["place"]["room"]),
                         ("2026-12-22", 7, "6"))

    def test_totals(self):
        d = core.data()
        views = [core.learner_bundle(d, i) for i in d.learners]
        self.assertEqual(sum(v["freeze"]["risk"] for v in views), 5)
        blocked = [a["id"] for v in views for s in v["path"] for part in [*[n["items"] for n in s["levels"]], s["extra"]]
                   for a in part if a["state"] == "blocked"]
        self.assertEqual(sorted(blocked), ["3D-07", "ANI-12", "MUS-02"])


    def test_january(self):
        d = core.data()
        lid = PASS["zhasmin.utebaeva"][0]
        got = {w["workshop_id"]: (w["subscribed"], w["ready"], w["fits_pair"]) for w in core.january(d, lid)}
        self.assertEqual(got, {"W33": (True, True, True), "W28": (False, False, True), "W30": (False, False, False)})
        self.assertEqual(core.january(d, PASS["kamila.bekova"][0]), [])          # онбординг: направлений ещё нет
        award = {(a["learner_id"], a["activity_id"]) for a in RAW["activity_attempts"] if a["status"] == "Award"}
        for me in RAW["learners"]:
            for w in core.january(d, me["learner_id"]):
                left = [a["title"] for a in RAW["activities"] if a["skill"] == w["skill"]
                        and a["prerequisite_for"] == "Level %d" % w["level"] and (me["learner_id"], a["activity_id"]) not in award]
                self.assertEqual((w["cycle"], sorted(w["missing"]), w["ready"]), ("Январь", sorted(left), not left), me["learner_id"])
                self.assertIn(w["skill"], me["skills"])


class Client:
    """Браузер в миниатюре: хранит cookie между запросами."""

    def __init__(self, port):
        self.port, self.jar = port, {}

    def call(self, method, path, body=None, headers=None):
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        head = {"Cookie": "; ".join("%s=%s" % kv for kv in self.jar.items())}
        if body is not None:
            head["Content-Type"] = "application/json"
        head.update(headers or {})
        con.request(method, path, json.dumps(body) if body is not None else None, head)
        res = con.getresponse()
        raw = res.read()
        for line in res.headers.get_all("Set-Cookie") or []:
            self.last_cookie = line
            name, value = line.split(";")[0].split("=", 1)
            self.jar[name] = value
        con.close()
        self.headers = res.headers
        try:
            return res.status, json.loads(raw)
        except ValueError:
            return res.status, raw

    def post(self, path, **body):
        return self.call("POST", path, body)

    def login(self, username, password=None):
        return self.post("/api/login", username=username, password=password or PASS[username][1])[0]


class Security(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        store.ROUNDS = 1000                              # быстрые хеши только для теста
        store.DUMMY_HASH = "1000$" + store.DUMMY_HASH.split("$", 1)[1]
        cls.prepare()
        cls.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def prepare(cls):
        store.DB_PATH = Path(cls.tmp.name) / "test.db"
        store.init(core.data())

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def client(self, username=None):
        c = Client(self.httpd.server_address[1])
        if username:
            self.assertEqual(c.login(username), 200)
        return c

    def link(self, learner, **extra):
        body = dict(label="Мама", days=30, sections=list(core.SECTIONS), **extra)
        return learner.post("/api/links/create", **body)[1]["created"]

    def test_private_without_login(self):
        c = self.client()
        for path in ("/api/me", "/api/parent", "/api/center", "/api/map/3.svg"):
            self.assertEqual(c.call("GET", path)[0], 401, path)
        for path in ("/data/accounts.csv", "/../data/accounts.csv", "/var/app.db", "/server.py", "/%2e%2e/server.py"):
            self.assertEqual(c.call("GET", path)[0], 404, path)
        for path in server.LEARNER_ACTIONS:
            self.assertEqual(c.post(path)[0], 401, path)

    def test_only_own_data(self):
        c = self.client("alikhan.abenov")
        other = core.data().accounts[1]
        mine = c.call("GET", "/api/me?learner_id=" + other["learner_id"])[1]
        self.assertEqual(mine["account"]["username"], "alikhan.abenov")
        self.assertNotIn("pass_hash", json.dumps(mine))
        friends = json.dumps(mine["friends"])
        for word in ("percent", "absent", "Freeze", "TA-20", "username"):
            self.assertNotIn(word, friends)

    def test_foreign_ids(self):
        owner, thief = self.client("aydana.zhumabaeva"), self.client("aruzhan.omarova")
        self.link(owner)
        lid = owner.call("GET", "/api/me")[1]["links"][0]["id"]
        self.assertEqual(thief.post("/api/links/revoke", id=lid)[0], 404)
        self.assertEqual(thief.post("/api/links/update", id=lid, sections=[])[0], 404)
        fid = owner.call("GET", "/api/me")[1]["friends"]["accepted"][0]["id"]
        self.assertEqual(self.client("zhasmin.utebaeva").post("/api/friends/action", action="remove", id=fid)[0], 404)

    def test_cookie_and_headers(self):
        c = self.client("temirlan.serikov")
        self.assertIn("HttpOnly", c.last_cookie)
        self.assertIn("SameSite=Strict", c.last_cookie)
        self.assertEqual(c.call("GET", "/fonts/cyrillic-400.woff2")[0], 200)
        self.assertEqual(c.call("GET", "/fonts/LICENSE.txt")[0], 404)          # только файлы из списка
        c.call("GET", "/")
        self.assertIn("script-src 'self'", c.headers["Content-Security-Policy"])
        self.assertEqual(c.call("POST", "/api/settings", {"new_code": True}, {"Origin": "https://evil.example"})[0], 403)
        old = dict(c.jar)
        c.post("/api/logout", kind="learner")
        c.jar = old
        self.assertEqual(c.call("GET", "/api/me")[0], 401)

    def test_login_guessing(self):
        name = core.data().accounts[20]["username"]
        c = self.client()
        self.assertEqual([c.login(name, "bad") for _ in range(6)], [401] * 5 + [429])
        self.assertEqual(c.login(name), 429)
        self.assertEqual(c.post("/api/login", username="nobody", password="x")[1],
                         c.post("/api/login", username="maybe", password="x")[1])

    def test_site_mode(self):
        """На сайте cookie только для HTTPS, а адрес посетителя берётся из заголовка Vercel. Локально заголовку не верим."""
        def counted(ip):
            self.client().call("POST", "/api/login", {"username": "nobody" + ip, "password": "x"}, {"X-Real-IP": ip})
            with store.db() as con:
                return con.execute("SELECT COUNT(*) FROM attempt WHERE key=?", ("ip:" + ip,)).fetchone()[0]
        self.assertEqual(counted("198.51.100.1"), 0)
        self.assertNotIn("Secure", self.client("alikhan.abenov").last_cookie)
        server.Handler.https, server.Handler.ip_header = True, "X-Real-IP"
        try:
            self.assertEqual(counted("198.51.100.2"), 1)
            c = self.client("alikhan.abenov")
            self.assertIn("; Secure", c.last_cookie)
            self.assertIn("max-age", c.headers["Strict-Transport-Security"])
        finally:
            server.Handler.https, server.Handler.ip_header = False, None

    def test_parallel(self):
        """Параллельные запросы не теряют изменения и не обходят защиту от подбора."""
        name = core.data().accounts[10]["username"]
        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda _: self.client().login(name, "bad"), range(8)))
        self.assertEqual((codes.count(401), codes.count(429)), (5, 3), codes)
        kid = self.client(core.data().accounts[11]["username"])
        with ThreadPoolExecutor(3) as pool:
            made = list(pool.map(lambda _: self.link(kid)["token"], range(3)))
        self.assertEqual(len(kid.call("GET", "/api/me")[1]["links"]), len(set(made)))

    def test_password_change(self):
        name = core.data().accounts[21]["username"]
        a, b = self.client(name), self.client(name)
        old = PASS[name][1]
        self.assertEqual(a.post("/api/password", old="no", new="long enough 1")[0], 403)
        first, last = name.split(".")
        for weak in ("short", "1234567890", "password123!", "Qwertyuiop", "abcdefghijk", "aaaaaaaaaaaa", "Пароль2026!", name, first + "2009!!!"):
            self.assertEqual(a.post("/api/password", old=old, new=weak), (400, {"error": "weak_password"}), weak)
        self.assertEqual(a.post("/api/password", old=old, new="long enough 1")[0], 200)
        self.assertEqual(b.call("GET", "/api/me")[0], 401)
        self.assertEqual(self.client().login(name), 401)
        self.assertEqual(self.client().login(name, "long enough 1"), 200)

    def test_parent_access(self):
        kid, mom = self.client(core.data().accounts[30]["username"]), self.client()
        got = self.link(kid)
        self.assertEqual(mom.post("/api/parent/open", token=got["token"], pin="abc")[0], 401)
        status, view = mom.post("/api/parent/open", token=got["token"], pin=got["pin"])
        self.assertEqual(status, 200)
        text = json.dumps(view, ensure_ascii=False)
        for word in ("friends", "feedback", "username", "learner_id", "TA-20"):
            self.assertNotIn(word, text)
        self.assertEqual(mom.call("GET", "/api/me")[0], 401)
        lid = kid.call("GET", "/api/me")[1]["links"][0]["id"]
        kid.post("/api/links/update", id=lid, sections=["workshops"])
        child = mom.call("GET", "/api/parent")[1]["children"][0]
        self.assertFalse({"attendance", "freeze", "status", "path", "schedule", "coach"} & set(child))
        kid.post("/api/links/revoke", id=lid)
        self.assertEqual(mom.call("GET", "/api/parent")[1]["children"], [])
        self.assertEqual(mom.post("/api/parent/check", token=got["token"])[1]["error"], "link_revoked")
        self.assertEqual(kid.post("/api/links/update", id=lid, sections=["workshops"])[0], 404)

    def test_parent_two_children_expiry_and_pin_limit(self):
        mom, kids = self.client(), [self.client(core.data().accounts[n]["username"]) for n in (31, 32)]
        for k in kids:
            got = self.link(k)
            view = mom.post("/api/parent/open", token=got["token"], pin=got["pin"])[1]
        self.assertEqual(len(view["children"]), 2)
        with store.db() as con:
            con.execute("UPDATE link SET expires=1 WHERE token_hash=?", (store.sha(got["token"]),))
        self.assertEqual(len(mom.call("GET", "/api/parent")[1]["children"]), 1)
        self.assertEqual(mom.post("/api/parent/check", token=got["token"])[1]["error"], "link_expired")
        got = self.link(kids[0])
        tries = [mom.post("/api/parent/open", token=got["token"], pin="x")[0] for _ in range(6)]
        self.assertEqual(tries, [401] * 5 + [429])

    def test_friends(self):
        a, b = self.client(core.data().accounts[40]["username"]), self.client(core.data().accounts[50]["username"])
        me = lambda c: c.call("GET", "/api/me")[1]
        code = me(b)["account"]["friend_code"]
        self.assertEqual(a.post("/api/friends/add", code="ZZZZ-ZZZZ")[0], 404)
        self.assertEqual(a.post("/api/friends/add", code=code.lower())[0], 200)
        rid = me(a)["friends"]["outgoing"][0]["id"]
        self.assertEqual(a.post("/api/friends/action", action="accept", id=rid)[0], 403)   # свою заявку не принять
        names = lambda c: {f["name"] for f in me(c)["friends"]["accepted"]}
        before = len(names(a))
        self.assertEqual(b.post("/api/friends/action", action="accept", id=rid)[0], 200)
        self.assertEqual(len(names(a)), before + 1)
        b.post("/api/settings", show_presence=False)
        self.assertNotIn("days", next(f for f in me(a)["friends"]["accepted"] if f["id"] == rid))
        b.post("/api/friends/action", action="block", id=rid)
        self.assertEqual(len(names(a)), before)
        self.assertEqual(a.post("/api/friends/add", code=code)[0], 404)

    def test_bad_input(self):
        c = self.client("nursultan.karimov")
        for path in server.LEARNER_ACTIONS:
            for body in ({"id": "1 OR 1=1"}, {"id": True, "action": "x"}, {"code": 5}, {"sections": ["friends"], "days": 7, "label": "x"}):
                self.assertIn(c.call("POST", path, body)[0], (200, 400, 403, 404, 409), path)
        self.assertEqual(c.call("POST", "/api/settings", {"x": "a" * 20000})[0], 400)
        self.assertEqual(c.call("POST", "/api/settings", [1])[0], 400)
        broken = {"label": "\ud800", "days": 7, "sections": ["workshops"]}               # «половинка» символа
        self.assertEqual(c.call("POST", "/api/links/create", broken)[0], 400)
        self.assertEqual(self.client().post("/api/login", username="\ud800", password="x")[0], 400)
        self.assertEqual(c.call("GET", "/api/me")[0], 200)

    def test_center(self):
        c = self.client()
        self.assertEqual(c.post("/api/center/login", code="nope")[0], 401)
        self.assertEqual(c.post("/api/center/login", code=server.CENTER_CODE)[0], 200)
        self.assertEqual(len(c.call("GET", "/api/center")[1]["learners"]), 60)
        self.assertEqual(self.client("alikhan.abenov").call("GET", "/api/center")[0], 401)


@unittest.skipUnless(hasattr(sqlite3.Connection, "deserialize"), "режим сайта работает с Python 3.11")
class Site(Security):
    """Те же проверки в режиме сайта: вместо Vercel Blob словарь с такими же правилами записи."""

    @classmethod
    def prepare(cls):
        files, lock = {}, threading.Lock()

        def put(name, data, version=None):
            with lock:
                if (files[name][1] if name in files else None) != version:
                    raise cloud.Conflict
                files[name] = data, secrets.token_hex(8)
        cls.real = cloud.ON, cloud.get, cloud.put
        cloud.ON, cloud.get, cloud.put = True, files.get, put

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cloud.ON, cloud.get, cloud.put = cls.real


if __name__ == "__main__":
    unittest.main()
