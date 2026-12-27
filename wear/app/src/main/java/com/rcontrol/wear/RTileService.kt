package com.rcontrol.wear

import android.content.Context
import android.content.Intent
import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.ColorBuilders.argb
import androidx.wear.protolayout.DimensionBuilders.dp
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.ResourceBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders
import androidx.wear.tiles.TileService
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture

/**
 * R tile for Galaxy Watch 4 (Wear OS): swipe from watch face to see
 * R status; tap opens R Control (media, approvals, share status).
 * Build/device verification pending (no Wear toolchain in VM).
 */
class RTileService : TileService() {

    override fun onTileRequest(
        requestParams: RequestBuilders.TileRequest
    ): ListenableFuture<TileBuilders.Tile> {
        val prefs = getSharedPreferences("rcontrol_wear", Context.MODE_PRIVATE)
        val host = prefs.getString("host", "") ?: ""
        val status = if (host.isNotBlank()) "Laptop: $host" else "Pair karva tap kar"

        val openApp = ModifiersBuilders.Clickable.Builder()
            .setId("open_r")
            .setOnClick(
                ActionBuilders.LaunchAction.Builder()
                    .setAndroidActivity(
                        ActionBuilders.AndroidActivity.Builder()
                            .setPackageName(packageName)
                            .setClassName(MainActivity::class.java.name)
                            .build())
                    .build())
            .build()

        val layout = LayoutElementBuilders.Column.Builder()
            .setWidth(dp(180f))
            .setModifiers(ModifiersBuilders.Modifiers.Builder()
                .setClickable(openApp).build())
            .addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText("💧 R")
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(dp(34f))
                            .setColor(argb(0xFFFFF8EC.toInt()))
                            .build())
                    .build())
            .addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText(status)
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(dp(14f))
                            .setColor(argb(0xFFFFE9C9.toInt()))
                            .build())
                    .build())
            .addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText("Media • Share • Approve")
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(dp(12f))
                            .setColor(argb(0xFFFFD9A0.toInt()))
                            .build())
                    .build())
            .build()

        val tile = TileBuilders.Tile.Builder()
            .setResourcesVersion("1")
            .setTileTimeline(
                TimelineBuilders.Timeline.Builder()
                    .addTimelineEntry(
                        TimelineBuilders.TimelineEntry.Builder()
                            .setLayout(
                                LayoutElementBuilders.Layout.Builder()
                                    .setRoot(layout).build())
                            .build())
                    .build())
            .build()
        return Futures.immediateFuture(tile)
    }

    override fun onTileResourcesRequest(
        requestParams: RequestBuilders.ResourcesRequest
    ): ListenableFuture<ResourceBuilders.Resources> {
        return Futures.immediateFuture(
            ResourceBuilders.Resources.Builder().setVersion("1").build())
    }

    companion object {
        fun openIntent(context: Context): Intent =
            Intent(context, MainActivity::class.java)
    }
}
