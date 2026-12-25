"""Состояние приложения в SQLite: пароли (только хеши), сессии, ссылки родителей, друзья.

Файл базы var/app.db создаётся при первом запуске и в архив не входит.
Токены сессий и ссылок лежат в базе как SHA-256, пароли и PIN как PBKDF2 с солью.
"""
import hashlib
import hmac
import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "var" / "app.db"
ROUNDS = 300_000

SCHEMA = """
CREATE TABLE account (learner_id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, pass_hash TEXT NOT NULL,
  changed INTEGER NOT NULL DEFAULT 0, friend_code TEXT UNIQUE NOT NULL, show_presence INTEGER NOT NULL DEFAULT 1);
CREATE TABLE session (token_hash TEXT PRIMARY KEY, kind TEXT NOT NULL, learner_id TEXT, device TEXT,
  created INTEGER NOT NULL, seen INTEGER NOT NULL);
CREATE TABLE link (id INTEGER PRIMARY KEY, learner_id TEXT NOT NULL, label TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL,
  pin_hash TEXT NOT NULL, sections TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0, opens INTEGER NOT NULL DEFAULT 0, last_open INTEGER);
CREATE TABLE parent_access (session_hash TEXT NOT NULL, link_id INTEGER NOT NULL, PRIMARY KEY (session_hash, link_id));
CREATE TABLE friendship (id INTEGER PRIMARY KEY, from_id TEXT NOT NULL, to_id TEXT NOT NULL, status TEXT NOT NULL,
  since TEXT NOT NULL, UNIQUE (from_id, to_id));
CREATE TABLE block (owner TEXT NOT NULL, target TEXT NOT NULL, PRIMARY KEY (owner, target));
CREATE TABLE login_log (learner_id TEXT NOT NULL, at INTEGER NOT NULL, ok INTEGER NOT NULL, device TEXT);
"""


def now():
    return int(time.time())


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def make_hash(secret):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, ROUNDS)
    return "%d$%s$%s" % (ROUNDS, salt.hex(), digest.hex())


def check_hash(secret, stored):
    rounds, salt, digest = stored.split("$")
    got = hashlib.pbkdf2_hmac("sha256", secret.encode(), bytes.fromhex(salt), int(rounds))
    return hmac.compare_digest(got.hex(), digest)


# Проверяется, когда логина нет: ответ занимает столько же времени, сколько для настоящего
DUMMY_HASH = "%d$%s$%s" % (ROUNDS, "00" * 16, "00" * 32)


def new_friend_code():
    letters = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(letters) for _ in range(8))
    return code[:4] + "-" + code[4:]


@contextmanager
def db():
    con = sqlite3.connect(str(DB_PATH), timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:                       # фиксирует изменения или откатывает при ошибке
            yield con
    finally:
        con.close()


def init(data, reset=False):
    """Создаёт базу при первом запуске: переносит логины и дружбу из CSV."""
    if reset and DB_PATH.exists():
        DB_PATH.unlink()
    if DB_PATH.exists():
        return
    DB_PATH.parent.mkdir(exist_ok=True)
    with ThreadPoolExecutor() as pool:
        hashes = list(pool.map(lambda a: make_hash(a["password"]), data.accounts))
    draft = DB_PATH.with_suffix(".tmp")  # прерванный первый запуск не оставит пустую базу
    if draft.exists():
        draft.unlink()
    con = sqlite3.connect(str(draft))
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO account (learner_id, username, pass_hash, friend_code) VALUES (?,?,?,?)",
                    [(a["learner_id"], a["username"], h, new_friend_code())
                     for a, h in zip(data.accounts, hashes)])
    con.executemany("INSERT INTO friendship (from_id, to_id, status, since) VALUES (?,?,?,?)",
                    [(f["learner_id"], f["friend_id"], f["status"], f["since"]) for f in data.friends])
    con.commit()
    con.close()
    draft.chmod(0o600)
    draft.replace(DB_PATH)
