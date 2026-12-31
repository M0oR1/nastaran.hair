"""Working hours for the salon, shared by customer and staff booking flows."""

import json
from datetime import date, datetime, timedelta
from itertools import groupby

import jdatetime
from flask import g


# Weekday numbers follow datetime.date.weekday, displayed Saturday first.
WEEKDAYS = {
    5: "شنبه", 6: "یکشنبه", 0: "دوشنبه", 1: "سه‌شنبه",
    2: "چهارشنبه", 3: "پنجشنبه", 4: "جمعه",
}
DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
SLOT_STEP = 30


def init_schedule(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS schedule (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            revision INTEGER NOT NULL,
            body TEXT NOT NULL
        )
    """)


def _legacy_schedule():
    start, end = int(g.t["start"]) * 60, int(g.t["end"]) * 60
    closed = {int(n) for n in g.t["closed"].split(",") if n.strip()}
    week = {str(n): [] if n in closed else [[start, end]] for n in WEEKDAYS}
    special = {iso.strip(): [] for iso in g.t["holidays"].split(",") if iso.strip()}
    display = g.t.get("hours", "").strip()
    if display == "شنبه تا پنجشنبه، ۱۰ تا ۱۹":
        display = ""
    return {"week": week, "special": special, "display": display}


def _schedule():
    if "schedule_data" not in g:
        row = g.db.execute("SELECT revision, body FROM schedule WHERE id=1").fetchone()
        g.schedule_revision = row[0] if row else 0
        g.schedule_data = json.loads(row[1]) if row else _legacy_schedule()
    return g.schedule_data


def working_intervals(day):
    """Return today's working intervals in local minutes, excluding the break."""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if isinstance(day, datetime):
        day = day.date()
    data = _schedule()
    return data["special"].get(day.isoformat(), data["week"][str(day.weekday())])


def slots(day, duration, exclude_code=None):
    """Available starts fitting the whole service, ignoring the booking being moved."""
    if day < g.now.date() or duration <= 0:
        return []
    windows = working_intervals(day)
    if not windows:
        return []
    busy = g.db.execute("""
        SELECT start, start + duration FROM bookings
        WHERE day=? AND status!='cancelled' AND (? IS NULL OR code!=?)
    """, (day.isoformat(), exclude_code, exclude_code)).fetchall()
    cutoff = g.now.hour * 60 + g.now.minute if day == g.now.date() else -1
    return [
        minute
        for start, stop in windows
        for minute in range(start, stop - duration + 1, SLOT_STEP)
        if minute > cutoff and all(minute + duration <= a or b <= minute for a, b in busy)
    ]


def _clock(minute):
    return f"{minute // 60:02}:{minute % 60:02}".translate(DIGITS)


def _describe(windows):
    return " و ".join(f"{_clock(a)} تا {_clock(b)}" for a, b in windows) or "تعطیل"


def day_hours(day):
    return _describe(working_intervals(day))


def _weekly_summary(week):
    lines = []
    for windows, indices in groupby(WEEKDAYS, lambda n: week[str(n)]):
        if not windows:
            continue
        days = list(indices)
        label = WEEKDAYS[days[0]]
        if len(days) > 1:
            label += " تا " + WEEKDAYS[days[-1]]
        lines.append(f"{label}، {_describe(windows)}")
    return " • ".join(lines) or "روزهای کاری را در بخش رزرو بررسی کنید."


def public_hours():
    schedule = _schedule()
    return schedule["display"] or _weekly_summary(schedule["week"])


def _jalali(day):
    local = jdatetime.date.fromgregorian(date=day)
    return f"{local.year:04}/{local.month:02}/{local.day:02}"


def _from_jalali(value):
    try:
        year, month, day = map(int, value.strip().split("/"))
        return jdatetime.date(year, month, day).togregorian()
    except (ValueError, OverflowError):
        raise ValueError("تاریخ شمسی را از تقویم انتخاب کنید.") from None


def _conflicts():
    today = g.now.date()
    now = g.now.hour * 60 + g.now.minute
    upcoming = g.db.execute("""
        SELECT day, start, duration, customer, code FROM bookings
        WHERE status!='cancelled' AND (day>? OR (day=? AND start+duration>?))
        ORDER BY day, start
    """, (today.isoformat(), today.isoformat(), now))
    return [
        {"day": day, "time": _clock(start), "customer": customer, "code": code}
        for day, start, duration, customer, code in upcoming
        if not any(a <= start and start + duration <= b for a, b in working_intervals(day))
    ]


def schedule_context():
    data = _schedule()
    today = g.now.date()
    week = [
        {"name": name, "key": f"wd{n}", "windows": data["week"][str(n)],
         "hours": _describe(data["week"][str(n)]), "today": n == today.weekday()}
        for n, name in WEEKDAYS.items()
    ]
    special = [
        {"iso": iso, "jalali": _jalali(date.fromisoformat(iso)),
         "windows": windows, "hours": _describe(windows)}
        for iso, windows in sorted(data["special"].items()) if iso >= today.isoformat()
    ]
    return {"schedule": {
        "week": week, "special": special, "today": _jalali(today),
        "today_hours": day_hours(today), "display": data["display"],
        "example": _weekly_summary(data["week"]), "revision": g.schedule_revision,
        "conflicts": _conflicts(),
    }}


def _read_windows(form, key, label):
    if key + "_open" not in form:
        return []

    def minute(field):
        try:
            value = int(form.get(key + "_" + field, ""))
        except ValueError:
            raise ValueError(f"ساعت {label} را وارد کنید.") from None
        if not 0 <= value <= 1440 or value % 15:
            raise ValueError(f"ساعت {label} معتبر نیست.")
        return value

    start, end = minute("start"), minute("end")
    if start >= end:
        raise ValueError(f"برای {label}، ساعت پایان باید بعد از ساعت شروع باشد.")
    if key + "_break" not in form:
        return [[start, end]]
    pause, resume = minute("pause"), minute("resume")
    if not start < pause < resume < end:
        raise ValueError(f"برای {label}، شروع و پایان استراحت را بین ساعت‌های کاری بگذارید.")
    return [[start, pause], [resume, end]]


def _update_special(form, data):
    start = _from_jalali(form.get("date_from", ""))
    end = _from_jalali(form.get("date_until") or form.get("date_from", ""))
    if start < g.now.date() or end < start:
        raise ValueError("شروع بازه باید از امروز به بعد و قبل از پایان آن باشد.")
    if (end - start).days > 365:
        raise ValueError("بازه را حداکثر برای یک سال انتخاب کنید.")
    windows = _read_windows(form, "special", "این تاریخ")
    original = form.get("original", "")
    dates = [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]
    if any(day in data["special"] and day != original for day in dates):
        raise ValueError("برای یکی از این روزها برنامه ویژه دارید. ابتدا همان برنامه را ویرایش کنید.")
    if original:
        if original not in data["special"]:
            raise ValueError("این برنامه تغییر کرده است. صفحه را تازه کنید.")
        del data["special"][original]
    for day in dates:
        data["special"][day] = windows


def save_schedule(form):
    """Validate and stage the change in the caller's existing write transaction."""
    data = _schedule()
    if form.get("schedule_revision") != str(g.schedule_revision):
        raise ValueError("برنامه تغییر کرده است. صفحه را تازه کنید و دوباره تلاش کنید.")
    mode = form.get("mode")
    if mode == "weekly":
        data["week"] = {
            str(n): _read_windows(form, f"wd{n}", label) for n, label in WEEKDAYS.items()
        }
        data["display"] = form.get("hours_display", "").strip()[:500]
        message = "برنامه هفتگی ذخیره شد."
    elif mode == "special":
        _update_special(form, data)
        message = "برنامه ویژه ثبت شد."
    elif mode == "remove" and form.get("original") in data["special"]:
        del data["special"][form["original"]]
        message = "برنامه هفتگی برای این روز فعال شد."
    else:
        raise ValueError("برنامه را دوباره بررسی کنید.")
    g.schedule_revision += 1
    g.db.execute("""
        INSERT INTO schedule(id, revision, body) VALUES(1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET revision=excluded.revision, bod