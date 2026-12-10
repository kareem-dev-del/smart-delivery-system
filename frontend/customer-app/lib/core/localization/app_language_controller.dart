import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

class AppLanguageController extends ChangeNotifier {
  AppLanguageController._();

  static final AppLanguageController instance = AppLanguageController._();
  static const _preferenceKey = 'app_language_code';

  Locale? _locale;
  Locale? get locale => _locale;

  String get languageCode {
    final code =
        _locale?.languageCode ??
        WidgetsBinding.instance.platformDispatcher.locale.languageCode;
    return code == 'ar' ? 'ar' : 'en';
  }

  Future<void> restore() async {
    final preferences = await SharedPreferences.getInstance();
    final savedCode = preferences.getString(_preferenceKey);
    if (savedCode == 'ar' || savedCode == 'en') {
      _locale = Locale(savedCode!);
      notifyListeners();
    }
  }

  Future<void> setLanguage(String? languageCode) async {
    if (languageCode != null && languageCode != 'ar' && languageCode != 'en') {
      throw ArgumentError.value(languageCode, 'languageCode');
    }
    final preferences = await SharedPreferences.getInstance();
    if (languageCode == null) {
      await preferences.remove(_preferenceKey);
    } else {
      await preferences.setString(_preferenceKey, languageCode);
    }
    _locale = languageCode == null ? null : Locale(languageCode);
    notifyListeners();
  }
}
