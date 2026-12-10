import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:shopease_mobile/core/localization/app_language_controller.dart';
import 'package:shopease_mobile/core/dependency_injection/di.dart';
import 'firebase_options.dart';

import 'app.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await AppLanguageController.instance.restore();
  try {
    await Firebase.initializeApp(
      options: DefaultFirebaseOptions.currentPlatform,
    );
    AppBlocProviders.pushNotificationService.initialize();
  } catch (error) {
    // The app remains usable without push while configuration is unavailable.
    if (kDebugMode) debugPrint('Firebase initialization failed: $error');
  }
  runApp(const ShopEaseApp());
}
