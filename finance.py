"""Cash reports and optional links between ledger entries and appointments."""

import csv
import io
import re
import secrets
from collections import Counter
from datetime import date, timedelta

from flask import Response, flash, g, redirect, request, url_for

from appointments import jalali, parse_date, solar


PERIODS = {
    "today": "امروز", "week": "این هفته", "month": "این ماه",
    "last": "ماه قبل", "all": "همه", "custom": "بازهٔ دلخواه",
}
CATEGORIES = {
    "income": {"service": "خدمات", "sale": "فروش محصول", "other_in": "سایر دریافتی‌ها"},
    "expense": {
        "supplies": "مواد و لوازم", "rent": "اجاره", "payroll": "حقوق و دستمزد",
        "bills": "قبوض", "refund": "بازپرداخت", "other_out": "سایر هزینه‌ها",
    },
}
METHODS = {"card": "کارت‌خوان", "transfer": "انتقال بانکی", "cash": "نقد", "other": "سایر"}
PAID = """
    SELECT booking_code, SUM(amount) AS paid FROM ledger
    WHERE booking_code IS NOT NULL AND voided_at IS NULL
    GROUP BY booking_code
"""


def init_db(db):
    """Expand existing ledgers in place, retaining unclassified past transactions."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    existing = {row[1] for row in db.execute("PRAGMA table_info(ledger)")}
    for column in ("booking_code", "category", "method", "voided_at", "void_reason", "entry_key"):
        if column not in existing:
            db.execute(f"ALTER TABLE ledger ADD COLUMN {column} TEXT")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS unique_entry ON ledger(entry_key)")
    db.execute("CREATE INDEX IF NOT EXISTS ledger_booking ON ledger(booking_code)")
    db.execute("CREATE INDEX IF NOT EXISTS ledger_day ON ledger(day)")


def parse_day(raw):
    try:
        year, month, day = map(int, raw.strip().replace("-", "/").split("/"))
        if 1300 <= year < 1600:
            return parse_date(raw.strip())
        if 1921 <= year < 2221:
            return date(year, month, day)
    except (ValueError, OverflowError):
        pass
    raise ValueError("تاریخ را به شکل ۱۴۰۵/۰۱/۰۱ وارد کنید.")


def report_range():
    today = g.now.date()
    current = solar(today)
    month = today - timedelta(days=current.day - 1)
    period = request.args.get("period", "month")
    if period == "today":
        return period, today, today
    if period == "week":
        return period, today - timedelta(days=(today.weekday() + 2) % 7), today
    if period == "last":
        last = month - timedelta(days=1)
        length = solar(last).day
        return period, month - timedelta(days=length), last
    if period == "all":
        return period, date.min, today
    if period == "custom":
        start = parse_day(request.args.get("since", ""))
        end = parse_day(request.args.get("until", ""))
        if start > end:
            raise ValueError("تاریخ شروع باید پیش از تاریخ پایان یا برابر آن باشد.")
        return period, start, end
    return "month", month, today


def money_url(period, start, end, **kwargs):
    if period == "custom":
        kwargs.update(since=jalali(start), until=jalali(end))
    return url_for("admin", section="money", period=period, **kwargs)


def ledger_rows(start, end):
    return g.db.execute("""
        SELECT l.*, b.service, b.customer FROM ledger l
        LEFT JOIN bookings b ON b.code = l.booking_code
        WHERE l.day BETWEEN ? AND ? ORDER BY l.day DESC, l.id DESC
    """, (start.isoformat(), end.isoformat()))


def category_name(row):
    kind = "income" if row["amount"] > 0 else "expense"
    return CATEGORIES[kind].get(row["category"], "بدون دسته‌بندی")


def report():
    today = g.now.date()
    try:
        period, start, end = report_range()
    except ValueError as exc:
        flash(str(exc))
        period, start, end = "today", today, today

    if not g.db.in_transaction:
        g.db.execute("BEGIN")
    entries = []
    groups = {"income": Counter(), "expense": Counter(), "services": Counter()}
    for row in ledger_rows(start, end):
        category = category_name(row)
        entries.append(dict(row, label=category, method_label=METHODS.get(row["method"], "")))
        if not row["voided_at"]:
            amount = row["amount"]
            kind = "income" if amount > 0 else "expense"
            groups[kind][category] += abs(amount)
            if amount > 0 and row["service"]:
                groups["services"][row["service"]] += amount

    # Payment dates affect the cash report. Service dates determine which visits
    # appear in outstanding estimates, using all receipts including deposits.
    bookings = []
    outstanding = []
    selected = request.args.get("booking")
    for row in g.db.execute(f"""
        SELECT code, day, start, customer, service, price, status, COALESCE(paid, 0) AS paid
        FROM bookings LEFT JOIN ({PAID}) p ON p.booking_code = bookings.code
        WHERE status IN ('pending', 'confirmed', 'done') OR paid > 0
        ORDER BY ABS(julianday(day) - julianday(?)), start
    """, (today.isoformat(),)):
        due = max(0, row["price"] - row["paid"])
        item = dict(row, due=due, solar=jalali(row["day"]))
        bookings.append(item)
        if due and row["status"] == "done" and start.isoformat() <= row["day"] <= end.isoformat():
            outstanding.append(item)

    if selected and not any(b["code"] == selected for b in bookings):
        flash("این نوبت برای پرداخت در دسترس نیست.")
        selected = None

    return dict(
        period=period, periods=PERIODS, today=jalali(today),
        since=jalali(today if start == date.min else start), until=jalali(end),
        entries=entries, bookings=bookings, selected=selected, categories=CATEGORIES,
        methods=METHODS, key=secrets.token_urlsafe(18),
        income=groups["income"].total(), expense=groups["expense"].total(),
        groups=groups, outstanding=outstanding, due=sum(b["due"] for b in outstanding),
        report_url=money_url(period, start, end), export_url=money_url(period, start, end, export="csv"),
    )


def record_payment(form):
    key = form.get("entry_key") or secrets.token_urlsafe(18)
    if len(key) > 64:
        raise ValueError("شناسه تراکنش نامعتبر است.")
    if g.db.execute("SELECT id FROM ledger WHERE entry_key=?", (key,)).fetchone():
        raise ValueError("این تراکنش قبلاً ثبت شده است.")
    raw = re.sub(r"[,٬،\s]", "", form.get("amount", ""))
    if not raw.isdecimal() or len(raw) > 12 or int(raw) == 0:
        raise ValueError("مبلغ را به تومان و با عدد صحیح مثبت وارد کنید.")
    amount = int(raw)
    kind = form.get("kind")
    if kind not in CATEGORIES:
        raise ValueError("نوع تراکنش را مشخص کنید.")
    category = form.get("category") or ("other_in" if kind == "income" else "other_out")
    method = form.get("method", "other")
    if category not in CATEGORIES[kind] or method not in METHODS:
        raise ValueError("دسته یا روش پرداخت را بررسی کنید.")
    day = parse_day(form["payment_day"]) if "payment_day" in form else g.now.date()
    if day > g.now.date():
        raise ValueError("تاریخ پرداخت نمی‌تواند در آینده باشد.")
    code = form.get("booking_code") or None
    description = form.get("description", "").strip()
    if code:
        booking = g.db.execute(f"""
            SELECT service, status, COALESCE(paid, 0) AS paid FROM bookings
            LEFT JOIN ({PAID}) p ON p.booking_code = bookings.code WHERE code=?
        """, (code,)).fetchone()
        if not booking or category not in ("service", "refund"):
            raise ValueError("برای این تراکنش نوبت معتبری انتخاب کنید.")
        if category == "refund" and amount > booking["paid"]:
            raise ValueError("بازپرداخت بیشتر از مبلغ دریافتی نوبت است.")
        if category == "service" and booking["status"] not in ("pending", "confirmed", "done"):
            raise ValueError("امکان ثبت دریافتی برای این نوبت وجود ندارد.")
        description = description or booking["service"]
    if len(description) > 250:
        raise ValueError("شرح تراکنش را به ۲۵۰ حرف محدود کنید.")
    g.db.execute("""
        INSERT INTO ledger (day, description, amount, booking_code, category, method, entry_key)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (day.isoformat(), description or CATEGORIES[kind][category],
          amount if kind == "income" else -amount, code, category, method, key))
    return day


def void_payment(form):
    reason = form.get("reason", "").strip()
    if not 1 <= len(reason) <= 250:
        raise ValueError("علت ابطال را بنویسید.")
    entry = g.db.execute(f"""
        SELECT amount, COALESCE(paid, 0) AS paid, l.booking_code FROM ledger l
        LEFT JOIN ({PAID}) p ON p.booking_code = l.booking_code
        WHERE l.id = ? AND l.voided_at IS NULL
    """, (form.get("id"),)).fetchone()
    if not entry:
        raise ValueError("تراکنش پیدا نشد یا قبلاً باطل شده است.")
    if entry["booking_code"] and entry["amount"] > entry["paid"]:
        raise ValueError("ابتدا بازپرداخت مربوط به این نوبت را اصلاح کنید.")
    g.db.execute("UPDATE ledger SET voided_at=?, void_reason=? WHERE id=?",
                 (g.now.isoformat(), reason, form["id"]))


def submit():
    period, start, end = report_range()
    if request.form["action"] == "money_void":
        void_payment(request.form)
        flash("تراکنش باطل شد و از جمع گزارش کنار رفت.")
    else:
        day = record_payment(request.form)
        if not start <= day <= end:
            period, start, end = "custom", day, day
        flash("تراکنش ثبت شد.")
    return redirect(money_url(period, start, end))


def export_csv():
    try:
        period, start, end = report_range()
    except ValueError as exc:
        flash(str(exc))
        return redirect(url_for("admin", section="money"))
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["تاریخ شمسی", "مبلغ خالص (تومان)", "دسته", "روش پرداخت", "شرح", "کد نوبت", "مشتری", "خدمت"])
    for row in ledger_rows(start, end):
        if row["voided_at"]:
            continue
        fields = [category_name(row), METHODS.get(row["method"], ""), row["description"],
                  row["booking_code"], row["customer"], row["service"]]
        safe = ["'" + value if value and value.lstrip().startswith(("=", "+", "-", "@")) else value
                for value in fields]
        writer.writerow([jalali(row["day"]), row["amount"], 