package com.shopease.mobile.shopease_mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.os.Build
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val channelId = "smartdrop_order_updates"

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        createNotificationChannel()
        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "smartdrop/local_notifications",
        ).setMethodCallHandler { call, result ->
            if (call.method != "show") {
                result.notImplemented()
                return@setMethodCallHandler
            }

            val title = call.argument<String>("title") ?: "SmartDrop update"
            val body = call.argument<String>("body")
                ?: "Open the app to view the update."
            val id = call.argument<Int>("id") ?: System.currentTimeMillis().toInt()
            try {
                val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    Notification.Builder(this, channelId)
                } else {
                    @Suppress("DEPRECATION")
                    Notification.Builder(this).setPriority(Notification.PRIORITY_HIGH)
                }
                val notification = builder
                    .setSmallIcon(applicationInfo.icon)
                    .setContentTitle(title)
                    .setContentText(body)
                    .setStyle(Notification.BigTextStyle().bigText(body))
                    .setAutoCancel(true)
                    .setContentIntent(
                        PendingIntent.getActivity(
                            this,
                            id,
                            packageManager.getLaunchIntentForPackage(packageName) ?: intent,
                            PendingIntent.FLAG_UPDATE_CURRENT or immutablePendingIntentFlag(),
                        ),
                    )
                    .build()

                getSystemService(Context.NOTIFICATION_SERVICE)
                    .let { it as NotificationManager }
                    .notify(id, notification)
                result.success(null)
            } catch (error: SecurityException) {
                result.error("permission_denied", error.message, null)
            }
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val channel = NotificationChannel(
            channelId,
            "Order updates",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "SmartDrop order and courier updates"
        }
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    private fun immutablePendingIntentFlag(): Int =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            PendingIntent.FLAG_IMMUTABLE
        } else {
            0
        }
}
