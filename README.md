# RESCUE-CONNECT

![Python](https://img.shields.io/badge/Python-3.11-blue?logo=python)
![Flask](https://img.shields.io/badge/Flask-Backend-black?logo=flask)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi)
![HTML5](https://img.shields.io/badge/HTML5-Markup-E34F26?logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-Styling-1572B6?logo=css3&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-ES6-F7DF1E?logo=javascript&logoColor=black)
![Bootstrap](https://img.shields.io/badge/Bootstrap-5-7952B3?logo=bootstrap)
![SQLite](https://img.shields.io/badge/SQLite-Database-003B57?logo=sqlite)
![Google Maps API](https://img.shields.io/badge/Google_Maps-API-4285F4?logo=googlemaps)
![Twilio](https://img.shields.io/badge/Twilio-SMS-F22F46?logo=twilio)
![Socket.IO](https://img.shields.io/badge/Socket.IO-Real--Time-010101?logo=socketdotio)
![Scikit-learn](https://img.shields.io/badge/Scikit--learn-AI-F7931E?logo=scikitlearn)
![Chart.js](https://img.shields.io/badge/Chart.js-Visualization-FF6384?logo=chartdotjs)
![OpenWeather API](https://img.shields.io/badge/OpenWeather-API-EB6E4B)
![License](https://img.shields.io/badge/License-MIT-green)
![Status](https://img.shields.io/badge/Project-Active-success)
![Version](https://img.shields.io/badge/Version-1.0-blue)
![Contributions](https://img.shields.io/badge/Contributions-Welcome-brightgreen)
![Made With Love](https://img.shields.io/badge/Made%20with-❤-red)
![GitHub Stars](https://img.shields.io/github/stars/your-username/rescue-connect?style=social)
![GitHub Forks](https://img.shields.io/github/forks/your-username/rescue-connect?style=social)
![GitHub Issues](https://img.shields.io/github/issues/your-username/rescue-connect)
![GitHub Last Commit](https://img.shields.io/github/last-commit/your-username/rescue-connect)

# Smart Emergency Alert & Disaster Response System

A working full-stack prototype: Flask + SQLite backend, Bootstrap +
Leaflet + Chart.js frontend. Runs completely offline/locally with
**zero paid API keys required** — see "Simulated vs Live services" below.

## Quick Start

```bash
cd emergency-alert-system
pip install -r requirements.txt

# create the database and demo accounts (run once)
flask --app app seed

# run the app
python app.py
```

Open **http://localhost:5000**

### Demo logins (password: `password123`)
| Username     | Role      |
|--------------|-----------|
| admin        | Control room admin |
| citizen      | Citizen reporter |
| police1      | Police unit |
| fire1        | Fire department |
| hospital1    | Hospital / ambulance |
| volunteer1   | Community volunteer |

Or click **Register** to create your own account with any role.

## What's fully working out of the box

- **Role-based auth** (citizen / police / hospital / fire / admin / volunteer)
- **Emergency reporting** — type, description, photo/video/audio upload, GPS capture
- **One-click SOS button** (floating red button on citizen screens) — captures live location and creates a Critical-priority report instantly
- **Rule-based AI classification** — text is scanned for keywords to predict the emergency type and assign a priority (Critical/High/Medium/Low); see `classify_emergency()` in `app.py`
- **Voice emergency reporting** — uses the browser's built-in Web Speech API (Chrome/Edge) for voice-to-text, no server-side speech API needed
- **Fake/duplicate report detection** — flags repeated reports from the same user/location within a short time window
- **Live map** (Leaflet + free OpenStreetMap tiles) — all active reports, colour-coded by priority, a toggleable heatmap layer, and nearest hospital/police/fire/shelter lookup using GPS + haversine distance
- **Live dashboard & KPIs** for staff roles: total/active/resolved/critical/fake counts, available units
- **Analytics** — charts by type/priority/status, reports-per-day trend, average response time
- **Case tracking** — auto-generated incident numbers (`EMG-2026-xxxxxx`), full status timeline (Received → Verified → Rescue Team Assigned → On the Way → Reached → Resolved → Closed)
- **In-app + simulated SMS/Email notifications** to staff, admin and the reporter's emergency contacts on every status change (see `notify()` in `app.py`)
- **Live chat** per incident (citizen ↔ responder), polling-based
- **AI chatbot** — rule-based safety FAQ (CPR, flood/fire/earthquake safety, "how do I report")
- **QR emergency card** — auto-generated per user with blood group, medical conditions, emergency contacts
- **Volunteer management** — volunteers see open tasks, accept them, track assigned work
- **Multi-language UI** — English, Hindi, Odia, Tamil, Bengali, Telugu, Kannada, Marathi
- **Dark mode**
- **Disaster prediction** — flood/cyclone/heatwave risk derived from weather data
- **Offline mode** — reports queue in the browser's localStorage when offline and auto-sync when the connection returns
- **Report export** — CSV and PDF download of all incidents
- **Incident history** with search/filter by type, status, date, keyword

## Simulated vs. Live services

Some features in the original spec require **paid third-party accounts**.
The app is built so every feature chain (classify → notify → route → track)
works end-to-end using a simulation layer, and you can flip it to "live"
by editing `config.py`:

| Feature | Default (no keys needed) | To go live |
|---|---|---|
| SMS alerts | Printed to server console | Set `TWILIO_LIVE = True` + Twilio credentials in `config.py` |
| Email alerts | Printed to server console | Set `EMAIL_LIVE = True` + SMTP credentials in `config.py` |
| Weather / disaster prediction | Deterministic mock data | Set `WEATHER_LIVE = True` + `OPENWEATHER_API_KEY` |
| Maps | Free Leaflet + OpenStreetMap | Optionally swap in Google Maps JS API using `GOOGLE_MAPS_API_KEY` |
| AI classification | Keyword/rule-based NLP (transparent, fast, no GPU) | Swap `classify_emergency()` for a call to a trained model/LLM API |
| Video calls | Not implemented (needs WebRTC/TURN infrastructure) | Add a service like Twilio Video / Agora / Daily.co |

## Project structure

```
app.py              Flask app: models, routes, AI logic, notifications
config.py            Third-party integration stubs (SMS/email/weather)
translations.json    UI strings for 8 languages
templates/            Jinja2 HTML templates
static/css/style.css  Styling incl. dark mode & SOS button
static/js/app.js      Geolocation, SOS, offline queue, notification polling
```

## Notes

- Database is SQLite (`emergency.db`) — fine for a demo/capstone project; swap
  `SQLALCHEMY_DATABASE_URI` in `app.py` for Postgres/MySQL in production.
- Uploaded files are stored under `static/uploads/`.
- This is a portfolio/capstone-grade prototype, not a production emergency
  system — real deployments need HTTPS, rate limiting, verified identity
  for police/hospital/fire accounts, and a genuine 24/7 ops backend.
