package es.cmos486.wiboxcall

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

/** One shortcut: an icon and a name. With "hold to confirm", it fills while pressed and only acts when it is full. */
class QuickChip(context: Context, private val option: QuickOption, private val horizontal: Boolean = false, private val onPress: (QuickChip) -> Unit) : LinearLayout(context) {
    private val d = resources.displayMetrics.density
    private val icon = ImageView(context)
    private val label = TextView(context)
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x664FC3F7 }
    private val rect = RectF()
    private var progress = 0f
    private var holding: ValueAnimator? = null
    private var restore: Runnable? = null
    private var unhint: Runnable? = null
    private val hint = TextView(context)
    private var holdMillis = HoldTime.DEFAULT_MILLIS
    private var downAt = 0L

    init {
        orientation = if (horizontal) HORIZONTAL else VERTICAL
        gravity = if (horizontal) Gravity.CENTER_VERTICAL else Gravity.CENTER
        background = Ui.surface(context, Ui.SURFACE2, 18, Ui.OUTLINE)
        if (horizontal) setPadding((18 * d).toInt(), (14 * d).toInt(), (18 * d).toInt(), (14 * d).toInt()) else setPadding((8 * d).toInt(), (12 * d).toInt(), (8 * d).toInt(), (12 * d).toInt())
        setWillNotDraw(false)
        setIcon()
        label.apply {
            text = option.label; textSize = if (horizontal) 17f else 13f; setTextColor(Ui.TEXT); gravity = if (horizontal) Gravity.START else Gravity.CENTER
            maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END
        }
        // A message is marked with a speaker; one that opens the door after it, with a speaker and a door.
        val icons = LinearLayout(context).apply {
            gravity = Gravity.CENTER
            addView(icon, LayoutParams((26 * d).toInt(), (26 * d).toInt()))
            if (option.message && option.door) addView(ImageView(context).apply { setImageResource(R.drawable.ic_q_door) }, LayoutParams((22 * d).toInt(), (22 * d).toInt()).apply { marginStart = (4 * d).toInt() })
        }
        addView(icons, LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        // Hold buttons say so under the name, all the time: a plain tap does nothing else.
        hint.apply {
            text = context.getString(R.string.hold_hint); textSize = if (horizontal) 12f else 10.5f; setTextColor(Ui.MUTED)
            gravity = label.gravity; maxLines = 2; visibility = if (option.hold) VISIBLE else GONE
        }
        val texts = LinearLayout(context).apply {
            orientation = VERTICAL; gravity = if (horizontal) Gravity.START else Gravity.CENTER_HORIZONTAL
            addView(label, LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
            addView(hint, LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = (2 * d).toInt() })
        }
        addView(texts, LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { if (horizontal) marginStart = (16 * d).toInt() else topMargin = (6 * d).toInt() })
        contentDescription = if (option.hold) "${option.label}. ${context.getString(R.string.hold_hint)}" else option.label
        if (!option.hold) setOnClickListener { onPress(this) }
    }

    override fun dispatchDraw(canvas: Canvas) {
        if (progress > 0f) {
            rect.set(0f, 0f, width * progress, height.toFloat())
            val save = canvas.save()
            canvas.clipRect(rect)
            canvas.drawRoundRect(0f, 0f, width.toFloat(), height.toFloat(), 18 * d, 18 * d, fill)
            canvas.restoreToCount(save)
        }
        super.dispatchDraw(canvas)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (!option.hold || !isEnabled) return super.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                downAt = event.eventTime
                if (progress == 0f) holdMillis = HoldTime.millis(OpenSettings(context).holdSeconds)  // read now: settings may have changed since this view was built
                holding?.cancel()
                holding = ValueAnimator.ofFloat(progress, 1f).apply {
                    duration = (holdMillis * (1f - progress)).toLong().coerceAtLeast(1)
                    interpolator = android.view.animation.LinearInterpolator()
                    addUpdateListener { progress = it.animatedValue as Float; invalidate() }
                    addListener(object : android.animation.AnimatorListenerAdapter() {
                        private var cancelled = false
                        override fun onAnimationCancel(animation: android.animation.Animator) { cancelled = true }
                        override fun onAnimationEnd(animation: android.animation.Animator) {
                            if (cancelled || progress < 1f) return
                            holding = null
                            confirmBuzz()
                            progress = 0f; invalidate(); onPress(this@QuickChip)
                        }
                    })
                    start()
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (progress < 1f && holding != null) {
                    holding?.cancel(); holding = null
                    if (event.actionMasked == MotionEvent.ACTION_UP && !HoldTime.confirmed(event.eventTime - downAt, holdMillis)) explain()
                    unwind()
                }
                return true
            }
        }
        return true
    }

    /** A short tap: a short buzz, the instruction in the button for a moment, and the fill runs back. */
    private fun explain() {
        buzz(longArrayOf(0, 30, 60, 30))
        hint.text = context.getString(if (option.door || option.message) R.string.hold_to_open else R.string.hold_to_confirm)
        hint.setTextColor(Ui.AMBER)
        announceForAccessibility(hint.text)
        unhint?.let { removeCallbacks(it) }
        unhint = Runnable { hint.text = context.getString(R.string.hold_hint); hint.setTextColor(Ui.MUTED) }.also { postDelayed(it, 2200) }
    }

    private fun unwind() {
        val from = progress
        holding = null
        ValueAnimator.ofFloat(from, 0f).apply {
            duration = HoldTime.unwindMillis(from)
            addUpdateListener { if (holding == null) { progress = it.animatedValue as Float; invalidate() } }
            start()
        }
    }

    private fun confirmBuzz() {
        performHapticFeedback(HapticFeedbackConstants.CONFIRM)
        buzz(longArrayOf(0, 60, 80, 120))
    }

    /** Haptics can be off system-wide for view feedback; a vibration pattern still tells the finger. */
    private fun buzz(pattern: LongArray) {
        try {
            val v = if (android.os.Build.VERSION.SDK_INT >= 31) (context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as android.os.VibratorManager).defaultVibrator
                    else @Suppress("DEPRECATION") (context.getSystemService(Context.VIBRATOR_SERVICE) as android.os.Vibrator)
            if (v.hasVibrator()) v.vibrate(android.os.VibrationEffect.createWaveform(pattern, -1))
        } catch (_: Exception) {}
    }

    /** While Home Assistant is being asked. */
    fun busy() {
        isEnabled = false; alpha = 0.6f
        label.text = if (option.door) context.getString(R.string.opening) else "\u2026"
        if (option.hold) hint.visibility = GONE
    }

    /** The answer: a tick for a moment, or back to normal. */
    fun done(ok: Boolean) {
        alpha = 1f
        label.text = if (ok && option.hold) context.getString(R.string.done_ok) else option.label
        if (option.hold) hint.visibility = VISIBLE
        if (ok) {
            icon.setImageResource(R.drawable.ic_check)
            icon.imageTintList = android.content.res.ColorStateList.valueOf(Ui.GREEN)
            restore?.let { removeCallbacks(it) }
            restore = Runnable { setIcon(); icon.imageTintList = null; label.text = option.label }.also { postDelayed(it, 1400) }
        }
        isEnabled = true
    }

    private fun setIcon() {
        if (option.message) { icon.setImageResource(R.drawable.ic_speaker); return }
        val id = resources.getIdentifier("ic_q_${option.icon}", "drawable", context.packageName)
        icon.setImageResource(if (id != 0) id else R.drawable.ic_q_bell)
    }

}

/** Up to four shortcuts side by side (or one under another). */
class QuickRow(context: Context, private val vertical: Boolean = false) : LinearLayout(context) {
    init { orientation = if (vertical) VERTICAL else HORIZONTAL; isBaselineAligned = false }

    fun set(options: List<QuickOption>, onPress: (QuickOption, QuickChip) -> Unit) {
        removeAllViews()
        val d = resources.displayMetrics.density
        for ((i, option) in options.take(QuickOption.MAX).withIndex()) {
            val chip = QuickChip(context, option, horizontal = vertical) { c -> onPress(option, c) }
            if (vertical) addView(chip, LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, WRAP_CONTENT).apply { if (i > 0) topMargin = (8 * d).toInt() })
            else addView(chip, LayoutParams(0, android.view.ViewGroup.LayoutParams.MATCH_PARENT, 1f).apply { if (i > 0) marginStart = (8 * d).toInt() })  // one height for all
        }
        visibility = if (options.isEmpty()) GONE else VISIBLE
    }
}
