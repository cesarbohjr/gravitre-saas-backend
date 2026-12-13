import AVFoundation
import CallKit
import SwiftRs
import Tauri
import UIKit
import WebKit

// The phone's audio session for Driving mode (FRONT-007 D4, D5). See src/lib.rs.
//
// - Category playAndRecord, mode voiceChat (echo cancellation for hands-free), with Bluetooth
//   hands-free (HFP) so the car's or headset's microphone and speaker are used when connected, and
//   the loudspeaker rather than the earpiece when nothing is connected.
// - Held only while a drive is active, and released with notifyOthersOnDeactivation, so the car's
//   audio and other apps get it back (CarPlay asks the same of voice-based conversation apps).
// - No background audio mode is requested here: working with the phone locked is decision D6.
// - Events go to the page only while the session is held, as "audio" events:
//     interruption began (cause: call, mic or other) / ended (shouldResume: the system's hint only),
//     route lost / added / other (with the current input and output), reset (audio services restarted).
//   The page decides what a pause means; this file never resumes anything by itself.

class AudioSessionPlugin: Plugin {
  private let calls = CXCallObserver()
  private var active = false
  private var observers: [NSObjectProtocol] = []

  public override func load(webview: WKWebView) {
    let center = NotificationCenter.default
    let session = AVAudioSession.sharedInstance()
    observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: session, queue: .main) { [weak self] n in
      self?.interruption(n)
    })
    observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: session, queue: .main) { [weak self] n in
      self?.routeChange(n)
    })
    observers.append(center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: session, queue: .main) { [weak self] _ in
      guard let self = self, self.active else { return }
      // The session the drive held no longer exists; the page has to activate a new one.
      self.active = false
      self.trigger("audio", data: ["type": "reset"])
    })
  }

  deinit {
    observers.forEach { NotificationCenter.default.removeObserver($0) }
  }

  @objc public func activate(_ invoke: Invoke) {
    let session = AVAudioSession.sharedInstance()
    if session.recordPermission == .denied {
      invoke.reject("The microphone isn't allowed for Gravitre.", code: "mic_denied")
      return
    }
    do {
      try session.setCategory(.playAndRecord, mode: .voiceChat, options: [.allowBluetooth, .defaultToSpeaker])
      try session.setActive(true)
      active = true
      invoke.resolve(["route": route(session)])
    } catch let error as NSError {
      // Another app (a call, for one) holds a session that can't be interrupted.
      let busy = error.code == AVAudioSession.ErrorCode.cannotInterruptOthers.rawValue
        || error.code == AVAudioSession.ErrorCode.insufficientPriority.rawValue
      invoke.reject(error.localizedDescription, code: busy ? "busy" : "failed")
    }
  }

  @objc public func deactivate(_ invoke: Invoke) {
    active = false
    do {
      try AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    } catch {
      // Already inactive, or audio still playing out: either way the drive no longer holds it.
    }
    invoke.resolve()
  }

  private func interruption(_ n: Notification) {
    guard active,
      let info = n.userInfo,
      let raw = info[AVAudioSessionInterruptionTypeKey] as? UInt,
      let type = AVAudioSession.InterruptionType(rawValue: raw)
    else { return }
    switch type {
    case .began:
      var cause = calls.calls.contains { !$0.hasEnded } ? "call" : "other"
      if #available(iOS 14.5, *),
        let r = info[AVAudioSessionInterruptionReasonKey] as? UInt,
        AVAudioSession.InterruptionReason(rawValue: r) == .builtInMicMuted
      {
        cause = "mic"
      }
      trigger("audio", data: ["type": "interruption", "phase": "began", "cause": cause])
    case .ended:
      let opts = (info[AVAudioSessionInterruptionOptionKey] as? UInt).map { AVAudioSession.InterruptionOptions(rawValue: $0) } ?? []
      trigger("audio", data: ["type": "interruption", "phase": "ended", "shouldResume": opts.contains(.shouldResume)])
    @unknown default:
      return
    }
  }

  private func routeChange(_ n: Notification) {
    guard active,
      let raw = n.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
      let reason = AVAudioSession.RouteChangeReason(rawValue: raw)
    else { return }
    let change: String
    switch reason {
    case .oldDeviceUnavailable: change = "lost"
    case .newDeviceAvailable: change = "added"
    default: change = "other"
    }
    trigger("audio", data: ["type": "route", "change": change, "route": route(AVAudioSession.sharedInstance())])
  }

  private func route(_ session: AVAudioSession) -> JSObject {
    let out = session.currentRoute.outputs.first.map { kind($0.portType) } ?? "unknown"
    let input = session.currentRoute.inputs.first.map { kind($0.portType) }
    // No input (for example, a route that only plays) is left out; the page reads it as none.
    var r: JSObject = ["output": out]
    if let input = input { r["input"] = input }
    return r
  }

  private func kind(_ port: AVAudioSession.Port) -> String {
    switch port {
    case .carAudio: return "car"
    case .bluetoothHFP, .bluetoothA2DP, .bluetoothLE: return "bluetooth"
    case .headphones, .headsetMic, .usbAudio, .lineOut, .lineIn: return "wired"
    case .builtInSpeaker: return "speaker"
    case .builtInReceiver: return "receiver"
    case .builtInMic: return "phone"
    default: return "unknown"
    }
  }
}

@_cdecl("init_plugin_gravitre_audio_session")
public func initPlugin() -> Plugin {
  return AudioSessionPlugin()
}
