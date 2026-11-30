from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, make_response, redirect, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)
APP_ENV = os.environ.get("APP_ENV", "development").lower()
DB_PATH = Path(os.environ.get("DATABASE_PATH", str(INSTANCE_DIR / "civic.sqlite3"))).resolve()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
SECRET_PATH = INSTANCE_DIR / "secret.key"


def load_secret() -> bytes:
    """Load a stable local secret, creating one for a first-run demo."""
    env_secret = os.environ.get("CIVIC_SECRET_KEY")
    if env_secret:
        return env_secret.encode("utf-8")
    if APP_ENV == "production":
        raise RuntimeError("Set CIVIC_SECRET_KEY to a stable random secret in production.")
    if not SECRET_PATH.exists():
        SECRET_PATH.write_bytes(secrets.token_bytes(48))
        try:
            SECRET_PATH.chmod(0o600)
        except OSError:
            pass
    return SECRET_PATH.read_bytes()


app = Flask(__name__, static_folder="static")
app.config.update(
    SECRET_KEY=load_secret(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    MAX_CONTENT_LENGTH=32 * 1024,
)


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db() -> None:
    with connect_db() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("""
            CREATE TABLE IF NOT EXISTS registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                date_of_birth TEXT NOT NULL,
                gender TEXT NOT NULL CHECK (gender IN ('female', 'male', 'other')),
                aadhaar_last4 TEXT NOT NULL,
                aadhaar_digest TEXT NOT NULL UNIQUE,
                mobile TEXT NOT NULL,
                email TEXT,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


def aadhaar_digest(value: str) -> str:
    # Store only an HMAC lookup token and the last four digits, never the full number.
    key = hmac.new(app.config["SECRET_KEY"], b"civic-aadhaar-index-v1", hashlib.sha256).digest()
    return hmac.new(key, value.encode("ascii"), hashlib.sha256).hexdigest()


def error(message: str, status: int):
    return jsonify(error=message), status


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/healthz")
def health_check():
    with connect_db() as db:
        db.execute("SELECT 1").fetchone()
    return jsonify(status="ok")


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/login")
def login_page():
    return send_from_directory(BASE_DIR, "login.html")


@app.get("/dashboard")

def dashboard_page():
    if not session.get("user_id"):
        return redirect("/login")
    return send_from_directory(BASE_DIR, "dashboard.html")


@app.get("/static/<path:filename>")
def static_file(filename: str):
    return send_from_directory(BASE_DIR / "static", filename)


@app.post("/api/register")
def register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("Send registration details as JSON.", 400)

    name = str(data.get("name", "")).strip()
    dob = str(data.get("dob", ""))
    gender = str(data.get("gender", ""))
    aadhaar = str(data.get("aadhaar", "")).strip()
    mobile = str(data.get("mobile", "")).strip()
    email = str(data.get("email", "")).strip().lower() or None
    password = data.get("password", "")

    if not 2 <= len(name) <= 120:
        return error("Enter a name between 2 and 120 characters.", 400)
    try:
        birth_date = date.fromisoformat(dob)
        if birth_date >= date.today():
            raise ValueError
    except (ValueError, TypeError):
        return error("Enter a valid date of birth in the past.", 400)
    if gender not in {"female", "male", "other"}:
        return error("Choose a valid gender option.", 400)
    if not re.fullmatch(r"[0-9]{12}", aadhaar):
        return error("Aadhaar number must contain exactly 12 digits.", 400)
    if not re.fullmatch(r"\+?[0-9 ()-]{10,15}", mobile):
        return error("Enter a valid mobile number.", 400)
    if email and (len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)):
        return error("Enter a valid email address.", 400)
    if not isinstance(password, str) or len(password) < 8 or len(password) > 256:
        return error("Password must contain at least 8 characters.", 400)

    try:
        with connect_db() as db:
            cursor = db.execute("""
                INSERT INTO registrations
                (full_name, date_of_birth, gender, aadhaar_last4, aadhaar_digest,
                 mobile, email, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                name, dob, gender, aadhaar[-4:], aadhaar_digest(aadhaar), mobile,
                email, generate_password_hash(password),
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ))
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        return error("An account with this Aadhaar number is already registered.", 409)

    session.clear()
    session["user_id"] = user_id
    return jsonify(message="Registration complete.", user={"id": user_id, "name": name}), 201


@app.post("/api/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error("Send login details as JSON.", 400)
    aadhaar = str(data.get("aadhaar", "")).strip()
    password = data.get("password", "")
    if not re.fullmatch(r"[0-9]{12}", aadhaar) or not isinstance(password, str):
        return error("Aadhaar number or password is incorrect.", 401)
    with connect_db() as db:
        user = db.execute(
            "SELECT id, full_name, password_hash FROM registrations WHERE aadhaar_digest = ?",
            (aadhaar_digest(aadhaar),),
        ).fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        return error("Aadhaar number or password is incorrect.", 401)
    session.clear()
    session["user_id"] = user["id"]
    return jsonify(message="Login successful.", user={"id": user["id"], "name": user["full_name"]})


@app.get("/api/me")
def me():
    user_id = session.get("user_id")
    if not user_id:
        return error("Not logged in.", 401)
    with connect_db() as db:
        user = db.execute("SELECT id, full_name, date_of_birth, gender, aadhaar_last4, mobile, email, created_at FROM registrations WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        session.clear()
        return error("Not logged in.", 401)
    return jsonify(user={"id": user["id"], "name": user["full_name"], "date_of_birth": user["date_of_birth"], "gender": user["gender"], "aadhaar_last4": user["aadhaar_last4"], "mobile": user["mobile"], "email": user["email"], "created_at": user["created_at"]})


@app.post("/api/logout")
def logout():
    session.clear()
    response = make_response(jsonify(message="Logged out."))
    response.delete_cookie(app.config.get("SESSION_COOKIE_NAME", "session"), path="/")
    return response


init_db()

if __name__ == "__main__":
    # Local development only. Put behind HTTPS and a production WSGI server when deployed.
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
