package com.homewatch.app

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions

/**
 * 配置与一键导入页：支持扫码导入、选择 .conf 文件、剪贴板粘贴与手动编辑。
 */
class SetupActivity : AppCompatActivity() {

    private lateinit var etHomeUrl: EditText
    private lateinit var etLanUrl: EditText
    private lateinit var cbAutoTunnel: CheckBox
    private lateinit var etWgConf: EditText
    private var importedPeerName: String = ""

    private val qrLauncher = registerForActivityResult(ScanContract()) { result ->
        val content = result.contents ?: return@registerForActivityResult
        applyImportedText(content, "扫码导入成功")
    }

    private val filePickerLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri == null) return@registerForActivityResult
        try {
            val text = contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() }
            if (!text.isNullOrBlank()) {
                applyImportedText(text, "文件导入成功")
            } else {
                Toast.makeText(this, "文件内容为空", Toast.LENGTH_SHORT).show()
            }
        } catch (e: Exception) {
            Toast.makeText(this, "读取文件失败：${e.message}", Toast.LENGTH_LONG).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)

        etHomeUrl = findViewById(R.id.etHomeUrl)
        etLanUrl = findViewById(R.id.etLanUrl)
        cbAutoTunnel = findViewById(R.id.cbAutoTunnel)
        etWgConf = findViewById(R.id.etWgConf)

        // 回填已保存配置
        val saved = ConfigStore.load(this)
        etHomeUrl.setText(saved.homeUrl)
        etLanUrl.setText(saved.lanUrl)
        cbAutoTunnel.isChecked = saved.autoTunnel
        etWgConf.setText(saved.wgConf)
        importedPeerName = saved.peerName

        findViewById<Button>(R.id.btnScanQr).setOnClickListener {
            val options = ScanOptions().apply {
                setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                setPrompt("扫描 HomeWatch 设置页生成的 WireGuard 二维码")
                setBeepEnabled(false)
                setOrientationLocked(false)
            }
            qrLauncher.launch(options)
        }

        findViewById<Button>(R.id.btnPickFile).setOnClickListener {
            filePickerLauncher.launch(arrayOf("text/*", "application/octet-stream", "*/*"))
        }

        findViewById<Button>(R.id.btnPaste).setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            val clipText = cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
            if (clipText.isBlank()) {
                Toast.makeText(this, "剪贴板为空", Toast.LENGTH_SHORT).show()
            } else {
                applyImportedText(clipText, "已从剪贴板导入")
            }
        }

        findViewById<Button>(R.id.btnSave).setOnClickListener {
            val homeUrl = etHomeUrl.text.toString().trim()
            val lanUrl = etLanUrl.text.toString().trim()
            val wgConf = etWgConf.text.toString().trim()
            val autoTunnel = cbAutoTunnel.isChecked

            if (homeUrl.isEmpty() && lanUrl.isEmpty()) {
                Toast.makeText(this, "请至少填写一个 HomeWatch 访问地址", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }

            ConfigStore.save(
                this,
                AppConfig(
                    homeUrl = homeUrl.ifEmpty { lanUrl },
                    lanUrl = lanUrl,
                    wgConf = wgConf,
                    peerName = importedPeerName,
                    autoTunnel = autoTunnel
                )
            )
            Toast.makeText(this, "配置已保存", Toast.LENGTH_SHORT).show()

            val intent = Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NEW_TASK
            }
            startActivity(intent)
            finish()
        }
    }

    private fun applyImportedText(raw: String, successMsg: String) {
        val parsed = ConfigStore.parseImport(raw)
        if (parsed == null) {
            Toast.makeText(this, "无法识别的配置格式，请扫描 HomeWatch 二维码或粘贴 .conf", Toast.LENGTH_LONG).show()
            return
        }
        parsed.homeUrl?.let { etHomeUrl.setText(it) }
        parsed.lanUrl?.let { etLanUrl.setText(it) }
        parsed.wgConf?.let { etWgConf.setText(it) }
        parsed.peerName?.let { importedPeerName = it }
        Toast.makeText(this, successMsg, Toast.LENGTH_SHORT).show()
    }
}
