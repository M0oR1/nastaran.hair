"""Appointment calendar and customer records for the salon manager."""
from datetime import date, timedelta
import re
import secrets

import jdatetime
from flask import abort, flash, g, redirect, request, session, url_for

from schedule import slots, day_hours

STATUSES = {
    "pending": "در انتظار تأیید",
    "confirmed": "تأیید شده",
    "done": "انجام شده",
    "cancelled": "لغو شده",
}
PERSIAN = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
ENGLISH = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def init_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS customers(
        id INTEGER PRIMARY KEY, mobile TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1)""")
    fields = {column[1] for column in db.execute("PRAGMA table_info(bookings)")}
    if "revision" not in fields:
        db.execute("ALTER TABLE bookings ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
    db.execute("CREATE INDEX IF NOT EXISTS appointment_day ON bookings(day,start)")
    db.execute("CREATE INDEX IF NOT EXISTS appointment_phone ON bookings(mobile)")
    db.execute("""INSERT OR IGNORE INTO customers(mobile,name)
                  SELECT mobile,customer FROM bookings ORDER BY day DESC,start DESC""")


def fa(value):
    return str(value).translate(PERSIAN)


def solar(day):
    if isinstance(day, str):
        day = date.fromisoformat(day)
    return jdatetime.date.fromgregorian(date=day)


def date_label(day):
    d = solar(day)
    return fa(f"{d.j_weekdays_fa[d.weekday()]} {d.day} {d.j_months_fa[d.month-1]} {d.year}")


def jalali(day):
    return solar(day).strftime("%Y/%m/%d")


def parse_date(text):
    try:
        parts = text.translate(ENGLISH).replace("-", "/").split("/")
        year, month, day = map(int, parts)
        if not 1200 <= year <= 1600:
            raise ValueError
        return jdatetime.date(year, month, day).togregorian()
    except (TypeError, ValueError, OverflowError):
        raise ValueError("تاریخ شمسی را بررسی کنید.") from None


def normalize_mobile(text):
    digits = re.sub(r"[\s()-]", "", text.translate(ENGLISH))
    return re.sub(r"^(\+98|0098)", "0", digits)


def contact_fields(form):
    name = form.get("customer", "").strip()
    mobile = normalize_mobile(form.get("mobile", ""))
    if not name or len(name) > 100 or not re.fullmatch("09[0-9]{9}", mobile):
        raise ValueError("نام و شماره موبایل ۱۱ رقمی مشتری را وارد کنید.")
    return name, mobile


def add_booking(day, start, duration, service, price, name, mobile, note, status):
    code = secrets.token_hex(4).upper()
    g.db.execute("INSERT OR IGNORE INTO customers(name,mobile) VALUES(?,?)", (name, mobile))
    g.db.execute("""INSERT INTO bookings(code,day,start,duration,service,price,customer,mobile,note,status)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                 (code, day, start, duration, service, price, name, mobile, note[:500], status))
    return code


def get_booking(code):
    row = g.db.execute("SELECT * FROM bookings WHERE code=?", (code,)).fetchone()
    if not row:
        abort(404)
    return row


def get_customer(customer_id):
    row = g.db.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
    if not row:
        abort(404)
    return row


def _check_revision(row):
    if row["revision"] != request.form.get("revision", type=int):
        raise ValueError("اطلاعات در دستگاه دیگری تغییر کرده است. لطفاً دوباره بررسی کنید.")


def change_status():
    row = get_booking(request.form["code"])
    _check_revision(row)
    status = request.form["status"]
    if row["status"] not in ("pending", "confirmed") or status not in ("confirmed", "done", "cancelled"):
        raise ValueError("تغییر وضعیت این نوبت ممکن نیست.")
    g.db.execute("UPDATE bookings SET status=?,revision=revision+1 WHERE code=?", (status, row["code"]))
    flash("وضعیت نوبت تغییر کرد.")
    return redirect(request.full_path)


def save_customer():
    f = request.form
    name, mobile = contact_fields(f)
    customer_id = f.get("id", type=int)
    existing = g.db.execute("SELECT id FROM customers WHERE mobile=?", (mobile,)).fetchone()
    if existing and existing["id"] != customer_id:
        raise ValueError("این شماره در فهرست مشتریان ثبت شده است.")
    notes = f["notes"].strip()[:2000]
    if customer_id:
        old = get_customer(customer_id)
        _check_revision(old)
        g.db.execute("""UPDATE customers SET name=?,mobile=?,notes=?,revision=revision+1 WHERE id=?""",
                     (name, mobile, notes, customer_id))
        if old["mobile"] != mobile or old["name"] != name:
            g.db.execute("""UPDATE bookings SET mobile=?,customer=?,revision=revision+1 WHERE mobile=?""",
                         (mobile, name, old["mobile"]))
    else:
        customer_id = g.db.execute("INSERT INTO customers(name,mobile,notes) VALUES(?,?,?)",
                                   (name, mobile, notes)).lastrowid
    flash("پرونده مشتری ذخیره شد.")
    return redirect(url_for("admin", section="customers", client=customer_id))


def _available(day, duration, old):
    if duration < 1 or duration > 1440:
        return []
    choices = slots(day, duration, exclude_code=old["code"] if old else None)
    if old and day.isoformat() == old["day"] and duration == old["duration"]:
        # Allow note/price edits on an existing appointment even after a schedule change.
        choices = sorted(set(choices) | {old["start"]})
    return choices


def save_booking():
    f = request.form
    old = get_booking(f["code"]) if f.get("code") else None
    if old:
        _check_revision(old)
        if old["status"] not in ("pending", "confirmed"):
            raise ValueError("این نوبت دیگر قابل ویرایش نیست.")
    if f.get("version", type=int) != g.version:
        raise ValueError("اطلاعات سایت به‌روز شده است. خدمت و زمان را دوباره بررسی کنید.")
    day = parse_date(f.get("date", ""))
    duration = f.get("duration", type=int)
    price = f.get("price", type=int)
    start = f.get("start", type=int)
    index = f.get("service", -1, type=int)
    if index == -1 and old:
        service = old["service"]
    elif 0 <= index < len(g.site["services"]):
        service = g.site["services"][index]["name"]
    else:
        raise ValueError("خدمت مورد نظر را انتخاب کنید.")
    if not duration or price is None or not 0 <= price < 10**12:
        raise ValueError("مدت و قیمت خدمت را بررسی کنید.")
    if start not in _available(day, duration, old):
        raise ValueError("این ساعت در دسترس نیست. ساعت دیگری انتخاب کنید.")
    note = f.get("note", "").strip()[:500]
    if old:
        g.db.execute("""UPDATE bookings SET day=?,start=?,duration=?,price=?,service=?,note=?,
                        revision=revision+1 WHERE code=?""",
                     (day.isoformat(), start, duration, price, service, note, old["code"]))
    else:
        name, mobile = contact_fields(f)
        add_booking(day.isoformat(), start, duration, service, price, name, mobile, note, "confirmed")
    flash("نوبت ذخیره شد.")
    return redirect(url_for("admin", day=day.isoformat()))


def register(app):
    app.add_template_filter(fa, "fa")
    app.add_template_filter(date_label, "date_label")
    app.add_template_filter(jalali, "jalali")

    @app.get("/admin/availability")
    def availability():
        if not session.get("admin"):
            abort(403)
        args = request.args
        old = get_booking(args["code"]) if args.get("code") else None
        try:
            day = parse_date(args.get("date", ""))
        except ValueError:
            return {"error": "تاریخ شمسی معتبر وارد کنید."}, 400
        duration = args.get("duration", 0, type=int)
        if args.get("next"):
            day = g.now.date()
            for offset in range(90):
                candidate = day + timedelta(days=offset)
                if slots(candidate, duration, exclude_code=old["code"] if old else None):
                    day = candidate
                    break
            else:
                return {"error": "تا ۹۰ روز آینده زمان آزادی برای این خدمت نیست."}, 400
        return {"slots": _available(day, duration, old), "jalali": jalali(day),
                "hours": day_hours(day), "date": date_label(day)}

    @app.get("/admin/calendar")
    def calendar():
        if not session.get("admin"):
            abort(403)
        year = request.args.get("year", type=int)
        month = request.args.get("month", type=int)
        if not year or not month or not 1200 <= year <= 1600 or not 1 <= month <= 12:
            abort(400)
        first = jdatetime.date(year, month, 1)
        end = jdatetime.date(year + month // 12, month % 12 + 1, 1)
        marked = []
        if request.args.get("marks"):
            rows = g.db.execute("""SELECT DISTINCT day FROM bookings WHERE day>=? AND day<?
                                  AND status!='cancelled'""",
                                (first.togregorian().isoformat(), end.togregorian().isoformat()))
            marked = [solar(r["day"]).day for r in rows]
        return {"offset": first.weekday(), "days": (end-first).days, "marked": marked,
                "title": fa(f"{first.j_months_fa[month-1]} {year}")}


BOOKING_QUERY = """
    SELECT b.*, c.id client_id, c.name profile_name, coalesce(p.paid,0) paid
    FROM bookings b LEFT JOIN customers c ON c.mobile=b.mobile
    LEFT JOIN (SELECT booking_code, sum(amount) paid FROM ledger
               WHERE voided_at IS NULL AND booking_code IS NOT NULL GROUP BY booking_code) p
    ON p.booking_code=b.code
"""


def customer_context():
    cid = request.args.get("client", type=int)
    if cid:
        client = get_customer(cid)
        visits = g.db.execute(BOOKING_QUERY + " WHERE c.id=? ORDER BY day DESC,start DESC", (cid,)).fetchall()
        return dict(client=client, visits=visits, paid=sum(v["paid"] for v in visits),
                    completed=sum(v["status"] == "done" for v in visits))
    clients = g.db.execute("""
        SELECT c.*, count(CASE WHEN b.status='done' THEN 1 END) completed,
               max(CASE WHEN b.status='done' THEN day END) last_visit,
               min(CASE WHEN b.status IN ('confirmed','pending') AND day>=? THEN day END) upcoming
        FROM customers c LEFT JOIN bookings b ON b.mobile=c.mobile
        GROUP BY c.id ORDER BY c.id DESC
    """, (g.now.date().isoformat(),)).fetchall()
    return dict(clients=clients)


def form_context():
    old = get_booking(request.args["code"]) if request.args.get("code") else None
    cid = request.args.get("client", type=int)
    client = get_customer(cid) if cid else None
    if old and old["status"] not in ("pending", "confirmed"):
        abort(409)
    if old:
        day = date.fromisoformat(old["day"])
    else:
        day = max(g.now.date(), requested_day())
    return dict(old=old, client=client, day=day, contacts=g.db.execute(
        "SELECT id,name,mobile FROM customers ORDER BY name").fetchall() if not old else [])


def requested_day():
    try:
        if request.args.get("date"):
            return parse_date(request.args["date"])
        chosen = date.fromisoformat(request.args.get("day", ""))
        if 1822 <= chosen.year <= 2221:
            return chosen
        return g.now.date()
    except ValueError:
        return g.now.date()


def agenda_context():
    today = g.now.date()
    day = requested_day()
    start = day - timedelta(days=solar(day).weekday())
    week = [start + timedelta(days=n) for n in range(7)]
    mode = request.args.get("view", "day")
    query = request.args.get("q","").strip()[:100]
    status = request.args.get("status", "")
    if mode not in ("day", "pending", "upcoming", "all"):
        mode = "day"
    where, params = [], []
    if query:
        mode = "all"
        where.append("(instr(b.customer,?) OR instr(b.mobile,?) OR instr(b.code,?) OR instr(b.service,?))")
        params.extend([query, normalize_mobile(query), query.upper(), query])
    if mode == "day":
        where.append("b.day=?")
        params.append(day.isoformat())
    elif mode == "pending":
        where.append("b.status='pending'")
    elif mode == "upcoming":
        where.append("b.day>=? AND b.status IN ('confirmed','pending')")
        params.append(today.isoformat())
    if status in STATUSES and mode in ("all", "day"):
        where.append("b.status=?")
        params.append(status)
    clause = " WHERE " + " AND ".join(where) if where else ""
    order = " ORDER BY b.day DESC,b.start DESC" if mode == "all" else " ORDER BY b.day,b.start"
    page = max(1,min(100000,request.args.get("page",1,type=int)))
    rows = g.db.execute(BOOKING_QUERY + clause + order + " LIMIT 31 OFFSET ?", params+[(page-1)*30]).fetchall()
    counts = dict(g.db.execute("""SELECT day,count(*) FROM bookings WHERE day BETWEEN ? AND ?
                                AND status!='cancelled' GROUP BY day""",
                               (week[0].isoformat(),week[-1].isoformat())).fetchall())
    totals = g.db.execute("""SELECT count(*) FILTER(WHERE day=? AND status!='cancelled') today,
        count(*) FILTER(WHERE status='pending') pending,
        count(*) FILTER(WHERE day>=? AND status IN ('pending','confirmed')) upcoming
        FROM bookings""", (today.isoformat(),today.isoformat())).fetchone()
    return dict(day