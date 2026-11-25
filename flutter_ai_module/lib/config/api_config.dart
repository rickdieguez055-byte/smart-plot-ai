library api_config;

import 'dart:io' show Platform, File, Directory;
import 'package:flutter/foundation.dart' show kIsWeb;

class ApiConfig {
  /// Generation request timeout in seconds (coordinated with backend)
  static const int requestTimeoutSeconds = 45;

  /// Default local gateway port
  static const int defaultPort = 5000;

  /// Default Production Cloud HTTPS Gateway URL.
  /// Can be overridden at compile time via:
  /// flutter build apk --dart-define=BACKEND_URL=https://your-server-domain.com
  static const String productionBaseUrl = String.fromEnvironment(
    'BACKEND_URL',
    defaultValue: 'https://smartplot-ai-production.up.railway.app',
  );

  /// Preset environment URLs for quick switching and fallback in UI
  static const List<Map<String, String>> presets = [
    {
      'label': 'Production Cloud HTTPS (Remote)',
      'url': 'https://smartplot-ai-production.up.railway.app',
    },
    {
      'label': 'Cloud HTTPS Gateway (https://api.smartplot.ai)',
      'url': 'https://api.smartplot.ai',
    },
    {
      'label': 'Local Wi-Fi Host (192.168.18.11:5000)',
      'url': 'http://192.168.18.11:5000',
    },
    {
      'label': 'Android Physical USB Reverse (127.0.0.1:5000)',
      'url': 'http://127.0.0.1:5000',
    },
    {
      'label': 'Android Emulator (10.0.2.2:5000)',
      'url': 'http://10.0.2.2:5000',
    },
  ];

  /// Resolves the default base URL.
  /// Always defaults to the persistent Cloud HTTPS backend for independent mobile usage.
  static String get defaultBaseUrl {
    // 1. Check if user configured a persistent custom URL in app settings
    final saved = getSavedBaseUrl();
    if (saved != null && saved.trim().isNotEmpty) {
      return saved.trim();
    }

    // 2. Default to remote HTTPS cloud backend (works without laptop/USB)
    return productionBaseUrl;
  }

  /// Resolves path to persistent local backend configuration file
  static File _getConfigFile() {
    try {
      if (!kIsWeb && Platform.isAndroid) {
        final appDir = Directory('/data/user/0/com.smartplot.ai.smartplot_ai_app');
        if (appDir.existsSync()) {
          return File('${appDir.path}/files/smartplot_server_url.txt');
        }
      }
      if (!kIsWeb && Platform.isIOS) {
        final docsDir = Directory('${Directory.systemTemp.parent.path}/Documents');
        if (docsDir.existsSync()) {
          return File('${docsDir.path}/smartplot_server_url.txt');
        }
      }
      final temp = Directory.systemTemp.path;
      return File('$temp/smartplot_server_url.txt');
    } catch (_) {
      return File('smartplot_server_url.txt');
    }
  }

  /// Retrieves user-saved custom base URL from disk
  static String? getSavedBaseUrl() {
    try {
      final file = _getConfigFile();
      if (file.existsSync()) {
        final text = file.readAsStringSync().trim();
        if (text.startsWith('http://') || text.startsWith('https://')) {
          return text;
        }
      }
    } catch (_) {}
    return null;
  }

  /// Persists user-configured base URL to disk across app restarts
  static void saveBaseUrl(String url) {
    try {
      final file = _getConfigFile();
      final parent = file.parent;
      if (!parent.existsSync()) {
        parent.createSync(recursive: true);
      }
      file.writeAsStringSync(url.trim());
    } catch (_) {}
  }
}
