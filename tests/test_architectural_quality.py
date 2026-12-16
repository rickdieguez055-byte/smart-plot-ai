"""Comprehensive Architectural & Visual Quality Regression Tests for SmartPlot AI."""
import xml.etree.ElementTree as ET
import pytest
from fastapi.testclient import TestClient

from backend.app.core.errors import SpatialInfeasibilityException
from backend.app.engine.architectural_rules import validate_layout_quality
from backend.app.main import app
from backend.app.schemas.layout import LayoutRequirements, PlanGenerateRequest
from backend.app.schemas.plot import OrientationEnum, PlotInput
from backend.app.services.plan_service import PlanGenerationService

client = TestClient(app)

PLOT_MATRIX = [
    ("5marla_25x45_1F_South", 25.0, 45.0, OrientationEnum.SOUTH, LayoutRequirements(bedrooms=2, bathrooms=2, floors=1, parking=True)),
    ("5marla_25x45_2F_South", 25.0, 45.0, OrientationEnum.SOUTH, LayoutRequirements(bedrooms=3, bathrooms=3, floors=2, parking=True)),
    ("5marla_25x50_1F_North", 25.0, 50.0, OrientationEnum.NORTH, LayoutRequirements(bedrooms=3, bathrooms=2, floors=1, parking=True)),
    ("5marla_25x50_2F_North", 25.0, 50.0, OrientationEnum.NORTH, LayoutRequirements(bedrooms=3, bathrooms=3, floors=2, parking=True)),
    ("7marla_30x55_1F_North", 30.0, 55.0, OrientationEnum.NORTH, LayoutRequirements(bedrooms=3, bathrooms=3, floors=1, parking=True, dining_room=True)),
    ("10marla_35x65_1F_South", 35.0, 65.0, OrientationEnum.SOUTH, LayoutRequirements(bedrooms=3, bathrooms=3, floors=1, parking=True, dining_room=True)),
    ("10marla_35x65_2F_East", 35.0, 65.0, OrientationEnum.EAST, LayoutRequirements(bedrooms=4, bathrooms=4, floors=2, parking=True)),
    ("1kanal_50x90_1F_West", 50.0, 90.0, OrientationEnum.WEST, LayoutRequirements(bedrooms=4, bathrooms=4, floors=1, parking=True, dining_room=True, store_room=True, lawn=True)),
    ("1kanal_50x90_2F_South", 50.0, 90.0, OrientationEnum.SOUTH, LayoutRequirements(bedrooms=5, bathrooms=5, floors=2, parking=True, dining_room=True, lawn=True)),
    ("2kanal_75x120_2F_North", 75.0, 120.0, OrientationEnum.NORTH, LayoutRequirements(bedrooms=5, bathrooms=5, floors=2, parking=True, dining_room=True, store_room=True, lawn=True)),
    ("custom_28x52_1F_East_NoPark", 28.0, 52.0, OrientationEnum.EAST, LayoutRequirements(bedrooms=2, bathrooms=2, floors=1, parking=False, store_room=True)),
]


@pytest.mark.parametrize("name,width,length,orient,req", PLOT_MATRIX)
def test_architectural_quality_across_plot_tiers(name, width, length, orient, req):
    """Verifies zero overlaps, bounds, balanced aspect ratios, 0% dead voids, 0 porch windows, valid XML SVG, and distinct Plan A vs Plan B."""
    plot = PlotInput(
        plot_width=width,
        plot_length=length,
        front_width=width,
        entrance_orientation=orient,
    )
    resp = PlanGenerationService.generate_plan(PlanGenerateRequest(plot=plot, requirements=req))

    assert resp.status == "success"
    assert len(resp.alternatives) == 2

    q_meta = resp.metadata.get("quality_score")
    assert q_meta is not None and q_meta["overall_score"] >= 80.0
    assert q_meta["passed_hard_gate"] is True
    assert resp.metadata.get("candidates_evaluated", 0) >= 2

    plan_a, plan_b = resp.alternatives[0], resp.alternatives[1]
    assert plan_a.generation_mode == "ml_hybrid"
    assert plan_b.generation_mode == "ml_hybrid"
    assert plan_a.quality_score is not None and plan_a.quality_score["overall_score"] >= 80.0
    assert plan_b.quality_score is not None and plan_b.quality_score["overall_score"] >= 80.0
    assert plan_a.candidates_evaluated >= 2
    assert plan_b.candidates_evaluated >= 2

    # Plan A and Plan B must produce meaningfully distinct geometries
    a_coords = [(r.id, r.x, r.y, r.width, r.length) for r in plan_a.rooms]
    b_coords = [(r.id, r.x, r.y, r.width, r.length) for r in plan_b.rooms]
    assert a_coords != b_coords, f"{name}: Plan A and Plan B geometries are identical"

    if req.floors == 2:
        # Both Ground Floor and First Floor must diverge meaningfully between Plan A and Plan B
        a_f2 = [(r.id, r.x, r.y, r.width, r.length) for r in plan_a.floor_layouts[1].rooms]
        b_f2 = [(r.id, r.x, r.y, r.width, r.length) for r in plan_b.floor_layouts[1].rooms]
        assert a_f2 != b_f2, f"{name}: Plan A and Plan B First Floor layouts are identical"

    orient_tag = f"MAIN ACCESS ROAD / ENTRANCE ({orient.value.upper()})"

    for alt in resp.alternatives:
        if req.floors == 1:
            root = ET.fromstring(alt.svg_floor_plan)
            assert root.tag.endswith("svg")
            assert orient_tag in alt.svg_floor_plan

            qual = validate_layout_quality(
                rooms=[r.model_dump() for r in alt.rooms],
                circulation_paths=[c.model_dump() for c in alt.circulation_paths],
                doors=[d.model_dump() for d in alt.doors],
                windows=[w.model_dump() for w in alt.windows],
                buildable_width=width,
                buildable_length=length,
                entrance_foyer_id="foyer",
            )
            assert qual.is_valid, f"{name} {alt.title} failed quality checks: {qual.errors}"
            assert qual.dead_void_pct <= 1.5, f"{name} has high internal dead void: {qual.dead_void_pct}%"
            assert qual.porch_window_count == 0
            assert not qual.door_window_collisions
            assert not qual.bad_aspect_ratios

            # Verify requested bedroom/bathroom counts are honored (none dropped)
            assert sum(1 for r in alt.rooms if r.category == "bedroom") == req.bedrooms
            assert sum(1 for r in alt.rooms if r.category == "bathroom") >= req.bathrooms
            if req.store_room:
                assert any(r.category == "utility" for r in alt.rooms)
        else:
            assert alt.staircase_aligned is True
            for fl in alt.floor_layouts:
                root = ET.fromstring(fl.svg_floor_plan)
                assert root.tag.endswith("svg")
                assert orient_tag in fl.svg_floor_plan

                foyer_id = "foyer" if fl.floor == 1 else fl.circulation_paths[0].id
                qual = validate_layout_quality(
                    rooms=[r.model_dump() for r in fl.rooms],
                    circulation_paths=[c.model_dump() for c in fl.circulation_paths],
                    doors=[d.model_dump() for d in fl.doors],
                    windows=[w.model_dump() for w in fl.windows],
                    buildable_width=width,
                    buildable_length=length,
                    entrance_foyer_id=foyer_id,
                )
                assert qual.is_valid, f"{name} F{fl.floor} {alt.title} failed quality checks: {qual.errors}"
                assert qual.dead_void_pct <= 1.5
                assert qual.porch_window_count == 0
                assert not qual.door_window_collisions

            total_beds = sum(1 for r in alt.rooms if r.category == "bedroom")
            total_baths = sum(1 for r in alt.rooms if r.category == "bathroom")
            assert total_beds == req.bedrooms
            assert total_baths >= req.bathrooms

            # Verify vertical plumbing shaft coordination: >= 1 F1 bathroom overlaps a GF wet-zone column
            gf_wet = [r for r in alt.floor_layouts[0].rooms if r.category in {"bathroom", "kitchen"}]
            f1_baths = [r for r in alt.floor_layouts[1].rooms if r.category == "bathroom"]
            if gf_wet and f1_baths:
                wet_aligned = any(
                    max(0.0, min(b.x + b.width, g.x + g.width) - max(b.x, g.x)) >= 1.5
                    for b in f1_baths
                    for g in gf_wet
                )
                assert wet_aligned, f"{name} F1 bathrooms do not share vertical wet-zone column with GF"


@pytest.mark.parametrize("orient", [OrientationEnum.NORTH, OrientationEnum.SOUTH, OrientationEnum.EAST, OrientationEnum.WEST])
def test_orientation_road_and_compass_consistency(orient):
    """Ensures rendered SVG rotates plot accurately so road sits on South(bottom)/North(top)/East(right)/West(left)."""
    plot = PlotInput(plot_width=25.0, plot_length=45.0, front_width=25.0, entrance_orientation=orient)
    req = LayoutRequirements(bedrooms=2, bathrooms=2, floors=1, parking=True)
    resp = PlanGenerationService.generate_plan(PlanGenerateRequest(plot=plot, requirements=req))
    svg = resp.svg_floor_plan

    ET.fromstring(svg)
    assert f"Road Facing: {orient.value}" in svg
    assert f"MAIN ACCESS ROAD / ENTRANCE ({orient.value.upper()})" in svg
    if orient in (OrientationEnum.EAST, OrientationEnum.WEST):
        # Rotated landscape SVG canvas renders 45.0 ft horizontally and 25.0 ft vertically
        assert ">45.0 ft</text>" in svg
        assert ">25.0 ft</text>" in svg


def test_six_bedroom_single_floor_1kanal_all_placed():
    """Verifies high-bedroom request (6 bedrooms, 5 bathrooms) on 1 Kanal 1F places all 6 bedrooms cleanly."""
    plot = PlotInput(plot_width=50.0, plot_length=90.0, front_width=50.0, entrance_orientation=OrientationEnum.SOUTH)
    req = LayoutRequirements(bedrooms=6, bathrooms=5, floors=1, parking=True, lawn=True)
    resp = PlanGenerationService.generate_plan(PlanGenerateRequest(plot=plot, requirements=req))
    for alt in resp.alternatives:
        assert sum(1 for r in alt.rooms if r.category == "bedroom") == 6
        assert sum(1 for r in alt.rooms if r.category == "bathroom") == 5
        ET.fromstring(alt.svg_floor_plan)


def test_interactive_edit_roundtrip_on_generated_plans():
    """Ensures newly generated 5 Marla & 10 Marla plans pass POST /api/v1/plans/validate-edit seamlessly."""
    for w, l, floors in [(25.0, 45.0, 1), (35.0, 65.0, 2)]:
        gen_resp = client.post(
            "/api/v1/plans/generate",
            json={
                "plot": {"plot_width": w, "plot_length": l, "front_width": w, "entrance_orientation": "South"},
                "requirements": {"bedrooms": 2 if floors == 1 else 4, "bathrooms": 2 if floors == 1 else 4, "floors": floors},
            },
        )
        assert gen_resp.status_code == 200
        data = gen_resp.json()
        alt = data["alternatives"][0]

        if floors == 1:
            rooms_f1 = alt["rooms"]
            circ_f1 = alt["circulation_paths"]
            other_rooms = []
        else:
            rooms_f1 = alt["floor_layouts"][0]["rooms"]
            circ_f1 = alt["floor_layouts"][0]["circulation_paths"]
            other_rooms = alt["floor_layouts"][1]["rooms"]

        edit_resp = client.post(
            "/api/v1/plans/validate-edit",
            json={
                "plot": {"plot_width": w, "plot_length": l, "front_width": w, "entrance_orientation": "South"},
                "floor": 1,
                "floors_count": floors,
                "rooms": rooms_f1,
                "circulation_paths": circ_f1,
                "other_floor_rooms": other_rooms,
            },
        )
        assert edit_resp.status_code == 200
        edit_data = edit_resp.json()
        assert edit_data["is_valid"] is True, f"Interactive edit failed on unmodified plan: {edit_data}"
        ET.fromstring(edit_data["recalculated_layout"]["svg_floor_plan"])


def test_infeasible_tiny_plot_rejected_cleanly():
    """Verifies genuinely impossible requirements (6 bedrooms on 15x20 plot) are rejected, not faked."""
    plot = PlotInput(plot_width=15.0, plot_length=20.0, front_width=15.0, entrance_orientation=OrientationEnum.SOUTH)
    req = LayoutRequirements(bedrooms=6, bathrooms=5, floors=1, parking=True)
    with pytest.raises(SpatialInfeasibilityException):
        PlanGenerationService.generate_plan(PlanGenerateRequest(plot=plot, requirements=req))
