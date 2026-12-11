import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:smartplot_ai_module/config/api_config.dart';
import 'package:smartplot_ai_module/models/plot_input.dart';
import 'package:smartplot_ai_module/providers/plan_provider.dart';
import 'package:smartplot_ai_module/services/ai_plan_api_service.dart';

Map<String, dynamic> _sampleGenerateResponse() => {
      'plan_id': 'plan_cloud_test_1',
      'total_built_area': 1125.0,
      'circulation_area': 171.0,
      'utilization_percentage': 100.0,
      'svg_floor_plan': '<svg>Plan A</svg>',
      'disclaimer': 'Preliminary conceptual layout only.',
      'rooms': [
        {
          'id': 'room_1',
          'name': 'Living Room',
          'category': 'living',
          'x': 0.0,
          'y': 6.0,
          'width': 13.5,
          'length': 14.0,
          'area': 189.0,
          'floor': 1,
        }
      ],
      'recommendations': const [],
      'alternatives': [
        {
          'layout_type': 'open_living',
          'title': 'Plan A: Open Living Concept',
          'description': 'Open living layout',
          'rooms': [
            {
              'id': 'room_1',
              'name': 'Living Room',
              'category': 'living',
              'x': 0.0,
              'y': 6.0,
              'width': 13.5,
              'length': 14.0,
              'area': 189.0,
              'floor': 1,
            }
          ],
          'circulation_paths': const [],
          'doors': const [],
          'windows': const [],
          'spatial_breakdown': {
            'total_plot_area': 1125.0,
            'net_room_area': 820.59,
            'circulation_area': 171.0,
            'wall_area': 133.41,
            'open_unallocated_area': 0.0,
            'setback_area': 0.0,
            'total_covered_area': 1125.0,
            'utilization_percentage': 100.0,
          },
          'recommendations': const [],
          'svg_floor_plan': '<svg>Plan A</svg>',
          'is_feasible': true,
          'connectivity_verified': true,
        },
        {
          'layout_type': 'privacy_focused',
          'title': 'Plan B: Privacy Focused',
          'description': 'Privacy focused layout',
          'rooms': const [],
          'circulation_paths': const [],
          'doors': const [],
          'windows': const [],
          'spatial_breakdown': {
            'total_plot_area': 1125.0,
            'net_room_area': 836.84,
            'circulation_area': 152.3,
            'wall_area': 135.86,
            'open_unallocated_area': 0.0,
            'setback_area': 0.0,
            'total_covered_area': 1125.0,
            'utilization_percentage': 100.0,
          },
          'recommendations': const [],
          'svg_floor_plan': '<svg>Plan B</svg>',
          'is_feasible': true,
          'connectivity_verified': true,
        },
      ],
    };

const _validPlotInput = PlotInput(
  plotLength: 45.0,
  plotWidth: 25.0,
  frontWidth: 25.0,
  entranceOrientation: 'South',
  unit: 'feet',
  bedrooms: 2,
  bathrooms: 2,
);

void main() {
  group('Cloud Resilience & Cold-Start Retry Tests', () {
    test('ApiConfig filters obsolete dead placeholder URLs and accepts valid URLs', () {
      expect(ApiConfig.isObsoleteUrl('https://smartplot-ai-production.up.railway.app/'), isTrue);
      expect(ApiConfig.isObsoleteUrl('https://api.smartplot.ai'), isTrue);
      expect(ApiConfig.isObsoleteUrl('https://mueed112-smartplot-ai.hf.space'), isTrue);
      expect(ApiConfig.productionBaseUrl, 'https://smart-plot-ai-production.up.railway.app');
      expect(ApiConfig.isObsoleteUrl(ApiConfig.productionBaseUrl), isFalse);
      expect(ApiConfig.presets.any((p) => p['label'] == 'Android Emulator (10.0.2.2:5000)'), isTrue);
    });

    test('checkHealth verifies JSON status=ok and ready flag', () async {
      final readyClient = MockClient((_) async => http.Response(
            jsonEncode({'status': 'ok', 'ready': true}),
            200,
          ));
      expect(
        await AiPlanApiService(initialBaseUrl: 'https://example.com', client: readyClient).checkHealth(),
        isTrue,
      );

      final legacyOkClient = MockClient((_) async => http.Response(
            jsonEncode({'status': 'ok'}),
            200,
          ));
      expect(
        await AiPlanApiService(initialBaseUrl: 'https://example.com', client: legacyOkClient).checkHealth(),
        isTrue,
      );

      final notReadyClient = MockClient((_) async => http.Response(
            jsonEncode({'status': 'ok', 'ready': false}),
            200,
          ));
      expect(
        await AiPlanApiService(initialBaseUrl: 'https://example.com', client: notReadyClient).checkHealth(),
        isFalse,
      );

      final htmlClient = MockClient((_) async => http.Response('<html>Waking</html>', 200));
      expect(
        await AiPlanApiService(initialBaseUrl: 'https://example.com', client: htmlClient).checkHealth(),
        isFalse,
      );

      final unavailableClient = MockClient((_) async => http.Response('error', 503));
      expect(
        await AiPlanApiService(initialBaseUrl: 'https://example.com', client: unavailableClient).checkHealth(),
        isFalse,
      );
    });

    test('generatePlan retries 502 -> 503 -> 200 and emits waking status updates', () async {
      int callCount = 0;
      final client = MockClient((_) async {
        callCount++;
        if (callCount == 1) return http.Response('Bad Gateway', 502);
        if (callCount == 2) return http.Response('Service Unavailable', 503);
        return http.Response(jsonEncode(_sampleGenerateResponse()), 200);
      });

      final service = AiPlanApiService(
        initialBaseUrl: 'https://example.com',
        client: client,
        retryDelay: Duration.zero,
      );

      final statuses = <String>[];
      final result = await service.generatePlan(
        _validPlotInput,
        onStatus: statuses.add,
      );

      expect(callCount, 3);
      expect(result.planId, 'plan_cloud_test_1');
      expect(statuses.length, 2);
      expect(statuses.first, contains('waking up from sleep'));
    });

    test('generatePlan bounds retries on persistent 503 to 1 + maxColdStartRetries', () async {
      int callCount = 0;
      final client = MockClient((_) async {
        callCount++;
        return http.Response(jsonEncode({'message': 'Starting'}), 503);
      });

      final service = AiPlanApiService(
        initialBaseUrl: 'https://example.com',
        client: client,
        retryDelay: Duration.zero,
      );

      await expectLater(
        () => service.generatePlan(_validPlotInput),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'statusCode', 503)),
      );
      expect(callCount, 1 + ApiConfig.maxColdStartRetries);
    });

    test('generatePlan does NOT retry HTTP 422 or HTTP 429', () async {
      int calls422 = 0;
      final client422 = MockClient((_) async {
        calls422++;
        return http.Response(jsonEncode({'message': 'Too many rooms for plot'}), 422);
      });
      final service422 = AiPlanApiService(
        initialBaseUrl: 'https://example.com',
        client: client422,
        retryDelay: Duration.zero,
      );
      await expectLater(
        () => service422.generatePlan(_validPlotInput),
        throwsA(
          isA<ApiException>()
              .having((e) => e.statusCode, 'statusCode', 422)
              .having((e) => e.message, 'message', contains('Dimensional Infeasibility')),
        ),
      );
      expect(calls422, 1);

      int calls429 = 0;
      final client429 = MockClient((_) async {
        calls429++;
        return http.Response(
          jsonEncode({'message': 'Rate limit'}),
          429,
          headers: {'retry-after': '12'},
        );
      });
      final service429 = AiPlanApiService(
        initialBaseUrl: 'https://example.com',
        client: client429,
        retryDelay: Duration.zero,
      );
      await expectLater(
        () => service429.generatePlan(_validPlotInput),
        throwsA(
          isA<ApiException>()
              .having((e) => e.statusCode, 'statusCode', 429)
              .having((e) => e.message, 'message', contains('12s')),
        ),
      );
      expect(calls429, 1);
    });

    test('PlanProvider blocks duplicate in-flight requests and preserves credits on failure', () async {
      int callCount = 0;
      final failingClient = MockClient((req) async {
        if (req.url.path.endsWith('/health')) {
          return http.Response(jsonEncode({'status': 'ok', 'ready': true}), 200);
        }
        callCount++;
        return http.Response('Service Unavailable', 503);
      });

      final provider = PlanProvider(
        apiService: AiPlanApiService(
          initialBaseUrl: 'https://example.com',
          client: failingClient,
          retryDelay: Duration.zero,
        ),
      );

      final fut1 = provider.generateFloorPlan();
      final secondAcceptedImmediately = await provider.generateFloorPlan();
      expect(secondAcceptedImmediately, isFalse);

      final firstResult = await fut1;
      expect(firstResult, isFalse);
      expect(callCount, 1 + ApiConfig.maxColdStartRetries);
      expect(provider.remainingFreeGenerations, 2);
      expect(provider.usedGenerations, 0);
      expect(provider.errorMessage, isNotNull);
    });
  });
}
