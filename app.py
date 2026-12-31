import json
import os
import secrets
import sqlite3

import appointments
import finance
import schedule
from media import register_media
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from flask import Flask, request, session, abort, redirect, render_template, flash, g
from PIL import Image, ImageOps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
root = Path(__file__).parent
data = root / os.getenv("SALON_DATA", "instance")
data.mkdir(exist_ok=True)
uploads = root / "static/uploads"
uploads.mkdir(exist_ok=True)
for name in ["secret", "password"]:
    if not (data/name).exists():
        (data/name).write_text(secrets.token_urlsafe(20))
app.config.update(SECRET_KEY=(data/"secret").read_text(), MAX_CONTENT_LENGTH=9000000,
                  SESSION_COOKIE_SAMESITE="Strict", PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
register_media(app, uploads)
appointments.register(app)
password = generate_password_hash((data/"password").read_text().strip())
zone = ZoneInfo("Asia/Tehran")
defaults = dict(brand="Nastaran", studio="H A I R   S T U D I O", title="زیبایی در هر تار مو",
    intro="رنگ، کوتاهی و مراقبت تخصصی مو با نسترن", book="رزرو نوبت", services="خدمات و قیمت‌ها",
    gallery="نمونه‌کارها", contact="تماس با نسترن", address="نشانی سالن به‌زودی اعلام می‌شود",
    phone="", instagram="", hours="شنبه تا پنجشنبه، ۱۰ تا ۱۹", start="10", end="19", closed="4",
    holidays="", hero="portrait.png", logo="logo.svg", notice="اطلاعات و تصاویر آزمایشی", currency="تومان", minutes="دقیقه",
    date="انتخاب روز", time="ساعت‌های آزاد", customer="نام و نام خانوادگی", mobile="شماره همراه",
    submit="ثبت درخواست", thanks="درخواست شما ثبت شد. تأیید نهایی با تماس سالن انجام می‌شود.",
    back="بازگشت", empty="زمان خالی وجود ندارد", error="اطلاعات یا زمان انتخابی معتبر نیست",
    code="کد پیگیری", fromprice="از", note="توضیحات اختیاری",
    moreMedia="نمونه‌کارهای بیشتر", home="خانه", shortContact="تماس", nextStep="ادامه و ثبت مشخصات", changeTime="تغییر زمان")
initial = dict(text=defaults, services=[
    dict(name=n, price=p, duration=d, image=i+".jpg", detail=s)
    for n,p,d,i,s in [("رنگ و بالیاژ",2500000,180,"1","مشاوره رنگ، روشن‌سازی و تونر"),
    ("کوتاهی و استایل",650000,60,"2","طراحی فرم متناسب با چهره"),
    ("احیا و آبرسانی",1200000,90,"0","مراقبت عمیق و براشینگ")]],
    photos=[dict(image=i+".jpg",caption=c) for i,c in zip("132",["مسی طلایی","بالیاژ عسلی","فر طبیعی"])])
def connect():
    db=sqlite3.connect(data/"salon.db",timeout=10)
    db.row_factory=sqlite3.Row
    return db

with connect() as db:
    db.executescript("""
    CREATE TABLE IF NOT EXISTS site(id INTEGER PRIMARY KEY, body TEXT, version INTEGER);
    CREATE TABLE IF NOT EXISTS bookings(code TEXT PRIMARY KEY, day TEXT, start INTEGER, duration INTEGER,
    service TEXT, price INTEGER, customer TEXT, mobile TEXT, note TEXT, status TEXT);
    CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, day TEXT, description TEXT, amount INTEGER);
    """)
    db.execute("INSERT OR IGNORE INTO site VALUES(1,?,1)",(json.dumps(initial),))
    finance.init_db(db)
    appointments.init_db(db)
    schedule.init_schedule(db)
db.close()

@app.before_request
def prepare():
    if request.endpoint == "static":
        return
    g.db=connect()
    g.now=datetime.now(zone)
    session.setdefault("token",secrets.token_urlsafe())
    if request.method=="POST":
        if request.form.get("token")!=session["token"]:
            abort(403)
        g.db.execute("BEGIN IMMEDIATE")
    body,g.version=g.db.execute("SELECT body,version FROM site").fetchone()
    g.site=json.loads(body)
    g.t=g.site["text"]
    if g.t.get("hero") == "3.jpg":
        g.t["hero"] = defaults["hero"]
    for key, value in defaults.items():
        g.t.setdefault(key, value)

@app.teardown_request
def close(error):
    if "db" in g:
        g.db.close()

@app.after_request
def headers(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["X-Content-Type-Options"]="nosniff"
    return response

@app.template_filter()
def clock(m):
    return f"{m//60:02}:{m%60:02}"

@app.route("/",methods=["GET","POST"])
def home():
    services=g.site["services"]
    index=request.values.get("service",-1,type=int)
    service=services[index] if 0<=index<len(services) else None
    days={}
    if service:
        for i in range(31):
            day=g.now.date()+timedelta(days=i)
            times=schedule.slots(day,service["duration"])
            if times:
                days[day.isoformat()]=times
    selected=request.values.get("day",next(iter(days),""))
    if selected not in days and request.method == "GET":
        selected = next(iter(days), "")
    if request.method=="POST":
        f=request.form
        m=f.get("slot",type=int)
        try:
            name, phone = appointments.contact_fields(f)
            if m not in days.get(selected, []) or f.get("version", type=int) != g.version:
                raise ValueError
        except ValueError:
            flash(g.t["error"])
            return redirect(f"/?service={index}")
        code = appointments.add_booking(selected, m, service["duration"], service["name"],
                                        service["price"], name, phone, f.get("note", ""), "pending")
        g.db.commit()
        session["receipt"]=code
        return redirect("/?success=1")
    receipt = None
    if request.args.get("success") and session.get("receipt"):
        receipt = g.db.execute(
            "SELECT service,day,start FROM bookings WHERE code=?", (session["receipt"],)
        ).fetchone()
    return render_template("site.html", t=g.t, site=g.site, s=service, index=index,
                           days=days, day=selected, receipt=receipt, public_hours=schedule.public_hours())

def picture(key,old):
    file=request.files.get(key)
    if not file or not file.filename:
        return old
    image=Image.open(file.stream)
    if image.width*image.height>25000000:
        raise ValueError
    image=ImageOps.exif_transpose(image)
    image.thumbnail((1600,1600))
    filename=secrets.token_hex(16)+".webp"
    has_alpha=image.mode in ("RGBA","LA") or (image.mode=="P" and "transparency" in image.info)
    image.convert("RGBA" if has_alpha else "RGB").save(uploads/filename,quality=87)
    return "uploads/"+filename

def edit(form):
    if form.get("version", type=int) != g.version:
        raise ValueError("محتوای سایت تغییر کرده است. تغییرات را دوباره بررسی کنید.")
    for key in g.t:
        if key not in {"hero", "start", "end", "closed", "holidays", "hours"} and key in form:
            g.t[key] = form[key].strip()
    services = []
    for index, old in enumerate(g.site["services"] + [{}]):
        key = f"services{index}"
        if key + "delete" in form:
            continue
        name = form[key+"name"].strip()
        if not name and not old:
            continue
        price = form.get(key+"price", type=int)
        duration = form.get(key+"duration", type=int)
        if not name or not duration or not 0 < duration <= 1440 or price is None or not 0 <= price < 10**12:
            raise ValueError("نام، قیمت و مدت خدمت را بررسی کنید.")
        services.append((key, dict(name=name, price=price, duration=duration,
                                   detail=form[key+"detail"].strip(), image=old.get("image"))))
    logo_file=request.files.get("logo")
    if "logo_delete" in form and (not logo_file or not logo_file.filename):
        g.t["logo"]=""
    else:
        g.t["logo"]=picture("logo",g.t.get("logo", ""))
    g.t["hero"] = picture("hero", g.t["hero"])
    for key, service in services:
        service["image"] = picture(key, service["image"] or g.t["hero"])
    g.site["services"] = [service for key, service in services]
    g.db.execute("UPDATE site SET body=?, version=version+1 WHERE id=1", (json.dumps(g.site),))


def admin_action():
    form = request.form
    action = form["action"]
    if action == "login":
        if check_password_hash(password, form["password"]):
            session.permanent = True
            session["admin"] = True
        else:
            flash("رمز نادرست است")
        return redirect(request.full_path)
    if not session.get("admin"):
        abort(403)
    if action == "logout":
        session.clear()
        return redirect("/admin")
    if action in ("money", "money_void"):
        return finance.submit()
    if action == "edit":
        edit(form)
        flash("تغییرات سایت ذخیره شد.")
    elif action == "schedule":
        flash(schedule.save_schedule(form))
    elif action == "status":
        return appointments.change_status()
    elif action == "appointment":
        return appointments.save_booking()
    elif action == "customer":
        return appointments.save_customer()
    else:
        abort(400)
    return redirect(request.full_path)


@app.route("/admin", methods=["GET", "POST"])
def admin():
    if request.method == "POST":
        try:
            response = admin_action()
            g.db.commit()
            return response
        except (ValueError, OSError, Image.DecompressionBombError) as error:
            g.db.rollback()
            flash(str(error) if isinstance(error, ValueError) else "تصویر قابل خواندن نیست.")
            return redirect(request.full_path)
    if not session.get("admin"):
        return render_template("admin.html")
    section = request.args.get("section", "appointments")
    if section == "appointments" and request.args.get("section") is None and not any(
            key in request.args for key in ("view", "day")):
        section = "dashboard"
    if section == "money" and request.args.get("export") == "csv":
        return finance.export_csv()
    contexts = {
        "dashboard": dashboard_context,
        "appointments": appointments.agenda_context,
        "booking": appointments.form_context,
        "customers": appointments.customer_context,
        "schedule": schedule.schedule_context,
        "money": lambda: {"finance": finance.report()},
        "edit": dict,
        "media": dict,
    }
    if section not in contexts:
        return redirect("/admin")
    return render_template("admin.html", site=g.site, section=section, statuses=appointments.STATUSES,
                           today=g.now.date(), **contexts[section]())


def dashboard_context():
    """Compact salon overview for the management landing page."""
    today = g.now.date()
    day = today.isoformat()
    totals = g.db.execute("""SELECT
        count(*) FILTER(WHERE day=? AND status!='cancelled') today,
        count(*) FILTER(WHERE day=? AND status='pending') pending,
        count(*) FILTER(WHERE day>=? AND status IN ('pending','confirmed')) upcoming
        FROM bookings""", (day, day, day)).fetchone()
    clients = g.db.execute("SELECT count(*) FROM customers").fetchone()[0]
    visits = g.db.execute("""SELECT code,day,start,duration,service,price,customer,mobile,note,status
        FROM bookings WHERE day>=? AND status IN ('pending','confirmed')
        ORDER BY day,start LIMIT 5""", (day,)).fetchall()
    pending = g.db.execute("""SELECT code,day,start,duration,service,price,customer,mobile,note,status
        FROM bookings WHERE status='pending' ORDER BY day,start LIMIT 3""").fetchall()
    cash = g.db.execute("""SELECT
        COALESCE(SUM(CASE WHEN amount>0 THEN amount ELSE 0 END),0) income,
        COALESCE(SUM(CASE WHEN amount<0 THEN -amount ELSE 0 END),0) expense
        FROM ledger WHERE day>=? AND day<=? AND voided_at IS NULL""",
        (appointments.parse_date(f"{appointments.solar(today).year}/{appointments.solar(today).month:02d}/01").isoformat(), day)).fetchone()
    return dict(dash_totals=totals, dash_clients=clients, dash_visits=visits,
                dash_pending=pending, dash_cash=cash)


if __name__ == "__main__":
    from waitress import serve
    serve(app, host="0.0.0.0", port=8741)
