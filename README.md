# Re-Defining the Future of Digital Voting

A learning demo for voter-registration-style forms, built with Flask, SQLite, and browser JavaScript. It is **not** an official voter registration service, does not connect to an election authority, and must not be used with real identity information.

## Run locally

Requires Python 3.10 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>. Camera access is available on localhost. The demo supports account creation, sign-in, a profile dashboard, and sign-out.

The app creates `instance/civic.sqlite3` and `instance/secret.key` on first run. These files are local-only and ignored by Git. Keep the database and its matching secret together for local backups. Do not upload either file.

## Data and privacy

- Passwords are stored as Werkzeug password hashes.
- The full Aadhaar number is not stored. A keyed HMAC digest is used for account lookup, and only the last four digits are retained.
- Face presence is checked in the browser. The captured image is not uploaded or used to establish identity.
- The local database stores name, date of birth, gender, mobile, optional email, password hash, Aadhaar lookup digest, and account creation time.
- Use fictional values only. Do not collect real personal data with this project.

## Deploy as a demo

A Dockerfile and Procfile are included for Python hosting platforms. The container expects a persistent disk at `/data`, a stable `CIVIC_SECRET_KEY` set in the host's secret manager, and HTTPS with `COOKIE_SECURE=1`. Use `/healthz` for the host health check. The SQLite configuration is for a small, single-instance demo.

GitHub Pages only serves static files and cannot run the Flask backend. Store this source in GitHub and deploy the backend to a host that runs Python and supports persistent storage. Never commit `.env`, `instance/`, database files, or real user data. The `.env.example` file contains only placeholder settings.

A live service handling real identity information would need an approved election-authority integration and a security, privacy, legal, and operational review. This demo does not provide those capabilities.

## GitHub sharing

1. Create an empty repository on GitHub.
2. Upload the project source files. Keep `.gitignore`, `.gitattributes`, `README.md`, `requirements.txt`, `Dockerfile`, and `Procfile` in the repository.
3. Do not upload `.venv/`, `instance/`, `.env`, or any database backups.
4. No open-source license is included. Add one only if you want to grant others permission to reuse or distribute the code.

## API

- `POST /api/register` - validate details, create an account, and start a session.
- `POST /api/login` - sign in with Aadhaar number and password.
- `GET /api/me` - return the signed-in user's account details.
- `POST /api/logout` - end the current session.
- `GET /healthz` - host health check.
