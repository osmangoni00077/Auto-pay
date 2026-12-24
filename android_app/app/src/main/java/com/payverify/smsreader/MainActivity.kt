package com.payverify.smsreader

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.util.Base64
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {
    private lateinit var prefs: SecurePrefs
    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .build()

    private val smsPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { refreshUi() }

    private var isConnecting = false
    private var statusMessage: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        prefs = SecurePrefs(this)

        val etConnectKey = findViewById<EditText>(R.id.etConnectKey)
        val btnConnect = findViewById<Button>(R.id.btnConnect)

        btnConnect.setOnClickListener {
            if (isConnecting) return@setOnClickListener

            if (prefs.isPaired()) {
                prefs.disconnect()
                statusMessage = null
                refreshUi()
                return@setOnClickListener
            }

            val rawInput = etConnectKey.text.toString()
            val decoded = parseConnectKey(rawInput)
            if (decoded == null) {
                prefs.setLastError("Invalid Connect Key. Copy the PV1-... key from Telegram Bot -> App Download.")
                refreshUi()
                return@setOnClickListener
            }

            val (baseUrl, code) = decoded
            isConnecting = true
            statusMessage = "Connecting to $baseUrl ..."
            prefs.setLastError(null)
            refreshUi()

            thread {
                try {
                    val body = JSONObject()
                        .put("pairing_code", code)
                        .put("device_name", android.os.Build.MODEL ?: "Android Phone")
                    val req = Request.Builder()
                        .url("$baseUrl/api/android/pair")
                        .post(body.toString().toRequestBody("application/json".toMediaType()))
                        .build()
                    httpClient.newCall(req).execute().use { res ->
                        val text = res.body?.string().orEmpty()
                        if (res.isSuccessful) {
                            val json = JSONObject(text)
                            prefs.savePairing(baseUrl, json.getString("device_id"), json.getString("device_token"))
                            prefs.setLastError(null)
                            runOnUiThread {
                                ensureSmsPermission()
                            }
                        } else {
                            val detail = try {
                                JSONObject(text).optString("detail", text)
                            } catch (_: Exception) {
                                text
                            }
                            prefs.setLastError("Server $baseUrl returned HTTP ${res.code}: ${detail.ifBlank { res.message }}")
                        }
                    }
                } catch (e: Exception) {
                    val msg = e.message ?: e.javaClass.simpleName
                    prefs.setLastError("Cannot reach $baseUrl ($msg)")
                } finally {
                    isConnecting = false
                    statusMessage = null
                    runOnUiThread { refreshUi() }
                }
            }
        }

        refreshUi()
    }

    private fun ensureSmsPermission() {
        val receiveGranted = ContextCompat.checkSelfPermission(this, Manifest.permission.RECEIVE_SMS) == PackageManager.PERMISSION_GRANTED
        val readGranted = ContextCompat.checkSelfPermission(this, Manifest.permission.READ_SMS) == PackageManager.PERMISSION_GRANTED
        if (!receiveGranted || !readGranted) {
            smsPermissionLauncher.launch(
                arrayOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS)
            )
        }
    }

    private fun parseConnectKey(input: String): Pair<String, String>? {
        val cleaned = input.trim().trim('`', '"', '\'').replace(Regex("\\s+"), "")
        if (cleaned.startsWith("PV1-", ignoreCase = true)) {
            return try {
                val payload = cleaned.substring(4)
                val decodedBytes = Base64.decode(payload, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
                val parts = String(decodedBytes, Charsets.UTF_8).split("|")
                if (parts.size == 2 && parts[0].isNotBlank() && parts[1].isNotBlank()) {
                    parts[0].trim().trimEnd('/') to parts[1].trim()
                } else null
            } catch (_: Exception) {
                null
            }
        }
        if (BuildConfig.DEFAULT_SERVER_URL.isNotEmpty() && cleaned.isNotBlank()) {
            return BuildConfig.DEFAULT_SERVER_URL.trimEnd('/') to cleaned
        }
        return null
    }

    private fun refreshUi() {
        val tvStatus = findViewById<TextView>(R.id.tvStatus)
        val etConnectKey = findViewById<EditText>(R.id.etConnectKey)
        val btnConnect = findViewById<Button>(R.id.btnConnect)

        val paired = prefs.isPaired()
        val hasSmsPerm = ContextCompat.checkSelfPermission(this, Manifest.permission.RECEIVE_SMS) == PackageManager.PERMISSION_GRANTED

        etConnectKey.visibility = if (paired) View.GONE else View.VISIBLE
        btnConnect.isEnabled = !isConnecting
        btnConnect.text = when {
            isConnecting -> "Connecting..."
            paired -> "Disconnect"
            else -> "Connect"
        }

        tvStatus.text = when {
            statusMessage != null -> statusMessage!!
            paired -> buildString {
                appendLine("Status: Connected (Checking SMS)")
                appendLine("Server: ${prefs.getBaseUrl()}")
                appendLine("SMS Permission: ${if (hasSmsPerm) "Granted" else "Tap Connect & Allow SMS"}")
                appendLine("Last Check: ${prefs.getLastSync()}")
                prefs.getLastError()?.let { appendLine("Error: $it") }
            }
            else -> buildString {
                appendLine("Status: Not Connected")
                appendLine("Paste the Connect Key from Telegram Bot -> App Download and tap Connect.")
                prefs.getLastError()?.let { appendLine("Error: $it") }
            }
        }
    }
}
