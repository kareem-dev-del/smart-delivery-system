import 'dart:async';
import 'package:shopease_mobile/core/localization/localized_text.dart';
import 'dart:io';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart' hide Text;
import 'package:flutter/services.dart';
import 'package:shopease_mobile/core/localization/app_language_controller.dart';
import 'package:shopease_mobile/core/localization/app_translations.dart';
import 'package:shopease_mobile/core/network/api_client.dart';

class PushNotificationService {
  PushNotificationService({required ApiClient client}) : _client = client;

  final ApiClient _client;
  static const _nativeNotifications = MethodChannel(
    'smartdrop/local_notifications',
  );
  StreamSubscription<String>? _tokenSubscription;
  StreamSubscription<RemoteMessage>? _foregroundSubscription;

  void initialize() {
    if (Firebase.apps.isEmpty || _foregroundSubscription != null) return;
    _foregroundSubscription = FirebaseMessaging.onMessage.listen(
      showForegroundMessage,
    );
  }

  Future<bool> registerCurrentDevice() async {
    if (Firebase.apps.isEmpty) return false;
    try {
      final messaging = FirebaseMessaging.instance;
      final permission = await messaging.requestPermission(
        alert: true,
        badge: true,
        sound: true,
      );
      if (permission.authorizationStatus == AuthorizationStatus.denied) {
        return false;
      }

      final token = await messaging.getToken();
      if (token == null || token.isEmpty) return false;
      final registered = await _registerToken(token);
      if (!registered) return false;
      await _tokenSubscription?.cancel();
      _tokenSubscription = messaging.onTokenRefresh.listen((token) {
        _registerToken(token);
      });
      return true;
    } catch (_) {
      // App notifications remain available when push permission or setup is missing.
      return false;
    }
  }

  Future<void> unregisterCurrentDevice() async {
    if (Firebase.apps.isEmpty) return;
    final token = await FirebaseMessaging.instance.getToken();
    if (token != null && token.isNotEmpty) {
      await _client.delete<Map<String, dynamic>>(
        '/api/notifications/devices/',
        queryParameters: {'token': token},
      );
    }
    await _tokenSubscription?.cancel();
    _tokenSubscription = null;
  }

  Future<void> updateRegisteredDeviceLanguage() async {
    if (Firebase.apps.isEmpty) return;
    final token = await FirebaseMessaging.instance.getToken();
    if (token != null && token.isNotEmpty) await _registerToken(token);
  }

  Future<void> showForegroundMessage(RemoteMessage message) async {
    final title = message.notification?.title ?? 'تحديث من SmartDrop';
    final body = message.notification?.body ?? 'افتح التطبيق لعرض التفاصيل.';
    final displayTitle = AppTranslations.translate(title);
    final displayBody = AppTranslations.translate(body);
    if (Platform.isAndroid) {
      try {
        await _nativeNotifications.invokeMethod<void>('show', {
          'id':
              int.tryParse(message.data['notification_id'] ?? '') ??
              message.hashCode,
          'title': displayTitle,
          'body': displayBody,
        });
      } catch (error) {
        if (kDebugMode) {
          debugPrint('Could not show Android push notification: $error');
        }
      }
    }
    final context = GlobalKeyHolder.messengerKey.currentContext;
    if (context == null || !context.mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text('$displayTitle: $displayBody'),
          duration: const Duration(seconds: 6),
        ),
      );
  }

  Future<bool> _registerToken(String token) async {
    try {
      await _client.post<Map<String, dynamic>>(
        '/api/notifications/devices/',
        body: {
          'token': token,
          'platform': Platform.isIOS ? 'ios' : 'android',
          'language_code': AppLanguageController.instance.languageCode,
        },
      );
      return true;
    } catch (error) {
      // The app inbox remains available if device registration is offline.
      if (kDebugMode) debugPrint('Push device registration failed: $error');
      return false;
    }
  }
}

abstract final class GlobalKeyHolder {
  static final messengerKey = GlobalKey<ScaffoldMessengerState>();
}
