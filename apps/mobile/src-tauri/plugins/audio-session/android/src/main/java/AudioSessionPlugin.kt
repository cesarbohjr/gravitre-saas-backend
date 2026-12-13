package app.gravitre.audiosession

import android.Manifest
import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import app.tauri.annotation.Command
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin

/*
 * The phone's audio session for Driving mode (FRONT-007 D4, D5). See src/lib.rs.
 *
 * - Transient audio focus for voice communication, communication mode, and the call audio routed to
 *   a Bluetooth headset or the car (SCO / BLE), else a wired headset, else the loudspeaker.
 * - Held only while a drive is active; released (focus abandoned, routing and mode restored) on
 *   deactivate, so the car's audio and other apps get it back.
 * - Events go to the page only while held, as "audio" events, with the same shape as iOS:
 *     interruption began (cause: call or other) / ended (shouldResume), route lost / added / other.
 *   A permanent focus loss sends "began" and no "ended". The page decides what a pause means; this
 *   file never resumes anything by itself.
 * - The microphone permission (RECORD_AUDIO) is asked for by the page's capture, not here: activation
 *   is refused while it isn't granted.
 */
@TauriPlugin
class AudioSessionPlugin(private val activity: Activity) : Plugin(activity) {
    private val audio = activity.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val main = Handler(Looper.getMainLooper())
    private var active = false
    private var focus: AudioFocusRequest? = null
    private var previousMode = AudioManager.MODE_NORMAL
    private var scoStarted = false

    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        if (!active) return@OnAudioFocusChangeListener
        when (change) {
            AudioManager.AUDIOFOCUS_LOSS, AudioManager.AUDIOFOCUS_LOSS_TRANSIENT, AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> {
                val inCall = audio.mode == AudioManager.MODE_IN_CALL || audio.mode == AudioManager.MODE_RINGTONE
                send(JSObject().put("type", "interruption").put("phase", "began").put("cause", if (inCall) "call" else "other"))
            }
            AudioManager.AUDIOFOCUS_GAIN ->
                send(JSObject().put("type", "interruption").put("phase", "ended").put("shouldResume", true))
        }
    }

    private val devices = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(added: Array<out AudioDeviceInfo>) {
            if (!active || added.none { it.isSink && kind(it.type) != "unknown" }) return
            route()
            send(JSObject().put("type", "route").put("change", "added").put("route", current()))
        }

        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>) {
            if (!active || removed.none { it.isSink && (kind(it.type) == "bluetooth" || kind(it.type) == "wired" || kind(it.type) == "car") }) return
            route()
            send(JSObject().put("type", "route").put("change", "lost").put("route", current()))
        }
    }

    // Headphones or the car unplugged: Android's own "about to play out loud" signal.
    private val noisy = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (!active || intent.action != AudioManager.ACTION_AUDIO_BECOMING_NOISY) return
            send(JSObject().put("type", "route").put("change", "lost").put("route", current()))
        }
    }

    @Command
    @Suppress("DEPRECATION")
    fun activate(invoke: Invoke) {
        if (activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            invoke.reject("The microphone isn't allowed for Gravitre.", "mic_denied")
            return
        }
        if (active) {
            invoke.resolve(JSObject().put("route", current()))
            return
        }
        val granted = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                .setOnAudioFocusChangeListener(focusListener, main)
                .build()
            focus = request
            audio.requestAudioFocus(request)
        } else {
            audio.requestAudioFocus(focusListener, AudioManager.STREAM_VOICE_CALL, AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
        }
        if (granted != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            focus = null
            invoke.reject("Another app is using the audio.", "busy")
            return
        }
        previousMode = audio.mode
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        active = true
        route()
        audio.registerAudioDeviceCallback(devices, main)
        activity.registerReceiver(noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY))
        invoke.resolve(JSObject().put("route", current()))
    }

    @Command
    fun deactivate(invoke: Invoke) {
        release()
        invoke.resolve()
    }

    override fun onDestroy() {
        release()
        super.onDestroy()
    }

    @Suppress("DEPRECATION")
    private fun release() {
        if (!active) return
        active = false
        audio.unregisterAudioDeviceCallback(devices)
        try { activity.unregisterReceiver(noisy) } catch (e: IllegalArgumentException) { /* not registered */ }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            audio.clearCommunicationDevice()
        } else {
            if (scoStarted) audio.stopBluetoothSco()
            audio.isSpeakerphoneOn = false
        }
        scoStarted = false
        audio.mode = previousMode
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            focus?.let { audio.abandonAudioFocusRequest(it) }
        } else {
            audio.abandonAudioFocus(focusListener)
        }
        focus = null
    }

    /** The car or a Bluetooth headset first, then a wired headset, then the loudspeaker. */
    @Suppress("DEPRECATION")
    private fun route() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val options = audio.availableCommunicationDevices
            val pick = options.firstOrNull { kind(it.type) == "car" }
                ?: options.firstOrNull { kind(it.type) == "bluetooth" }
                ?: options.firstOrNull { kind(it.type) == "wired" }
                ?: options.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            if (pick != null) audio.setCommunicationDevice(pick)
            return
        }
        val outputs = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)
        if (outputs.any { it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO }) {
            if (!scoStarted) { audio.startBluetoothSco(); audio.isBluetoothScoOn = true; scoStarted = true }
            audio.isSpeakerphoneOn = false
        } else {
            if (scoStarted) { audio.stopBluetoothSco(); audio.isBluetoothScoOn = false; scoStarted = false }
            audio.isSpeakerphoneOn = outputs.none { kind(it.type) == "wired" }
        }
    }

    @Suppress("DEPRECATION")
    private fun current(): JSObject {
        val out: String = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            audio.communicationDevice?.let { kind(it.type) } ?: "unknown"
        } else {
            when {
                scoStarted -> "bluetooth"
                audio.isSpeakerphoneOn -> "speaker"
                audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS).any { kind(it.type) == "wired" } -> "wired"
                else -> "receiver"
            }
        }
        val input = if (out == "bluetooth" || out == "car" || out == "wired") out else "phone"
        return JSObject().put("output", out).put("input", input)
    }

    private fun kind(type: Int): String = when (type) {
        AudioDeviceInfo.TYPE_BUS -> "car"
        AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLUETOOTH_A2DP -> "bluetooth"
        AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_USB_HEADSET -> "wired"
        AudioDeviceInfo.TYPE_BUILTIN_SPEAKER -> "speaker"
        AudioDeviceInfo.TYPE_BUILTIN_EARPIECE -> "receiver"
        else -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && (type == AudioDeviceInfo.TYPE_BLE_HEADSET || type == AudioDeviceInfo.TYPE_BLE_SPEAKER)) "bluetooth" else "unknown"
    }

    private fun send(event: JSObject) = trigger("audio", event)
}
