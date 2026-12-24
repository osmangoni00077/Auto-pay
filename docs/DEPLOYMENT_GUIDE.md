# Deployment Guide & Free Hosting Limitations

## 1. Host the Python Telegram Bot + API Server (Single Process)
Everything lives in `telegram_bot/` (just `bot.py` and `requirements.txt`):
```bash
cd telegram_bot
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN="your_bot_token_from_botfather"
export BACKEND_BASE_URL="https://your-hosted-domain.com"
export PORT=8000
python bot.py
```
On startup, `bot.py` automatically creates the SQLite database (`data/payverify.sqlite`), starts the FastAPI server for the Android App and Merchant APIs, and starts the Telegram Bot polling loop together.

## 2. Connect the Android App
1. Build the APK via GitHub Actions (`.github/workflows/build-apk.yml`).
2. Inside Telegram Bot, tap **App Download -> Generate Connect Code**.
3. Open the Android App, enter your hosted `BACKEND_BASE_URL` and the 6-digit Connect Code, and tap **Connect**.
4. Whenever a bKash or Nagad payment SMS arrives, the Android App sends it to your hosted `bot.py` server and you receive a Telegram alert immediately.

## 3. Free Hosting Limitations
If hosted on free tiers (Render Free, Railway Trial, Koyeb Free, Fly.io Free):
- **Sleep / Cold Starts**: Free web services sleep after ~15 minutes of inactivity, which pauses Telegram bot polling and delays incoming Android SMS notifications by 30–50 seconds.
- **Ephemeral Disk Reset**: Container restarts wipe local SQLite files unless a persistent disk/volume is mounted.
- **HTTPS Required**: Android 9+ requires HTTPS (`usesCleartextTraffic="false"`), so always use your host's `https://` URL.
