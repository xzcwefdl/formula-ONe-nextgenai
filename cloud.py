"""Хранилище для сайта на Vercel.

На Vercel у сервера нет постоянного диска, поэтому база SQLite целиком лежит в приватном хранилище Vercel Blob.
Каждый запрос берёт свежую копию, а изменённую записывает обратно. Если другой запрос успел записать раньше,
хранилище отвечает отказом (не совпала метка версии), и сервер повторяет запрос на новых данных.
При запуске на своём компьютере этот файл ничего не делает.
"""
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager

ON = bool(os.environ.get("VERCEL"))
TOKEN = os.environ.get("BLOB_READ_WRITE_TOKEN", "")      # ключ создаёт Vercel, в файлах проекта его нет
SEED = "seed-1.db"                                       # начальная база: хеши считаются один раз

QUEUE = threading.Lock()


class Conflict(Exception):
    """Данные изменил другой запрос."""


def today():
    """Каждую ночь в 4:00 по Астане сайт начинает с начальных данных: чужая смена пароля не закроет вход остальным."""
    return time.strftime("state-%Y-%m-%d.db", time.gmtime(time.time() + 3600))


def call(method, url, headers, body=None):
    request = urllib.request.Request(url, data=body, method=method, headers=dict(headers, Authorization="Bearer " + TOKEN))
    try:
        with urllib.request.urlopen(request, timeout=20) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def get(name):
    """(данные, метка версии) или None, если файла ещё нет."""
    host = TOKEN.split("_")[3] + ".private.blob.vercel-storage.com"
    status, data, headers = call("GET", "https://%s/%s?cache=0" % (host, name), {})
    if status == 404:
        return None
    if status != 200:
        raise RuntimeError("Blob GET %d" % status)
    return data, headers["ETag"]


def put(name, data, version=None):
    """Без version файл только создаётся, с version заменяется, если с тех пор не менялся."""
    headers = {"x-api-version": "13", "x-vercel-blob-store-id": TOKEN.split("_")[3], "x-vercel-blob-access": "private",
               "x-add-random-suffix": "0", "x-allow-overwrite": "1" if version else "0",
               "x-cache-control-max-age": "60", "x-content-type": "application/octet-stream"}
    if version:
        headers["x-if-match"] = version
    status, answer, _ = call("PUT", "https://vercel.com/api/blob/?" + urllib.parse.urlencode({"pathname": name}), headers, data)
    if status == 200:
        return
    try:
        error = json.loads(answer)["error"]
    except (ValueError, KeyError, TypeError):
        error = {}
    if error.get("code") == "precondition_failed" or "already exists" in str(error.get("message")):
        raise Conflict
    raise RuntimeError("Blob PUT %d %s" % (status, error.get("code")))


def load(build):
    name = today()
    found = get(name)
    if not found:                                        # первый запрос за день
        seed = get(SEED)
        try:
            if not seed:
                seed = build(), None
                put(SEED, seed[0])
            put(name, seed[0])
        except Conflict:
            pass                                         # базу только что создал другой запрос
        found = get(name)
        if not found:
            raise Conflict
    return name, found[0], found[1]


@contextmanager
def db(build):
    name, before, version = load(build)
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.deserialize(before)
    try:
        try:
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:                                         # и при отказе: попытка входа должна сохраниться
            after = con.serialize()
            if after != before:
                put(name, after, version)
    finally:
        con.close()
