package com.payverify.smsreader

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.util.Base64
import android.view.View
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.textfield.TextInputEditText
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
    ) { grants ->
        val allGranted = grants.values.all { it }
        if (!allGranted && !hasSmsPermissions()) {
            prefs.setLastError("SMS permission denied. If blocked on Android 13+, open App Settings -> ⋮ -> Allow restricted settings -> Permissions -> SMS.")
        } else if (hasSmsPermissions()) {
            prefs.setLastError(null)
        }
        refreshUi()
    }

    private var isConnecting = false
    private var statusMessage: String? = null
    private var requestedSmsOnce = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        prefs = SecurePrefs(this)

        val etConnectKey = findViewById<TextInputEditText>(R.id.etConnectKey)
        val btnConnect = findViewById<MaterialButton>(R.id.btnConnect)
        val btnDisconnect = findViewById<MaterialButton>(R.id.btnDisconnect)
        val btnSmsPermission = findViewById<MaterialButton>(R.id.btnSmsPermission)
        val btnBatteryOptimize = findViewById<MaterialButton>(R.id.btnBatteryOptimize)

        btnSmsPermission.setOnClickListener {
            requestOrOpenSmsSettings()
        }

        btnBatteryOptimize.setOnClickListener {
            openBatteryOptimizationPrompt()
        }

        btnDisconnect.setOnClickListener {
            prefs.disconnect()
            statusMessage = null
            refreshUi()
        }

        btnConnect.setOnClickListener {
            if (isConnecting) return@setOnClickListener

            val rawInput = etConnectKey.text?.toString().orEmpty()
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
                                etConnectKey.setText("")
                                if (!hasSmsPermissions()) {
                                    requestOrOpenSmsSettings()
                                }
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

    override fun onResume() {
        super.onResume()
        if (hasSmsPermissions()) {
            val currentErr = prefs.getLastError().orEmpty()
            if (currentErr.contains("SMS permission", ignoreCase = true)) {
                prefs.setLastError(null)
            }
        }
        refreshUi()
    }

    private fun hasSmsPermissions(): Boolean {
        val receiveGranted = ContextCompat.checkSelfPermission(this, Manifest.permission.RECEIVE_SMS) == PackageManager.PERMISSION_GRANTED
        val readGranted = ContextCompat.checkSelfPermission(this, Manifest.permission.READ_SMS) == PackageManager.PERMISSION_GRANTED
        return receiveGranted && readGranted
    }

    private fun isIgnoringBatteryOptimizations(): Boolean {
        val pm = getSystemService(Context.POWER_SERVICE) as? PowerManager ?: return true
        return pm.isIgnoringBatteryOptimizations(packageName)
    }

    private fun requestOrOpenSmsSettings() {
        if (hasSmsPermissions()) {
            refreshUi()
            return
        }
        val canAskDirectly = !requestedSmsOnce ||
            ActivityCompat.shouldShowRequestPermissionRationale(this, Manifest.permission.RECEIVE_SMS) ||
            ActivityCompat.shouldShowRequestPermissionRationale(this, Manifest.permission.READ_SMS)

        if (canAskDirectly) {
            requestedSmsOnce = true
            smsPermissionLauncher.launch(
                arrayOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS)
            )
        } else {
            openAppSettings()
        }
    }

    private fun openAppSettings() {
        val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
            data = Uri.fromParts("package", packageName, null)
        }
        startActivity(intent)
    }

    private fun openBatteryOptimizationPrompt() {
        try {
            val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                data = Uri.parse("package:$packageName")
            }
            startActivity(intent)
        } catch (_: Exception) {
            openAppSettings()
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
        val tvConnectionBadge = findViewById<TextView>(R.id.tvConnectionBadge)
        val tvStatusDetails = findViewById<TextView>(R.id.tvStatusDetails)
        val tvErrorBanner = findViewById<TextView>(R.id.tvErrorBanner)
        val tvSmsPermissionStatus = findViewById<TextView>(R.id.tvSmsPermissionStatus)
        val btnSmsPermission = findViewById<MaterialButton>(R.id.btnSmsPermission)
        val tvBatteryStatus = findViewById<TextView>(R.id.tvBatteryStatus)
        val btnBatteryOptimize = findViewById<MaterialButton>(R.id.btnBatteryOptimize)
        val cardConnect = findViewById<MaterialCardView>(R.id.cardConnect)
        val btnConnect = findViewById<MaterialButton>(R.id.btnConnect)
        val btnDisconnect = findViewById<MaterialButton>(R.id.btnDisconnect)

        val paired = prefs.isPaired()
        val hasSms = hasSmsPermissions()
        val batteryUnrestricted = isIgnoringBatteryOptimizations()

        // Connection badge + details
        when {
            isConnecting -> {
                tvConnectionBadge.setBackgroundResource(R.drawable.bg_badge_warning)
                tvConnectionBadge.setTextColor(Color.parseColor("#92400E"))
                tvConnectionBadge.text = "● CONNECTING..."
                tvStatusDetails.text = statusMessage ?: "Contacting server..."
            }
            paired -> {
                tvConnectionBadge.setBackgroundResource(R.drawable.bg_badge_connected)
                tvConnectionBadge.setTextColor(Color.parseColor("#065F46"))
                tvConnectionBadge.text = if (hasSms) {
                    "● CONNECTED · SMS Reader Active"
                } else {
                    "● CONNECTED · Allow SMS Permission Below"
                }
                tvStatusDetails.text = buildString {
                    appendLine("Device ID: ${prefs.getDeviceId()}")
                    appendLine("Server: ${prefs.getBaseUrl()}")
                    append("Last SMS Sync: ${prefs.getLastSync()}")
                }
            }
            else -> {
                tvConnectionBadge.setBackgroundResource(R.drawable.bg_badge_disconnected)
                tvConnectionBadge.setTextColor(Color.parseColor("#334155"))
                tvConnectionBadge.text = "○ NOT CONNECTED"
                tvStatusDetails.text = "Paste your Connect Key from Telegram Bot -> App Download to pair this phone."
            }
        }

        // Error banner
        val err = prefs.getLastError()
        if (err.isNullOrBlank()) {
            tvErrorBanner.visibility = View.GONE
        } else {
            tvErrorBanner.visibility = View.VISIBLE
            tvErrorBanner.text = "Error: $err"
        }

        // SMS Permission status
        if (hasSms) {
            tvSmsPermissionStatus.setBackgroundResource(R.drawable.bg_badge_connected)
            tvSmsPermissionStatus.setTextColor(Color.parseColor("#065F46"))
            tvSmsPermissionStatus.text = "SMS Permission: Granted ✓ (Ready to read bKash/Nagad SMS)"
            btnSmsPermission.visibility = View.GONE
        } else {
            tvSmsPermissionStatus.setBackgroundResource(R.drawable.bg_badge_warning)
            tvSmsPermissionStatus.setTextColor(Color.parseColor("#92400E"))
            tvSmsPermissionStatus.text = "SMS Permission: Required (Tap button below to allow)"
            btnSmsPermission.visibility = View.VISIBLE
            btnSmsPermission.text = if (requestedSmsOnce) "Allow SMS / Open App Settings" else "Allow SMS Permission"
        }

        // Battery optimization status
        if (batteryUnrestricted) {
            tvBatteryStatus.text = "Background Run: Unrestricted ✓"
            tvBatteryStatus.setTextColor(Color.parseColor("#065F46"))
            btnBatteryOptimize.visibility = View.GONE
        } else {
            tvBatteryStatus.text = "Background Run: Battery optimized (allow unrestricted for instant SMS)"
            tvBatteryStatus.setTextColor(Color.parseColor("#92400E"))
            btnBatteryOptimize.visibility = View.VISIBLE
        }

        // Connect / Disconnect visibility
        cardConnect.visibility = if (paired) View.GONE else View.VISIBLE
        btnDisconnect.visibility = if (paired) View.VISIBLE else View.GONE
        btnConnect.isEnabled = !isConnecting
        btnConnect.text = if (isConnecting) "Connecting..." else "Connect Now"
    }
}
