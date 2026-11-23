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

  AiPlanApiService({String? initialBaseUrl})
      : baseUrl = initialBaseUrl ?? ApiConfig.defaultBaseUrl;

  /// Checks Gateway and Microservice connectivity
  Future<bool> checkHealth() async {
    try {
      final uri = Uri.parse('$baseUrl/health');
      final res = await http.get(uri).timeout(
            const Duration(seconds: 5),
          );
      return res.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  /// Sends plot measurements and requirements to the AI gateway
  Future<FloorPlanResult> generatePlan(PlotInput input) async {
    final validationError = input.validate();
    if (validationError != null) {
      throw ApiException(validationError, statusCode: 400, code: 'CLIENT_VALIDATION');
    }

    final uri = Uri.parse('$baseUrl/api/v1/plans/generate');
    final payload = input.toJson();

    try {
      final response = await http
          .post(
            uri,
            headers: {
              'Content-Type': 'application/json',
              'Accept': 'application/json',
            },
            body: jsonEncode(payload),
          )
          .timeout(
            const Duration(seconds: ApiConfig.requestTimeoutSeconds),
          );

      if (response.statusCode == 200) {
        final Map<String, dynamic> data = jsonDecode(response.body);
        return FloorPlanResult.fromJson(data);
      }

      // Handle specific HTTP error payloads
      String errorMsg = 'Failed to generate floor plan (HTTP ${response.statusCode}).';
      String? errorCode;
      dynamic errorDetails;

      try {
        final Map<String, dynamic> errorBody = jsonDecode(response.body);
        errorCode = errorBody['code'] as String?;
        errorDetails = errorBody['detail'] ?? errorBody['error'];

        if (errorBody['message'] != null) {
          errorMsg = errorBody['message'] as String;
        } else if (errorBody['detail'] != null) {
          if (errorBody['detail'] is String) {
            errorMsg = errorBody['detail'] as String;
          } else if (errorBody['detail'] is List) {
            final list = errorBody['detail'] as List;
            if (list.isNotEmpty && list.first is Map) {
              errorMsg = list.first['msg'] ?? errorMsg;
            }
          }
        }
      } catch (_) {}

      if (response.statusCode == 422) {
        errorMsg = 'Dimensional Infeasibility: $errorMsg';
      } else if (response.statusCode == 503) {
        errorMsg = 'Backend Service Starting Up: AI microservice is loading models. Please retry in a few seconds.';
      } else if (response.statusCode >= 500) {
        errorMsg = 'Server Error ($response.statusCode): Layout generation encountered an internal issue. Please retry.';
      }

      throw ApiException(
        errorMsg,
        statusCode: response.statusCode,
        code: errorCode,
        details: errorDetails,
      );
    } on SocketException {
      final isLocal = baseUrl.contains('127.0.0.1') ||
          baseUrl.contains('localhost') ||
          baseUrl.contains('10.0.2.2') ||
          baseUrl.contains('192.168.');

      if (isLocal) {
        throw ApiException(
          'Cannot connect to local development backend ($baseUrl).\n\n'
          '• To generate floor plans without your laptop, open Settings and switch to the Cloud HTTPS backend.\n'
          '• If developing locally, verify your laptop is running with USB cable or Wi-Fi connected.',
          code: 'NETWORK_UNREACHABLE',
        );
      } else {
        throw ApiException(
          'Cannot connect to SmartPlot Cloud Backend ($baseUrl).\n\n'
          '• Please check your mobile Wi-Fi or cellular data connection.\n'
          '• Ensure the remote cloud backend service is running and accessible.',
          code: 'NETWORK_UNREACHABLE',
        );
      }
    } on TimeoutException {
      throw ApiException(
        'Request timed out after ${ApiConfig.requestTimeoutSeconds}s while calculating spatial layouts.\n\n'
        '• The spatial solver encountered complex room constraints or network latency.\n'
        '• Please tap Retry to recalculate, or review plot setback requirements.',
        code: 'GATEWAY_TIMEOUT',
      );
    } on FormatException {
      throw ApiException(
        'Invalid response received from SmartPlot Gateway.',
        code: 'INVALID_JSON',
      );
    }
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
  }) async {
    final uri = Uri.parse('$baseUrl/api/v1/plans/validate-edit');
    final payload = {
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
    };

    try {
      final response = await http
          .post(
            uri,
            headers: {
              'Content-Type': 'application/json',
              'Accept': 'application/json',
            },
            body: jsonEncode(payload),
          )
          .timeout(const Duration(seconds: 8));

      if (response.statusCode == 200) {
        final Map<String, dynamic> data = jsonDecode(response.body);
        return PlanEditValidationResultModel.fromJson(data);
      } else {
        return PlanEditValidationResultModel(
          isValid: false,
          errorCode: 'HTTP_${response.statusCode}',
          rejectionReason: 'Validation request failed with status ${response.statusCode}.',
        );
      }
    } catch (e) {
      return PlanEditValidationResultModel(
        isValid: false,
        errorCode: 'NETWORK_ERROR',
        rejectionReason: 'Could not connect to validation server: $e',
      );
    }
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
  }) async {
    final uri = Uri.parse('$baseUrl/api/v1/plans/apply-edit');
    final payload = {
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
    };

    try {
      final response = await http
          .post(
            uri,
            headers: {
              'Content-Type': 'application/json',
              'Accept': 'application/json',
            },
            body: jsonEncode(payload),
          )
          .timeout(const Duration(seconds: 10));

      if (response.statusCode == 200) {
        final Map<String, dynamic> data = jsonDecode(response.body);
        return PlanEditValidationResultModel.fromJson(data);
      } else {
        return PlanEditValidationResultModel(
          isValid: false,
          errorCode: 'HTTP_${response.statusCode}',
          rejectionReason: 'Apply edit request failed with status ${response.statusCode}.',
        );
      }
    } catch (e) {
      return PlanEditValidationResultModel(
        isValid: false,
        errorCode: 'NETWORK_ERROR',
        rejectionReason: 'Could not connect to validation server: $e',
      );
    }
  }
}
