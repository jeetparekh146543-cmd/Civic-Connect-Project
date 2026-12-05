"""
CivicConnect - Crowdsourced Civic Issue Reporting and Resolution System
Phase 1 prototype

app.py - the entire backend. All routes, validation and storage live here
so the whole project can be read and explained in one file for a college viva.

Phase 1 has the same features, layout and UI as the final project (citizen
login/registration, admin panel, status tracking, support/voting, public
map, notifications, CSV export) but deliberately has NO database.
Users, issues, supports and status history are kept in plain Python
lists/dicts in memory, so all data resets when the server restarts.
Phase 2 swaps these in-memory structures for a real MySQL database.

Demo accounts (recreated on every start):
    Admin:   admin@civicconnect.com   /  Admin@123
    Citizen: citizen@example.com      /  Admin@123

Run with:
    python app.py
"""
import csv
import io
import os
import re
import secrets
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (
    Flask, Response, flash, jsonify, redirect, render_template, request, session, url_for
)
from flask_wtf import CSRFProtect
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "civicconnect-phase1-dev-secret-key")

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)

UPLOAD_FOLDER = os.path.join("static", "uploads")
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png"}
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB upload limit

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

CATEGORIES = ["Road", "Garbage", "Street Light", "Water", "Drainage", "Other"]
STATUSES = ["PENDING", "IN REVIEW", "IN PROGRESS", "RESOLVED"]

# Default map view: centered between Morbi and Rajkot, Gujarat.
DEFAULT_MAP_CENTER = {"lat": 22.56, "lng": 70.82, "zoom": 11}

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ----------------------------------------------------------------------
# IN-MEMORY "DATABASE" (Phase 1 only)
# ----------------------------------------------------------------------
# Each list below stands in for a database table; each dict is one row.
DEMO_PASSWORD_HASH = generate_password_hash("Admin@123")

users = [
    {"id": 1, "name": "System Admin", "email": "admin@civicconnect.com",
     "password": DEMO_PASSWORD_HASH, "role": "admin",
     "reset_token": None, "reset_token_expires": None,
     "created_at": datetime(2026, 8, 1, 9, 0)},
    {"id": 2, "name": "Demo Citizen", "email": "citizen@example.com",
     "password": DEMO_PASSWORD_HASH, "role": "citizen",
     "reset_token": None, "reset_token_expires": None,
     "created_at": datetime(2026, 8, 1, 9, 5)},
]


def _seed_issue(id, title, description, category, location, lat, lng,
                incident_date, status, admin_remark, created_at):
    return {
        "id": id, "user_id": 2, "title": title, "description": description,
        "category": category, "location": location, "latitude": lat,
        "longitude": lng, "incident_date": incident_date, "image": None,
        "status": status, "admin_remark": admin_remark,
        "created_at": created_at, "updated_at": created_at,
    }


issues = [
    _seed_issue(1, "Large pothole near Race Course Ring Road",
                "A large, deep pothole has formed on the Race Course Ring Road and is causing traffic to swerve dangerously, especially at night.",
                "Road", "Race Course Ring Road, Rajkot", 22.3072, 70.7813,
                date(2026, 8, 20), "IN PROGRESS",
                "Work order raised with the Rajkot Municipal Corporation roads department.",
                datetime(2026, 8, 21, 10, 15)),
    _seed_issue(2, "Garbage not collected near Kalawad Road market",
                "Garbage bins near the Kalawad Road market have not been cleared in over a week and are overflowing onto the footpath.",
                "Garbage", "Kalawad Road Market, Rajkot", 22.2955, 70.7625,
                date(2026, 9, 5), "PENDING", None, datetime(2026, 9, 6, 9, 5)),
    _seed_issue(3, "Street lights not working near railway station",
                "Several street lights on the road leading to Rajkot railway station have been non-functional for weeks, making the area unsafe at night.",
                "Street Light", "Railway Station Road, Rajkot", 22.2887, 70.7898,
                date(2026, 8, 10), "RESOLVED",
                "Faulty fixtures replaced by the electrical department.",
                datetime(2026, 8, 11, 8, 30)),
    _seed_issue(4, "Open drainage near Morbi Bridge",
                "An open, uncovered drain near the Morbi Bridge (Jhulta Pul) is a serious safety hazard for pedestrians and tourists visiting the area.",
                "Drainage", "Near Jhulta Pul, Morbi", 22.8095, 70.8374,
                date(2026, 9, 15), "PENDING", None, datetime(2026, 9, 16, 11, 40)),
    _seed_issue(5, "Water pipeline leakage near Green Chowk",
                "A water pipeline is leaking continuously near Green Chowk, wasting water and creating a waterlogged patch on the road.",
                "Water", "Green Chowk, Morbi", 22.8213, 70.8350,
                date(2026, 9, 1), "IN REVIEW",
                "Site inspected by the water works department; repair scheduled.",
                datetime(2026, 9, 2, 14, 20)),
    _seed_issue(6, "Damaged road near ceramic zone",
                "The road surface near the Wankaner Road ceramic zone has broken down badly due to heavy truck traffic.",
                "Road", "Wankaner Road, Morbi", 22.79, 70.86,
                date(2026, 9, 20), "PENDING", None, datetime(2026, 9, 21, 16, 0)),
]

# (issue_id, user_id) pairs - one citizen can support an issue only once.
supports = [(1, 2), (4, 2)]

status_history = [
    {"id": 1, "issue_id": 1, "old_status": "PENDING", "new_status": "IN PROGRESS",
     "admin_remark": issues[0]["admin_remark"], "changed_by": 1,
     "created_at": datetime(2026, 8, 22, 12, 0)},
    {"id": 2, "issue_id": 3, "old_status": "PENDING", "new_status": "RESOLVED",
     "admin_remark": issues[2]["admin_remark"], "changed_by": 1,
     "created_at": datetime(2026, 8, 15, 12, 0)},
    {"id": 3, "issue_id": 5, "old_status": "PENDING", "new_status": "IN REVIEW",
     "admin_remark": issues[4]["admin_remark"], "changed_by": 1,
     "created_at": datetime(2026, 9, 3, 12, 0)},
]

# Auto-increment counters (the job AUTO_INCREMENT does in a real database).
next_ids = {"user": 3, "issue": 7, "history": 4}


def take_id(kind):
    value = next_ids[kind]
    next_ids[kind] += 1
    return value


# ----------------------------------------------------------------------
# Data-access helpers (plain Python list/dict logic)
# ----------------------------------------------------------------------
def find_user(user_id):
    return next((u for u in users if u["id"] == user_id), None)


def find_user_by_email(email):
    return next((u for u in users if u["email"] == email), None)


def find_issue(issue_id):
    return next((i for i in issues if i["id"] == issue_id), None)


def support_count(issue_id):
    return sum(1 for iid, _ in supports if iid == issue_id)


def with_details(issue):
    """Copy of an issue plus the joined/computed fields templates expect."""
    reporter = find_user(issue["user_id"])
    row = dict(issue)
    row["reporter_name"] = reporter["name"] if reporter else "Unknown"
    row["reporter_email"] = reporter["email"] if reporter else ""
    row["support_count"] = support_count(issue["id"])
    return row


def history_for(issue_id):
    """Status history of one issue (newest first) with the admin's name."""
    rows = []
    for h in status_history:
        if h["issue_id"] == issue_id:
            admin = find_user(h["changed_by"])
            row = dict(h)
            row["admin_name"] = admin["name"] if admin else None
            rows.append(row)
    return sorted(rows, key=lambda r: r["id"], reverse=True)


def filter_issues(search, category, status):
    """Shared search/category/status filter used by the admin issues list
    and its CSV export, so the two never drift."""
    result = list(issues)
    if search:
        result = [i for i in result if search.lower() in i["title"].lower()]
    if category in CATEGORIES:
        result = [i for i in result if i["category"] == category]
    if status in STATUSES:
        result = [i for i in result if i["status"] == status]
    result.sort(key=lambda i: i["created_at"], reverse=True)
    return [with_details(i) for i in result]


# ----------------------------------------------------------------------
# Helpers (validation + image handling)
# ----------------------------------------------------------------------
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def is_genuine_image(file_storage):
    """Confirms the uploaded file's *content* is really a JPEG/PNG, not just
    a spoofed extension. Leaves the stream rewound so it can still be saved."""
    try:
        file_storage.stream.seek(0)
        with Image.open(file_storage.stream) as img:
            img.verify()
            valid = img.format in ("JPEG", "PNG")
    except Exception:
        valid = False
    finally:
        file_storage.stream.seek(0)
    return valid


def send_password_reset_email(to_email, reset_url):
    """Emails the reset link if SMTP is configured; returns True on success.
    Otherwise returns False so the caller can show the link on-screen."""
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        return False

    import smtplib
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["Subject"] = "Reset your CivicConnect password"
    msg["From"] = os.environ.get("SMTP_FROM", "no-reply@civicconnect.local")
    msg["To"] = to_email
    msg.set_content(
        "Someone requested a password reset for your CivicConnect account.\n\n"
        f"Reset your password here (valid for 1 hour):\n{reset_url}\n\n"
        "If you didn't request this, you can safely ignore this email."
    )
    try:
        with smtplib.SMTP(smtp_host, int(os.environ.get("SMTP_PORT", "587")), timeout=10) as server:
            server.starttls()
            server.login(os.environ.get("SMTP_USER", ""), os.environ.get("SMTP_PASSWORD", ""))
            server.send_message(msg)
        return True
    except Exception:
        return False


def save_issue_image(file_storage):
    """Saves an uploaded image (if valid) and returns the stored filename, else None."""
    if (
        file_storage and file_storage.filename
        and allowed_file(file_storage.filename)
        and is_genuine_image(file_storage)
    ):
        ext = file_storage.filename.rsplit(".", 1)[1].lower()
        filename = f"{uuid.uuid4().hex}.{ext}"
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
        file_storage.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        return filename
    return None


def parse_issue_form(form, files):
    """Validates the shared report/edit issue form fields, including the
    map-picked coordinates and the incident date. Returns (data, errors)."""
    data = {
        "title": form.get("title", "").strip(),
        "description": form.get("description", "").strip(),
        "category": form.get("category", ""),
        "location": form.get("location", "").strip(),
        "latitude": None,
        "longitude": None,
        "incident_date": None,
        "incident_date_str": form.get("incident_date", "").strip(),
        "image_file": files.get("image"),
    }

    errors = []
    if not data["title"] or not data["description"] or not data["location"]:
        errors.append("Title, description and location are required.")
    if data["category"] not in CATEGORIES:
        errors.append("Please select a valid category.")
    if data["image_file"] and data["image_file"].filename:
        if not allowed_file(data["image_file"].filename):
            errors.append("Only JPG, JPEG and PNG images are allowed.")
        elif not is_genuine_image(data["image_file"]):
            errors.append("That file doesn't look like a genuine JPG/PNG image. Please choose a real photo.")

    lat_raw, lng_raw = form.get("latitude", "").strip(), form.get("longitude", "").strip()
    if lat_raw and lng_raw:
        try:
            lat_val, lng_val = float(lat_raw), float(lng_raw)
            if -90 <= lat_val <= 90 and -180 <= lng_val <= 180:
                data["latitude"], data["longitude"] = lat_val, lng_val
            else:
                errors.append("The picked map location is invalid.")
        except ValueError:
            errors.append("The picked map location is invalid.")

    if not data["incident_date_str"]:
        errors.append("Please enter the date the issue occurred.")
    else:
        try:
            parsed = datetime.strptime(data["incident_date_str"], "%Y-%m-%d").date()
            if parsed > date.today():
                errors.append("The incident date cannot be in the future.")
            else:
                data["incident_date"] = parsed
        except ValueError:
            errors.append("Please enter a valid incident date.")

    return data, errors


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def citizen_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "citizen":
            flash("This page is only available to citizens.", "danger")
            return redirect(url_for("index"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            flash("This page is only available to the admin.", "danger")
            return redirect(url_for("index"))
        return view(*args, **kwargs)
    return wrapped


# ----------------------------------------------------------------------
# Public pages
# ----------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/about")
def about():
    total_issues = len(issues)
    resolved_issues = sum(1 for i in issues if i["status"] == "RESOLVED")
    stats = {
        "total_issues": total_issues,
        "resolved_issues": resolved_issues,
        "active_citizens": len({i["user_id"] for i in issues}),
        "total_supports": len(supports),
        "resolution_rate": round((resolved_issues / total_issues) * 100) if total_issues else 0,
    }
    return render_template("about.html", stats=stats, default_center=DEFAULT_MAP_CENTER)


@app.route("/map")
def public_map():
    pinned = sorted(
        (i for i in issues if i["latitude"] is not None and i["longitude"] is not None),
        key=lambda i: i["created_at"], reverse=True,
    )
    unpinned_count = sum(1 for i in issues if i["latitude"] is None)

    if session.get("role") == "admin":
        detail_endpoint = "admin_issue_details"
    elif session.get("role") == "citizen":
        detail_endpoint = "issue_details"
    else:
        detail_endpoint = "login"

    map_issues = [
        {
            "id": row["id"],
            "title": row["title"],
            "category": row["category"],
            "status": row["status"],
            "location": row["location"],
            "lat": float(row["latitude"]),
            "lng": float(row["longitude"]),
            "reported": row["created_at"].strftime("%d %b %Y"),
            "detail_url": url_for(detail_endpoint, issue_id=row["id"]) if detail_endpoint != "login" else url_for("login"),
        }
        for row in pinned
    ]
    return render_template(
        "public_map.html", map_issues=map_issues, unpinned_count=unpinned_count,
        default_center=DEFAULT_MAP_CENTER,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = []
        if not name or not email or not password or not confirm_password:
            errors.append("All fields are required.")
        if email and not EMAIL_REGEX.match(email):
            errors.append("Please enter a valid email address.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Password and Confirm Password do not match.")

        if not errors:
            if find_user_by_email(email):
                errors.append("An account with this email already exists.")
            else:
                users.append({
                    "id": take_id("user"), "name": name, "email": email,
                    "password": generate_password_hash(password), "role": "citizen",
                    "reset_token": None, "reset_token_expires": None,
                    "created_at": datetime.now(),
                })

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("register.html", name=name, email=email)

        flash("Registration successful! Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = find_user_by_email(email)
        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['name']}!", "success")
            if user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("citizen_dashboard"))

        flash("Invalid email or password.", "danger")
        return render_template("login.html", email=email)

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = find_user_by_email(email)

        reset_link = None
        emailed = False
        if user:
            token = secrets.token_urlsafe(32)
            user["reset_token"] = token
            user["reset_token_expires"] = datetime.now() + timedelta(hours=1)
            reset_link = url_for("reset_password", token=token, _external=True)
            emailed = send_password_reset_email(email, reset_link)

        # Same message whether or not the email exists, so this can't be
        # used to probe which addresses have accounts.
        flash("If an account exists for that email, a password reset link has been sent.", "info")
        if user and not emailed:
            flash(
                "Email sending isn't configured on this deployment yet, so here's your reset link "
                f"directly: {reset_link}",
                "warning",
            )
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = next((u for u in users if u["reset_token"] == token), None)
    valid = bool(user and user["reset_token_expires"] and user["reset_token_expires"] > datetime.now())

    if not valid:
        flash("This password reset link is invalid or has expired. Please request a new one.", "danger")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = []
        if len(new_password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if new_password != confirm_password:
            errors.append("Passwords do not match.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("reset_password.html", token=token)

        user["password"] = generate_password_hash(new_password)
        user["reset_token"] = None
        user["reset_token_expires"] = None
        flash("Password reset successfully. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html", token=token)


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = find_user(session["user_id"])
    if user is None:
        session.clear()
        return redirect(url_for("login"))

    if request.method == "POST":
        form_type = request.form.get("form_type")

        if form_type == "profile":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()

            errors = []
            if not name or not email:
                errors.append("Name and email are required.")
            if email and not EMAIL_REGEX.match(email):
                errors.append("Please enter a valid email address.")

            if not errors and email != user["email"]:
                other = find_user_by_email(email)
                if other and other["id"] != user["id"]:
                    errors.append("Another account already uses this email address.")

            if errors:
                for e in errors:
                    flash(e, "danger")
            else:
                user["name"] = name
                user["email"] = email
                session["name"] = name
                flash("Profile updated successfully.", "success")

        elif form_type == "password":
            current_password = request.form.get("current_password", "")
            new_password = request.form.get("new_password", "")
            confirm_password = request.form.get("confirm_new_password", "")

            errors = []
            if not check_password_hash(user["password"], current_password):
                errors.append("Current password is incorrect.")
            if len(new_password) < 6:
                errors.append("New password must be at least 6 characters long.")
            if new_password != confirm_password:
                errors.append("New password and confirmation do not match.")

            if errors:
                for e in errors:
                    flash(e, "danger")
            else:
                user["password"] = generate_password_hash(new_password)
                flash("Password changed successfully.", "success")

        return redirect(url_for("profile"))

    return render_template("profile.html", user=user)


# ----------------------------------------------------------------------
# Citizen pages
# ----------------------------------------------------------------------
@app.route("/citizen/dashboard")
@login_required
@citizen_required
def citizen_dashboard():
    mine = [i for i in issues if i["user_id"] == session["user_id"]]
    stats = {s: sum(1 for i in mine if i["status"] == s) for s in STATUSES}
    stats["total"] = len(mine)

    recent = sorted(issues, key=lambda i: i["created_at"], reverse=True)[:10]
    recent_issues = [with_details(i) for i in recent]
    return render_template("citizen_dashboard.html", stats=stats, recent_issues=recent_issues)


@app.route("/citizen/api/notifications")
@login_required
@citizen_required
def citizen_notifications():
    """Lightweight JSON endpoint the citizen navbar polls to pop a live
    notification when one of the citizen's own issues gets a status update."""
    my_ids = {i["id"] for i in issues if i["user_id"] == session["user_id"]}
    mine = [h for h in status_history if h["issue_id"] in my_ids]
    latest = max(mine, key=lambda h: h["id"]) if mine else None
    issue = find_issue(latest["issue_id"]) if latest else None

    return jsonify({
        "latest_history_id": latest["id"] if latest else 0,
        "issue_id": issue["id"] if issue else None,
        "issue_title": issue["title"] if issue else "",
        "new_status": latest["new_status"] if latest else "",
    })


@app.route("/citizen/report", methods=["GET", "POST"])
@login_required
@citizen_required
def report_issue():
    if request.method == "POST":
        data, errors = parse_issue_form(request.form, request.files)

        if errors:
            for e in errors:
                flash(e, "danger")
            form_data = dict(data)
            form_data["incident_date"] = data["incident_date_str"]
            return render_template(
                "report_issue.html", categories=CATEGORIES, form_data=form_data,
                today=date.today().isoformat(), default_center=DEFAULT_MAP_CENTER,
            )

        now = datetime.now()
        new_issue = {
            "id": take_id("issue"), "user_id": session["user_id"],
            "title": data["title"], "description": data["description"],
            "category": data["category"], "location": data["location"],
            "latitude": data["latitude"], "longitude": data["longitude"],
            "incident_date": data["incident_date"],
            "image": save_issue_image(data["image_file"]),
            "status": "PENDING", "admin_remark": None,
            "created_at": now, "updated_at": now,
        }
        issues.append(new_issue)

        flash(f"Issue #{new_issue['id']} submitted successfully! Status: PENDING", "success")
        return redirect(url_for("my_issues"))

    return render_template(
        "report_issue.html", categories=CATEGORIES, form_data={},
        today=date.today().isoformat(), default_center=DEFAULT_MAP_CENTER,
    )


@app.route("/citizen/my-issues")
@login_required
@citizen_required
def my_issues():
    search = request.args.get("search", "").strip()

    mine = [i for i in issues if i["user_id"] == session["user_id"]]
    if search:
        mine = [i for i in mine if search.lower() in i["title"].lower()]
    mine.sort(key=lambda i: i["created_at"], reverse=True)
    return render_template("my_issues.html", issues=[with_details(i) for i in mine], search=search)


@app.route("/citizen/issue/<int:issue_id>")
@login_required
@citizen_required
def issue_details(issue_id):
    issue = find_issue(issue_id)
    if not issue:
        flash("Issue not found.", "danger")
        return redirect(url_for("citizen_dashboard"))

    detail = with_details(issue)
    already_supported = (issue_id, session["user_id"]) in supports
    can_edit = issue["user_id"] == session["user_id"] and issue["status"] == "PENDING"
    return render_template(
        "issue_details.html", issue=detail, support_count=detail["support_count"],
        already_supported=already_supported, can_edit=can_edit, is_admin=False,
        history=history_for(issue_id),
    )


@app.route("/citizen/issue/<int:issue_id>/edit", methods=["GET", "POST"])
@login_required
@citizen_required
def edit_issue(issue_id):
    issue = find_issue(issue_id)

    if not issue or issue["user_id"] != session["user_id"]:
        flash("Issue not found.", "danger")
        return redirect(url_for("my_issues"))

    if issue["status"] != "PENDING":
        flash("This issue is already being processed and can no longer be edited.", "warning")
        return redirect(url_for("issue_details", issue_id=issue_id))

    if request.method == "POST":
        data, errors = parse_issue_form(request.form, request.files)

        if errors:
            for e in errors:
                flash(e, "danger")
            form_data = dict(data)
            form_data["incident_date"] = data["incident_date_str"]
            return render_template(
                "report_issue.html", categories=CATEGORIES, editing=True, issue_id=issue_id,
                form_data=form_data, today=date.today().isoformat(), default_center=DEFAULT_MAP_CENTER,
            )

        new_image_filename = save_issue_image(data["image_file"])
        issue.update({
            "title": data["title"], "description": data["description"],
            "category": data["category"], "location": data["location"],
            "latitude": data["latitude"], "longitude": data["longitude"],
            "incident_date": data["incident_date"], "updated_at": datetime.now(),
        })
        if new_image_filename:
            issue["image"] = new_image_filename
        flash("Issue updated successfully.", "success")
        return redirect(url_for("issue_details", issue_id=issue_id))

    form_data = dict(issue)
    form_data["incident_date"] = issue["incident_date"].isoformat() if issue.get("incident_date") else ""
    return render_template(
        "report_issue.html", categories=CATEGORIES, editing=True, issue_id=issue_id,
        form_data=form_data, today=date.today().isoformat(), default_center=DEFAULT_MAP_CENTER,
    )


def remove_issue(issue_id):
    """Deletes an issue plus its supports and history (like ON DELETE CASCADE)."""
    issue = find_issue(issue_id)
    if issue:
        issues.remove(issue)
    supports[:] = [s for s in supports if s[0] != issue_id]
    status_history[:] = [h for h in status_history if h["issue_id"] != issue_id]


@app.route("/citizen/issue/<int:issue_id>/delete", methods=["POST"])
@login_required
@citizen_required
def delete_issue(issue_id):
    issue = find_issue(issue_id)

    if not issue or issue["user_id"] != session["user_id"]:
        flash("Issue not found.", "danger")
    elif issue["status"] != "PENDING":
        flash("This issue is already being processed and can no longer be deleted.", "warning")
    else:
        remove_issue(issue_id)
        flash("Issue deleted.", "success")

    return redirect(url_for("my_issues"))


@app.route("/issue/<int:issue_id>/support", methods=["POST"])
@login_required
@citizen_required
def support_issue(issue_id):
    if not find_issue(issue_id):
        flash("Issue not found.", "danger")
        return redirect(url_for("citizen_dashboard"))

    pair = (issue_id, session["user_id"])
    if pair in supports:
        flash("You have already supported this issue.", "info")
    else:
        supports.append(pair)
        flash("Thanks for supporting this issue!", "success")

    return redirect(url_for("issue_details", issue_id=issue_id))


# ----------------------------------------------------------------------
# Admin pages
# ----------------------------------------------------------------------
@app.route("/admin/dashboard")
@login_required
@admin_required
def admin_dashboard():
    status_stats = {s: sum(1 for i in issues if i["status"] == s) for s in STATUSES}
    category_stats = {c: sum(1 for i in issues if i["category"] == c) for c in CATEGORIES}

    return render_template(
        "admin_dashboard.html",
        total_issues=len(issues),
        status_stats=status_stats,
        category_stats=category_stats,
    )


@app.route("/admin/api/notifications")
@login_required
@admin_required
def admin_notifications():
    """Lightweight JSON endpoint the admin navbar polls to pop a live
    notification when a new issue is reported."""
    latest = max(issues, key=lambda i: i["id"]) if issues else None
    return jsonify({
        "pending_count": sum(1 for i in issues if i["status"] == "PENDING"),
        "latest_id": latest["id"] if latest else 0,
        "latest_title": latest["title"] if latest else "",
    })


@app.route("/admin/issues")
@login_required
@admin_required
def admin_issues():
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "")
    status = request.args.get("status", "")
    page = max(1, request.args.get("page", 1, type=int))
    page_size = 20

    filtered = filter_issues(search, category, status)
    total_issues = len(filtered)
    total_pages = max(1, (total_issues + page_size - 1) // page_size)
    page = min(page, total_pages)
    page_rows = filtered[(page - 1) * page_size: page * page_size]

    return render_template(
        "admin_issues.html", issues=page_rows, categories=CATEGORIES, statuses=STATUSES,
        search=search, selected_category=category, selected_status=status,
        page=page, total_pages=total_pages, total_issues=total_issues,
    )


@app.route("/admin/issues/export.csv")
@login_required
@admin_required
def admin_issues_export():
    search = request.args.get("search", "").strip()
    category = request.args.get("category", "")
    status = request.args.get("status", "")

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "ID", "Title", "Category", "Status", "Location", "Latitude", "Longitude",
        "Reporter", "Incident Date", "Reported On", "Support Count", "Admin Remark",
    ])
    for issue in filter_issues(search, category, status):
        writer.writerow([
            issue["id"], issue["title"], issue["category"], issue["status"], issue["location"],
            issue["latitude"] if issue["latitude"] is not None else "",
            issue["longitude"] if issue["longitude"] is not None else "",
            issue["reporter_name"],
            issue["incident_date"].isoformat() if issue["incident_date"] else "",
            issue["created_at"].strftime("%Y-%m-%d %H:%M"),
            issue["support_count"], issue["admin_remark"] or "",
        ])

    filename = f"civicconnect-issues-{date.today().isoformat()}.csv"
    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/admin/issue/<int:issue_id>")
@login_required
@admin_required
def admin_issue_details(issue_id):
    issue = find_issue(issue_id)
    if not issue:
        flash("Issue not found.", "danger")
        return redirect(url_for("admin_issues"))

    detail = with_details(issue)
    return render_template(
        "admin_issue_details.html", issue=detail, support_count=detail["support_count"],
        statuses=STATUSES, history=history_for(issue_id),
    )


@app.route("/admin/issue/<int:issue_id>/update", methods=["POST"])
@login_required
@admin_required
def admin_update_issue(issue_id):
    status = request.form.get("status", "")
    admin_remark = request.form.get("admin_remark", "").strip()

    if status not in STATUSES:
        flash("Invalid status selected.", "danger")
        return redirect(url_for("admin_issue_details", issue_id=issue_id))

    issue = find_issue(issue_id)
    if not issue:
        flash("Issue not found.", "danger")
        return redirect(url_for("admin_issues"))

    old_status = issue["status"]
    issue["status"] = status
    issue["admin_remark"] = admin_remark or None
    issue["updated_at"] = datetime.now()
    status_history.append({
        "id": take_id("history"), "issue_id": issue_id, "old_status": old_status,
        "new_status": status, "admin_remark": admin_remark or None,
        "changed_by": session["user_id"], "created_at": datetime.now(),
    })

    flash(f"Issue #{issue_id} updated to {status}.", "success")
    return redirect(url_for("admin_issue_details", issue_id=issue_id))


@app.route("/admin/issue/<int:issue_id>/delete", methods=["POST"])
@login_required
@admin_required
def admin_delete_issue(issue_id):
    remove_issue(issue_id)
    flash(f"Issue #{issue_id} deleted.", "success")
    return redirect(url_for("admin_issues"))


# ----------------------------------------------------------------------
# Error pages
# ----------------------------------------------------------------------
@app.errorhandler(404)
def not_found(_error):
    return render_template("errors/404.html"), 404


@app.errorhandler(403)
def forbidden(_error):
    return render_template("errors/403.html"), 403


@app.errorhandler(500)
def server_error(_error):
    return render_template("errors/500.html"), 500


if __name__ == "__main__":
    app.run(debug=True)
