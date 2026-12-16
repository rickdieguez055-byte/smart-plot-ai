import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('flutter_svg renders upgraded SmartPlot architectural SVG primitives without errors', (tester) async {
    const sampleSvg = '''
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 972.0 1120.0" width="100%" height="100%">
  <defs>
    <pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">
      <path d="M 24 0 L 0 0 0 24" fill="none" stroke="#F1F5F9" stroke-width="0.9"/>
    </pattern>
    <pattern id="corridor_pattern" width="10" height="10" patternUnits="userSpaceOnUse">
      <rect width="10" height="10" fill="#F8FAFC" />
      <path d="M 0 10 L 10 0 M 5 10 L 10 5 M 0 5 L 5 0" fill="none" stroke="#E2E8F0" stroke-width="0.7" />
    </pattern>
    <pattern id="lawn_pattern" width="16" height="16" patternUnits="userSpaceOnUse">
      <rect width="16" height="16" fill="#ECFDF5" />
      <circle cx="4" cy="5" r="0.9" fill="#86EFAC" />
    </pattern>
    <pattern id="porch_hatch" width="14" height="14" patternUnits="userSpaceOnUse">
      <rect width="14" height="14" fill="#F1F5F9" />
      <path d="M 0 0 L 14 0 L 14 14" fill="none" stroke="#E2E8F0" stroke-width="0.7" />
    </pattern>
  </defs>
  <rect width="972.0" height="1120.0" fill="url(#grid)" />
  <g transform="translate(866.0,42.0) rotate(-45.0)">
    <circle cx="0" cy="0" r="20" fill="#F8FAFC" stroke="#94A3B8" stroke-width="1.4"/>
    <polygon points="0,-14 4.5,-2 -4.5,-2" fill="#DC2626"/>
    <text x="0" y="-15" font-size="8.5" font-weight="800" fill="#DC2626" text-anchor="middle">N</text>
  </g>
  <rect x="76.0" y="160.0" width="820.0" height="720.0" fill="url(#lawn_pattern)" stroke="#86EFAC" stroke-width="1.0" />
  <rect x="76.0" y="160.0" width="400.0" height="400.0" fill="url(#porch_hatch)" stroke="#0F172A" stroke-width="4.5" />
  <rect x="476.0" y="160.0" width="120.0" height="220.0" fill="url(#corridor_pattern)" stroke="#CBD5E1" stroke-width="1.2" />
  <line x1="200.0" y1="560.0" x2="200.0" y2="534.0" stroke="#0F172A" stroke-width="1.6" />
  <path d="M 200.0 534.0 A 26.0 26.0 0 0 1 226.0 560.0" fill="none" stroke="#64748B" stroke-width="1.0" stroke-dasharray="2,2" />
  <line x1="120.0" y1="160.0" x2="200.0" y2="160.0" stroke="#0284C7" stroke-width="3.2" />
  <rect x="600.0" y="200.0" width="56.0" height="13.0" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="0.9" rx="2" />
  <rect x="612.0" y="217.0" width="32.0" height="8.0" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="0.7" rx="1.5" />
  <rect x="700.0" y="200.0" width="11.0" height="5.0" rx="1.5" fill="#CCFBF1" stroke="#0F766E" stroke-width="0.7" />
  <ellipse cx="705.5" cy="209.0" rx="4.2" ry="4.8" fill="#FFFFFF" stroke="#0F766E" stroke-width="0.7" />
  <text x="276.0" y="360.0" font-size="10.0" font-weight="700" fill="#0F172A" text-anchor="middle">Master Bedroom</text>
</svg>
''';

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 400,
            height: 500,
            child: SvgPicture.string(sampleSvg, fit: BoxFit.contain),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(SvgPicture), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
