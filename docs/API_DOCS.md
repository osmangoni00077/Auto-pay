# PayVerify REST API Documentation (`/api/v1`)

Authenticate every request with your Secret API Key:
```http
Authorization: Bearer pv_live_your_secret_key
```

## 1. Connection Test
`GET /api/v1/connection-test`
Marks your API setup as `Connected` only after a valid authenticated response.

## 2. Create Dynamic Payment
`POST /api/v1/payments/create`
```json
{
  "order_id": "ORD-2026-991",
  "amount": 450.0,
  "provider": "bKash"
}
```
Response (`201 Created`):
```json
{
  "payment_id": "PAY-9F3A21C8",
  "order_id": "ORD-2026-991",
  "amount": 450.0,
  "provider": "bKash",
  "payment_type": "Send Money",
  "payment_number": "01711000111",
  "instructions": "Open bKash App -> Send Money to 01711000111...",
  "expires_at": "2026-12-24T00:06:26Z",
  "status": "PENDING"
}
```

## 3. Verify Payment (Customer submits TrxID)
`POST /api/v1/payments/verify`
```json
{
  "payment_id": "PAY-9F3A21C8",
  "trx_id": "BK99X12A44"
}
```
Possible statuses: `VERIFIED`, `PENDING`, `FAILED`, `NOT FOUND`. Verified payments return `verification_method: "SMS-Matched Verification"`.

## 4. Check Status, Account, Methods & History
- `GET /api/v1/payments/{payment_id}`
- `GET /api/v1/account`
- `GET /api/v1/payment-methods`
- `GET /api/v1/transactions`
- `PUT /api/v1/webhook`

## 5. Integration Examples

### Python (`httpx`)
```python
import httpx

headers = {"Authorization": "Bearer pv_live_xxx"}
res = httpx.post("https://your-domain.com/api/v1/payments/create", headers=headers, json={
    "order_id": "ORD-501", "amount": 320, "provider": "Nagad"
})
print(res.json())
```

### JavaScript (`fetch`)
```javascript
const res = await fetch("https://your-domain.com/api/v1/payments/verify", {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    "Authorization": "Bearer pv_live_xxx"
  },
  body: JSON.stringify({ payment_id: "PAY-9F3A21C8", trx_id: "BK99X12A44" })
});
console.log(await res.json());
```

## 6. Webhook Verification (`X-PayVerify-Signature`)
Compute `HMAC-SHA256(webhook_secret, f"{X-PayVerify-Timestamp}.{raw_body}")` and compare in constant time against the hex digest after `sha256=`.
Events: `payment.created`, `payment.pending`, `payment.verified`, `payment.failed`, `payment.expired`.
