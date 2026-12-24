package com.payverify.smsreader

import java.util.Locale
import java.util.regex.Pattern

data class ParsedPaymentSms(
    val provider: String,
    val trxId: String,
    val amount: Double,
    val transactionType: String
)

object SmsParser {
    private val AMOUNT_PATTERN = Pattern.compile("(?:amount\\s*:?\\s*)?tk\\.?\\s*([0-9,]+(?:\\.[0-9]{1,2})?)", Pattern.CASE_INSENSITIVE)
    private val TRX_PATTERN = Pattern.compile("(?:trxid|txnid|trx\\s*id|txn\\s*id)\\s*:?\\s*([A-Z0-9]{6,20})", Pattern.CASE_INSENSITIVE)

    /**
     * Filters incoming SMS strictly on-device.
     * Personal messages and Cash Out messages return null and NEVER leave the Android phone.
     */
    fun parse(sender: String, body: String): ParsedPaymentSms? {
        val text = body.trim()
        if (text.isEmpty()) return null

        val lower = text.lowercase(Locale.US)
        val senderLower = sender.lowercase(Locale.US)

        val provider = when {
            senderLower.contains("nagad") || lower.contains("nagad") || lower.contains("money received") || lower.contains("txnid") -> "Nagad"
            senderLower.contains("bkash") || lower.contains("bkash") || lower.contains("you have received tk") || lower.contains("trxid") -> "bKash"
            else -> return null
        }

        // Ignore Cash Out explicitly
        if (lower.contains("cash out") || lower.contains("cash-out")) {
            return null
        }

        val txType = when {
            lower.contains("received payment") || lower.contains("payment received") -> "Payment"
            lower.contains("received tk") || lower.contains("money received") || lower.contains("send money") -> "Send Money"
            else -> return null
        }

        val amtMatcher = AMOUNT_PATTERN.matcher(text)
        if (!amtMatcher.find()) return null
        val amount = amtMatcher.group(1)?.replace(",", "")?.toDoubleOrNull() ?: return null
        if (amount <= 0.0) return null

        val trxMatcher = TRX_PATTERN.matcher(text)
        if (!trxMatcher.find()) return null
        val trxId = trxMatcher.group(1)?.uppercase(Locale.US) ?: return null

        return ParsedPaymentSms(
            provider = provider,
            trxId = trxId,
            amount = amount,
            transactionType = txType
        )
    }
}
