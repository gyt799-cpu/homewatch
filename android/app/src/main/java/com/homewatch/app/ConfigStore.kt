package com.homewatch.app

import android.content.Context
import org.json.JSONObject

/**
 * 本地配置存储（SharedPreferences）与一键导入解析器。
 * 支持两种导入格式：
 * 1. HomeWatch 扫码/复制的 JSON 组合包：{"v":1,"app":"homewatch","name":"...","url":"...","lan_url":"...","wg":"[Interface]..."}
 * 2. 标准 WireGuard .conf 文本
 */
data class AppConfig(
    val homeUrl: String = "",
    val lanUrl: String = "",
    val wgConf: String = "",
    val peerName: String = "",
    val autoTunnel: Boolean = true
) {
    val isConfigured: Boolean
        get() = homeUrl.isNotBlank() || lanUrl.isNotBlank()
}

data class ImportResult(
    val homeUrl: String? = null,
    val lanUrl: String? = null,
    val wgConf: String? = null,
    val peerName: String? = null
)

object ConfigStore {
    private const val PREF_NAME = "homewatch_config"
    private const val KEY_HOME_URL = "home_url"
    private const val KEY_LAN_URL = "lan_url"
    private const val KEY_WG_CONF = "wg_conf"
    private const val KEY_PEER_NAME = "peer_name"
    private const val KEY_AUTO_TUNNEL = "auto_tunnel"

    fun load(context: Context): AppConfig {
        val sp = context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
        return AppConfig(
            homeUrl = sp.getString(KEY_HOME_URL, "")?.trim().orEmpty(),
            lanUrl = sp.getString(KEY_LAN_URL, "")?.trim().orEmpty(),
            wgConf = sp.getString(KEY_WG_CONF, "")?.trim().orEmpty(),
            peerName = sp.getString(KEY_PEER_NAME, "")?.trim().orEmpty(),
            autoTunnel = sp.getBoolean(KEY_AUTO_TUNNEL, true)
        )
    }

    fun save(context: Context, cfg: AppConfig) {
        context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE).edit()
            .putString(KEY_HOME_URL, normalizeUrl(cfg.homeUrl))
            .putString(KEY_LAN_URL, normalizeUrl(cfg.lanUrl))
            .putString(KEY_WG_CONF, cfg.wgConf.trim())
            .putString(KEY_PEER_NAME, cfg.peerName.trim())
            .putBoolean(KEY_AUTO_TUNNEL, cfg.autoTunnel)
            .apply()
    }

    fun normalizeUrl(raw: String): String {
        val s = raw.trim().trimEnd('/')
        if (s.isEmpty()) return ""
        return if (s.startsWith("http://", true) || s.startsWith("https://", true)) {
            s
        } else {
            "http://$s"
        }
    }

    /**
     * 解析扫码、文件或剪贴板导入的内容。
     */
    fun parseImport(raw: String): ImportResult? {
        val text = raw.trim()
        if (text.isEmpty()) return null

        // 1. 优先尝试解析 HomeWatch 一键配置 JSON
        if (text.startsWith("{")) {
            try {
                val obj = JSONObject(text)
                val wg = obj.optString("wg", "").trim()
                val url = obj.optString("url", "").trim()
                val lanUrl = obj.optString("lan_url", "").trim()
                val name = obj.optString("name", "").trim()
                if (wg.isNotEmpty() || url.isNotEmpty() || lanUrl.isNotEmpty()) {
                    return ImportResult(
                        homeUrl = url.ifEmpty { null },
                        lanUrl = lanUrl.ifEmpty { null },
                        wgConf = wg.ifEmpty { null },
                        peerName = name.ifEmpty { null }
                    )
                }
            } catch (_: Exception) {
                // 非有效 JSON，继续尝试按纯文本解析
            }
        }

        // 2. 标准 WireGuard .conf 文本
        if (text.contains("[Interface]", ignoreCase = true) &&
            text.contains("[Peer]", ignoreCase = true)
        ) {
            return ImportResult(wgConf = text)
        }

        // 3. 纯 URL
        if (text.startsWith("http://", true) || text.startsWith("https://", true)) {
            return ImportResult(homeUrl = text)
        }

        return null
    }
}
