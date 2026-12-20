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
class QuickChip(context: Context, private val option: QuickOption, private val horizontal: Boolean = false, private val onLongPress: ((QuickChip) -> Unit)? = null,
                private val onPress: (QuickChip) -> Unit) : LinearLayout(context) {
    private val d = resources.displayMetrics.density
    private val icon = ImageView(context)
    private val label = TextView(context)
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x664FC3F7 }
    private val rect = RectF()
    private var progress = 0f
    private var holding: ValueAnimator? = null
    private var restore: Runnable? = null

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
        addView(label, LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { if (horizontal) marginStart = (16 * d).toInt() else topMargin = (6 * d).toInt() })
        contentDescription = option.label
        if (!option.hold) setOnClickListener { onPress(this) }
        // A long press plays a message on the phone (a preview). Not on hold-to-confirm buttons: there holding confirms.
        if (!option.hold && onLongPress != null) setOnLongClickListener { performHapticFeedback(HapticFeedbackConstants.LONG_PRESS); onLongPress.invoke(this); true }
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
                holding = ValueAnimator.ofFloat(0f, 1f).apply {
                    duration = HOLD_MILLIS
                    addUpdateListener { progress = it.animatedValue as Float; invalidate() }
                    addListener(object : android.animation.AnimatorListenerAdapter() {
                        override fun onAnimationEnd(animation: android.animation.Animator) {
                            if (progress >= 1f) { performHapticFeedback(HapticFeedbackConstants.CONFIRM); progress = 0f; invalidate(); onPress(this@QuickChip) }
                        }
                    })
                    start()
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (progress < 1f) { holding?.cancel(); holding = null; progress = 0f; invalidate() }
                return true
            }
        }
        return true
    }

    /** While Home Assistant is being asked. */
    fun busy() { isEnabled = false; alpha = 0.6f; label.text = "\u2026" }

    /** The answer: a tick for a moment, or back to normal. */
    fun done(ok: Boolean) {
        alpha = 1f
        label.text = option.label
        if (ok) {
            icon.setImageResource(R.drawable.ic_check)
            icon.imageTintList = android.content.res.ColorStateList.valueOf(Ui.GREEN)
            restore?.let { removeCallbacks(it) }
            restore = Runnable { setIcon(); icon.imageTintList = null }.also { postDelayed(it, 1400) }
        }
        isEnabled = true
    }

    private fun setIcon() {
        if (option.message) { icon.setImageResource(R.drawable.ic_speaker); return }
        val id = resources.getIdentifier("ic_q_${option.icon}", "drawable", context.packageName)
        icon.setImageResource(if (id != 0) id else R.drawable.ic_q_bell)
    }

    private companion object { const val HOLD_MILLIS = 700L }
}

/** Up to four shortcuts side by side (or one under another). */
class QuickRow(context: Context, private val vertical: Boolean = false) : LinearLayout(context) {
    init { orientation = if (vertical) VERTICAL else HORIZONTAL; isBaselineAligned = false }

    /** [onPreview]: plays a message option on the phone; a long press on it, and in a list also a play button beside it. */
    fun set(options: List<QuickOption>, onPreview: ((QuickOption) -> Unit)? = null, onPress: (QuickOption, QuickChip) -> Unit) {
        removeAllViews()
        val d = resources.displayMetrics.density
        for ((i, option) in options.take(QuickOption.MAX).withIndex()) {
            val preview = if (option.message && onPreview != null) { _: QuickChip -> onPreview(option) } else null
            val chip = QuickChip(context, option, horizontal = vertical, onLongPress = preview) { c -> onPress(option, c) }
            if (vertical && preview != null) {
                // In a list, a play button beside each message: also for hold-to-confirm ones, which have no long press.
                val play = ImageView(context).apply {
                    setImageResource(R.drawable.ic_play)
                    background = Ui.surface(context, Ui.SURFACE2, 18, Ui.OUTLINE)
                    scaleType = ImageView.ScaleType.CENTER
                    contentDescription = context.getString(R.string.preview_message)
                    setOnClickListener { onPreview!!(option) }
                }
                val line = LinearLayout(context).apply {
                    isBaselineAligned = false
                    addView(chip, LayoutParams(0, android.view.ViewGroup.LayoutParams.MATCH_PARENT, 1f))
                    addView(play, LayoutParams((56 * d).toInt(), android.view.ViewGroup.LayoutParams.MATCH_PARENT).apply { marginStart = (8 * d).toInt() })
                }
                addView(line, LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, WRAP_CONTENT).apply { if (i > 0) topMargin = (8 * d).toInt() })
            } else if (vertical) addView(chip, LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, WRAP_CONTENT).apply { if (i > 0) topMargin = (8 * d).toInt() })
            else addView(chip, LayoutParams(0, android.view.ViewGroup.LayoutParams.MATCH_PARENT, 1f).apply { if (i > 0) marginStart = (8 * d).toInt() })  // one height for all
        }
        visibility = if (options.isEmpty()) GONE else VISIBLE
    }
}
