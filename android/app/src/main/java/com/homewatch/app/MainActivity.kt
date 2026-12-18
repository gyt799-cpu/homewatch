package com.homewatch.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.net.http.SslError
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.SslErrorHandler
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.wireguard.android.backend.Tunnel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.net.InetSocketAddress
import java.net.Socket

/**
 * HomeWatch 主界面：
 * 1. 智能分流：优先探测局域网是否可达，在家直连不耗隧道；在外自动拉起内置 WireGuard 隧道。
 * 2. WebView 完整支持：自签内网 HTTPS、WebRTC 麦克风语音对讲、HLS 全屏历史回放。
 * 3. 右下角悬浮胶囊：查看连接状态（局域网直连 / WireGuard 已加密），一键切换隧道或扫码重配。
 */
class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var fullscreenContainer: FrameLayout
    private lateinit var loadingOverlay: LinearLayout
    private lateinit var loadingText: TextView
    private lateinit var statusFab: TextView

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var currentConfig: AppConfig = AppConfig()
    private var currentLoadedUrl: String = ""
    private var pendingWebPermission: PermissionRequest? = null
    private var customView: View? = null
    private var customViewCallback: WebChromeClient.CustomViewCallback? = null

    private val vpnPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            connectTunnelAndLoad()
        } else {
            hideLoading()
            updateBadge("● 未授权隧道", false)
            Toast.makeText(this, "未授予 VPN 权限，将尝试直接访问地址", Toast.LENGTH_LONG).show()
            loadTargetUrl(pickPrimaryUrl())
        }
    }

    private val audioPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        val req = pendingWebPermission
        pendingWebPermission = null
        if (req != null) {
            if (granted) {
                req.grant(req.resources)
            } else {
                req.deny()
                Toast.makeText(this, "未授予麦克风权限，无法使用语音对讲", Toast.LENGTH_SHORT).show()
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        currentConfig = ConfigStore.load(this)
        if (!currentConfig.isConfigured) {
            openSetup(finishSelf = true)
            return
        }

        setContentView(R.layout.activity_main)
        webView = findViewById(R.id.webView)
        fullscreenContainer = findViewById(R.id.fullscreenContainer)
        loadingOverlay = findViewById(R.id.loadingOverlay)
        loadingText = findViewById(R.id.loadingText)
        statusFab = findViewById(R.id.statusFab)

        setupWebView()
        setupBackHandler()

        statusFab.setOnClickListener { showQuickMenu() }

        WgTunnelManager.setStateListener { state ->
            runOnUiThread {
                if (state == Tunnel.State.UP) {
                    updateBadge("● WG 已加密", true)
                } else {
                    updateBadge("● 局域网/直连", false)
                }
            }
        }

        smartConnectAndLoad()
    }

    override fun onDestroy() {
        WgTunnelManager.setStateListener(null)
        scope.cancel()
        super.onDestroy()
    }

    private fun setupBackHandler() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (customView != null) {
                    exitFullscreen()
                } else if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    finish()
                }
            }
        })
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        val ws = webView.settings
        ws.javaScriptEnabled = true
        ws.domStorageEnabled = true
        ws.databaseEnabled = true
        ws.mediaPlaybackRequiresUserGesture = false
        ws.allowFileAccess = true
        ws.mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
        ws.useWideViewPort = true
        ws.loadWithOverviewMode = true
        ws.builtInZoomControls = false

        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(webView, true)
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView?,
                request: WebResourceRequest?
            ): Boolean {
                return false
            }

            @SuppressLint("WebViewClientOnReceivedSslError")
            override fun onReceivedSslError(
                view: WebView?,
                handler: SslErrorHandler?,
                error: SslError?
            ) {
                val host = Uri.parse(error?.url.orEmpty()).host.orEmpty()
                if (isPrivateLanHost(host)) {
                    // 仅对内网私有 IP 的自签名证书放行（例如内置 HTTPS 8444 端口），公网域名仍严格校验
                    handler?.proceed()
                } else {
                    handler?.cancel()
                }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                hideLoading()
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: android.webkit.WebResourceError?
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    hideLoading()
                    Toast.makeText(
                        this@MainActivity,
                        "页面加载失败：${error?.description ?: "连接超时"}，可点右下角菜单重试或切换地址",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest?) {
                if (request == null) return
                runOnUiThread {
                    val needsAudio = request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                    if (needsAudio) {
                        val granted = ContextCompat.checkSelfPermission(
                            this@MainActivity,
                            Manifest.permission.RECORD_AUDIO
                        ) == PackageManager.PERMISSION_GRANTED
                        if (granted) {
                            request.grant(request.resources)
                        } else {
                            pendingWebPermission = request
                            audioPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    } else {
                        request.grant(request.resources)
                    }
                }
            }

            override fun onShowCustomView(view: View?, callback: CustomViewCallback?) {
                if (view == null) return
                if (customView != null) {
                    callback?.onCustomViewHidden()
                    return
                }
                customView = view
                customViewCallback = callback
                fullscreenContainer.addView(view)
                fullscreenContainer.visibility = View.VISIBLE
                statusFab.visibility = View.GONE
            }

            override fun onHideCustomView() {
                exitFullscreen()
            }
        }
    }

    private fun exitFullscreen() {
        customView?.let { fullscreenContainer.removeView(it) }
        customView = null
        customViewCallback?.onCustomViewHidden()
        customViewCallback = null
        fullscreenContainer.visibility = View.GONE
        statusFab.visibility = View.VISIBLE
    }

    /**
     * 智能连接流程：
     * 1. 若隧道已开启，直接加载 HomeWatch。
     * 2. 优先 TCP 探测局域网地址（1.2 秒超时）；在家直接进入，无需拉起隧道。
     * 3. 局域网不可达且已配置 WireGuard，自动拉起加密隧道再加载。
     */
    private fun smartConnectAndLoad() {
        val primaryUrl = pickPrimaryUrl()
        if (primaryUrl.isBlank()) {
            openSetup(finishSelf = true)
            return
        }

        if (WgTunnelManager.isUp()) {
            updateBadge("● WG 已加密", true)
            loadTargetUrl(primaryUrl)
            return
        }

        showLoading("正在检测家庭网络…")
        scope.launch {
            val probeUrl = currentConfig.lanUrl.ifBlank { primaryUrl }
            val lanReachable = probeTcpReachable(probeUrl, timeoutMs = 1200)

            if (lanReachable) {
                updateBadge("● 局域网直连", false)
                loadTargetUrl(primaryUrl)
            } else if (currentConfig.autoTunnel && currentConfig.wgConf.isNotBlank()) {
                requestVpnAndConnect()
            } else {
                updateBadge("● 直连模式", false)
                loadTargetUrl(primaryUrl)
            }
        }
    }

    private fun requestVpnAndConnect() {
        val intent = WgTunnelManager.prepareVpn(this)
        if (intent != null) {
            showLoading("请授予 WireGuard 隧道权限…")
            vpnPermissionLauncher.launch(intent)
        } else {
            connectTunnelAndLoad()
        }
    }

    private fun connectTunnelAndLoad() {
        showLoading("正在建立 WireGuard 加密隧道…")
        scope.launch {
            val res = WgTunnelManager.connect(this@MainActivity, currentConfig.wgConf)
            if (res.isSuccess) {
                updateBadge("● WG 已加密", true)
                // 等待系统路由表与 WebView 网络栈同步新创建的 tun0 接口
                delay(450)
                val target = pickPrimaryUrl()
                if (probeTcpReachable(target, timeoutMs = 3500)) {
                    loadTargetUrl(target)
                } else {
                    // 若 192.168.x.x 暂不可达，自动尝试通过 WireGuard 服务端自身隧道 IP（10.88.0.1）访问
                    val fallback = buildWgGatewayFallbackUrl(target)
                    if (fallback != null && probeTcpReachable(fallback, timeoutMs = 3000)) {
                        loadTargetUrl(fallback)
                    } else {
                        hideLoading()
                        loadTargetUrl(target)
                    }
                }
            } else {
                hideLoading()
                updateBadge("● 隧道失败", false)
                Toast.makeText(
                    this@MainActivity,
                    "WireGuard 启动失败：${res.exceptionOrNull()?.message}",
                    Toast.LENGTH_LONG
                ).show()
                loadTargetUrl(pickPrimaryUrl())
            }
        }
    }

    private fun pickPrimaryUrl(): String {
        return currentConfig.homeUrl.ifBlank { currentConfig.lanUrl }
    }

    private fun loadTargetUrl(url: String) {
        currentLoadedUrl = url
        showLoading("正在加载 HomeWatch…")
        webView.loadUrl(url)
    }

    private fun showQuickMenu() {
        val tunnelUp = WgTunnelManager.isUp()
        val hasWg = currentConfig.wgConf.isNotBlank()
        val items = mutableListOf<String>()

        if (hasWg) {
            items.add(if (tunnelUp) "断开 WireGuard 加密隧道" else "手动连接 WireGuard 加密隧道")
        }
        items.add("刷新当前页面")
        if (currentConfig.homeUrl.isNotBlank() && currentConfig.lanUrl.isNotBlank() &&
            currentConfig.homeUrl != currentConfig.lanUrl
        ) {
            items.add("切换访问地址（HTTPS / 局域网）")
        }
        items.add("扫码导入 / 修改连接配置")

        AlertDialog.Builder(this)
            .setTitle(
                if (tunnelUp) "HomeWatch · WireGuard 已加密"
                else "HomeWatch · 连接菜单"
            )
            .setItems(items.toTypedArray()) { _, which ->
                val picked = items[which]
                when {
                    picked.startsWith("断开 WireGuard") -> {
                        scope.launch {
                            WgTunnelManager.disconnect(this@MainActivity)
                            updateBadge("● 已断开隧道", false)
                            Toast.makeText(this@MainActivity, "WireGuard 已断开", Toast.LENGTH_SHORT).show()
                        }
                    }
                    picked.startsWith("手动连接 WireGuard") -> {
                        requestVpnAndConnect()
                    }
                    picked == "刷新当前页面" -> {
                        webView.reload()
                    }
                    picked.startsWith("切换访问地址") -> {
                        val nextUrl = if (currentLoadedUrl == currentConfig.homeUrl) {
                            currentConfig.lanUrl
                        } else {
                            currentConfig.homeUrl
                        }
                        loadTargetUrl(nextUrl)
                    }
                    picked.startsWith("扫码导入") -> {
                        openSetup(finishSelf = false)
                    }
                }
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun openSetup(finishSelf: Boolean) {
        startActivity(Intent(this, SetupActivity::class.java))
        if (finishSelf) finish()
    }

    private fun showLoading(msg: String) {
        loadingText.text = msg
        loadingOverlay.visibility = View.VISIBLE
    }

    private fun hideLoading() {
        loadingOverlay.visibility = View.GONE
    }

    private fun updateBadge(text: String, encrypted: Boolean) {
        statusFab.text = text
        statusFab.alpha = if (encrypted) 0.92f else 0.78f
    }

    private suspend fun probeTcpReachable(urlStr: String, timeoutMs: Int): Boolean =
        withContext(Dispatchers.IO) {
            try {
                val uri = Uri.parse(urlStr)
                val host = uri.host ?: return@withContext false
                val port = if (uri.port > 0) uri.port else if (uri.scheme.equals("https", true)) 443 else 80
                Socket().use { socket ->
                    socket.connect(InetSocketAddress(host, port), timeoutMs)
                }
                true
            } catch (_: Exception) {
                false
            }
        }

    private fun buildWgGatewayFallbackUrl(urlStr: String): String? {
        return try {
            val uri = Uri.parse(urlStr)
            val scheme = uri.scheme ?: "https"
            val port = if (uri.port > 0) ":${uri.port}" else ""
            "$scheme://10.88.0.1$port"
        } catch (_: Exception) {
            null
        }
    }

    private fun isPrivateLanHost(host: String): Boolean {
        if (host.isBlank()) return false
        if (host == "localhost" || host == "127.0.0.1" || host == "::1") return true
        if (host.startsWith("10.") || host.startsWith("192.168.")) return true
        if (host.startsWith("172.")) {
            val second = host.split(".").getOrNull(1)?.toIntOrNull() ?: return false
            if (second in 16..31) return true
        }
        return false
    }
}
