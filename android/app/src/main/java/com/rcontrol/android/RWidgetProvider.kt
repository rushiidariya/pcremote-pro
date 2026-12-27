package com.rcontrol.android

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews

/**
 * R home-screen widget: tap opens R Control; "Share file moklo" opens
 * the R Drop Share picker flow in the app. Status text shows whether
 * this phone is paired with the laptop (no network call from widget).
 */
class RWidgetProvider : AppWidgetProvider() {

    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        for (id in ids) updateWidget(context, manager, id)
    }

    private fun updateWidget(context: Context, manager: AppWidgetManager, id: Int) {
        val views = RemoteViews(context.packageName, R.layout.widget_r)
        val prefs = context.getSharedPreferences("rcontrol", Context.MODE_PRIVATE)
        val host = prefs.getString("host", "") ?: ""
        views.setTextViewText(
            R.id.widget_status,
            if (host.isNotBlank()) "Laptop sathe pair chhe 💧" else "Pair karva tap kar")
        val openApp = PendingIntent.getActivity(
            context, 0,
            Intent(context, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        views.setOnClickPendingIntent(R.id.widget_root, openApp)
        views.setOnClickPendingIntent(R.id.widget_share, openApp)
        manager.updateAppWidget(id, views)
    }
}
