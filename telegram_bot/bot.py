import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import platform
import re
import secrets
import socket
import sqlite3
import stat
import time
import urllib.request
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple
from urllib.parse import urlparse

import httpx
import uvicorn
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

load_dotenv()

# ==============================================================================
# 1. CONFIGURATION & SQLITE DATABASE (AUTO-CREATED)
# ==============================================================================

# Optional direct token slot for private hosting (keep placeholder before pushing to public GitHub)
BOT_TOKEN = "PASTE_YOUR_BOT_TOKEN_HERE"
TELEGRAM_BOT_TOKEN = (
    BOT_TOKEN.strip()
    if BOT_TOKEN.strip() and BOT_TOKEN.strip() != "PASTE_YOUR_BOT_TOKEN_HERE"
    else os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
)

DB_PATH = Path(os.getenv("SQLITE_DB_PATH", "data/payverify.sqlite"))
PORT = int(
    os.getenv("PORT")
    or os.getenv("SERVER_PORT")
    or os.getenv("APP_PORT")
    or os.getenv("P_SERVER_PORT")
    or "8000"
)


def detect_public_base_url() -> str:
    for env_key in ("BACKEND_BASE_URL", "RENDER_EXTERNAL_URL", "RAILWAY_STATIC_URL"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val.rstrip("/")
    for domain_key in ("RAILWAY_PUBLIC_DOMAIN", "KOYEB_PUBLIC_DOMAIN", "REPLIT_DEV_DOMAIN"):
        dom = os.getenv(domain_key, "").strip()
        if dom:
            return f"https://{dom.strip('/')}"
    fly_app = os.getenv("FLY_APP_NAME", "").strip()
    if fly_app:
        return f"https://{fly_app}.fly.dev"
    # Fallback when hosting without any domain: detect server public IPv4 + port
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=3) as resp:
            public_ip = resp.read().decode("utf-8").strip()
            if public_ip:
                return f"http://{public_ip}:{PORT}"
    except Exception:
        pass
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        local_ip = sock.getsockname()[0]
        sock.close()
        return f"http://{local_ip}:{PORT}"
    except Exception:
        return f"http://127.0.0.1:{PORT}"


PUBLIC_BASE_URL = detect_public_base_url()
ACTIVE_PORT: int = PORT
TUNNEL_BASE_URL: Optional[str] = None
TUNNEL_ERROR: Optional[str] = None
_TUNNEL_LOCK: Optional[asyncio.Lock] = None
_TUNNEL_PROC: Optional[asyncio.subprocess.Process] = None
api_listen_error: Optional[str] = None


def build_connect_key(base_url: str, pairing_code: str) -> str:
    raw = f"{base_url}|{pairing_code}".encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"PV1-{encoded}"
APP_DOWNLOAD_LINK = os.getenv(
    "APP_DOWNLOAD_LINK",
    "https://github.com/your-org/payverify/releases/latest/download/app-debug.apk",
)
SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "https://t.me/payverify_support")

bot_instance: Optional[Bot] = None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_code TEXT UNIQUE NOT NULL,
                telegram_user_id TEXT UNIQUE NOT NULL,
                username TEXT NOT NULL,
                full_name TEXT NOT NULL,
                account_status TEXT NOT NULL DEFAULT 'ACTIVE',
                custom_amount REAL NOT NULL DEFAULT 100.0,
                api_connection_verified INTEGER NOT NULL DEFAULT 0,
                last_api_test_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                key_prefix TEXT NOT NULL,
                key_hash TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL,
                revoked_at TEXT,
                last_used_at TEXT
            );

            CREATE TABLE IF NOT EXISTS payment_methods (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                provider TEXT NOT NULL,
                account_number TEXT NOT NULL,
                payment_type TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                instructions TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(member_id, provider)
            );

            CREATE TABLE IF NOT EXISTS payment_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payment_id TEXT UNIQUE NOT NULL,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                order_id TEXT NOT NULL,
                amount REAL NOT NULL,
                amount_source TEXT NOT NULL,
                provider TEXT NOT NULL,
                payment_type TEXT NOT NULL,
                payment_number TEXT NOT NULL,
                instructions TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                verification_mode TEXT,
                submitted_trx_id TEXT,
                failure_reason TEXT,
                expires_at TEXT NOT NULL,
                verified_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(member_id, order_id)
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                payment_request_id INTEGER NOT NULL REFERENCES payment_requests(id) ON DELETE CASCADE,
                payment_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                trx_id TEXT UNIQUE NOT NULL,
                amount REAL NOT NULL,
                payment_type TEXT NOT NULL,
                verification_status TEXT NOT NULL,
                verification_method TEXT NOT NULL DEFAULT 'SMS-Matched Verification',
                sms_record_id INTEGER REFERENCES sms_records(id),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sms_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                device_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                trx_id TEXT NOT NULL,
                amount REAL NOT NULL,
                transaction_type TEXT NOT NULL,
                sms_received_at TEXT NOT NULL,
                matched_payment_id TEXT,
                consumed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(member_id, provider, trx_id)
            );

            CREATE TABLE IF NOT EXISTS reader_devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                device_id TEXT UNIQUE NOT NULL,
                device_name TEXT NOT NULL,
                pairing_code TEXT,
                pairing_token_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PAIRED',
                last_sync_at TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS webhook_settings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER UNIQUE NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                webhook_url TEXT NOT NULL DEFAULT '',
                secret_key TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS webhook_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                event TEXT NOT NULL,
                payment_id TEXT,
                webhook_url TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                signature TEXT NOT NULL,
                attempt_count INTEGER NOT NULL DEFAULT 1,
                http_status INTEGER,
                delivery_status TEXT NOT NULL,
                response_body TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
                endpoint TEXT NOT NULL,
                method TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                latency_ms INTEGER NOT NULL,
                error_message TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS support_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bot_config (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )


def has_explicit_cloud_url() -> bool:
    for env_key in (
        "BACKEND_BASE_URL",
        "RENDER_EXTERNAL_URL",
        "RAILWAY_STATIC_URL",
        "RAILWAY_PUBLIC_DOMAIN",
        "KOYEB_PUBLIC_DOMAIN",
        "REPLIT_DEV_DOMAIN",
        "FLY_APP_NAME",
    ):
        if os.getenv(env_key, "").strip():
            return True
    return False


def get_effective_base_url() -> str:
    try:
        with db_session() as conn:
            row = conn.execute("SELECT value FROM bot_config WHERE key = 'server_url'").fetchone()
            if row and row["value"].strip():
                return row["value"].strip().rstrip("/")
    except Exception:
        pass
    if TUNNEL_BASE_URL:
        return TUNNEL_BASE_URL
    return PUBLIC_BASE_URL


async def check_server_reachability(base_url: str) -> Tuple[bool, str]:
    if api_listen_error:
        return False, f"API server port {ACTIVE_PORT} failed to bind ({api_listen_error})"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            res = await client.get(f"{base_url.rstrip('/')}/health")
            if res.status_code == 200:
                return True, "Reachable"
            return False, f"HTTP {res.status_code}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _cloudflared_download_url() -> Optional[str]:
    if platform.system().lower() != "linux":
        return None
    arch = platform.machine().lower()
    if arch in ("x86_64", "amd64"):
        return "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
    if arch in ("aarch64", "arm64"):
        return "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64"
    return None


def _ensure_cloudflared_binary() -> Path:
    url = _cloudflared_download_url()
    if not url:
        raise RuntimeError(f"Auto-tunnel unsupported on {platform.system()} {platform.machine()}")
    bin_path = DB_PATH.parent / "cloudflared"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    if not bin_path.exists() or bin_path.stat().st_size < 1_000_000:
        logging.info("Downloading cloudflared for automatic HTTPS tunnel...")
        urllib.request.urlretrieve(url, str(bin_path))
    mode = bin_path.stat().st_mode
    bin_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return bin_path


async def _drain_stream(stream: Optional[asyncio.StreamReader]) -> None:
    if not stream:
        return
    try:
        while await stream.readline():
            pass
    except Exception:
        pass


async def ensure_public_tunnel() -> Optional[str]:
    global TUNNEL_BASE_URL, TUNNEL_ERROR, _TUNNEL_LOCK, _TUNNEL_PROC
    if _TUNNEL_LOCK is None:
        _TUNNEL_LOCK = asyncio.Lock()

    async with _TUNNEL_LOCK:
        if TUNNEL_BASE_URL and _TUNNEL_PROC and _TUNNEL_PROC.returncode is None:
            return TUNNEL_BASE_URL

        # Skip tunnel if user manually configured server_url or a cloud domain is present
        try:
            with db_session() as conn:
                row = conn.execute("SELECT value FROM bot_config WHERE key = 'server_url'").fetchone()
                if row and row["value"].strip():
                    return None
        except Exception:
            pass

        if has_explicit_cloud_url() and ACTIVE_PORT == PORT:
            ok, _ = await check_server_reachability(PUBLIC_BASE_URL)
            if ok:
                return None

        if ACTIVE_PORT == PORT:
            ok, _ = await check_server_reachability(PUBLIC_BASE_URL)
            if ok:
                logging.info("Direct public URL is reachable: %s", PUBLIC_BASE_URL)
                return None

        try:
            bin_path = await asyncio.to_thread(_ensure_cloudflared_binary)
            proc = await asyncio.create_subprocess_exec(
                str(bin_path),
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{ACTIVE_PORT}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _TUNNEL_PROC = proc
            found_url: Optional[str] = None
            deadline = time.monotonic() + 25.0
            pattern = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)

            while time.monotonic() < deadline:
                if proc.returncode is not None:
                    break
                if proc.stderr is None:
                    break
                try:
                    raw_line = await asyncio.wait_for(proc.stderr.readline(), timeout=1.5)
                except asyncio.TimeoutError:
                    continue
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", errors="ignore")
                match = pattern.search(line)
                if match:
                    found_url = match.group(0).rstrip("/")
                    break

            if found_url:
                TUNNEL_BASE_URL = found_url
                TUNNEL_ERROR = None
                asyncio.create_task(_drain_stream(proc.stdout))
                asyncio.create_task(_drain_stream(proc.stderr))
                logging.info("Automatic HTTPS Tunnel Ready: %s -> http://127.0.0.1:%s", found_url, ACTIVE_PORT)
                return found_url

            TUNNEL_ERROR = "Tunnel URL did not appear in time"
            if proc.returncode is None:
                proc.terminate()
        except Exception as exc:
            TUNNEL_ERROR = str(exc) or type(exc).__name__
            logging.warning("Auto-tunnel failed: %s", TUNNEL_ERROR)
        return None


# ==============================================================================
# 2. SECURITY, SMS PARSER & WEBHOOK DISPATCHER
# ==============================================================================

_RATE_BUCKETS: Dict[str, List[float]] = defaultdict(list)


def hash_secret(raw_value: str) -> str:
    return hashlib.sha256(raw_value.encode("utf-8")).hexdigest()


def generate_api_key() -> Tuple[str, str, str]:
    raw_key = f"pv_live_{secrets.token_hex(24)}"
    prefix = f"{raw_key[:14]}...{raw_key[-4:]}"
    return raw_key, prefix, hash_secret(raw_key)


def generate_device_token() -> Tuple[str, str]:
    raw_token = f"pv_dev_{secrets.token_hex(24)}"
    return raw_token, hash_secret(raw_token)


def generate_webhook_secret() -> str:
    return f"whsec_{secrets.token_hex(24)}"


def sign_webhook_payload(secret: str, timestamp: str, payload_json: str) -> str:
    return hmac.new(secret.encode("utf-8"), f"{timestamp}.{payload_json}".encode("utf-8"), hashlib.sha256).hexdigest()


def is_allowed_webhook_url(url: str) -> Tuple[bool, Optional[str]]:
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "Invalid URL"
    if parsed.scheme not in ("http", "https"):
        return False, "Only http:// and https:// URLs are permitted"
    host = (parsed.hostname or "").lower()
    if not host or host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "169.254.169.254") or host.endswith(".local"):
        return False, "Loopback and link-local hosts are blocked"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False, "Private network IPs are blocked"
    except ValueError:
        pass
    return True, None


def check_rate_limit(bucket: str, max_requests: int = 90, window_seconds: int = 60) -> bool:
    now = time.time()
    recent = [ts for ts in _RATE_BUCKETS[bucket] if now - ts < window_seconds]
    if len(recent) >= max_requests:
        _RATE_BUCKETS[bucket] = recent
        return False
    recent.append(now)
    _RATE_BUCKETS[bucket] = recent
    return True


def parse_mobile_wallet_sms(raw_text: str, sender_hint: str = "") -> dict:
    text = raw_text.strip()
    if not text:
        return {"relevant": False, "reason": "Empty SMS"}
    lower = text.lower()
    sender_lower = sender_hint.lower()

    provider = None
    if "nagad" in sender_lower or "nagad" in lower or "money received" in lower or "txnid" in lower:
        provider = "Nagad"
    elif "bkash" in sender_lower or "bkash" in lower or "you have received tk" in lower or "trxid" in lower:
        provider = "bKash"
    if not provider:
        return {"relevant": False, "reason": "Not a recognized bKash or Nagad SMS"}
    if "cash out" in lower or "cash-out" in lower:
        return {"relevant": False, "reason": "Cash Out SMS ignored"}

    tx_type = None
    if "received payment" in lower or "payment received" in lower:
        tx_type = "Payment"
    elif "received tk" in lower or "money received" in lower or "send money" in lower:
        tx_type = "Send Money"
    if not tx_type:
        return {"relevant": False, "reason": "Not an incoming Send Money or Payment SMS"}

    amt_match = re.search(r"(?:amount\s*:?\s*)?tk\.?\s*([0-9,]+(?:\.[0-9]{1,2})?)", text, re.IGNORECASE)
    if not amt_match:
        return {"relevant": False, "reason": "Amount not found"}
    amount = float(amt_match.group(1).replace(",", ""))
    if amount <= 0:
        return {"relevant": False, "reason": "Invalid amount"}

    trx_match = re.search(r"(?:trxid|txnid|trx\s*id|txn\s*id)\s*:?\s*([A-Z0-9]{6,20})", text, re.IGNORECASE)
    if not trx_match:
        return {"relevant": False, "reason": "Transaction ID not found"}

    return {
        "relevant": True,
        "provider": provider,
        "trx_id": trx_match.group(1).upper(),
        "amount": amount,
        "transaction_type": tx_type,
    }


async def notify_member_telegram(member_id: int, text: str) -> None:
    if bot_instance is None:
        return
    with db_session() as conn:
        row = conn.execute("SELECT telegram_user_id FROM members WHERE id = ?", (member_id,)).fetchone()
    if not row:
        return
    try:
        await bot_instance.send_message(chat_id=int(row["telegram_user_id"]), text=text)
    except Exception as exc:
        logging.warning("Telegram notify failed: %s", exc)


async def dispatch_webhook(member_id: int, event: str, payment_id: str, data: dict) -> dict:
    with db_session() as conn:
        setting = conn.execute(
            "SELECT webhook_url, secret_key, enabled FROM webhook_settings WHERE member_id = ?",
            (member_id,),
        ).fetchone()
    if not setting or not setting["enabled"] or not setting["webhook_url"]:
        return {"delivered": False, "status": "SKIPPED"}

    webhook_url = setting["webhook_url"]
    ok, reason = is_allowed_webhook_url(webhook_url)
    timestamp = utc_now()
    payload_json = json.dumps({"event": event, "payment_id": payment_id, "timestamp": timestamp, "data": data})
    if not ok:
        with db_session() as conn:
            conn.execute(
                "INSERT INTO webhook_logs (member_id, event, payment_id, webhook_url, payload_json, signature, attempt_count, delivery_status, response_body, created_at) VALUES (?, ?, ?, ?, ?, 'blocked', 1, 'FAILED', ?, ?)",
                (member_id, event, payment_id, webhook_url, payload_json, reason, timestamp),
            )
        return {"delivered": False, "status": "FAILED", "reason": reason}

    signature = sign_webhook_payload(setting["secret_key"], timestamp, payload_json)
    http_status = None
    response_body = ""
    delivered = False
    attempts = 0
    async with httpx.AsyncClient(timeout=4.0) as client:
        for _ in range(2):
            attempts += 1
            try:
                res = await client.post(
                    webhook_url,
                    content=payload_json,
                    headers={
                        "Content-Type": "application/json",
                        "X-PayVerify-Event": event,
                        "X-PayVerify-Timestamp": timestamp,
                        "X-PayVerify-Signature": f"sha256={signature}",
                    },
                )
                http_status = res.status_code
                response_body = res.text[:500]
                if 200 <= res.status_code < 300:
                    delivered = True
                    break
            except Exception as exc:
                response_body = str(exc)[:500]

    delivery_status = "DELIVERED" if delivered else "FAILED"
    with db_session() as conn:
        conn.execute(
            "INSERT INTO webhook_logs (member_id, event, payment_id, webhook_url, payload_json, signature, attempt_count, http_status, delivery_status, response_body, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (member_id, event, payment_id, webhook_url, payload_json, signature, attempts, http_status, delivery_status, response_body, utc_now()),
        )
    return {"delivered": delivered, "status": delivery_status, "http_status": http_status}


# ==============================================================================
# 3. FASTAPI HEADLESS BACKEND (NO WEBPAGE — API + ANDROID APP ENDPOINTS ONLY)
# ==============================================================================

api_app = FastAPI(title="PayVerify API", docs_url=None, redoc_url=None, openapi_url=None)


def get_authenticated_member(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict:
    raw_key = ""
    if authorization and authorization.lower().startswith("bearer "):
        raw_key = authorization[7:].strip()
    elif x_api_key:
        raw_key = x_api_key.strip()
    if not raw_key:
        raise HTTPException(status_code=401, detail="Missing API Key")

    key_hash = hash_secret(raw_key)
    if not check_rate_limit(f"api:{key_hash}"):
        raise HTTPException(status_code=429, detail="Rate limit exceeded")

    with db_session() as conn:
        key_row = conn.execute("SELECT id, member_id, status FROM api_keys WHERE key_hash = ?", (key_hash,)).fetchone()
        if not key_row or key_row["status"] != "ACTIVE":
            raise HTTPException(status_code=401, detail="Invalid or revoked API Key")
        member = conn.execute("SELECT * FROM members WHERE id = ?", (key_row["member_id"],)).fetchone()
        if not member or member["account_status"] != "ACTIVE":
            raise HTTPException(status_code=403, detail="Account inactive")
        conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (utc_now(), key_row["id"]))
        conn.execute(
            "INSERT INTO api_logs (member_id, endpoint, method, status_code, latency_ms, created_at) VALUES (?, ?, ?, 200, 1, ?)",
            (member["id"], request.url.path, request.method, utc_now()),
        )
        return dict(member)


class CreatePaymentBody(BaseModel):
    order_id: str = Field(min_length=2, max_length=64)
    amount: float = Field(gt=0, le=500000)
    provider: Literal["bKash", "Nagad"]


class VerifyPaymentBody(BaseModel):
    payment_id: str
    trx_id: str = Field(min_length=6, max_length=20)


class WebhookUpdateBody(BaseModel):
    webhook_url: str
    enabled: bool = True


class AndroidPairBody(BaseModel):
    pairing_code: str
    device_name: str = "Android Phone"


class AndroidSmsBody(BaseModel):
    device_id: str
    provider: Literal["bKash", "Nagad"]
    trx_id: str
    amount: float = Field(gt=0)
    transaction_type: Literal["Send Money", "Payment"]
    sms_received_at: str


@api_app.get("/")
def root_status():
    return {"service": "PayVerify Telegram Bot & API", "status": "running", "web_ui": False}


@api_app.get("/health")
def health_check():
    return {"ok": True}


@api_app.get("/api/v1/connection-test")
def api_connection_test(member: dict = Depends(get_authenticated_member)):
    now = utc_now()
    with db_session() as conn:
        conn.execute(
            "UPDATE members SET api_connection_verified = 1, last_api_test_at = ?, updated_at = ? WHERE id = ?",
            (now, now, member["id"]),
        )
    return {"connected": True, "member_id": member["member_code"], "username": member["username"], "tested_at": now}


@api_app.get("/api/v1/account")
def api_account(member: dict = Depends(get_authenticated_member)):
    with db_session() as conn:
        stats = conn.execute(
            "SELECT COUNT(*) as total, SUM(CASE WHEN status='VERIFIED' THEN 1 ELSE 0 END) as verified FROM payment_requests WHERE member_id = ?",
            (member["id"],),
        ).fetchone()
    return {
        "member_id": member["member_code"],
        "username": member["username"],
        "account_status": member["account_status"],
        "custom_amount": member["custom_amount"],
        "total_payments": stats["total"] or 0,
        "verified_payments": stats["verified"] or 0,
    }


@api_app.get("/api/v1/payment-methods")
def api_payment_methods(member: dict = Depends(get_authenticated_member)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT provider, account_number, payment_type, enabled, instructions FROM payment_methods WHERE member_id = ? AND enabled = 1",
            (member["id"],),
        ).fetchall()
    return {"payment_methods": [dict(r) for r in rows]}


@api_app.post("/api/v1/payments/create", status_code=201)
async def api_create_payment(body: CreatePaymentBody, member: dict = Depends(get_authenticated_member)):
    now_dt = datetime.now(timezone.utc)
    expires_at = (now_dt + timedelta(minutes=30)).isoformat()
    payment_id = f"PAY-{secrets.token_hex(4).upper()}"

    with db_session() as conn:
        method = conn.execute(
            "SELECT * FROM payment_methods WHERE member_id = ? AND provider = ? AND enabled = 1",
            (member["id"], body.provider),
        ).fetchone()
        if not method:
            raise HTTPException(status_code=400, detail=f"{body.provider} is not enabled for your account")
        if method["payment_type"] == "Cash Out":
            raise HTTPException(status_code=400, detail="Cash Out cannot be used as customer payment method")
        dup = conn.execute(
            "SELECT payment_id FROM payment_requests WHERE member_id = ? AND order_id = ?",
            (member["id"], body.order_id.strip()),
        ).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail="Order ID already exists for your account")
        conn.execute(
            "INSERT INTO payment_requests (payment_id, member_id, order_id, amount, amount_source, provider, payment_type, payment_number, instructions, status, expires_at, created_at) VALUES (?, ?, ?, ?, 'DYNAMIC', ?, ?, ?, ?, 'PENDING', ?, ?)",
            (
                payment_id,
                member["id"],
                body.order_id.strip(),
                body.amount,
                body.provider,
                method["payment_type"],
                method["account_number"],
                method["instructions"],
                expires_at,
                now_dt.isoformat(),
            ),
        )

    await dispatch_webhook(member["id"], "payment.created", payment_id, {"order_id": body.order_id, "amount": body.amount, "provider": body.provider, "status": "PENDING"})
    await dispatch_webhook(member["id"], "payment.pending", payment_id, {"order_id": body.order_id, "amount": body.amount, "status": "PENDING"})
    return {
        "payment_id": payment_id,
        "order_id": body.order_id.strip(),
        "amount": body.amount,
        "provider": body.provider,
        "payment_type": method["payment_type"],
        "payment_number": method["account_number"],
        "instructions": method["instructions"],
        "expires_at": expires_at,
        "status": "PENDING",
    }


@api_app.get("/api/v1/payments/{payment_id}")
def api_check_payment(payment_id: str, member: dict = Depends(get_authenticated_member)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM payment_requests WHERE payment_id = ? AND member_id = ?",
            (payment_id, member["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Payment not found for this account")
    return dict(row)


@api_app.post("/api/v1/payments/verify")
async def api_verify_payment(body: VerifyPaymentBody, member: dict = Depends(get_authenticated_member)):
    clean_trx = body.trx_id.strip().upper()
    now = utc_now()
    with db_session() as conn:
        payment = conn.execute(
            "SELECT * FROM payment_requests WHERE payment_id = ? AND member_id = ?",
            (body.payment_id.strip(), member["id"]),
        ).fetchone()
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found for this account")
        if payment["status"] == "VERIFIED":
            raise HTTPException(status_code=409, detail="Already verified")
        if payment["expires_at"] < now:
            conn.execute("UPDATE payment_requests SET status = 'EXPIRED' WHERE id = ?", (payment["id"],))
            raise HTTPException(status_code=400, detail="Payment expired")

        if conn.execute("SELECT id FROM transactions WHERE trx_id = ?", (clean_trx,)).fetchone():
            conn.execute("UPDATE payment_requests SET status = 'FAILED', submitted_trx_id = ?, failure_reason = 'Duplicate TrxID' WHERE id = ?", (clean_trx, payment["id"]))
            raise HTTPException(status_code=409, detail="Duplicate TrxID rejected")

        sms = conn.execute("SELECT * FROM sms_records WHERE member_id = ? AND trx_id = ?", (member["id"], clean_trx)).fetchone()
        if not sms:
            return {"payment_id": payment["payment_id"], "verification_status": "NOT FOUND", "payment_status": "PENDING"}

        if sms["consumed"] or sms["provider"] != payment["provider"] or abs(sms["amount"] - payment["amount"]) > 0.01 or sms["transaction_type"] != payment["payment_type"]:
            conn.execute("UPDATE payment_requests SET status = 'FAILED', submitted_trx_id = ?, failure_reason = 'SMS mismatch' WHERE id = ?", (clean_trx, payment["id"]))
            await dispatch_webhook(member["id"], "payment.failed", payment["payment_id"], {"trx_id": clean_trx, "status": "FAILED"})
            raise HTTPException(status_code=422, detail="SMS details do not match payment request")

        conn.execute(
            "UPDATE payment_requests SET status = 'VERIFIED', verification_mode = 'SMS_MATCHED', submitted_trx_id = ?, verified_at = ? WHERE id = ?",
            (clean_trx, now, payment["id"]),
        )
        conn.execute("UPDATE sms_records SET consumed = 1, matched_payment_id = ? WHERE id = ?", (payment["payment_id"], sms["id"]))
        conn.execute(
            "INSERT INTO transactions (member_id, payment_request_id, payment_id, order_id, provider, trx_id, amount, payment_type, verification_status, verification_method, sms_record_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED', 'SMS-Matched Verification', ?, ?)",
            (member["id"], payment["id"], payment["payment_id"], payment["order_id"], payment["provider"], clean_trx, payment["amount"], payment["payment_type"], sms["id"], now),
        )

    await dispatch_webhook(member["id"], "payment.verified", payment["payment_id"], {"order_id": payment["order_id"], "trx_id": clean_trx, "amount": payment["amount"], "status": "VERIFIED"})
    await notify_member_telegram(
        member["id"],
        f"Payment Verified (SMS-Matched Verification)\nPayment ID: {payment['payment_id']}\nOrder ID: {payment['order_id']}\nAmount: {payment['amount']} BDT ({payment['provider']})\nTrxID: {clean_trx}",
    )
    return {
        "payment_id": payment["payment_id"],
        "order_id": payment["order_id"],
        "trx_id": clean_trx,
        "verification_status": "VERIFIED",
        "verification_method": "SMS-Matched Verification",
    }


@api_app.get("/api/v1/transactions")
def api_transactions(member: dict = Depends(get_authenticated_member)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM transactions WHERE member_id = ? ORDER BY id DESC LIMIT 100", (member["id"],)).fetchall()
    return {"transactions": [dict(r) for r in rows]}


@api_app.put("/api/v1/webhook")
def api_update_webhook(body: WebhookUpdateBody, member: dict = Depends(get_authenticated_member)):
    if body.webhook_url:
        ok, reason = is_allowed_webhook_url(body.webhook_url)
        if not ok:
            raise HTTPException(status_code=400, detail=reason)
    now = utc_now()
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM webhook_settings WHERE member_id = ?", (member["id"],)).fetchone()
        if existing:
            conn.execute("UPDATE webhook_settings SET webhook_url = ?, enabled = ?, updated_at = ? WHERE member_id = ?", (body.webhook_url, 1 if body.enabled else 0, now, member["id"]))
        else:
            conn.execute("INSERT INTO webhook_settings (member_id, webhook_url, secret_key, enabled, updated_at) VALUES (?, ?, ?, ?, ?)", (member["id"], body.webhook_url, generate_webhook_secret(), 1 if body.enabled else 0, now))
    return {"updated": True}


@api_app.post("/api/android/pair")
async def android_pair(body: AndroidPairBody):
    now = utc_now()
    raw_token, token_hash = generate_device_token()
    with db_session() as conn:
        device = conn.execute(
            "SELECT * FROM reader_devices WHERE pairing_code = ? AND status != 'DISCONNECTED' ORDER BY id DESC LIMIT 1",
            (body.pairing_code.strip(),),
        ).fetchone()
        if not device:
            raise HTTPException(status_code=404, detail="Invalid or expired connect code")
        conn.execute(
            "UPDATE reader_devices SET pairing_token_hash = ?, device_name = ?, status = 'ACTIVE', last_sync_at = ?, last_error = NULL, updated_at = ? WHERE id = ?",
            (token_hash, body.device_name.strip() or "Android Phone", now, now, device["id"]),
        )
        member_id = device["member_id"]
        device_id = device["device_id"]

    await notify_member_telegram(member_id, f"Android App Connected!\nDevice: {body.device_name} ({device_id})\nSMS checking is now active.")
    return {"paired": True, "device_id": device_id, "device_token": raw_token, "status": "ACTIVE"}


@api_app.post("/api/android/sms-ingest")
async def android_sms_ingest(body: AndroidSmsBody, authorization: str = Header(...)):
    token = authorization.replace("Bearer ", "").strip()
    token_hash = hash_secret(token)
    clean_trx = body.trx_id.strip().upper()
    now = utc_now()

    with db_session() as conn:
        device = conn.execute(
            "SELECT * FROM reader_devices WHERE device_id = ? AND pairing_token_hash = ?",
            (body.device_id, token_hash),
        ).fetchone()
        if not device or device["status"] != "ACTIVE":
            raise HTTPException(status_code=403, detail="Device not connected or paused")
        try:
            conn.execute(
                "INSERT INTO sms_records (member_id, device_id, provider, trx_id, amount, transaction_type, sms_received_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (device["member_id"], body.device_id, body.provider, clean_trx, body.amount, body.transaction_type, body.sms_received_at, now),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Duplicate SMS TrxID already recorded")
        conn.execute("UPDATE reader_devices SET last_sync_at = ?, last_error = NULL, updated_at = ? WHERE id = ?", (now, now, device["id"]))
        member_id = device["member_id"]

    await notify_member_telegram(
        member_id,
        f"New Payment SMS Detected\nProvider: {body.provider} ({body.transaction_type})\nAmount: {body.amount} BDT\nTrxID: {clean_trx}",
    )
    return {"accepted": True, "trx_id": clean_trx}


# ==============================================================================
# 4. TELEGRAM BOT CONTROL PANEL (6 PERMANENT MENU BUTTONS)
# ==============================================================================

router = Router()


class BotForms(StatesGroup):
    waiting_api_key_test = State()
    waiting_webhook_url = State()
    waiting_custom_amount = State()
    waiting_pm_number = State()
    waiting_pm_type = State()
    waiting_pm_instructions = State()
    waiting_support_report = State()
    waiting_server_url = State()


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Profile"), KeyboardButton(text="App Download")],
            [KeyboardButton(text="Support / Help"), KeyboardButton(text="Key Generate")],
            [KeyboardButton(text="Custom Amount"), KeyboardButton(text="Payment Method")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def ensure_member(user) -> dict:
    tg_id = str(user.id)
    username = user.username or f"user_{tg_id}"
    full_name = user.full_name or "Bot Member"
    now = utc_now()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM members WHERE telegram_user_id = ?", (tg_id,)).fetchone()
        if row:
            return dict(row)
        cnt = conn.execute("SELECT COUNT(*) as cnt FROM members").fetchone()["cnt"]
        code = f"MBR-{1001 + cnt}"
        cur = conn.execute(
            "INSERT INTO members (member_code, telegram_user_id, username, full_name, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (code, tg_id, username, full_name, now, now),
        )
        member_id = cur.lastrowid
        conn.execute(
            "INSERT INTO webhook_settings (member_id, webhook_url, secret_key, enabled, updated_at) VALUES (?, '', ?, 0, ?)",
            (member_id, generate_webhook_secret(), now),
        )
        return dict(conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone())


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    member = ensure_member(message.from_user)
    await message.answer(
        f"PayVerify Control Panel\n\nMember ID: {member['member_code']}\nStatus: {member['account_status']}\nUse the 6 permanent buttons below to manage everything directly inside Telegram.",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text == "Profile")
async def handle_profile(message: Message) -> None:
    member = ensure_member(message.from_user)
    with db_session() as conn:
        stats = conn.execute(
            "SELECT COUNT(*) as total, SUM(CASE WHEN status='VERIFIED' THEN 1 ELSE 0 END) as verified FROM payment_requests WHERE member_id = ?",
            (member["id"],),
        ).fetchone()
        device = conn.execute(
            "SELECT status, last_sync_at FROM reader_devices WHERE member_id = ? ORDER BY id DESC LIMIT 1",
            (member["id"],),
        ).fetchone()
        txs = conn.execute(
            "SELECT payment_id, provider, amount, trx_id FROM transactions WHERE member_id = ? ORDER BY id DESC LIMIT 5",
            (member["id"],),
        ).fetchall()

    tx_lines = "\n".join(f"- {t['payment_id']} · {t['provider']} {t['amount']} BDT · {t['trx_id']}" for t in txs) or "No verified payments yet."
    await message.answer(
        f"Profile\n"
        f"Member ID: {member['member_code']}\n"
        f"Account Status: {member['account_status']}\n"
        f"API Status: {'Connected' if member['api_connection_verified'] else 'Not Connected'}\n"
        f"App Connection: {device['status'] if device else 'NOT PAIRED'}\n"
        f"Total Payment: {stats['total'] or 0} | Verified Payment: {stats['verified'] or 0}\n\n"
        f"Recent Transactions:\n{tx_lines}",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text == "App Download")
async def handle_app_download(message: Message) -> None:
    member = ensure_member(message.from_user)
    with db_session() as conn:
        device = conn.execute(
            "SELECT device_id, status, last_sync_at, last_error FROM reader_devices WHERE member_id = ? ORDER BY id DESC LIMIT 1",
            (member["id"],),
        ).fetchone()

    status_txt = device["status"] if device else "NOT CONNECTED"
    last_sync = device["last_sync_at"] if device and device["last_sync_at"] else "Never"
    err_txt = f"\nSync Error: {device['last_error']}" if device and device["last_error"] else ""
    current_url = get_effective_base_url()

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Generate Connect Key", callback_data="app:pair")],
            [
                InlineKeyboardButton(text="Pause", callback_data="app:pause"),
                InlineKeyboardButton(text="Resume", callback_data="app:resume"),
                InlineKeyboardButton(text="Disconnect", callback_data="app:disconnect"),
            ],
            [InlineKeyboardButton(text="Set Server IP:Port / URL", callback_data="app:seturl")],
        ]
    )
    await message.answer(
        f"Android SMS Reader App\n"
        f"APK Download: {APP_DOWNLOAD_LINK}\n"
        f"Server URL: {current_url}\n"
        f"Connection Status: {status_txt}\n"
        f"Last Sync: {last_sync}{err_txt}\n\n"
        f"Tap 'Generate Connect Key' below, paste the key inside the Android App, and tap Connect.",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("app:"))
async def cb_app_action(callback: CallbackQuery, state: FSMContext) -> None:
    member = ensure_member(callback.from_user)
    action = callback.data.split(":")[1]
    now = utc_now()
    if action == "seturl":
        await state.set_state(BotForms.waiting_server_url)
        await callback.message.answer(
            "Send your hosting Server URL or IP:Port (example: `http://123.45.67.89:25410` or `https://mybot.onrender.com`), or send `auto` to reset:",
            parse_mode="Markdown",
        )
        await callback.answer()
        return

    if action == "pair":
        await callback.answer()
        code = f"{secrets.randbelow(900000) + 100000}"
        dev_id = f"DEV-{secrets.token_hex(3).upper()}"
        _, tok_hash = generate_device_token()
        with db_session() as conn:
            conn.execute("UPDATE reader_devices SET status = 'DISCONNECTED', updated_at = ? WHERE member_id = ?", (now, member["id"]))
            conn.execute(
                "INSERT INTO reader_devices (member_id, device_id, device_name, pairing_code, pairing_token_hash, status, created_at, updated_at) VALUES (?, ?, 'Android Phone', ?, ?, 'PAIRED', ?, ?)",
                (member["id"], dev_id, code, tok_hash, now, now),
            )
        if not TUNNEL_BASE_URL:
            await ensure_public_tunnel()
        effective_url = get_effective_base_url()
        connect_key = build_connect_key(effective_url, code)
        reachable, reach_note = await check_server_reachability(effective_url)
        if reachable:
            reach_line = f"Server Reachable: YES ({effective_url})"
        else:
            tunnel_hint = f" (Auto-tunnel: {TUNNEL_ERROR})" if TUNNEL_ERROR else ""
            reach_line = (
                f"Warning: {effective_url} is NOT reachable from outside ({reach_note}){tunnel_hint}.\n"
                f"If your host gave you a specific IP:Port or domain, tap 'Set Server IP:Port / URL' in App Download."
            )
        await callback.message.answer(
            f"Copy this Connect Key and paste it into the Android App:\n\n`{connect_key}`\n\n{reach_line}",
            parse_mode="Markdown",
        )
        return

    with db_session() as conn:
        dev = conn.execute("SELECT id FROM reader_devices WHERE member_id = ? ORDER BY id DESC LIMIT 1", (member["id"],)).fetchone()
        if not dev:
            await callback.answer("No device paired yet.", show_alert=True)
            return
        new_status = {"pause": "PAUSED", "resume": "ACTIVE", "disconnect": "DISCONNECTED"}.get(action, "PAUSED")
        conn.execute("UPDATE reader_devices SET status = ?, updated_at = ? WHERE id = ?", (new_status, now, dev["id"]))
        await callback.message.answer(f"Android App status changed to: {new_status}")
    await callback.answer()


@router.message(BotForms.waiting_server_url)
async def process_server_url(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    await state.clear()
    with db_session() as conn:
        if raw.lower() == "auto":
            conn.execute("DELETE FROM bot_config WHERE key = 'server_url'")
            effective = PUBLIC_BASE_URL
        else:
            cleaned = raw if raw.startswith(("http://", "https://")) else f"http://{raw}"
            cleaned = cleaned.rstrip("/")
            conn.execute(
                "INSERT INTO bot_config (key, value) VALUES ('server_url', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (cleaned,),
            )
            effective = cleaned
    reachable, note = await check_server_reachability(effective)
    status_note = "Reachable!" if reachable else f"Not reachable yet ({note})"
    await message.answer(
        f"Server URL updated to: {effective}\nTest result: {status_note}\nNow tap 'App Download' -> 'Generate Connect Key'.",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text == "Support / Help")
async def handle_support(message: Message) -> None:
    current_url = get_effective_base_url()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Report Problem", callback_data="sup:report")]]
    )
    await message.answer(
        f"Support / Help\n"
        f"Contact: {SUPPORT_CONTACT}\n"
        f"API Base: {current_url}/api/v1\n\n"
        f"FAQ:\n"
        f"- API Key identifies your account automatically (no platform selection needed).\n"
        f"- Custom Amount never restricts dynamic API amounts.\n"
        f"- Verification is SMS-Matched Verification (non-official carrier confirmation).",
        reply_markup=kb,
    )


@router.callback_query(F.data == "sup:report")
async def cb_report(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BotForms.waiting_support_report)
    await callback.message.answer("Write your problem description:")
    await callback.answer()


@router.message(BotForms.waiting_support_report)
async def save_report(message: Message, state: FSMContext) -> None:
    member = ensure_member(message.from_user)
    with db_session() as conn:
        conn.execute("INSERT INTO support_reports (member_id, message, created_at) VALUES (?, ?, ?)", (member["id"], message.text.strip(), utc_now()))
    await state.clear()
    await message.answer("Problem report saved.", reply_markup=main_menu_keyboard())


@router.message(F.text == "Key Generate")
async def handle_key_generate(message: Message) -> None:
    member = ensure_member(message.from_user)
    with db_session() as conn:
        key_row = conn.execute("SELECT key_prefix FROM api_keys WHERE member_id = ? AND status = 'ACTIVE' ORDER BY id DESC LIMIT 1", (member["id"],)).fetchone()
        wh = conn.execute("SELECT webhook_url, enabled FROM webhook_settings WHERE member_id = ?", (member["id"],)).fetchone()

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Generate / Change Key", callback_data="key:gen"),
                InlineKeyboardButton(text="Revoke Key", callback_data="key:revoke"),
            ],
            [
                InlineKeyboardButton(text="Webhook Setup", callback_data="key:webhook"),
                InlineKeyboardButton(text="Connection Test", callback_data="key:test"),
            ],
            [InlineKeyboardButton(text="API Documentation", callback_data="key:docs")],
        ]
    )
    await message.answer(
        f"API Setup Center\n"
        f"Endpoint: {get_effective_base_url()}/api/v1\n"
        f"Active Key: {key_row['key_prefix'] if key_row else 'None'}\n"
        f"Connection Status: {'Connected' if member['api_connection_verified'] and key_row else 'Not Connected'}\n"
        f"Webhook: {wh['webhook_url'] if wh and wh['webhook_url'] else 'Not Configured'}",
        reply_markup=kb,
    )


@router.callback_query(F.data == "key:gen")
async def cb_key_gen(callback: CallbackQuery) -> None:
    member = ensure_member(callback.from_user)
    now = utc_now()
    raw_key, prefix, key_hash = generate_api_key()
    with db_session() as conn:
        conn.execute("UPDATE api_keys SET status = 'REVOKED', revoked_at = ? WHERE member_id = ? AND status = 'ACTIVE'", (now, member["id"]))
        conn.execute("INSERT INTO api_keys (member_id, key_prefix, key_hash, status, created_at) VALUES (?, ?, ?, 'ACTIVE', ?)", (member["id"], prefix, key_hash, now))
        conn.execute("UPDATE members SET api_connection_verified = 0, updated_at = ? WHERE id = ?", (now, member["id"]))
    await callback.message.answer(
        f"New Secret API Key (previous key revoked):\n`{raw_key}`\n\nKeep it secret and run Connection Test once integrated.",
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data == "key:revoke")
async def cb_key_revoke(callback: CallbackQuery) -> None:
    member = ensure_member(callback.from_user)
    now = utc_now()
    with db_session() as conn:
        conn.execute("UPDATE api_keys SET status = 'REVOKED', revoked_at = ? WHERE member_id = ? AND status = 'ACTIVE'", (now, member["id"]))
        conn.execute("UPDATE members SET api_connection_verified = 0, updated_at = ? WHERE id = ?", (now, member["id"]))
    await callback.message.answer("API Key revoked. Status is now Not Connected.")
    await callback.answer()


@router.callback_query(F.data == "key:test")
async def cb_key_test(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BotForms.waiting_api_key_test)
    await callback.message.answer("Paste your Secret API Key to run Connection Test:")
    await callback.answer()


@router.message(BotForms.waiting_api_key_test)
async def process_key_test(message: Message, state: FSMContext) -> None:
    raw_key = message.text.strip()
    await state.clear()
    with db_session() as conn:
        key_row = conn.execute("SELECT member_id, status FROM api_keys WHERE key_hash = ?", (hash_secret(raw_key),)).fetchone()
        if not key_row or key_row["status"] != "ACTIVE":
            await message.answer("Connection Failed: Invalid or revoked API Key.", reply_markup=main_menu_keyboard())
            return
        conn.execute("UPDATE members SET api_connection_verified = 1, last_api_test_at = ? WHERE id = ?", (utc_now(), key_row["member_id"]))
    await message.answer("Connection Verified! Status: Connected.", reply_markup=main_menu_keyboard())


@router.callback_query(F.data == "key:webhook")
async def cb_webhook(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BotForms.waiting_webhook_url)
    await callback.message.answer("Enter your HTTPS Webhook URL (events: payment.created, payment.pending, payment.verified, payment.failed, payment.expired):")
    await callback.answer()


@router.message(BotForms.waiting_webhook_url)
async def process_webhook_url(message: Message, state: FSMContext) -> None:
    member = ensure_member(message.from_user)
    url = message.text.strip()
    ok, reason = is_allowed_webhook_url(url)
    if not ok:
        await message.answer(f"Invalid URL: {reason}")
        return
    await state.clear()
    with db_session() as conn:
        row = conn.execute("SELECT secret_key FROM webhook_settings WHERE member_id = ?", (member["id"],)).fetchone()
        secret = row["secret_key"] if row else generate_webhook_secret()
        conn.execute("UPDATE webhook_settings SET webhook_url = ?, enabled = 1, updated_at = ? WHERE member_id = ?", (url, utc_now(), member["id"]))
    await message.answer(f"Webhook saved!\nURL: {url}\nSigning Secret: `{secret}`", parse_mode="Markdown", reply_markup=main_menu_keyboard())


@router.callback_query(F.data == "key:docs")
async def cb_key_docs(callback: CallbackQuery) -> None:
    await callback.message.answer(
        f"API Documentation ({get_effective_base_url()}/api/v1)\n"
        f"Header: Authorization: Bearer <API_KEY>\n\n"
        f"1. GET /api/v1/connection-test\n"
        f"2. POST /api/v1/payments/create  -> {{order_id, amount, provider}}\n"
        f"3. POST /api/v1/payments/verify  -> {{payment_id, trx_id}}\n"
        f"4. GET  /api/v1/payments/{{payment_id}}\n"
        f"5. GET  /api/v1/account | /payment-methods | /transactions",
    )
    await callback.answer()


@router.message(F.text == "Custom Amount")
async def handle_custom_amount(message: Message) -> None:
    member = ensure_member(message.from_user)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Change Fixed Amount", callback_data="amt:edit")],
            [
                InlineKeyboardButton(text="Request via bKash", callback_data="amt:req:bKash"),
                InlineKeyboardButton(text="Request via Nagad", callback_data="amt:req:Nagad"),
            ],
        ]
    )
    await message.answer(
        f"Custom Fixed Amount: {member['custom_amount']} BDT\n"
        f"(External API requests always accept dynamic order amounts.)",
        reply_markup=kb,
    )


@router.callback_query(F.data == "amt:edit")
async def cb_amt_edit(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BotForms.waiting_custom_amount)
    await callback.message.answer("Enter new fixed amount in BDT (e.g. 100):")
    await callback.answer()


@router.message(BotForms.waiting_custom_amount)
async def process_custom_amount(message: Message, state: FSMContext) -> None:
    try:
        amt = float(message.text.strip())
        if amt <= 0 or amt > 500000:
            raise ValueError
    except ValueError:
        await message.answer("Enter a valid positive number.")
        return
    member = ensure_member(message.from_user)
    await state.clear()
    with db_session() as conn:
        conn.execute("UPDATE members SET custom_amount = ?, updated_at = ? WHERE id = ?", (amt, utc_now(), member["id"]))
    await message.answer(f"Fixed Custom Amount updated to {amt} BDT.", reply_markup=main_menu_keyboard())


@router.callback_query(F.data.startswith("amt:req:"))
async def cb_amt_request(callback: CallbackQuery) -> None:
    provider = callback.data.split(":")[2]
    member = ensure_member(callback.from_user)
    now_dt = datetime.now(timezone.utc)
    payment_id = f"PAY-{secrets.token_hex(4).upper()}"
    order_id = f"BOT-{int(time.time())}"
    with db_session() as conn:
        method = conn.execute("SELECT * FROM payment_methods WHERE member_id = ? AND provider = ? AND enabled = 1", (member["id"], provider)).fetchone()
        if not method:
            await callback.message.answer(f"{provider} is not configured/enabled yet. Set it up in Payment Method.")
            await callback.answer()
            return
        conn.execute(
            "INSERT INTO payment_requests (payment_id, member_id, order_id, amount, amount_source, provider, payment_type, payment_number, instructions, status, expires_at, created_at) VALUES (?, ?, ?, ?, 'CUSTOM_FIXED', ?, ?, ?, ?, 'PENDING', ?, ?)",
            (payment_id, member["id"], order_id, member["custom_amount"], provider, method["payment_type"], method["account_number"], method["instructions"], (now_dt + timedelta(minutes=30)).isoformat(), now_dt.isoformat()),
        )
    await callback.message.answer(
        f"Payment Request Created\nPayment ID: {payment_id}\nOrder ID: {order_id}\nAmount: {member['custom_amount']} BDT\n{provider} ({method['payment_type']}): {method['account_number']}\n{method['instructions']}"
    )
    await callback.answer()


@router.message(F.text == "Payment Method")
async def handle_payment_method(message: Message) -> None:
    member = ensure_member(message.from_user)
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM payment_methods WHERE member_id = ?", (member["id"],)).fetchall()
    summary = "\n".join(f"- {r['provider']}: {r['account_number']} ({r['payment_type']}) · {'Enabled' if r['enabled'] else 'Disabled'}" for r in rows) or "No payment methods configured yet."
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Setup bKash", callback_data="pm:cfg:bKash"),
                InlineKeyboardButton(text="Setup Nagad", callback_data="pm:cfg:Nagad"),
            ],
            [
                InlineKeyboardButton(text="Toggle bKash", callback_data="pm:tog:bKash"),
                InlineKeyboardButton(text="Toggle Nagad", callback_data="pm:tog:Nagad"),
            ],
        ]
    )
    await message.answer(
        f"Current Payment Methods:\n{summary}\n\nNote: Cash Out is strictly disallowed.",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("pm:tog:"))
async def cb_pm_toggle(callback: CallbackQuery) -> None:
    provider = callback.data.split(":")[2]
    member = ensure_member(callback.from_user)
    with db_session() as conn:
        row = conn.execute("SELECT id, enabled FROM payment_methods WHERE member_id = ? AND provider = ?", (member["id"], provider)).fetchone()
        if not row:
            await callback.answer(f"Configure {provider} first.", show_alert=True)
            return
        new_val = 0 if row["enabled"] else 1
        conn.execute("UPDATE payment_methods SET enabled = ?, updated_at = ? WHERE id = ?", (new_val, utc_now(), row["id"]))
    await callback.message.answer(f"{provider} is now {'Enabled' if new_val else 'Disabled'}.")
    await callback.answer()


@router.callback_query(F.data.startswith("pm:cfg:"))
async def cb_pm_cfg(callback: CallbackQuery, state: FSMContext) -> None:
    provider = callback.data.split(":")[2]
    await state.update_data(provider=provider)
    await state.set_state(BotForms.waiting_pm_number)
    await callback.message.answer(f"Enter 11-digit {provider} number (e.g. 01711000111):")
    await callback.answer()


@router.message(BotForms.waiting_pm_number)
async def process_pm_number(message: Message, state: FSMContext) -> None:
    num = message.text.strip()
    if not re.match(r"^01[3-9][0-9]{8}$", num):
        await message.answer("Invalid number. Enter an 11-digit Bangladeshi mobile number starting with 01:")
        return
    await state.update_data(account_number=num)
    await state.set_state(BotForms.waiting_pm_type)
    await message.answer("Type `Send Money` or `Payment` (Cash Out is blocked):")


@router.message(BotForms.waiting_pm_type)
async def process_pm_type(message: Message, state: FSMContext) -> None:
    pm_type = message.text.strip()
    if pm_type not in ("Send Money", "Payment"):
        await message.answer("Only `Send Money` or `Payment` is allowed. Cash Out cannot be used.")
        return
    await state.update_data(payment_type=pm_type)
    await state.set_state(BotForms.waiting_pm_instructions)
    await message.answer("Enter payment instructions for customers (or send `-` for default):")


@router.message(BotForms.waiting_pm_instructions)
async def process_pm_instructions(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    member = ensure_member(message.from_user)
    raw_inst = message.text.strip()
    instructions = (
        f"Open {data['provider']} -> {data['payment_type']} to {data['account_number']} -> Submit TrxID."
        if raw_inst == "-"
        else raw_inst
    )
    now = utc_now()
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO payment_methods (member_id, provider, account_number, payment_type, enabled, instructions, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT(member_id, provider) DO UPDATE SET
                account_number = excluded.account_number,
                payment_type = excluded.payment_type,
                enabled = 1,
                instructions = excluded.instructions,
                updated_at = excluded.updated_at
            """,
            (member["id"], data["provider"], data["account_number"], data["payment_type"], instructions, now),
        )
    await message.answer(
        f"Saved {data['provider']} ({data['payment_type']}) -> {data['account_number']}.",
        reply_markup=main_menu_keyboard(),
    )


# ==============================================================================
# 5. COMBINED ENTRYPOINT (FASTAPI SERVER + TELEGRAM BOT IN ONE HOSTED PROCESS)
# ==============================================================================

def _pick_bind_host_port() -> Tuple[str, int]:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", PORT))
            return "0.0.0.0", PORT
    except OSError:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            free_port = s.getsockname()[1]
            logging.warning("Port %s is already in use; using local port %s with auto-tunnel.", PORT, free_port)
            return "127.0.0.1", free_port


async def _serve_api(server: uvicorn.Server, listen_host: str, listen_port: int) -> None:
    global api_listen_error
    try:
        logging.info("Starting FastAPI server on http://%s:%s", listen_host, listen_port)
        await server.serve()
    except (OSError, SystemExit) as exc:
        api_listen_error = str(exc) or f"Port {listen_port} unavailable"
        logging.warning("API server port %s unavailable (%s); Telegram Bot polling stays active.", listen_port, exc)


async def _bootstrap_tunnel_after_boot() -> None:
    await asyncio.sleep(1.5)
    await ensure_public_tunnel()


async def run_all() -> None:
    global bot_instance, ACTIVE_PORT
    init_db()

    listen_host, ACTIVE_PORT = _pick_bind_host_port()
    config = uvicorn.Config(api_app, host=listen_host, port=ACTIVE_PORT, log_level="info")
    server = uvicorn.Server(config)

    token = TELEGRAM_BOT_TOKEN
    if not token:
        logging.warning("TELEGRAM_BOT_TOKEN not set — set env var or replace BOT_TOKEN in bot.py.")
        await asyncio.gather(_serve_api(server, listen_host, ACTIVE_PORT), _bootstrap_tunnel_after_boot())
        return

    bot_instance = Bot(token=token)
    me = await bot_instance.get_me()
    await bot_instance.delete_webhook(drop_pending_updates=True)
    logging.info("Telegram Bot connected as @%s (id=%s)", me.username, me.id)

    dp = Dispatcher()
    dp.include_router(router)
    await asyncio.gather(
        _serve_api(server, listen_host, ACTIVE_PORT),
        _bootstrap_tunnel_after_boot(),
        dp.start_polling(bot_instance, handle_signals=False),
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_all())
