"""
SMART EMERGENCY ALERT & DISASTER RESPONSE SYSTEM
--------------------------------------------------
A working full-stack prototype (Flask + SQLite) implementing the core
feature set from the spec. Services that require paid third-party
accounts (Twilio SMS, billed Google Maps, WebRTC video infra) are
implemented as clearly-labelled SIMULATION / STUB layers so the whole
app runs out of the box with zero API keys. Swap in real credentials
in config.py to go live.
"""
import os
import re
import json
import math
import random
import string
import datetime as dt
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                    flash, jsonify, session, send_file, abort)
from flask_sqlalchemy import SQLAlchemy
from flask_login import (LoginManager, UserMixin, login_user, logout_user,
                          login_required, current_user)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import qrcode

import config

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config["SECRET_KEY"] = config.SECRET_KEY
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{os.path.join(BASE_DIR, 'emergency.db')}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "static", "uploads")
app.config["QR_FOLDER"] = os.path.join(BASE_DIR, "static", "qrcodes")
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB uploads

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

ROLES = ["citizen", "police", "hospital", "fire", "admin", "volunteer"]

STATUS_FLOW = ["Received", "Verified", "Rescue Team Assigned",
               "On the Way", "Reached", "Resolved", "Closed"]

PRIORITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}

# ---------------------------------------------------------------------------
# MODELS
# ---------------------------------------------------------------------------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="citizen")
    full_name = db.Column(db.String(120))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(120))
    blood_group = db.Column(db.String(5))
    medical_conditions = db.Column(db.String(255))
    emergency_contacts = db.Column(db.Text)  # JSON list
    language = db.Column(db.String(5), default="en")
    dark_mode = db.Column(db.Boolean, default=False)
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    available = db.Column(db.Boolean, default=True)  # for police/fire/hospital/volunteer units
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    def contacts(self):
        try:
            return json.loads(self.emergency_contacts or "[]")
        except Exception:
            return []


class Report(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    incident_number = db.Column(db.String(20), unique=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    emergency_type = db.Column(db.String(40))
    description = db.Column(db.Text)
    media_files = db.Column(db.Text)  # JSON list of filenames
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    priority = db.Column(db.String(10), default="Medium")
    status = db.Column(db.String(30), default="Received")
    is_sos = db.Column(db.Boolean, default=False)
    is_fake = db.Column(db.Boolean, default=False)
    assigned_to = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)

    reporter = db.relationship("User", foreign_keys=[user_id])
    responder = db.relationship("User", foreign_keys=[assigned_to])

    def media(self):
        try:
            return json.loads(self.media_files or "[]")
        except Exception:
            return []

    def to_dict(self):
        return {
            "id": self.id,
            "incident_number": self.incident_number,
            "emergency_type": self.emergency_type,
            "description": self.description,
            "lat": self.lat, "lng": self.lng,
            "priority": self.priority,
            "status": self.status,
            "is_sos": self.is_sos,
            "is_fake": self.is_fake,
            "reporter": self.reporter.full_name if self.reporter else "Unknown",
            "phone": self.reporter.phone if self.reporter else "",
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M"),
        }


class StatusEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.Integer, db.ForeignKey("report.id"))
    status = db.Column(db.String(30))
    note = db.Column(db.String(255))
    timestamp = db.Column(db.DateTime, default=dt.datetime.utcnow)


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    message = db.Column(db.String(255))
    channel = db.Column(db.String(20), default="web")  # web/sms/email (simulated)
    read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class ChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.Integer, db.ForeignKey("report.id"))
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    message = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class SafePlace(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))
    kind = db.Column(db.String(30))  # Hospital / Police Station / Fire Station / Shelter / Food Camp / Water Camp
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    phone = db.Column(db.String(20))


@login_manager.user_loader
def load_user(uid):
    return User.query.get(int(uid))


# ---------------------------------------------------------------------------
# LIGHTWEIGHT "AI" LAYER  (keyword/rule based — documented, not a black box)
# ---------------------------------------------------------------------------
# A real deployment would swap this module for a trained NLP/CV model.
# This keeps the whole feature chain (classify -> prioritize -> route)
# fully working without needing model weights or GPU.

KEYWORDS = {
    "Fire": ["fire", "smoke", "burning", "flame", "explosion"],
    "Medical Emergency": ["unconscious", "heart attack", "bleeding", "pregnant",
                            "not breathing", "injured", "pain", "sick", "poison"],
    "Crime": ["robbery", "theft", "attack", "assault", "gun", "knife", "violence", "kidnap"],
    "Flood": ["flood", "water rising", "drowning", "submerged"],
    "Cyclone": ["cyclone", "storm", "hurricane", "high wind"],
    "Earthquake": ["earthquake", "tremor", "shaking", "collapsed building"],
    "Road Accident": ["accident", "crash", "collision", "hit by car", "overturned"],
    "Gas Leak": ["gas leak", "gas smell", "lpg", "cylinder leak"],
}

CRITICAL_HINTS = ["unconscious", "not breathing", "explosion", "collapsed",
                  "drowning", "gun", "critical", "dying", "trapped"]


def classify_emergency(text, declared_type=None):
    """Rule-based NLP classification + priority scoring."""
    text_l = (text or "").lower()
    scores = {}
    for etype, words in KEYWORDS.items():
        score = sum(1 for w in words if w in text_l)
        if score:
            scores[etype] = score

    if declared_type and declared_type != "Others":
        predicted = declared_type
    elif scores:
        predicted = max(scores, key=scores.get)
    else:
        predicted = declared_type or "Others"

    if any(h in text_l for h in CRITICAL_HINTS):
        priority = "Critical"
    elif predicted in ("Fire", "Medical Emergency", "Earthquake"):
        priority = "High"
    elif predicted in ("Crime", "Road Accident", "Gas Leak", "Flood"):
        priority = "Medium"
    else:
        priority = "Low" if not text_l.strip() else "Medium"

    return predicted, priority


def detect_fake(user_id, emergency_type, lat, lng):
    """Flags duplicate/spam reports: same user+type near same location within 10 min."""
    window = dt.datetime.utcnow() - dt.timedelta(minutes=10)
    recent = Report.query.filter(
        Report.user_id == user_id,
        Report.emergency_type == emergency_type,
        Report.created_at >= window,
    ).all()
    for r in recent:
        if r.lat and lat and haversine(r.lat, r.lng, lat, lng) < 0.2:  # <200m
            return True
    return len(recent) >= 3


def haversine(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return 999999
    R = 6371
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def nearest_units(lat, lng, role, limit=3):
    if lat is None or lng is None:
        return []
    units = User.query.filter_by(role=role, available=True).all()
    scored = [(haversine(lat, lng, u.lat, u.lng), u) for u in units if u.lat and u.lng]
    scored.sort(key=lambda x: x[0])
    return [{"name": u.full_name, "phone": u.phone, "distance_km": round(d, 2)}
            for d, u in scored[:limit]]


def nearest_safe_places(lat, lng, limit=6):
    if lat is None or lng is None:
        return []
    places = SafePlace.query.all()
    scored = [(haversine(lat, lng, p.lat, p.lng), p) for p in places]
    scored.sort(key=lambda x: x[0])
    return [{"name": p.name, "kind": p.kind, "phone": p.phone,
              "distance_km": round(d, 2), "lat": p.lat, "lng": p.lng}
             for d, p in scored[:limit]]


def gen_incident_number():
    year = dt.datetime.utcnow().year
    rand = "".join(random.choices(string.digits, k=6))
    inc = f"EMG-{year}-{rand}"
    while Report.query.filter_by(incident_number=inc).first():
        rand = "".join(random.choices(string.digits, k=6))
        inc = f"EMG-{year}-{rand}"
    return inc


def notify(user_id, message, channels=("web",)):
    """SIMULATED multi-channel notification. Real SMS/Email require
    Twilio / SMTP credentials — see config.py send_sms()/send_email()."""
    for ch in channels:
        db.session.add(Notification(user_id=user_id, message=message, channel=ch))
        if ch == "sms":
            config.send_sms(User.query.get(user_id).phone if User.query.get(user_id) else None, message)
        elif ch == "email":
            config.send_email(User.query.get(user_id).email if User.query.get(user_id) else None, message)
    db.session.commit()


# ---------------------------------------------------------------------------
# CHATBOT (rule based FAQ)
# ---------------------------------------------------------------------------
FAQ = [
    (["cpr", "cardiac"], "CPR steps: 1) Call for help 2) 30 chest compressions, 2 inches deep, "
     "100-120/min 3) 2 rescue breaths 4) Repeat until help arrives or person responds."),
    (["earthquake"], "During an earthquake: Drop, Cover, and Hold On. Stay away from windows. "
     "If outdoors, move to open ground away from buildings and power lines."),
    (["flood", "flood safety"], "Flood safety: Move to higher ground immediately, avoid walking/driving "
     "through moving water, disconnect electrical appliances, keep emergency kit ready."),
    (["fire", "fire safety"], "Fire safety: Get low and go, feel doors before opening, use stairs not "
     "lifts, stop-drop-roll if clothing catches fire, call the fire department immediately."),
    (["hospital", "nearest hospital"], "Use the Live Map page — it lists the nearest hospitals based on "
     "your current GPS location with distance and phone number."),
    (["police", "nearest police"], "Use the Live Map page to see the nearest police station with distance "
     "and contact number."),
    (["sos", "panic"], "Press the big red SOS button on your dashboard — it instantly sends your live "
     "location, phone number and emergency type to police, ambulance, fire station and your emergency contacts."),
    (["report", "how to report"], "Go to 'Report Emergency', choose the type, add a description/photo/voice "
     "note, and submit — GPS location is captured automatically."),
]


def chatbot_reply(msg):
    m = (msg or "").lower()
    for keys, reply in FAQ:
        if any(k in m for k in keys):
            return reply
    return ("I can help with things like: CPR steps, earthquake/flood/fire safety, "
            "nearest hospital/police, or how to report an emergency. What do you need?")


# ---------------------------------------------------------------------------
# AUTH HELPERS
# ---------------------------------------------------------------------------
def role_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if not current_user.is_authenticated:
                return redirect(url_for("login"))
            if current_user.role not in roles:
                abort(403)
            return f(*a, **kw)
        return wrapper
    return deco


LANGS = {
    "en": {"name": "English"}, "hi": {"name": "हिन्दी"}, "or": {"name": "ଓଡ଼ିଆ"},
    "ta": {"name": "தமிழ்"}, "bn": {"name": "বাংলা"}, "te": {"name": "తెలుగు"},
    "kn": {"name": "ಕನ್ನಡ"}, "mr": {"name": "मराठी"},
}

STRINGS = json.load(open(os.path.join(BASE_DIR, "translations.json"), "r", encoding="utf-8"))


def t(key):
    lang = session.get("language", "en")
    return STRINGS.get(lang, STRINGS["en"]).get(key, STRINGS["en"].get(key, key))


app.jinja_env.globals.update(t=t, LANGS=LANGS, STATUS_FLOW=STATUS_FLOW)


@app.before_request
def sync_prefs():
    if current_user.is_authenticated:
        session["language"] = current_user.language or "en"
        session["dark_mode"] = current_user.dark_mode


# ---------------------------------------------------------------------------
# ROUTES — PUBLIC
# ---------------------------------------------------------------------------
@app.route("/")
def landing():
    stats = {
        "total": Report.query.count(),
        "active": Report.query.filter(~Report.status.in_(["Resolved", "Closed"])).count(),
        "resolved": Report.query.filter(Report.status == "Resolved").count(),
    }
    return render_template("landing.html", stats=stats)


@app.route("/set-language/<lang>")
def set_language(lang):
    if lang in LANGS:
        session["language"] = lang
        if current_user.is_authenticated:
            current_user.language = lang
            db.session.commit()
    return redirect(request.referrer or url_for("landing"))


@app.route("/toggle-dark")
def toggle_dark():
    session["dark_mode"] = not session.get("dark_mode", False)
    if current_user.is_authenticated:
        current_user.dark_mode = session["dark_mode"]
        db.session.commit()
    return redirect(request.referrer or url_for("landing"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        uname = request.form["username"].strip()
        if User.query.filter_by(username=uname).first():
            flash("Username already taken", "danger")
            return redirect(url_for("register"))
        u = User(
            username=uname,
            role=request.form.get("role", "citizen"),
            full_name=request.form.get("full_name"),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            blood_group=request.form.get("blood_group"),
            medical_conditions=request.form.get("medical_conditions"),
            emergency_contacts=json.dumps([
                c.strip() for c in request.form.get("emergency_contacts", "").split(",") if c.strip()
            ]),
        )
        u.set_password(request.form["password"])
        db.session.add(u)
        db.session.commit()
        generate_qr(u)
        login_user(u)
        flash("Account created!", "success")
        return redirect(url_for("dashboard"))
    return render_template("register.html", roles=ROLES)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = User.query.filter_by(username=request.form["username"].strip()).first()
        if u and u.check_password(request.form["password"]):
            login_user(u)
            return redirect(url_for("dashboard"))
        flash("Invalid credentials", "danger")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("landing"))


# ---------------------------------------------------------------------------
# ROUTES — DASHBOARD
# ---------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    if current_user.role in ("admin", "police", "fire", "hospital"):
        return redirect(url_for("staff_dashboard"))
    if current_user.role == "volunteer":
        return redirect(url_for("volunteer_dashboard"))
    my_reports = Report.query.filter_by(user_id=current_user.id).order_by(Report.created_at.desc()).all()
    unread = Notification.query.filter_by(user_id=current_user.id, read=False).count()
    return render_template("citizen_dashboard.html", reports=my_reports, unread=unread)


@app.route("/staff")
@role_required("admin", "police", "fire", "hospital")
def staff_dashboard():
    q = Report.query
    if current_user.role != "admin":
        type_map = {"police": "Crime", "fire": "Fire", "hospital": "Medical Emergency"}
        # staff see everything but their queue highlights relevant type
    reports = q.order_by(Report.created_at.desc()).limit(200).all()
    kpis = {
        "total": Report.query.count(),
        "active": Report.query.filter(~Report.status.in_(["Resolved", "Closed"])).count(),
        "resolved": Report.query.filter(Report.status == "Resolved").count(),
        "fake": Report.query.filter_by(is_fake=True).count(),
        "critical": Report.query.filter_by(priority="Critical").filter(~Report.status.in_(["Resolved", "Closed"])).count(),
        "ambulances": User.query.filter_by(role="hospital", available=True).count(),
        "fire_trucks": User.query.filter_by(role="fire", available=True).count(),
        "police_units": User.query.filter_by(role="police", available=True).count(),
        "volunteers": User.query.filter_by(role="volunteer", available=True).count(),
    }
    reports_sorted = sorted(reports, key=lambda r: (PRIORITY_ORDER.get(r.priority, 9), r.created_at))
    return render_template("staff_dashboard.html", reports=reports_sorted, kpis=kpis)


@app.route("/volunteer")
@role_required("volunteer")
def volunteer_dashboard():
    open_tasks = Report.query.filter(Report.assigned_to.is_(None),
                                      ~Report.status.in_(["Resolved", "Closed"])).order_by(Report.created_at.desc()).all()
    my_tasks = Report.query.filter_by(assigned_to=current_user.id).order_by(Report.created_at.desc()).all()
    return render_template("volunteer_dashboard.html", open_tasks=open_tasks, my_tasks=my_tasks)


@app.route("/volunteer/accept/<int:rid>")
@role_required("volunteer")
def volunteer_accept(rid):
    r = Report.query.get_or_404(rid)
    r.assigned_to = current_user.id
    add_status(r, "Rescue Team Assigned", f"Volunteer {current_user.full_name} accepted")
    db.session.commit()
    notify(r.user_id, f"Volunteer {current_user.full_name} is responding to your report {r.incident_number}", ("web", "sms"))
    return redirect(url_for("volunteer_dashboard"))


# ---------------------------------------------------------------------------
# ROUTES — EMERGENCY REPORTING
# ---------------------------------------------------------------------------
def save_uploaded_files():
    saved = []
    for f in request.files.getlist("media"):
        if f and f.filename:
            fname = secure_filename(f"{dt.datetime.utcnow().timestamp()}_{f.filename}")
            f.save(os.path.join(app.config["UPLOAD_FOLDER"], fname))
            saved.append(fname)
    return saved


def add_status(report, status, note=""):
    report.status = status
    if status == "Resolved":
        report.resolved_at = dt.datetime.utcnow()
    db.session.add(StatusEvent(report_id=report.id, status=status, note=note))


def create_report(user, emergency_type, description, lat, lng, is_sos=False):
    predicted_type, priority = classify_emergency(description, emergency_type)
    media = []
    try:
        if request and request.files:
            media = save_uploaded_files()
    except RuntimeError:
        pass  # called outside an HTTP request context (e.g. CLI seed)
    r = Report(
        incident_number=gen_incident_number(),
        user_id=user.id,
        emergency_type=predicted_type,
        description=description,
        media_files=json.dumps(media),
        lat=lat, lng=lng,
        priority=priority,
        is_sos=is_sos,
    )
    r.is_fake = detect_fake(user.id, predicted_type, lat, lng)
    db.session.add(r)
    db.session.commit()
    add_status(r, "Received", "Auto-created" if is_sos else "Citizen report")
    db.session.commit()

    if not r.is_fake:
        # notify relevant staff roles + emergency contacts (simulated SMS/email)
        role_for_type = {"Fire": "fire", "Medical Emergency": "hospital", "Crime": "police"}
        target_role = role_for_type.get(predicted_type, "police")
        for staff in User.query.filter_by(role=target_role).limit(10):
            notify(staff.id, f"New {priority} priority {predicted_type} report {r.incident_number}", ("web",))
        for admin in User.query.filter_by(role="admin"):
            notify(admin.id, f"New report {r.incident_number}: {predicted_type} ({priority})", ("web",))
        if is_sos:
            for contact in user.contacts():
                notify(user.id, f"SOS sent — your emergency contact {contact} was notified (simulated).", ("web",))
    return r


@app.route("/report", methods=["GET", "POST"])
@login_required
def report_emergency():
    if request.method == "POST":
        lat = request.form.get("lat", type=float)
        lng = request.form.get("lng", type=float)
        description = request.form.get("description", "")
        etype = request.form.get("emergency_type", "Others")
        r = create_report(current_user, etype, description, lat, lng)
        flash(f"Report submitted. Incident No: {r.incident_number}", "success")
        return redirect(url_for("report_detail", rid=r.id))
    return render_template("report.html")


@app.route("/sos", methods=["POST"])
@login_required
def sos():
    data = request.get_json(force=True)
    lat, lng = data.get("lat"), data.get("lng")
    r = create_report(current_user, "Others", "SOS Panic Button Pressed", lat, lng, is_sos=True)
    return jsonify({"ok": True, "incident_number": r.incident_number, "report_id": r.id})


@app.route("/voice-report", methods=["POST"])
@login_required
def voice_report():
    """Receives transcript from browser Web Speech API (client-side voice-to-text)."""
    data = request.get_json(force=True)
    transcript = data.get("transcript", "")
    lat, lng = data.get("lat"), data.get("lng")
    predicted_type, _ = classify_emergency(transcript)
    r = create_report(current_user, predicted_type, transcript, lat, lng)
    return jsonify({"ok": True, "incident_number": r.incident_number,
                     "predicted_type": r.emergency_type, "priority": r.priority,
                     "report_id": r.id})


@app.route("/offline-sync", methods=["POST"])
@login_required
def offline_sync():
    """Client posts queued offline reports (stored in browser localStorage) once back online."""
    items = request.get_json(force=True).get("items", [])
    created = []
    for it in items:
        predicted_type, priority = classify_emergency(it.get("description", ""), it.get("emergency_type"))
        r = Report(incident_number=gen_incident_number(), user_id=current_user.id,
                    emergency_type=predicted_type, description=it.get("description", ""),
                    media_files="[]", lat=it.get("lat"), lng=it.get("lng"), priority=priority)
        db.session.add(r)
        db.session.commit()
        add_status(r, "Received", "Synced from offline queue")
        db.session.commit()
        created.append(r.incident_number)
    return jsonify({"ok": True, "synced": created})


@app.route("/report/<int:rid>")
@login_required
def report_detail(rid):
    r = Report.query.get_or_404(rid)
    history = StatusEvent.query.filter_by(report_id=rid).order_by(StatusEvent.timestamp).all()
    chat = ChatMessage.query.filter_by(report_id=rid).order_by(ChatMessage.created_at).all()
    return render_template("report_detail.html", r=r, history=history, chat=chat)


@app.route("/report/<int:rid>/status", methods=["POST"])
@role_required("admin", "police", "fire", "hospital", "volunteer")
def update_status(rid):
    r = Report.query.get_or_404(rid)
    new_status = request.form["status"]
    note = request.form.get("note", "")
    add_status(r, new_status, note)
    db.session.commit()
    notify(r.user_id, f"Your report {r.incident_number} status: {new_status}", ("web", "sms"))
    return redirect(url_for("report_detail", rid=rid))


@app.route("/report/<int:rid>/flag-fake")
@role_required("admin", "police", "fire", "hospital")
def flag_fake(rid):
    r = Report.query.get_or_404(rid)
    r.is_fake = not r.is_fake
    db.session.commit()
    return redirect(url_for("staff_dashboard"))


@app.route("/history")
@login_required
def history():
    q = Report.query
    if current_user.role == "citizen":
        q = q.filter_by(user_id=current_user.id)
    etype = request.args.get("type")
    status = request.args.get("status")
    date = request.args.get("date")
    keyword = request.args.get("q")
    if etype:
        q = q.filter_by(emergency_type=etype)
    if status:
        q = q.filter_by(status=status)
    if date:
        try:
            d = dt.datetime.strptime(date, "%Y-%m-%d")
            q = q.filter(db.func.date(Report.created_at) == d.date())
        except ValueError:
            pass
    if keyword:
        like = f"%{keyword}%"
        q = q.filter(db.or_(Report.description.like(like), Report.incident_number.like(like)))
    reports = q.order_by(Report.created_at.desc()).all()
    return render_template("history.html", reports=reports)


# ---------------------------------------------------------------------------
# ROUTES — MAP / SAFE PLACES / WEATHER
# ---------------------------------------------------------------------------
@app.route("/map")
@login_required
def live_map():
    return render_template("map.html")


@app.route("/api/reports")
@login_required
def api_reports():
    q = Report.query.filter(Report.lat.isnot(None))
    if current_user.role == "citizen":
        pass  # citizens can see nearby public reports too (non-sensitive)
    reports = q.order_by(Report.created_at.desc()).limit(300).all()
    return jsonify([r.to_dict() for r in reports])


@app.route("/api/safe-places")
@login_required
def api_safe_places():
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    return jsonify(nearest_safe_places(lat, lng, limit=10))


@app.route("/api/nearest-units")
@login_required
def api_nearest_units():
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    return jsonify({
        "police": nearest_units(lat, lng, "police"),
        "fire": nearest_units(lat, lng, "fire"),
        "hospital": nearest_units(lat, lng, "hospital"),
    })


@app.route("/api/weather")
@login_required
def api_weather():
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    return jsonify(config.get_weather(lat, lng))


# ---------------------------------------------------------------------------
# ROUTES — NOTIFICATIONS
# ---------------------------------------------------------------------------
@app.route("/api/notifications")
@login_required
def api_notifications():
    notes = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(30).all()
    return jsonify([{"id": n.id, "message": n.message, "read": n.read,
                       "created_at": n.created_at.strftime("%H:%M")} for n in notes])


@app.route("/api/notifications/read/<int:nid>", methods=["POST"])
@login_required
def mark_read(nid):
    n = Notification.query.get_or_404(nid)
    if n.user_id == current_user.id:
        n.read = True
        db.session.commit()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# ROUTES — CHAT
# ---------------------------------------------------------------------------
@app.route("/api/chat/<int:rid>", methods=["GET", "POST"])
@login_required
def api_chat(rid):
    if request.method == "POST":
        msg = request.get_json(force=True).get("message", "").strip()
        if msg:
            db.session.add(ChatMessage(report_id=rid, sender_id=current_user.id, message=msg))
            db.session.commit()
        return jsonify({"ok": True})
    msgs = ChatMessage.query.filter_by(report_id=rid).order_by(ChatMessage.created_at).all()
    return jsonify([{"sender": m.sender_id, "sender_name": m.sender_id and User.query.get(m.sender_id).full_name,
                       "is_me": m.sender_id == current_user.id, "message": m.message,
                       "time": m.created_at.strftime("%H:%M")} for m in msgs])


# ---------------------------------------------------------------------------
# ROUTES — CHATBOT
# ---------------------------------------------------------------------------
@app.route("/chatbot")
@login_required
def chatbot_page():
    return render_template("chatbot.html")


@app.route("/api/chatbot", methods=["POST"])
@login_required
def api_chatbot():
    msg = request.get_json(force=True).get("message", "")
    return jsonify({"reply": chatbot_reply(msg)})


# ---------------------------------------------------------------------------
# ROUTES — ANALYTICS
# ---------------------------------------------------------------------------
@app.route("/analytics")
@role_required("admin", "police", "fire", "hospital")
def analytics():
    reports = Report.query.all()
    by_type, by_status, by_priority = {}, {}, {}
    daily_counts = {}
    response_times = []
    for r in reports:
        by_type[r.emergency_type] = by_type.get(r.emergency_type, 0) + 1
        by_status[r.status] = by_status.get(r.status, 0) + 1
        by_priority[r.priority] = by_priority.get(r.priority, 0) + 1
        day = r.created_at.strftime("%Y-%m-%d")
        daily_counts[day] = daily_counts.get(day, 0) + 1
        if r.resolved_at:
            response_times.append((r.resolved_at - r.created_at).total_seconds() / 60)
    avg_response = round(sum(response_times) / len(response_times), 1) if response_times else 0
    return render_template("analytics.html", by_type=by_type, by_status=by_status,
                            by_priority=by_priority, daily_counts=dict(sorted(daily_counts.items())),
                            avg_response=avg_response, total=len(reports))


@app.route("/export/<fmt>")
@role_required("admin", "police", "fire", "hospital")
def export_reports(fmt):
    reports = Report.query.order_by(Report.created_at.desc()).all()
    if fmt == "csv":
        import csv, io
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Incident No", "Type", "Priority", "Status", "Reporter", "Phone", "Created At"])
        for r in reports:
            w.writerow([r.incident_number, r.emergency_type, r.priority, r.status,
                         r.reporter.full_name if r.reporter else "", r.reporter.phone if r.reporter else "",
                         r.created_at.strftime("%Y-%m-%d %H:%M")])
        mem = io.BytesIO(buf.getvalue().encode("utf-8"))
        return send_file(mem, mimetype="text/csv", as_attachment=True, download_name="emergency_reports.csv")
    elif fmt == "pdf":
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
        import io
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4))
        data = [["Incident No", "Type", "Priority", "Status", "Reporter", "Created At"]]
        for r in reports:
            data.append([r.incident_number, r.emergency_type, r.priority, r.status,
                          r.reporter.full_name if r.reporter else "", r.created_at.strftime("%Y-%m-%d %H:%M")])
        tbl = Table(data, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d32f2f")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        doc.build([tbl])
        buf.seek(0)
        return send_file(buf, mimetype="application/pdf", as_attachment=True, download_name="emergency_reports.pdf")
    abort(404)


# ---------------------------------------------------------------------------
# ROUTES — DISASTER PREDICTION (weather-based)
# ---------------------------------------------------------------------------
@app.route("/predict")
@login_required
def predict():
    lat = request.args.get("lat", type=float, default=20.2961)
    lng = request.args.get("lng", type=float, default=85.8245)
    weather = config.get_weather(lat, lng)
    risks = []
    if weather["rainfall_mm"] > 50:
        risks.append({"type": "Flood", "level": "High", "note": "Heavy rainfall detected"})
    elif weather["rainfall_mm"] > 20:
        risks.append({"type": "Flood", "level": "Medium", "note": "Moderate rainfall"})
    if weather["wind_kmh"] > 60:
        risks.append({"type": "Cyclone", "level": "High", "note": "Very high wind speed"})
    elif weather["wind_kmh"] > 35:
        risks.append({"type": "Storm", "level": "Medium", "note": "Strong winds"})
    if weather["temp_c"] > 42:
        risks.append({"type": "Heatwave", "level": "High", "note": "Extreme temperature"})
    if not risks:
        risks.append({"type": "None", "level": "Low", "note": "No significant risk detected"})
    return render_template("predict.html", weather=weather, risks=risks, lat=lat, lng=lng)


# ---------------------------------------------------------------------------
# ROUTES — PROFILE / SETTINGS / QR
# ---------------------------------------------------------------------------
def generate_qr(user):
    payload = {
        "name": user.full_name, "blood_group": user.blood_group,
        "medical_conditions": user.medical_conditions, "phone": user.phone,
        "emergency_contacts": user.contacts(),
    }
    img = qrcode.make(json.dumps(payload))
    path = os.path.join(app.config["QR_FOLDER"], f"user_{user.id}.png")
    img.save(path)
    return path


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        current_user.full_name = request.form.get("full_name")
        current_user.phone = request.form.get("phone")
        current_user.email = request.form.get("email")
        current_user.blood_group = request.form.get("blood_group")
        current_user.medical_conditions = request.form.get("medical_conditions")
        current_user.emergency_contacts = json.dumps([
            c.strip() for c in request.form.get("emergency_contacts", "").split(",") if c.strip()
        ])
        db.session.commit()
        generate_qr(current_user)
        flash("Profile updated", "success")
        return redirect(url_for("profile"))
    qr_path = f"qrcodes/user_{current_user.id}.png"
    if not os.path.exists(os.path.join(BASE_DIR, "static", qr_path)):
        generate_qr(current_user)
    return render_template("profile.html", qr_path=qr_path)


@app.route("/settings")
@login_required
def settings():
    return render_template("settings.html")


@app.route("/update-location", methods=["POST"])
@login_required
def update_location():
    data = request.get_json(force=True)
    current_user.lat = data.get("lat")
    current_user.lng = data.get("lng")
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/toggle-availability")
@login_required
def toggle_availability():
    current_user.available = not current_user.available
    db.session.commit()
    return redirect(request.referrer or url_for("dashboard"))


# ---------------------------------------------------------------------------
# CLI: seed database with demo data
# ---------------------------------------------------------------------------
@app.cli.command("seed")
def seed():
    """flask --app app seed"""
    db.drop_all()
    db.create_all()

    def mkuser(username, role, name, phone, lat, lng, pw="password123"):
        u = User(username=username, role=role, full_name=name, phone=phone,
                  email=f"{username}@example.com", lat=lat, lng=lng,
                  blood_group="O+", emergency_contacts=json.dumps(["+91-9000000001"]))
        u.set_password(pw)
        db.session.add(u)
        return u

    admin = mkuser("admin", "admin", "Control Room Admin", "+91-9000000000", 20.2961, 85.8245)
    citizen = mkuser("citizen", "citizen", "Ravi Kumar", "+91-9000000010", 20.2961, 85.8245)
    police1 = mkuser("police1", "police", "PS Cuttack Sadar", "+91-9000000020", 20.3, 85.83)
    fire1 = mkuser("fire1", "fire", "Cuttack Fire Station", "+91-9000000030", 20.29, 85.82)
    hosp1 = mkuser("hospital1", "hospital", "SCB Medical College", "+91-9000000040", 20.47, 85.88)
    vol1 = mkuser("volunteer1", "volunteer", "Anita Volunteer", "+91-9000000050", 20.3, 85.81)
    db.session.commit()

    places = [
        ("SCB Medical College Hospital", "Hospital", 20.4693, 85.8825, "+91-671-2414080"),
        ("City Hospital Cuttack", "Hospital", 20.4750, 85.8790, "+91-671-2300000"),
        ("Cuttack Sadar Police Station", "Police Station", 20.4700, 85.8830, "+91-671-2301000"),
        ("Malgodown Fire Station", "Fire Station", 20.4650, 85.8800, "+91-671-2302000"),
        ("Community Shelter - Buxi Bazar", "Shelter", 20.4720, 85.8850, "+91-671-2303000"),
        ("Relief Food Camp - Choudwar", "Food Camp", 20.5300, 85.8700, "+91-671-2304000"),
        ("Water Distribution Camp - Link Road", "Water Camp", 20.4680, 85.8770, "+91-671-2305000"),
        ("Evacuation Center - Stadium", "Shelter", 20.4600, 85.8900, "+91-671-2306000"),
    ]
    for name, kind, lat, lng, phone in places:
        db.session.add(SafePlace(name=name, kind=kind, lat=lat, lng=lng, phone=phone))
    db.session.commit()

    r1 = create_report(citizen, "Fire", "Fire in the kitchen, smoke everywhere, please help fast", 20.30, 85.83)
    print("Seeded database. Demo logins (password: password123):")
    print("  admin / citizen / police1 / fire1 / hospital1 / volunteer1")


os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(app.config["QR_FOLDER"], exist_ok=True)

with app.app_context():
    if not os.path.exists(os.path.join(BASE_DIR, "emergency.db")):
        db.create_all()


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
