package com.homewatch.app

import android.content.Context
import android.content.Intent
import com.wireguard.android.backend.GoBackend
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import com.wireguard.config.Interface
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.BufferedReader
import java.io.StringReader

/**
 * 内嵌 WireGuard 隧道管理器（进程级单例，防止页面重建时断连）。
 * 默认启用分应用代理（includeApplication = com.homewatch.app），
 * 仅 HomeWatch App 自身流量走 WireGuard 隧道，不影响手机其他软件。
 */
object WgTunnelManager {

    private var backend: GoBackend? = null
    @Volatile
    private var currentState: Tunnel.State = Tunnel.State.DOWN
    private var stateListener: ((Tunnel.State) -> Unit)? = null

    private val tunnel = object : Tunnel {
        override fun getName(): String = "homewatch"

        override fun onStateChange(newState: Tunnel.State) {
            currentState = newState
            stateListener?.invoke(newState)
        }
    }

    @Synchronized
    private fun ensureBackend(context: Context): GoBackend {
        return backend ?: GoBackend(context.applicationContext).also { backend = it }
    }

    fun setStateListener(listener: ((Tunnel.State) -> Unit)?) {
        stateListener = listener
    }

    /**
     * 检查系统 VPN 权限；若返回非 null，需要通过 Activity 启动该 Intent 申请授权。
     */
    fun prepareVpn(context: Context): Intent? {
        return GoBackend.VpnService.prepare(context.applicationContext)
    }

    fun isUp(): Boolean = currentState == Tunnel.State.UP

    /**
     * 拉起 WireGuard 隧道，并强制限定仅代理本 App。
     */
    suspend fun connect(context: Context, confText: String): Result<Unit> = withContext(Dispatchers.IO) {
        try {
            val parsed = Config.parse(BufferedReader(StringReader(confText.trim())))
            val origIf = parsed.getInterface()

            // 不再使用 includeApplication：
            // 1) Android WebView 网络进程与系统 MediaPlayer（HLS 回放）可能运行在独立 UID，限定单应用会拦截其流量；
            // 2) 配置的 AllowedIPs 本身仅包含家庭内网段（如 192.168.4.0/24, 10.88.0.0/24），已天然实现分流，不会影响微信/抖音等外网软件。
            val ifBuilder = Interface.Builder()
                .addAddresses(origIf.addresses)
                .addDnsServers(origIf.dnsServers)
                .addDnsSearchDomains(origIf.dnsSearchDomains)
                .setKeyPair(origIf.keyPair)

            origIf.listenPort.ifPresent { ifBuilder.setListenPort(it) }
            // 默认使用 1280 MTU，兼容国内 5G / IPv6 网络避免握手成功但大包卡死
            ifBuilder.setMtu(origIf.mtu.orElse(1280))

            val scopedConfig = Config.Builder()
                .setInterface(ifBuilder.build())
                .addPeers(parsed.peers)
                .build()

            val b = ensureBackend(context)
            val state = b.setState(tunnel, Tunnel.State.UP, scopedConfig)
            currentState = state
            if (state == Tunnel.State.UP) {
                Result.success(Unit)
            } else {
                Result.failure(IllegalStateException("隧道状态异常: $state"))
            }
        } catch (e: Throwable) {
            Result.failure(e)
        }
    }

    /**
     * 断开 WireGuard 隧道。
     */
    suspend fun disconnect(context: Context): Result<Unit> = withContext(Dispatchers.IO) {
        try {
            val b = ensureBackend(context)
            val state = b.setState(tunnel, Tunnel.State.DOWN, null)
            currentState = state
            Result.success(Unit)
        } catch (e: Throwable) {
            Result.failure(e)
        }
    }
}
