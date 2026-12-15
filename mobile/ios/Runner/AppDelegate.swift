import Flutter
import UIKit
import UserNotifications

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    // The red number on the app icon (unread notifications and chat messages), set from Dart: lib/push/app_badge.dart
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "OeBadge") {
      let channel = FlutterMethodChannel(name: "oe/badge", binaryMessenger: registrar.messenger())
      channel.setMethodCallHandler { call, result in
        guard call.method == "set", let n = call.arguments as? Int else {
          result(FlutterMethodNotImplemented)
          return
        }
        if #available(iOS 16.0, *) {
          UNUserNotificationCenter.current().setBadgeCount(n) { _ in DispatchQueue.main.async { result(nil) } }
        } else {
          UIApplication.shared.applicationIconBadgeNumber = n
          result(nil)
        }
      }
    }
  }
}
