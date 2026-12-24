# PayVerify Architecture (Headless Telegram Bot + Android App)

## 1. No Webpage in Production
PayVerify has **no web dashboard or admin webpage**. Everything is hosted inside a single Python service (`telegram_bot/bot.py`) which runs:
1. **aiogram 3 Telegram Bot**: The complete 6-button Control Panel (`Profile`, `App Download`, `Support / Help`, `Key Generate`, `Custom Amount`, `Payment Method`) + instant Telegram notifications whenever the Android App connects, reads a bKash/Nagad SMS, or verifies a payment.
2. **FastAPI Headless API**: `/api/v1/*` for merchant websites/bots/software and `/api/android/*` for Android App pairing and SMS syncing (auto-creating SQLite tables on startup).

## 2. Folder Structure
- `telegram_bot/` (**2 files only**): `bot.py` + `requirements.txt`
- `android_app/`: Minimal Kotlin **Connect & Check** Android SMS Reader app
- `.github/workflows/build-apk.yml`: Automated GitHub Actions APK build
- `tests/test_system.py`: Automated 2-member isolation, SMS parsing, and duplicate TrxID tests
