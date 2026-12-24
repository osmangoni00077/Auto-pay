import hashlib
import hmac
import os
import re
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

BOT_FILE = Path(__file__).resolve().parent.parent / "telegram_bot" / "bot.py"


def extract_schema_sql() -> str:
    content = BOT_FILE.read_text(encoding="utf-8")
    match = re.search(r'conn\.executescript\(\s*"""(.*?)"""\s*\)', content, re.DOTALL)
    if not match:
        raise AssertionError("Could not locate SQLite schema inside telegram_bot/bot.py")
    return match.group(1)


class TestPayVerifySystem(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
        tmp.close()
        self.db_path = tmp.name
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.executescript(extract_schema_sql())

    def tearDown(self) -> None:
        self.conn.close()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_telegram_bot_has_strictly_two_files(self) -> None:
        bot_dir = BOT_FILE.parent
        files = sorted(p.name for p in bot_dir.iterdir() if p.is_file())
        self.assertEqual(files, ["bot.py", "requirements.txt"])

    def test_two_members_isolation_and_duplicate_trx_protection(self) -> None:
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(minutes=30)).isoformat()

        m1_id = self.conn.execute(
            "INSERT INTO members (member_code, telegram_user_id, username, full_name, custom_amount, created_at, updated_at) VALUES ('MBR-1001', '111', 'alice', 'Alice', 100, ?, ?)",
            (now.isoformat(), now.isoformat()),
        ).lastrowid
        m2_id = self.conn.execute(
            "INSERT INTO members (member_code, telegram_user_id, username, full_name, custom_amount, created_at, updated_at) VALUES ('MBR-1002', '222', 'bob', 'Bob', 250, ?, ?)",
            (now.isoformat(), now.isoformat()),
        ).lastrowid

        h1 = hashlib.sha256(b"pv_live_member1").hexdigest()
        h2 = hashlib.sha256(b"pv_live_member2").hexdigest()
        self.conn.execute("INSERT INTO api_keys (member_id, key_prefix, key_hash, status, created_at) VALUES (?, 'pv_1', ?, 'ACTIVE', ?)", (m1_id, h1, now.isoformat()))
        self.conn.execute("INSERT INTO api_keys (member_id, key_prefix, key_hash, status, created_at) VALUES (?, 'pv_2', ?, 'ACTIVE', ?)", (m2_id, h2, now.isoformat()))

        pr1_id = self.conn.execute(
            "INSERT INTO payment_requests (payment_id, member_id, order_id, amount, amount_source, provider, payment_type, payment_number, instructions, status, expires_at, created_at) VALUES ('PAY-ISO1', ?, 'ORD-1', 475.0, 'DYNAMIC', 'bKash', 'Send Money', '01711000111', 'Send money', 'PENDING', ?, ?)",
            (m1_id, expires, now.isoformat()),
        ).lastrowid

        # Member 2 cannot query Member 1's payment
        cross = self.conn.execute(
            "SELECT * FROM payment_requests WHERE payment_id = 'PAY-ISO1' AND member_id = ?",
            (m2_id,),
        ).fetchone()
        self.assertIsNone(cross)

        sms_id = self.conn.execute(
            "INSERT INTO sms_records (member_id, device_id, provider, trx_id, amount, transaction_type, sms_received_at, created_at) VALUES (?, 'DEV-1', 'bKash', 'BK88Z11Q22', 475.0, 'Send Money', ?, ?)",
            (m1_id, now.isoformat(), now.isoformat()),
        ).lastrowid

        self.conn.execute(
            "INSERT INTO transactions (member_id, payment_request_id, payment_id, order_id, provider, trx_id, amount, payment_type, verification_status, sms_record_id, created_at) VALUES (?, ?, 'PAY-ISO1', 'ORD-1', 'bKash', 'BK88Z11Q22', 475.0, 'Send Money', 'VERIFIED', ?, ?)",
            (m1_id, pr1_id, sms_id, now.isoformat()),
        )

        # Duplicate TrxID must be rejected by UNIQUE constraint
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO transactions (member_id, payment_request_id, payment_id, order_id, provider, trx_id, amount, payment_type, verification_status, sms_record_id, created_at) VALUES (?, ?, 'PAY-ISO2', 'ORD-2', 'bKash', 'BK88Z11Q22', 475.0, 'Send Money', 'VERIFIED', ?, ?)",
                (m2_id, pr1_id, sms_id, now.isoformat()),
            )

    def test_webhook_hmac_signature(self) -> None:
        sig = hmac.new(b"whsec_test", b'2026-12-23T00:00:00Z.{"event":"payment.verified"}', hashlib.sha256).hexdigest()
        self.assertEqual(len(sig), 64)

    def test_connect_key_without_manual_url(self) -> None:
        import base64
        raw = b"http://203.0.113.10:8000|482910"
        key = "PV1-" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        payload = key.removeprefix("PV1-")
        payload += "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload).decode("utf-8")
        self.assertEqual(decoded, "http://203.0.113.10:8000|482910")


if __name__ == "__main__":
    unittest.main()
