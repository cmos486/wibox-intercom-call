package es.cmos486.wiboxcall

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.LinearLayout
import android.widget.ScrollView

/** The settings: the doorbells this phone knows (open or remove one), pairing, about, and forgetting everything. */
class SettingsActivity : Activity() {
    private lateinit var list: LinearLayout
    private lateinit var companionStatus: android.widget.TextView
    private lateinit var companionBox: LinearLayout
    private lateinit var openTestStatus: android.widget.TextView
    private lateinit var openTestHelp: android.widget.TextView
    private lateinit var openTestButton: android.widget.Button
    private lateinit var permissionButton: android.widget.Button
    private val handler = android.os.Handler(android.os.Looper.getMainLooper())
    private val openTestTimeout = Runnable {
        if (OpenTest.pending(this)) { OpenTest.failed(this); DiagLog.log(this, "open test: the test screen did not open within ${OpenTest.WAIT_MILLIS / 1000}s") }
        if (!isDestroyed) refresh()
    }
    private lateinit var ringWarning: android.widget.TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        fun dp(v: Int) = Ui.dp(this, v)
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(4), dp(16), dp(24))
            addView(Ui.text(this@SettingsActivity, getString(R.string.doorbells_title), 14f, Ui.MUTED, bold = true).apply { setPadding(dp(4), dp(4), 0, dp(8)) })
            addView(list)
            addView(Ui.button(this@SettingsActivity, getString(R.string.pair_phone), Ui.Kind.PRIMARY) {
                startActivity(Intent(this@SettingsActivity, PairActivity::class.java))
            }, Ui.lp(context = this@SettingsActivity, top = 20))
            addView(Ui.button(this@SettingsActivity, getString(R.string.history_title), Ui.Kind.TONAL) {
                startActivity(Intent(this@SettingsActivity, HistoryActivity::class.java))
            }, Ui.lp(context = this@SettingsActivity, top = 10))
            addView(Ui.text(this@SettingsActivity, getString(R.string.open_section), 14f, Ui.MUTED, bold = true).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
            addView(Ui.card(this@SettingsActivity) {
                val group = android.widget.RadioGroup(this@SettingsActivity)
                val direct = android.view.View.generateViewId()
                val messages = android.view.View.generateViewId()
                for ((id, label) in listOf(direct to R.string.open_direct, messages to R.string.open_messages)) {
                    group.addView(android.widget.RadioButton(this@SettingsActivity).apply {
                        this.id = id
                        text = getString(label)
                        setTextColor(Ui.TEXT)
                        textSize = 16f
                        buttonTintList = android.content.res.ColorStateList.valueOf(Ui.PRIMARY)
                    })
                }
                group.check(if (OpenSettings(this@SettingsActivity).messagesScreen) messages else direct)
                group.setOnCheckedChangeListener { _, id -> OpenSettings(this@SettingsActivity).messagesScreen = id == messages }
                addView(group)
                addView(Ui.text(this@SettingsActivity, getString(R.string.open_help), 13f, Ui.MUTED).apply { setPadding(dp(6), dp(2), 0, 0) })
            })
            addView(Ui.text(this@SettingsActivity, getString(R.string.hold_section), 14f, Ui.MUTED, bold = true).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
            addView(Ui.card(this@SettingsActivity) {
                val value = Ui.text(this@SettingsActivity, "", 16f, Ui.TEXT)
                fun show(seconds: Float) { value.text = getString(R.string.hold_seconds, String.format(java.util.Locale.getDefault(), "%.1f", seconds)) }
                show(OpenSettings(this@SettingsActivity).holdSeconds)
                addView(value)
                addView(android.widget.SeekBar(this@SettingsActivity).apply {
                    max = HoldTime.STEPS
                    progress = HoldTime.toStep(OpenSettings(this@SettingsActivity).holdSeconds)
                    progressTintList = android.content.res.ColorStateList.valueOf(Ui.PRIMARY)
                    thumbTintList = android.content.res.ColorStateList.valueOf(Ui.PRIMARY)
                    setOnSeekBarChangeListener(object : android.widget.SeekBar.OnSeekBarChangeListener {
                        override fun onProgressChanged(bar: android.widget.SeekBar, step: Int, fromUser: Boolean) {
                            val seconds = HoldTime.fromStep(step)
                            show(seconds)
                            if (fromUser) OpenSettings(this@SettingsActivity).holdSeconds = seconds
                        }
                        override fun onStartTrackingTouch(bar: android.widget.SeekBar) {}
                        override fun onStopTrackingTouch(bar: android.widget.SeekBar) {}
                    })
                }, Ui.lp(context = this@SettingsActivity, top = 6))
                addView(Ui.text(this@SettingsActivity, getString(R.string.hold_help), 13f, Ui.MUTED).apply { setPadding(dp(6), dp(2), 0, 0) })
            })
            addView(Ui.text(this@SettingsActivity, getString(R.string.talk_section), 14f, Ui.MUTED, bold = true).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
            addView(Ui.card(this@SettingsActivity) {
                addView(android.widget.CheckBox(this@SettingsActivity).apply {
                    text = getString(R.string.echo_cancel)
                    setTextColor(Ui.TEXT)
                    textSize = 16f
                    isChecked = TalkSettings(this@SettingsActivity).echoCancel
                    buttonTintList = android.content.res.ColorStateList.valueOf(Ui.PRIMARY)
                    setOnCheckedChangeListener { _, on -> TalkSettings(this@SettingsActivity).echoCancel = on }
                })
                addView(Ui.text(this@SettingsActivity, getString(R.string.echo_cancel_help), 13f, Ui.MUTED).apply { setPadding(dp(6), dp(2), 0, 0) })
            })
            // Why the ring would be silent, said where the sound settings are.
            ringWarning = Ui.text(this@SettingsActivity, "", 14f, Ui.AMBER).apply { setPadding(dp(6), dp(10), dp(6), 0) }
            addView(ringWarning)
            addView(Ui.button(this@SettingsActivity, getString(R.string.sound_title), Ui.Kind.TONAL) {
                startActivity(Intent(this@SettingsActivity, SoundActivity::class.java))
            }, Ui.lp(context = this@SettingsActivity, top = 10))
            // The automatic opening (a ring opening this app through the Home Assistant app): tested end to end, since
            // another app's permission cannot be read reliably.
            companionBox = LinearLayout(this@SettingsActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(Ui.text(this@SettingsActivity, getString(R.string.companion_section), 14f, Ui.MUTED, bold = true).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
                addView(Ui.card(this@SettingsActivity) {
                    openTestStatus = Ui.text(this@SettingsActivity, "", 15f, bold = true)
                    addView(openTestStatus)
                    companionStatus = Ui.text(this@SettingsActivity, "", 14f, Ui.MUTED)
                    addView(companionStatus, Ui.lp(context = this@SettingsActivity, top = 6))
                    openTestHelp = Ui.text(this@SettingsActivity, getString(R.string.open_test_fail_help), 14f, Ui.AMBER)
                    addView(openTestHelp, Ui.lp(context = this@SettingsActivity, top = 6))
                    openTestButton = Ui.button(this@SettingsActivity, getString(R.string.open_test_button), Ui.Kind.PRIMARY) { runOpenTest() }
                    addView(openTestButton, Ui.lp(context = this@SettingsActivity, top = 10))
                    permissionButton = Ui.button(this@SettingsActivity, getString(R.string.companion_open), Ui.Kind.TONAL) {
                        runCatching { startActivity(CompanionCheck.settingsIntent(this@SettingsActivity)) }
                    }
                    addView(permissionButton, Ui.lp(context = this@SettingsActivity, top = 8))
                })
            }
            addView(companionBox)
            addView(Ui.text(this@SettingsActivity, getString(R.string.diag_section), 14f, Ui.MUTED, bold = true).apply { setPadding(dp(4), dp(24), 0, dp(8)) })
            addView(Ui.card(this@SettingsActivity) {
                addView(Ui.text(this@SettingsActivity, getString(R.string.diag_help), 14f, Ui.MUTED))
                addView(Ui.button(this@SettingsActivity, getString(R.string.diag_share), Ui.Kind.TONAL) { shareDiagnostics() }, Ui.lp(context = this@SettingsActivity, top = 8))
            })
            addView(Ui.button(this@SettingsActivity, getString(R.string.info), Ui.Kind.TONAL) {
                startActivity(Intent(this@SettingsActivity, InfoActivity::class.java))
            }, Ui.lp(context = this@SettingsActivity, top = 10))
            addView(Ui.button(this@SettingsActivity, getString(R.string.forget_everything), Ui.Kind.DANGER) {
                Doorbell(this@SettingsActivity).forgetEverything(); refresh()
            }, Ui.lp(context = this@SettingsActivity, top = 28))
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Ui.BG)
            addView(Ui.header(this@SettingsActivity, getString(R.string.settings_title)) { finish() })
            addView(ScrollView(this@SettingsActivity).apply { addView(content) }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            Ui.fitSystemBars(this)
        }
        setContentView(root)
    }

    override fun onResume() {
        super.onResume()
        refresh()
        Banner.showPending(this)
    }

    /** Ask Home Assistant to have the Home Assistant app open the test screen; it worked if that happens within 10 s. */
    private fun runOpenTest() {
        val config = Doorbell(this).list().firstOrNull() ?: return
        OpenTest.requested(this)
        DiagLog.log(this, "open test: asked Home Assistant")
        refresh()
        Thread {
            val sent = QuickClient.openTest(config)
            runOnUiThread {
                if (sent !is QuickClient.Result.Sent && OpenTest.pending(this)) {
                    OpenTest.notAsked(this)
                    val reason = (sent as? QuickClient.Result.Failed)?.reason
                    DiagLog.log(this, "open test: Home Assistant was not asked (${reason ?: sent})")
                    Banner.show(this, if (reason == QuickClient.OLD_INTEGRATION) getString(R.string.open_test_old_integration)
                        else getString(R.string.open_test_not_sent, reason ?: getString(R.string.pair_again)))
                    handler.removeCallbacks(openTestTimeout)
                    if (!isDestroyed) refresh()
                }
            }
        }.start()
        handler.removeCallbacks(openTestTimeout)
        handler.postDelayed(openTestTimeout, OpenTest.WAIT_MILLIS)
    }

    override fun onDestroy() { handler.removeCallbacks(openTestTimeout); super.onDestroy() }

    private fun shareDiagnostics() {
        val text = DiagLog.recent(this, DIAG_MINUTES)
        if (text.isBlank()) { Banner.show(this, getString(R.string.diag_empty)); return }
        val send = Intent(Intent.ACTION_SEND).setType("text/plain")
            .putExtra(Intent.EXTRA_SUBJECT, "WiBox Call diagnostics ${BuildConfig.VERSION_NAME}")
            .putExtra(Intent.EXTRA_TEXT, "WiBox Call ${BuildConfig.VERSION_NAME}, Android ${android.os.Build.VERSION.RELEASE}, ${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}\n\n$text")
        runCatching { startActivity(Intent.createChooser(send, getString(R.string.diag_share))) }
    }

    private fun refresh() {
        // Another app's permission can only be read on a best-effort basis (seen wrong on a real phone): only a clear
        // "allowed" hides the note, anything else is information, never an error.
        val warnings = mutableListOf<String>()
        if (RingPlayer.alarmMuted(this)) warnings += getString(R.string.warn_alarm_muted)
        val filter = (getSystemService(NOTIFICATION_SERVICE) as android.app.NotificationManager).currentInterruptionFilter
        if (filter != android.app.NotificationManager.INTERRUPTION_FILTER_ALL && filter != android.app.NotificationManager.INTERRUPTION_FILTER_UNKNOWN && !RingSettings(this).ringInDnd)
            warnings += getString(R.string.warn_dnd)
        ringWarning.text = warnings.joinToString("\n")
        ringWarning.visibility = if (warnings.isEmpty()) View.GONE else View.VISIBLE
        val companion = CompanionCheck.state(this)
        val result = OpenTest.result(this)
        val at = OpenTest.at(this)
        val `when` = if (at > 0) android.text.format.DateUtils.formatDateTime(this, at, android.text.format.DateUtils.FORMAT_SHOW_DATE or android.text.format.DateUtils.FORMAT_SHOW_TIME) else ""
        openTestStatus.text = when (result) {
            OpenTest.Result.NEVER -> getString(R.string.open_test_never)
            OpenTest.Result.TESTING -> getString(R.string.open_test_testing)
            OpenTest.Result.OK -> getString(R.string.open_test_last_ok, `when`)
            OpenTest.Result.FAILED -> getString(R.string.open_test_last_failed, `when`)
        }
        openTestStatus.setTextColor(when (result) { OpenTest.Result.OK -> Ui.GREEN; OpenTest.Result.FAILED -> Ui.AMBER; else -> Ui.TEXT })
        companionStatus.text = getString(when {
            companion == CompanionCheck.State.NOT_INSTALLED -> R.string.companion_missing
            result == OpenTest.Result.OK -> R.string.open_test_ok_hint
            else -> R.string.companion_info
        })
        openTestHelp.visibility = if (result == OpenTest.Result.FAILED) View.VISIBLE else View.GONE
        permissionButton.visibility = if (result == OpenTest.Result.OK) View.GONE else View.VISIBLE
        val canTest = Doorbell(this).list().isNotEmpty()
        openTestButton.isEnabled = canTest && result != OpenTest.Result.TESTING
        openTestButton.alpha = if (openTestButton.isEnabled) 1f else 0.5f
        list.removeAllViews()
        val doorbells = Doorbell(this).list()
        if (doorbells.isEmpty()) {
            list.addView(Ui.card(this) { addView(Ui.text(this@SettingsActivity, getString(R.string.no_doorbells), 15f, Ui.MUTED)) })
        }
        for (config in doorbells) {
            val row = LinearLayout(this).apply {
                gravity = Gravity.CENTER_VERTICAL
                background = Ui.surface(this@SettingsActivity, Ui.SURFACE, 20, Ui.OUTLINE)
                setPadding(Ui.dp(this@SettingsActivity, 18), Ui.dp(this@SettingsActivity, 6), Ui.dp(this@SettingsActivity, 8), Ui.dp(this@SettingsActivity, 6))
                setOnClickListener {
                    startActivity(Intent(this@SettingsActivity, CallActivity::class.java).putExtra(Doorbell.EXTRA_DOORBELL, config.id).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP))
                    finish()
                }
                addView(Ui.text(this@SettingsActivity, config.name, 18f, bold = true), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
                addView(Ui.iconButton(this@SettingsActivity, R.drawable.ic_trash, getString(R.string.remove), 44, 0x00000000) {
                    Doorbell(this@SettingsActivity).forget(config.id); refresh()
                })
            }
            list.addView(row, Ui.lp(context = this, bottom = 8))
        }
    }

    private companion object { const val DIAG_MINUTES = 60 }
}
