package com.crowdraise.app

import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import android.view.WindowManager
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        createChannels()
        // See lib/core/secure_screen.dart: no screenshots and no preview in the list of recent apps.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "crowdraise/secure_screen")
            .setMethodCallHandler { call, result ->
                if (call.method != "set") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val secure = WindowManager.LayoutParams.FLAG_SECURE
                if (call.arguments == true) window.addFlags(secure) else window.clearFlags(secure)
                result.success(null)
            }
    }

    /** The kinds of push that the user can switch in Android's settings. The server names one in each message. */
    private fun createChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java)
        for ((id, name) in listOf(
            "messages" to "Messages",
            "money" to "Payments and payouts",
            "contracts" to "Contracts and milestones",
            "general" to "General",
        )) {
            val importance =
                if (id == "general") NotificationManager.IMPORTANCE_DEFAULT else NotificationManager.IMPORTANCE_HIGH
            manager.createNotificationChannel(NotificationChannel(id, name, importance))
        }
    }
}
