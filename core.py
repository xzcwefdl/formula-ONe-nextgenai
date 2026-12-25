"""Учебные данные и правила расчёта.

Здесь нет ни сети, ни паролей: только чтение CSV из папки data/ и функции,
которые считают цифры по правилам из data/README_data.md.
"""
import csv
import datetime as dt
from collections import defaultdict
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

TODAY = dt.date(2026, 12, 22)                      # «сегодня» в демо-данных
RISK_FROM = TODAY - dt.timedelta(days=14)          # 08.12
RISK_TO = TODAY - dt.timedelta(days=1)             # 21.12
WEEK_FROM = TODAY - dt.timedelta(days=7)           # 15.12, для недельной сводки
CAME = ("present", "late")
ATTENDANCE_GUIDE = 70                              # ориентир коуча из сообщения S20
DAY_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
FILES = ["learners", "workshops", "subscriptions", "activities",
         "activity_attempts", "attendance", "friends", "rooms",
         "accounts", "messages"]


def read_csv(name):
    with open(DATA_DIR / (name + ".csv"), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_date(text):
    return dt.date.fromisoformat(text)


def percent(part, whole):
    """Процент с округлением до целого (0,5 вверх). None, если считать не из чего."""
    return None if whole == 0 else (200 * part + whole) // (2 * whole)


class Data:
    """Все CSV в памяти, разложенные по ученикам."""

    def __init__(self):
        self.stamp = self.current_stamp()
        raw = {name: read_csv(name) for name in FILES}
        self.accounts = raw["accounts"]
        self.friends = raw["friends"]
        self.messages = raw["messages"]
        self.learners = {r["learner_id"]: r for r in raw["learners"]}
        self.workshops = {r["workshop_id"]: r for r in raw["workshops"]}
        self.activities = {r["activity_id"]: r for r in raw["activities"]}
        self.rooms = {r["room"]: r for r in raw["rooms"]}
        self.skills = list(dict.fromkeys(a["skill"] for a in raw["activities"]))
        self.subs = defaultdict(list)
        self.attempts = defaultdict(lambda: defaultdict(list))
        self.attendance = defaultdict(list)
        for r in raw["subscriptions"]:
            self.subs[r["learner_id"]].append(r)
        for r in raw["activity_attempts"]:
            self.attempts[r["learner_id"]][r["activity_id"]].append(r)
        for r in raw["attendance"]:
            self.attendance[r["learner_id"]].append(r)
        for per_learner in self.attempts.values():
            for tries in per_learner.values():
                tries.sort(key=lambda r: int(r["attempt"]))
        for rows in self.attendance.values():
            rows.sort(key=lambda r: r["date"])

    @staticmethod
    def current_stamp():
        return max((DATA_DIR / (n + ".csv")).stat().st_mtime for n in FILES)


_data = None


def data():
    """Данные перечитываются сами, если CSV изменился (например, сменилась пара)."""
    global _data
    if _data is None or _data.stamp != Data.current_stamp():
        _data = Data()
    return _data


# ---------- активности и пререквизиты ----------

def activity_state(tries):
    """award, blocked (3 Reject и ни одного Award), pending, reject или none."""
    statuses = [t["status"] for t in tries]
    if "Award" in statuses:
        return "award"
    if statuses.count("Reject") >= 3:
        return "blocked"
    if not statuses:
        return "none"
    return "pending" if statuses[-1] == "Pending" else "reject"


def activity_view(d, lid, act):
    tries = d.attempts[lid].get(act["activity_id"], [])
    state = activity_state(tries)
    last = tries[-1] if tries else None
    return {
        "id": act["activity_id"], "title": act["title"], "skill": act["skill"],
        "branch": act["branch"], "state": state,
        "rejects": sum(t["status"] == "Reject" for t in tries),
        "date": last["submitted"] if last else None,
        # Замечание нужно, пока работа не принята
        "feedback": last["wl_feedback"] if last and state in ("reject", "blocked") else "",
    }


def prerequisites(d, lid, skill, level):
    wanted = "Level %d" % int(level)
    items = [activity_view(d, lid, a) for a in d.activities.values()
             if a["skill"] == skill and a["prerequisite_for"] == wanted]
    done = sum(i["state"] == "award" for i in items)
    return {"level": int(level), "items": items, "done": done, "total": len(items),
            "ready": bool(items) and done == len(items)}


# ---------- воркшопы ----------

def workshop_view(d, wid, status=None):
    w = d.workshops[wid]
    room = d.rooms[w["room"]]
    view = {k: w[k] for k in ("workshop_id", "skill", "title", "cycle", "workshop_leader",
                              "room", "days", "time", "start_date", "end_date")}
    view.update(level=int(w["level"]), floor=int(w["floor"]), sessions=int(w["sessions"]),
                svg_id=room["svg_id"])
    if status:
        view["status"] = status
    return view


def sub_with(d, lid, status):
    for s in d.subs[lid]:
        if s["status"] == status:
            return workshop_view(d, s["workshop_id"], status)
    return None


# ---------- посещаемость ----------

def attendance_summary(rows):
    count = {s: sum(r["status"] == s for r in rows)
             for s in ("present", "late", "absent", "excused")}
    came = count["present"] + count["late"]
    counted = came + count["absent"]
    return dict(count, came=came, counted=counted, percent=percent(came, counted))


def attendance(d, lid):
    rows = d.attendance[lid]
    result = attendance_summary(rows)
    came, counted = result["came"], result["counted"]
    months = [dict(attendance_summary([r for r in rows if r["date"].startswith(m)]), month=m)
              for m in sorted({r["date"][:7] for r in rows})]
    need = 0
    while counted and (came + need) * 100 < ATTENDANCE_GUIDE * (counted + need):
        need += 1
    visits = [r["date"] for r in rows if r["status"] in CAME]
    result.update(
        months=months,
        rows=[{"date": r["date"], "mode": r["mode"], "status": r["status"],
               "workshop": d.workshops[r["workshop_id"]]["title"] if r["workshop_id"] else None}
              for r in rows],
        last_visit=visits[-1] if visits else None,
        guide=ATTENDANCE_GUIDE, need_for_guide=need,
        if_come=percent(came + 1, counted + 1), if_miss=percent(came, counted + 1))
    return result


def freeze(d, lid):
    window = [r for r in d.attendance[lid]
              if RISK_FROM.isoformat() <= r["date"] <= RISK_TO.isoformat()]
    came = sum(r["status"] in CAME for r in window)
    frozen = d.learners[lid]["status"] == "Freeze"
    return {"risk": frozen or came == 0, "frozen": frozen, "came": came,
            "planned": len(window), "from": RISK_FROM.isoformat(), "to": RISK_TO.isoformat()}


# ---------- расписание ----------

def place(d, room):
    r = d.rooms[room]
    return {"room": room, "floor": int(r["floor"]), "svg_id": r["svg_id"]}


def schedule(d, lid):
    """Прошлые занятия берутся из attendance.csv, будущие считаются из пары и записей."""
    learner = d.learners[lid]
    out = []
    for r in d.attendance[lid]:
        w = d.workshops.get(r["workshop_id"])
        out.append({"date": r["date"], "status": r["status"], "past": True,
                    "kind": {"Workshop": "workshop", "Self-learning": "self"}.get(r["mode"], "onboarding"),
                    "time": w["time"] if w else learner["pair_time"],
                    "title": w["title"] if w else None,
                    "place": place(d, w["room"]) if w else
                             (place(d, "SL") if r["mode"] == "Self-learning" else None)})
    active = [d.workshops[s["workshop_id"]] for s in d.subs[lid]
              if s["status"] in ("Ongoing", "Subscribed")]
    last_day = max(parse_date(w["end_date"]) for w in d.workshops.values())
    cycles = {(w["start_date"], w["end_date"]) for w in d.workshops.values()}
    pair_days = learner["pair_days"].split(", ")
    day = TODAY
    while day <= last_day:
        iso, name = day.isoformat(), DAY_NAMES[day.weekday()]
        w = next((w for w in active if w["start_date"] <= iso <= w["end_date"]
                  and name in w["days"].split(", ")), None)
        if w or name in pair_days:
            item = {"date": iso, "past": False, "status": None,
                    "time": w["time"] if w else learner["pair_time"],
                    "title": w["title"] if w else None,
                    "between_cycles": not any(a <= iso <= b for a, b in cycles)}
            if w:
                start = parse_date(w["start_date"])
                item.update(kind="workshop", place=place(d, w["room"]),
                            number=sum(DAY_NAMES[(start + dt.timedelta(n)).weekday()] in w["days"].split(", ")
                                       for n in range((day - start).days + 1)),
                            sessions=int(w["sessions"]))
            elif learner["stage"] == "Онбординг":
                item.update(kind="onboarding", place=None)
            else:
                item.update(kind="self", place=place(d, "SL"))
            out.append(item)
        day += dt.timedelta(days=1)
    return out


# ---------- путь по направлениям ----------

def learner_skills(d, lid):
    return [s.strip() for s in d.learners[lid]["skills"].split(";") if s.strip()]


def best_level(d, lid, skill):
    """Самый высокий уровень, который пройден, идёт сейчас или уже выбран."""
    return max([int(d.workshops[s["workshop_id"]]["level"]) for s in d.subs[lid]
                if d.workshops[s["workshop_id"]]["skill"] == skill
                and s["status"] in ("Complete", "Ongoing", "Subscribed")] or [0])


def open_workshops(d, lid):
    """Воркшопы следующего цикла в направлениях ученика, к которым всё сдано."""
    if sub_with(d, lid, "Subscribed"):
        return []
    me = d.learners[lid]
    return [dict(workshop_view(d, w["workshop_id"]),
                 fits_pair=(w["days"], w["time"]) == (me["pair_days"], me["pair_time"]))
            for w in d.workshops.values()
            if parse_date(w["start_date"]) > TODAY and w["skill"] in learner_skills(d, lid)
            and int(w["level"]) > best_level(d, lid, w["skill"])
            and prerequisites(d, lid, w["skill"], w["level"])["ready"]]


def january(d, lid):
    """Все воркшопы следующего цикла в направлениях ученика: что уже сдано к ним и что осталось."""
    me, out = d.learners[lid], []
    taken = {s["workshop_id"]: s["status"] for s in d.subs[lid]}
    for w in d.workshops.values():
        skill, level = w["skill"], int(w["level"])
        passed = max([int(d.workshops[i]["level"]) for i, status in taken.items()
                      if d.workshops[i]["skill"] == skill and status in ("Complete", "Ongoing")] or [0])
        if parse_date(w["start_date"]) <= TODAY or skill not in learner_skills(d, lid) or level <= passed:
            continue
        need = prerequisites(d, lid, skill, level)
        out.append(dict(workshop_view(d, w["workshop_id"]), done=need["done"], total=need["total"], ready=need["ready"],
                        missing=[i["title"] for i in need["items"] if i["state"] != "award"],
                        subscribed=taken.get(w["workshop_id"]) == "Subscribed",
                        fits_pair=(w["days"], w["time"]) == (me["pair_days"], me["pair_time"])))
    return sorted(out, key=lambda w: (not w["subscribed"], not w["ready"], len(w["missing"]), not w["fits_pair"]))


def path(d, lid):
    out = []
    for skill in learner_skills(d, lid):
        extra = [activity_view(d, lid, a) for a in d.activities.values()
                 if a["skill"] == skill and not a["prerequisite_for"]]
        out.append({"skill": skill,
                    "levels": [prerequisites(d, lid, skill, n) for n in (1, 2)],
                    "extra": extra,
                    "workshops": [workshop_view(d, s["workshop_id"], s["status"]) for s in d.subs[lid]
                                  if d.workshops[s["workshop_id"]]["skill"] == skill]})
    return out


def orientation(d, lid):
    """Онбординг: в каких из 11 направлений ученик уже сдал Orientation."""
    out = []
    for skill in d.skills:
        items = [activity_view(d, lid, a) for a in d.activities.values()
                 if a["skill"] == skill and a["branch"] == "Orientation"]
        out.append({"skill": skill, "items": items,
                    "done": any(i["state"] == "award" for i in items)})
    return out


def next_steps(d, lid):
    """Что делать дальше, от самого срочного. Текст собирает интерфейс (два языка)."""
    learner, risk, steps = d.learners[lid], freeze(d, lid), []
    coach = learner["learning_coach"]
    if risk["frozen"]:
        steps.append({"code": "frozen", "coach": coach})
    elif risk["risk"]:
        steps.append({"code": "risk", "coach": coach})
    mine = set(learner_skills(d, lid))
    target = sub_with(d, lid, "Subscribed")
    seen = set()
    groups = []
    if target:
        need = prerequisites(d, lid, target["skill"], target["level"])
        groups.append(need["items"])
        if need["ready"]:
            steps.append({"code": "ready", "title": target["title"], "date": target["start_date"]})
    groups.append([activity_view(d, lid, a) for a in d.activities.values()
                   if a["skill"] in mine and d.attempts[lid].get(a["activity_id"])])
    for number, group in enumerate(groups):
        for state in ("blocked", "reject", "pending", "none"):
            for a in group:
                if a["state"] == state and a["id"] not in seen:
                    seen.add(a["id"])
                    step = {"code": state, "activity": a, "coach": coach}
                    if target and number == 0:
                        step.update(title=target["title"], date=target["start_date"])
                    steps.append(step)
    for w in open_workshops(d, lid):
        steps.append({"code": "can_enroll", "title": w["title"], "date": w["start_date"], "coach": coach,
                      "fits_pair": w["fits_pair"], "days": w["days"], "time": w["time"]})
    if learner["stage"] == "Онбординг":
        left = next((o for o in orientation(d, lid) if not o["done"]), None)
        if left:
            steps.append({"code": "orientation", "skill": left["skill"], "activity": left["items"][0]})
    elif not target and not any(s["code"] in ("can_enroll", "none") for s in steps):
        gaps = [prerequisites(d, lid, s, best_level(d, lid, s) + 1)
                for s in learner_skills(d, lid) if best_level(d, lid, s) < 2]
        gaps = [g for g in gaps if any(i["state"] == "none" for i in g["items"])]
        if gaps:
            nearest = min(gaps, key=lambda g: g["total"] - g["done"])
            steps.append({"code": "none", "coach": coach,
                          "activity": next(i for i in nearest["items"] if i["state"] == "none")})
    order = {"frozen": 0, "risk": 1, "blocked": 2, "reject": 3, "none": 4, "can_enroll": 5,
             "orientation": 5, "ready": 6, "pending": 7}
    return sorted(steps, key=lambda s: (order[s["code"]], "date" not in s))


# ---------- готовые наборы для экранов ----------

def learner_bundle(d, lid):
    me = d.learners[lid]
    subs = [workshop_view(d, s["workshop_id"], s["status"]) for s in d.subs[lid]]
    plan = schedule(d, lid)
    following = sub_with(d, lid, "Subscribed")
    return {
        "today": TODAY.isoformat(),
        "profile": {"first_name": me["first_name"], "last_name": me["last_name"],
                    "age": int(me["age"]), "stage": me["stage"], "status": me["status"],
                    "coach": me["learning_coach"], "skills": learner_skills(d, lid),
                    "pair_days": me["pair_days"], "pair_time": me["pair_time"],
                    "joined": me["joined_date"], "coach_since": me["coach_assigned_date"]},
        "current": sub_with(d, lid, "Ongoing"),
        "next": following,
        "next_prereqs": prerequisites(d, lid, following["skill"], following["level"]) if following else None,
        "workshops": sorted(subs, key=lambda w: w["start_date"]),
        "completed": sum(w["status"] == "Complete" for w in subs),
        "attendance": attendance(d, lid),
        "freeze": freeze(d, lid),
        "schedule": plan,
        "next_class": next((s for s in plan if not s["past"]), None),
        "path": path(d, lid),
        "orientation": orientation(d, lid) if me["stage"] == "Онбординг" else None,
        "january": january(d, lid),
        "upcoming": [workshop_view(d, w) for w in d.workshops if parse_date(d.workshops[w]["start_date"]) > TODAY],
        "steps": next_steps(d, lid),
    }


SECTIONS = ("attendance", "workshops", "activities", "schedule")


def parent_view(d, lid, sections):
    """Только разделы, которые разрешил ученик. Без друзей, ID, логина и замечаний.

    Статус аккаунта (Active или Freeze) говорит о посещаемости, поэтому открывается вместе с ней.
    """
    full = learner_bundle(d, lid)
    week = WEEK_FROM.isoformat(), RISK_TO.isoformat()
    p = full["profile"]
    out = {"today": full["today"], "first_name": p["first_name"], "last_name": p["last_name"],
           "stage": p["stage"], "skills": p["skills"],
           "sections": [s for s in SECTIONS if s in sections],
           "week": {"from": week[0], "to": week[1]}}
    if "attendance" in sections:
        out["attendance"] = full["attendance"]
        out["freeze"] = full["freeze"]
        out["status"] = p["status"]
        in_week = [r for r in d.attendance[lid] if week[0] <= r["date"] <= week[1]]
        out["week"]["attendance"] = attendance_summary(in_week)
    if "workshops" in sections:
        out["workshops"] = full["workshops"]
        out["completed"] = full["completed"]
        out["current"], out["next"] = full["current"], full["next"]
    if "activities" in sections:
        def short(items):
            return [{"title": i["title"], "state": i["state"]} for i in items]
        out["path"] = [{"skill": s["skill"],
                        "levels": [{"level": n["level"], "done": n["done"], "total": n["total"],
                                    "items": short(n["items"])} for n in s["levels"]]}
                       for s in full["path"]]
        if full["orientation"]:
            out["orientation"] = [{"skill": o["skill"], "done": o["done"]} for o in full["orientation"]]
        out["week"]["awards"] = [
            {"title": d.activities[aid]["title"], "skill": d.activities[aid]["skill"]}
            for aid, tries in d.attempts[lid].items()
            if any(t["status"] == "Award" and week[0] <= t["submitted"] <= week[1] for t in tries)]
    if "schedule" in sections:
        out["coach"], out["pair_days"], out["pair_time"] = p["coach"], p["pair_days"], p["pair_time"]
        out["schedule"] = [s for s in full["schedule"] if not s["past"]][:6]
        if "attendance" not in sections:                 # не выдаём отметки через расписание
            out["schedule"] = [dict(s, status=None) for s in out["schedule"]]
    return out


def center_view(d):
    """Сводка для центра: кому помочь в первую очередь."""
    rows = []
    for lid, me in d.learners.items():
        att, risk = attendance_summary(d.attendance[lid]), freeze(d, lid)
        following = sub_with(d, lid, "Subscribed")
        need = prerequisites(d, lid, following["skill"], following["level"]) if following else None
        views = [activity_view(d, lid, d.activities[a]) for a in d.attempts[lid]]
        rows.append({
            "name": me["first_name"] + " " + me["last_name"], "coach": me["learning_coach"],
            "stage": me["stage"], "status": me["status"], "percent": att["percent"],
            "risk": risk["risk"], "frozen": risk["frozen"],
            "blocked": [v["title"] for v in views if v["state"] == "blocked"],
            "pending": [v["title"] for v in views if v["state"] == "pending"],
            "next": following["title"] if following else None,
            "missing": [i["title"] for i in need["items"] if i["state"] != "award"] if need else [],
            "days": me["pair_days"], "time": me["pair_time"]})
    return {"today": TODAY.isoformat(), "learners": rows, "messages": d.messages,
            "coaches": sorted({r["coach"] for r in rows})}
