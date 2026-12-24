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
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {
    private lateinit var prefs: SecurePrefs
    private val httpClient = OkHttpClient()

    private val smsPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { refreshUi() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        prefs = SecurePrefs(this)

        val etConnectKey = findViewById<EditText>(R.id.etConnectKey)
        val btnConnect = findViewById<Button>(R.id.btnConnect)

        btnConnect.setOnClickListener {
            if (prefs.isPaired()) {
                prefs.disconnect()
                refreshUi()
                return@setOnClickListener
            }

            if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECEIVE_SMS) != PackageManager.PERMISSION_GRANTED) {
                smsPermissionLauncher.launch(
                    arrayOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS)
                )
            }

            val rawInput = etConnectKey.text.toString().trim()
            val decoded = parseConnectKey(rawInput)
            if (decoded == null) {
                prefs.setLastError("Invalid Connect Key. Copy PV1-... key from Telegram Bot -> App Download.")
                refreshUi()
                return@setOnClickListener
            }

            val (baseUrl, code) = decoded
            thread {
                try {
                    val body = JSONObject().put("pairing_code", code).put("device_name", android.os.Build.MODEL)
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
                        } else {
                            prefs.setLastError("Connect error ${res.code}")
                        }
                    }
                } catch (e: Exception) {
                    prefs.setLastError(e.message)
                }
                runOnUiThread { refreshUi() }
            }
        }

        refreshUi()
    }

    private fun parseConnectKey(input: String): Pair<String, String>? {
        if (input.startsWith("PV1-")) {
            return try {
                val payload = input.removePrefix("PV1-")
                val decodedBytes = Base64.decode(payload, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
                val parts = String(decodedBytes, Charsets.UTF_8).split("|")
                if (parts.size == 2 && parts[0].isNotBlank() && parts[1].isNotBlank()) {
                    parts[0].trimEnd('/') to parts[1].trim()
                } else null
            } catch (_: Exception) {
                null
            }
        }
        if (BuildConfig.DEFAULT_SERVER_URL.isNotEmpty() && input.isNotBlank()) {
            return BuildConfig.DEFAULT_SERVER_URL.trimEnd('/') to input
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
        btnConnect.text = if (paired) "Disconnect" else "Connect"

        tvStatus.text = if (paired) {
            buildString {
                appendLine("Status: Connected (Checking SMS)")
                appendLine("SMS Permission: ${if (hasSmsPerm) "Granted" else "Tap Connect & Allow SMS"}")
                appendLine("Last Check: ${prefs.getLastSync()}")
                prefs.getLastError()?.let { appendLine("Error: $it") }
            }
        } else {
            buildString {
                appendLine("Status: Not Connected")
                appendLine("Paste the Connect Key from Telegram Bot -> App Download and tap Connect.")
                prefs.getLastError()?.let { appendLine("Error: $it") }
            }
        }
    }
}
