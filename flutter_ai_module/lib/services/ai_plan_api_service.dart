library ai_plan_api_service;

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import '../config/api_config.dart';
import '../models/floor_plan_result.dart';
import '../models/plot_input.dart';

class ApiException implements Exception {
  final String message;
  final int? statusCode;
  final String? code;
  final dynamic details;

  ApiException(this.message, {this.statusCode, this.code, this.details});

  @override
  String toString() => message;
}

class AiPlanApiService {
  String baseUrl;
  final http.Client? _injectedClient;
  final Duration _retryDelay;

  AiPlanApiService({
    String? initialBaseUrl,
    http.Client? client,
    Duration? retryDelay,
  })  : baseUrl = initialBaseUrl ?? ApiConfig.defaultBaseUrl,
        _injectedClient = client,
        _retryDelay = retryDelay ?? const Duration(seconds: ApiConfig.retryDelaySeconds);

  Future<T> _withClient<T>(Future<T> Function(http.Client client) action) async {
    final injected = _injectedClient;
    if (injected != null) {
      return action(injected);
    }
    final client = http.Client();
    try {
      return await action(client);
    } finally {
      client.close();
    }
  }

  bool _isTransientStatus(int statusCode) =>
      statusCode == 502 || statusCode == 503 || statusCode == 504;

  /// Checks Gateway and Microservice connectivity & readiness
  Future<bool> checkHealth() async {
    try {
      final uri = Uri.parse('$baseUrl/health');
      final res = await _withClient(
        (client) => client.get(uri).timeout(
              const Duration(seconds: ApiConfig.healthCheckTimeoutSeconds),
            ),
      );
      if (res.statusCode != 200) return false;
      final decoded = jsonDecode(res.body);
      if (decoded is! Map<String, dynamic>) return false;
      if (decoded['status'] != 'ok') return false;
      if (decoded['ready'] == false) return false;
      return true;
    } catch (_) {
      return false;
    }
  }

  /// Sends plot measurements and requirements to the AI gateway with bounded cold-start retries
  Future<FloorPlanResult> generatePlan(
    PlotInput input, {
    void Function(String status)? onStatus,
  }) async {
    final validationError = input.validate();
    if (validationError != null) {
      throw ApiException(validationError, statusCode: 400, code: 'CLIENT_VALIDATION');
    }

    final uri = Uri.parse('$baseUrl/api/v1/plans/generate');
    final encodedBody = jsonEncode(input.toJson());
    const maxAttempts = 1 + ApiConfig.maxColdStartRetries;

    return _withClient((client) async {
      for (int attempt = 1; attempt <= maxAttempts; attempt++) {
        try {
          final response = await client
              .post(
                uri,
                headers: const {
                  'Content-Type': 'application/json',
                  'Accept': 'application/json',
                },
                body: encodedBody,
              )
              .timeout(
                const Duration(seconds: ApiConfig.requestTimeoutSeconds),
              );

          if (response.statusCode == 200) {
            final decoded = jsonDecode(response.body);
            if (decoded is! Map<String, dynamic>) {
              throw const FormatException('Expected JSON object response');
            }
            return FloorPlanResult.fromJson(decoded);
          }

          // Retry transient proxy/gateway/cold-start statuses if budget remains
          if (_isTransientStatus(response.statusCode) && attempt < maxAttempts) {
            onStatus?.call(
              'Cloud backend is waking up from sleep (attempt ${attempt + 1}/$maxAttempts)... Please wait...',
            );
            await Future.delayed(_retryDelay);
            continue;
          }

          throw _buildHttpErrorException(response);
        } on SocketException {
          throw _buildUnreachableException();
        } on TimeoutException {
          if (attempt < maxAttempts) {
            onStatus?.call(
              'Cloud backend is waking up from sleep (attempt ${attempt + 1}/$maxAttempts)... Please wait...',
            );
            await Future.delayed(_retryDelay);
            continue;
          }
          throw ApiException(
            'Request timed out after ${ApiConfig.requestTimeoutSeconds}s while calculating spatial layouts.\n\n'
            '• Remote cloud servers may still be waking from idle sleep, or layout constraints were too tight.\n'
            '• Please tap Retry now that the backend is warm.',
            code: 'GATEWAY_TIMEOUT',
          );
        } on FormatException {
          if (attempt < maxAttempts) {
            onStatus?.call(
              'Cloud backend is waking up from sleep (attempt ${attempt + 1}/$maxAttempts)... Please wait...',
            );
            await Future.delayed(_retryDelay);
            continue;
          }
          throw ApiException(
            'Invalid non-JSON response received from SmartPlot Gateway ($baseUrl).\n\n'
            '• The cloud host may be starting up or returning an HTML status page. Please retry shortly.',
            code: 'INVALID_JSON',
          );
        }
      }

      throw ApiException(
        'Backend Service Unavailable: Exhausted $maxAttempts attempts waiting for AI gateway.',
        statusCode: 503,
        code: 'BACKEND_UNAVAILABLE',
      );
    });
  }

  ApiException _buildHttpErrorException(http.Response response) {
    String errorMsg = 'Failed to generate floor plan (HTTP ${response.statusCode}).';
    String? errorCode;
    dynamic errorDetails;

    try {
      final decoded = jsonDecode(response.body);
      if (decoded is Map<String, dynamic>) {
        errorCode = decoded['code'] as String?;
        errorDetails = decoded['detail'] ?? decoded['error'] ?? decoded['details'];

        if (decoded['message'] is String) {
          errorMsg = decoded['message'] as String;
        } else if (decoded['detail'] is String) {
          errorMsg = decoded['detail'] as String;
        } else if (decoded['detail'] is List) {
          final list = decoded['detail'] as List;
          if (list.isNotEmpty && list.first is Map && list.first['msg'] != null) {
            errorMsg = list.first['msg'].toString();
          }
        }
      }
    } catch (_) {}

    if (response.statusCode == 422) {
      errorMsg = 'Dimensional Infeasibility: $errorMsg';
      errorCode ??= 'SPATIAL_INFEASIBILITY';
    } else if (response.statusCode == 429) {
      final retryAfter = response.headers['retry-after'];
      final waitHint = retryAfter != null ? ' Please wait ${retryAfter}s before retrying.' : ' Please wait briefly and try again.';
      errorMsg = 'Too many generation requests.$waitHint';
      errorCode ??= 'RATE_LIMIT_EXCEEDED';
    } else if (_isTransientStatus(response.statusCode)) {
      errorMsg =
          'Cloud Backend Starting Up (HTTP ${response.statusCode}): AI microservice is initializing Random Forest models. Please tap Retry in a few seconds.';
      errorCode ??= 'BACKEND_STARTING';
    } else if (response.statusCode >= 500) {
      errorMsg = 'Server Error (${response.statusCode}): Layout generation encountered an internal issue. Please retry.';
      errorCode ??= 'SERVER_ERROR';
    }

    return ApiException(
      errorMsg,
      statusCode: response.statusCode,
      code: errorCode,
      details: errorDetails,
    );
  }

  ApiException _buildUnreachableException() {
    final isLocal = baseUrl.contains('127.0.0.1') ||
        baseUrl.contains('localhost') ||
        baseUrl.contains('10.0.2.2') ||
        baseUrl.contains('192.168.');

    if (isLocal) {
      return ApiException(
        'Cannot connect to local development backend ($baseUrl).\n\n'
        '• To generate floor plans without your laptop, open Settings and switch to the Cloud HTTPS backend.\n'
        '• If developing locally, verify your laptop is running with USB cable or Wi-Fi connected.',
        code: 'NETWORK_UNREACHABLE',
      );
    }

    return ApiException(
      'Cannot connect to SmartPlot Cloud Backend ($baseUrl).\n\n'
      '• Please check your mobile Wi-Fi or cellular data connection.\n'
      '• Ensure the remote cloud backend service is running and accessible.',
      code: 'NETWORK_UNREACHABLE',
    );
  }

  Future<PlanEditValidationResultModel> _postPlanEdit({
    required String endpointPath,
    required Duration timeout,
    required String actionLabel,
    required PlotInput plot,
    required int floor,
    required int floorsCount,
    required List<RoomModel> rooms,
    List<RoomModel>? otherFloorRooms,
    List<Map<String, dynamic>>? circulationPaths,
    String? alternativeType,
    String? originalPlanId,
  }) async {
    final uri = Uri.parse('$baseUrl$endpointPath');
    final encodedBody = jsonEncode({
      'plot': plot.toJson()['plot'],
      'floor': floor,
      'floors_count': floorsCount,
      'rooms': rooms.map((r) => r.toJson()).toList(),
      if (otherFloorRooms != null && otherFloorRooms.isNotEmpty)
        'other_floor_rooms': otherFloorRooms.map((r) => r.toJson()).toList(),
      if (circulationPaths != null && circulationPaths.isNotEmpty)
        'circulation_paths': circulationPaths,
      'alternative_type': alternativeType ?? 'open_living',
      'original_plan_id': originalPlanId,
    });

    return _withClient((client) async {
      const maxAttempts = 2; // 1 initial attempt + 1 bounded retry for waking gateway
      for (int attempt = 1; attempt <= maxAttempts; attempt++) {
        try {
          final response = await client
              .post(
                uri,
                headers: const {
                  'Content-Type': 'application/json',
                  'Accept': 'application/json',
                },
                body: encodedBody,
              )
              .timeout(timeout);

          if (response.statusCode == 200) {
            final Map<String, dynamic> data = jsonDecode(response.body);
            return PlanEditValidationResultModel.fromJson(data);
          }

          if (_isTransientStatus(response.statusCode) && attempt < maxAttempts) {
            await Future.delayed(_retryDelay);
            continue;
          }

          return PlanEditValidationResultModel(
            isValid: false,
            errorCode: 'HTTP_${response.statusCode}',
            rejectionReason: '$actionLabel request failed with status ${response.statusCode}.',
          );
        } catch (e) {
          return PlanEditValidationResultModel(
            isValid: false,
            errorCode: 'NETWORK_ERROR',
            rejectionReason: 'Could not connect to validation server: $e',
          );
        }
      }

      return PlanEditValidationResultModel(
        isValid: false,
        errorCode: 'NETWORK_ERROR',
        rejectionReason: '$actionLabel timed out waiting for validation server.',
      );
    });
  }

  /// Sends edited room geometry to backend for architectural validation and live layout recalculation
  Future<PlanEditValidationResultModel> validatePlanEdit({
    required PlotInput plot,
    required int floor,
    required int floorsCount,
    required List<RoomModel> rooms,
    List<RoomModel>? otherFloorRooms,
    List<Map<String, dynamic>>? circulationPaths,
    String? alternativeType,
    String? originalPlanId,
  }) {
    return _postPlanEdit(
      endpointPath: '/api/v1/plans/validate-edit',
      timeout: const Duration(seconds: ApiConfig.editValidationTimeoutSeconds),
      actionLabel: 'Validation',
      plot: plot,
      floor: floor,
      floorsCount: floorsCount,
      rooms: rooms,
      otherFloorRooms: otherFloorRooms,
      circulationPaths: circulationPaths,
      alternativeType: alternativeType,
      originalPlanId: originalPlanId,
    );
  }

  /// Applies verified edit, updating doors, windows, walls, and receiving new SVG drawing
  Future<PlanEditValidationResultModel> applyPlanEdit({
    required PlotInput plot,
    required int floor,
    required int floorsCount,
    required List<RoomModel> rooms,
    List<RoomModel>? otherFloorRooms,
    List<Map<String, dynamic>>? circulationPaths,
    String? alternativeType,
    String? originalPlanId,
  }) {
    return _postPlanEdit(
      endpointPath: '/api/v1/plans/apply-edit',
      timeout: const Duration(seconds: ApiConfig.editApplyTimeoutSeconds),
      actionLabel: 'Apply edit',
      plot: plot,
      floor: floor,
      floorsCount: floorsCount,
      rooms: rooms,
      otherFloorRooms: otherFloorRooms,
      circulationPaths: circulationPaths,
      alternativeType: alternativeType,
      originalPlanId: originalPlanId,
    );
  }
}
