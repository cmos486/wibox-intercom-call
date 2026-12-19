package es.cmos486.wiboxcall

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import com.google.zxing.client.android.Intents
import com.google.zxing.integration.android.IntentIntegrator
import com.journeyapps.barcodescanner.CaptureActivity

/**
 * Pairs this phone with Home Assistant: scan the QR code the WiBox Intercom Call integration shows, or paste its text code.
 * After the scan the pairing is not over: Home Assistant still has to send the intercom (Submit in its dialog). So the
 * screen says so, waits, and turns into "Paired" by itself when the intercom arrives.
 */
class PairActivity : Activity() {
    private lateinit var content: LinearLayout
    private var waitingFor: String? = null  // the phone id just paired, while waiting for its first intercom
    private val check = object : Runnable {
        override fun run() {
            if (waitingFor == null || isFinishing) return
            if (!showIfArrived()) content.postDelayed(this, 1500)
        }
    }

    private fun dp(v: Int) = Ui.dp(this, v)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val field = EditText(this).apply {
            hint = "wiboxcall1:\u2026"
            setSingleLine(true)
            setTextColor(Ui.TEXT)
            setHintTextColor(0xFF6B717B.toInt())
            textSize = 16f
            background = Ui.shape(this@PairActivity, Ui.SURFACE2, 14, Ui.OUTLINE)
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(4), dp(16), dp(24))
            addView(Ui.card(this@PairActivity) { addView(Ui.text(this@PairActivity, getString(R.string.pair_help), 16f)) })
            addView(Ui.button(this@PairActivity, getString(R.string.scan_button), Ui.Kind.PRIMARY, 56) { scan() }, Ui.lp(context = this@PairActivity, top = 18))
            addView(Ui.text(this@PairActivity, getString(R.string.or_paste), 14f, Ui.MUTED, bold = true), Ui.lp(context = this@PairActivity, top = 32, bottom = 8, start = 4))
            addView(field, Ui.lp())
            addView(Ui.button(this@PairActivity, getString(R.string.pair), Ui.Kind.TONAL) { pair(field.text.toString()) }, Ui.lp(context = this@PairActivity, top = 10))
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Ui.BG)
            addView(Ui.header(this@PairActivity, getString(R.string.pair_phone)) { finish() })
            addView(ScrollView(this@PairActivity).apply { addView(content) }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            Ui.fitSystemBars(this)
        }
        setContentView(root)
    }

    private fun scan() {
        IntentIntegrator(this)
            .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
            .setPrompt(getString(R.string.scan_prompt))
            .setBeepEnabled(false)
            .setOrientationLocked(false)
            .setCaptureActivity(PortraitCapture::class.java)
            // Home Assistant draws the code in the theme's colours: in a dark theme the squares are light on a dark
            // background, an inverted code. Look for both kinds.
            .addExtra(Intents.Scan.SCAN_TYPE, Intents.Scan.MIXED_SCAN)
            .initiateScan()
    }

    /** Either way ends here: a scanned or pasted code is stored, and the screen waits for Home Assistant's last step. */
    private fun pair(code: String) {
        try {
            val pairing = Sealed.parsePairing(code)
            KeyVault.save(pairing)
            waitingFor = pairing.phoneId
            showWaiting(false)
            content.removeCallbacks(check)
            content.postDelayed(check, 1500)
        } catch (e: Sealed.SealException) {
            Banner.show(this, getString(R.string.pair_failed))
        }
    }

    private fun arrived(): List<CameraConfig> = waitingFor?.let { id -> Doorbell(this).list().filter { it.phoneId == id } }.orEmpty()

    private fun showIfArrived(): Boolean {
        val got = arrived()
        if (got.isEmpty()) return false
        waitingFor = null
        content.removeAllViews()
        content.addView(Ui.card(this) {
            addView(Ui.text(this@PairActivity, getString(R.string.pair_done_title), 22f, bold = true))
            addView(Ui.text(this@PairActivity, getString(R.string.pair_done_text, got.joinToString { it.name }), 16f).apply { setPadding(0, dp(8), 0, 0) })
        })
        content.addView(Ui.button(this, getString(R.string.done), Ui.Kind.PRIMARY, 56) { finish() }, Ui.lp(context = this, top = 18))
        return true
    }

    /** "Code read. Last step: in Home Assistant, press Submit..." with a check button; [nothingYet] after a manual check. */
    private fun showWaiting(nothingYet: Boolean) {
        content.removeAllViews()
        content.addView(Ui.card(this) {
            addView(Ui.text(this@PairActivity, getString(R.string.pair_read_title), 22f, bold = true))
            addView(Ui.text(this@PairActivity, getString(R.string.pair_last_step), 16f).apply { setPadding(0, dp(8), 0, 0) })
            addView(Ui.text(this@PairActivity, getString(if (nothingYet) R.string.pair_not_yet else R.string.pair_waiting), 14f, Ui.MUTED).apply { setPadding(0, dp(12), 0, 0) })
        })
        content.addView(Ui.button(this, getString(R.string.pair_check), Ui.Kind.TONAL) { if (!showIfArrived()) showWaiting(true) }, Ui.lp(context = this, top = 18))
    }

    override fun onResume() {
        super.onResume()
        Banner.showPending(this)
        if (waitingFor != null && !showIfArrived()) { content.removeCallbacks(check); content.postDelayed(check, 1500) }
    }

    override fun onPause() {
        super.onPause()
        content.removeCallbacks(check)
    }

    @Deprecated("The plain Activity has no result API; the scanner returns here.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        IntentIntegrator.parseActivityResult(requestCode, resultCode, data)?.contents?.let { pair(it) }  // nothing when cancelled
    }
}

/** The scanner, kept upright like the rest of the app. */
class PortraitCapture : CaptureActivity()
