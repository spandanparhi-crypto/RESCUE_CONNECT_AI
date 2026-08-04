"""
Configuration + third-party integration stubs.

Everything here runs in SIMULATION mode by default (prints/logs instead of
calling a paid API) so the app works with zero external accounts. To go
live, fill in the credentials below and flip the corresponding *_LIVE flag.
"""
import os
import random

SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

# ---- Twilio SMS -------------------------------------------------------
TWILIO_LIVE = False
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "")

# ---- Email (SMTP) -------------------------------------------------------
EMAIL_LIVE = False
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")

# ---- OpenWeather --------------------------------------------------------
WEATHER_LIVE = False
OPENWEATHER_API_KEY = os.environ.get("OPENWEATHER_API_KEY", "")

# ---- Google Maps (optional; app defaults to free Leaflet+OSM instead) --
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")


def send_sms(phone, message):
    """SIMULATED unless TWILIO_LIVE=True and credentials are set."""
    if TWILIO_LIVE and TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN:
        try:
            from twilio.rest import Client
            client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            client.messages.create(body=message, from_=TWILIO_FROM_NUMBER, to=phone)
            return True
        except Exception as e:
            print(f"[SMS ERROR] {e}")
            return False
    print(f"[SIMULATED SMS] -> {phone}: {message}")
    return True


def send_email(email, message):
    """SIMULATED unless EMAIL_LIVE=True and SMTP credentials are set."""
    if EMAIL_LIVE and SMTP_HOST and SMTP_USER:
        try:
            import smtplib
            from email.mime.text import MIMEText
            msg = MIMEText(message)
            msg["Subject"] = "Emergency Alert System Notification"
            msg["From"] = SMTP_USER
            msg["To"] = email
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
                server.starttls()
                server.login(SMTP_USER, SMTP_PASS)
                server.send_message(msg)
            return True
        except Exception as e:
            print(f"[EMAIL ERROR] {e}")
            return False
    print(f"[SIMULATED EMAIL] -> {email}: {message}")
    return True


def get_weather(lat, lng):
    """Returns live OpenWeather data if WEATHER_LIVE + API key are set,
    otherwise a deterministic pseudo-random mock so the UI/prediction
    logic is always fully functional in demos."""
    if WEATHER_LIVE and OPENWEATHER_API_KEY:
        try:
            import requests
            r = requests.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={"lat": lat, "lng": lng, "appid": OPENWEATHER_API_KEY, "units": "metric"},
                timeout=5,
            )
            d = r.json()
            return {
                "temp_c": d["main"]["temp"],
                "rainfall_mm": d.get("rain", {}).get("1h", 0),
                "wind_kmh": d["wind"]["speed"] * 3.6,
                "condition": d["weather"][0]["description"],
                "source": "OpenWeather (live)",
            }
        except Exception as e:
            print(f"[WEATHER ERROR] {e}")

    seed = int(((lat or 0) + (lng or 0)) * 1000) % 1000
    rnd = random.Random(seed)
    return {
        "temp_c": round(24 + rnd.random() * 14, 1),
        "rainfall_mm": round(rnd.random() * 70, 1),
        "wind_kmh": round(rnd.random() * 80, 1),
        "condition": rnd.choice(["Clear sky", "Partly cloudy", "Overcast", "Light rain", "Thunderstorm"]),
        "source": "Simulated (set WEATHER_LIVE + OPENWEATHER_API_KEY in config.py for live data)",
    }
