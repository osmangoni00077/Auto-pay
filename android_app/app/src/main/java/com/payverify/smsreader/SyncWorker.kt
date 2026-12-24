package com.payverify.smsreader

import android.content.Context
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import androidx.work.Worker
import androidx.work.WorkerParameters
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.time.Instant
import java.util.concurrent.TimeUnit

class SecurePrefs(context: Context) {
    private val masterKey = MasterKey.Builder(context)
        .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
        .build()

    private val prefs = EncryptedSharedPreferences.create(
        context,
        "payverify_secure_prefs",
        masterKey,
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
    )

    fun savePairing(baseUrl: String, deviceId: String, token: String) {
        prefs.edit()
            .putString("base_url", baseUrl.trimEnd('/'))
            .putString("device_id", deviceId)
            .putString("device_token", token)
            .putBoolean("active", true)
            .apply()
    }

    fun setActive(active: Boolean) = prefs.edit().putBoolean("active", active).apply()
    fun isListeningActive(): Boolean = prefs.getBoolean("active", false)
    fun isPaired(): Boolean = !prefs.getString("device_token", null).isNullOrEmpty()
    fun getBaseUrl(): String = prefs.getString("base_url", "") ?: ""
    fun getDeviceId(): String = prefs.getString("device_id", "") ?: ""
    fun getToken(): String = prefs.getString("device_token", "") ?: ""
    fun setLastSync(ts: String) = prefs.edit().putString("last_sync", ts).apply()
    fun getLastSync(): String = prefs.getString("last_sync", "Never") ?: "Never"
    fun setLastError(err: String?) = prefs.edit().putString("last_error", err).apply()
    fun getLastError(): String? = prefs.getString("last_error", null)

    fun disconnect() {
        prefs.edit().clear().apply()
    }
}

class SyncWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .build()

    override fun doWork(): Result {
        val prefs = SecurePrefs(applicationContext)
        val baseUrl = prefs.getBaseUrl()
        val token = prefs.getToken()
        val deviceId = prefs.getDeviceId()
        if (baseUrl.isEmpty() || token.isEmpty()) return Result.failure()

        val payload = JSONObject().apply {
            put("device_id", deviceId)
            put("provider", inputData.getString("provider"))
            put("trx_id", inputData.getString("trx_id"))
            put("amount", inputData.getDouble("amount", 0.0))
            put("transaction_type", inputData.getString("transaction_type"))
            put("sms_received_at", inputData.getString("sms_received_at"))
        }

        val req = Request.Builder()
            .url("$baseUrl/api/android/sms-ingest")
            .addHeader("Authorization", "Bearer $token")
            .post(payload.toString().toRequestBody("application/json".toMediaType()))
            .build()

        return try {
            client.newCall(req).execute().use { res ->
                if (res.isSuccessful) {
                    prefs.setLastSync(Instant.now().toString())
                    prefs.setLastError(null)
                    Result.success()
                } else {
                    prefs.setLastError("HTTP ${res.code}: ${res.message}")
                    Result.retry()
                }
            }
        } catch (e: Exception) {
            prefs.setLastError(e.message ?: "Network failure")
            Result.retry()
        }
    }
}
