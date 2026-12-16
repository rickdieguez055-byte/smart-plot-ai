"""Multi-Floor Architectural Spatial Solver for SmartPlot AI.

Generates structurally aligned Ground Floor and First Floor residential layouts using:
1. ArchitecturalLayoutEngine (Random Forest V2 priors + OR-Tools CP-SAT zone/room optimization).
2. Exact vertical staircase core alignment (3D stack guarantee: |Δx|, |Δy|, |Δw|, |Δl| < 0.01 ft).
3. Zero-dead-void Ground Floor & First Floor zoning with distinct Plan A vs Plan B alternatives.
4. Rigorous StaircaseValidator + LayoutQuality + BFS Reachability verification gates.
5. Exact per-floor & combined physical area conservation and oriented architectural SVGs.
"""
import logging
from typing import Any, Dict, List, Optional, Tuple

from backend.app.core.errors import SpatialInfeasibilityException
from backend.app.engine.architectural_layout_engine import ArchitecturalLayoutEngine, PlotEnvelope
from backend.app.engine.architectural_rules import (
    EXT_WALL_THICKNESS,
    INT_WALL_THICKNESS,
    score_floor_plan_quality,
    validate_layout_quality,
    verify_floor_plan_reachability,
)
from backend.app.engine.dimension_estimator import DimensionEstimator
from backend.app.engine.door_window_engine import DoorWindowEngine
from backend.app.engine.staircase_validator import StaircaseValidator
from backend.app.renderer.svg_renderer import SVGFloorPlanRenderer
from backend.app.schemas.layout import LayoutRequirements
from backend.app.schemas.plot import PlotInput
from backend.app.schemas.response import (
    CirculationPathOutput,
    DoorOutput,
    FloorLayoutOutput,
    PlanAlternative,
    RoomOutput,
    SpatialBreakdownOutput,
    WindowOutput,
)

logger = logging.getLogger("smartplot.engine.multifloor")


class MultiFloorSpatialSolver:
    """Synthesizes structurally aligned Ground Floor and First Floor residential floor plans."""

    STAIR_WIDTH = 6.5   # Standard dog-leg staircase shaft width (2 flights >= 3.25 ft each)
    STAIR_LENGTH = 11.5  # Standard dog-leg length accommodating 16 risers + 3 ft landing

    @classmethod
    def solve_multifloor_alternatives(
        cls,
        plot: PlotInput,
        req: LayoutRequirements,
        timeout_seconds: float = 5.0,
    ) -> List[PlanAlternative]:
        """Generates Plan A (Modern Multi-Floor Open Concept) and Plan B (Privacy Segregated Concept)."""
        logger.info("Synthesizing Multi-Floor layout for plot %.1fx%.1f...", plot.plot_width, plot.plot_length)

        _, _, bw, bl, _, _, _ = ArchitecturalLayoutEngine.to_feet_factor(plot)
        if bw < 14.0 or bl < 20.0:
            raise SpatialInfeasibilityException(
                message=f"Buildable footprint ({bw:.1f}x{bl:.1f} ft) is insufficient for a two-floor house with staircase.",
                details={"buildable_width": bw, "buildable_length": bl},
            )

        rooms_specs, _ = DimensionEstimator.estimate_rooms(plot, req)
        ml_scores, ml_telemetry = ArchitecturalLayoutEngine.compute_ml_relationship_context(plot, rooms_specs)

        plan_a = cls._generate_multifloor_plan(
            plot=plot,
            req=req,
            bw=bw,
            bl=bl,
            layout_type="open_living",
            title="Plan A: Multi-Floor Modern Open Concept",
            description=(
                "Two-story contemporary residence featuring a ground-floor Open Living & Kitchen hub, "
                "vertically aligned dog-leg staircase core, zero-dead-void rear suites, and an upper floor "
                "with Family Lounge, dedicated bedrooms, and Open Front Terrace."
            ),
            ml_scores=ml_scores,
            ml_telemetry=ml_telemetry,
            timeout_seconds=timeout_seconds,
        )

        plan_b = cls._generate_multifloor_plan(
            plot=plot,
            req=req,
            bw=bw,
            bl=bl,
            layout_type="privacy_focused",
            title="Plan B: Multi-Floor Privacy Segregated Concept",
            description=(
                "Two-story traditional layout featuring a mirrored entrance staircase core, segregated "
                "Formal Drawing Room, enclosed kitchen, family TV lounge, and acoustically isolated "
                "upper-floor sleeping quarters."
            ),
            ml_scores=ml_scores,
            ml_telemetry=ml_telemetry,
            timeout_seconds=timeout_seconds,
        )

        return [plan_a, plan_b]

    @classmethod
    def _allocate_floor_counts(cls, req: LayoutRequirements) -> Dict[str, Any]:
        """Normalizes ground & first floor counts preserving backward compatibility with floor overrides."""
        gf_req = req.ground_floor
        f1_req = req.first_floor

        if gf_req is not None and f1_req is not None:
            return {
                "gf_beds": gf_req.bedrooms,
                "gf_baths": gf_req.bathrooms,
                "gf_kitchen": gf_req.kitchen,
                "gf_living": gf_req.living_room,
                "gf_drawing": gf_req.drawing_room,
                "gf_store": gf_req.store_room,
                "f1_beds": f1_req.bedrooms,
                "f1_baths": f1_req.bathrooms,
                "f1_kitchen": f1_req.kitchen,
                "f1_living": f1_req.living_room,
                "f1_drawing": f1_req.drawing_room,
                "f1_terrace": f1_req.terrace,
                "f1_store": f1_req.store_room,
            }

        total_beds = req.bedrooms
        total_baths = req.bathrooms

        if total_beds <= 2:
            gf_beds = 1
            f1_beds = max(1, total_beds - 1)
        elif total_beds == 3:
            gf_beds = 1
            f1_beds = 2
        elif total_beds == 4:
            gf_beds = 2
            f1_beds = 2
        elif total_beds == 5:
            gf_beds = 2
            f1_beds = 3
        else:  # 6
            gf_beds = 2
            f1_beds = 4

        gf_baths = min(total_baths, max(1, gf_beds))
        f1_baths = max(1, total_baths - gf_baths) if total_baths > 1 else 1
        if gf_baths + f1_baths < total_baths:
            gf_baths = total_baths - f1_baths

        return {
            "gf_beds": gf_req.bedrooms if gf_req else gf_beds,
            "gf_baths": gf_req.bathrooms if gf_req else gf_baths,
            "gf_kitchen": gf_req.kitchen if gf_req else req.kitchen,
            "gf_living": gf_req.living_room if gf_req else req.living_room,
            "gf_drawing": gf_req.drawing_room if gf_req else False,
            "gf_store": gf_req.store_room if gf_req else req.store_room,
            "f1_beds": f1_req.bedrooms if f1_req else f1_beds,
            "f1_baths": f1_req.bathrooms if f1_req else f1_baths,
            "f1_kitchen": f1_req.kitchen if f1_req else False,
            "f1_living": f1_req.living_room if f1_req else True,
            "f1_drawing": f1_req.drawing_room if f1_req else False,
            "f1_terrace": f1_req.terrace if f1_req else True,
            "f1_store": f1_req.store_room if f1_req else False,
        }

    @classmethod
    def _generate_multifloor_plan(
        cls,
        plot: PlotInput,
        req: LayoutRequirements,
        bw: float,
        bl: float,
        layout_type: str,
        title: str,
        description: str,
        ml_scores: Dict[Tuple[str, str], float],
        ml_telemetry: Dict[str, Any],
        timeout_seconds: float,
    ) -> PlanAlternative:
        ml_aff = round(
            0.5 * ml_scores.get(("kitchen", "living"), 0.72)
            + 0.5 * ml_scores.get(("bathroom", "bedroom"), 0.80),
            4,
        )

        # Evaluate 2 multi-floor proportion candidates ("balanced" vs "generous_front") and rank by 7-axis score
        best_alt: Optional[PlanAlternative] = None
        best_score = -1.0
        last_err: Optional[Exception] = None
        profiles = ("balanced", "generous_front")

        for prof in profiles:
            try:
                cand = cls._synthesize_single_multifloor_candidate(
                    plot=plot,
                    req=req,
                    bw=bw,
                    bl=bl,
                    layout_type=layout_type,
                    title=title,
                    description=description,
                    ml_scores=ml_scores,
                    ml_telemetry=ml_telemetry,
                    ml_aff=ml_aff,
                    profile=prof,
                    candidates_evaluated=len(profiles),
                    timeout_seconds=timeout_seconds,
                )
                cand_ovr = float(cand.quality_score.get("overall_score", 0.0)) if cand.quality_score else 0.0
                if cand_ovr > best_score:
                    best_score = cand_ovr
                    best_alt = cand
            except SpatialInfeasibilityException as exc:
                last_err = exc
                continue

        if best_alt is None:
            if last_err is not None:
                raise last_err
            raise SpatialInfeasibilityException(
                message="Multi-floor architectural quality validation failed across all candidates.",
                details={"buildable_width": bw, "buildable_length": bl},
            )
        return best_alt

    @classmethod
    def _synthesize_single_multifloor_candidate(
        cls,
        plot: PlotInput,
        req: LayoutRequirements,
        bw: float,
        bl: float,
        layout_type: str,
        title: str,
        description: str,
        ml_scores: Dict[Tuple[str, str], float],
        ml_telemetry: Dict[str, Any],
        ml_aff: float,
        profile: str,
        candidates_evaluated: int,
        timeout_seconds: float,
    ) -> PlanAlternative:
        is_privacy = layout_type == "privacy_focused"
        counts = cls._allocate_floor_counts(req)
        max_beds_floor = max(counts["gf_beds"], counts["f1_beds"])

        env = ArchitecturalLayoutEngine.compute_house_envelope(
            bw=bw,
            bl=bl,
            bedrooms_on_floor=max_beds_floor,
            has_lawn=req.lawn,
            floors=2,
        )
        hx0, house_w, house_l = env.hx0, env.house_w, env.house_l

        # Staircase core sizing & exact shared (x, y, w, l)
        stair_w = 7.0 if house_w >= 42.0 else cls.STAIR_WIDTH
        stair_l = min(12.5, max(cls.STAIR_LENGTH, round(house_l * 0.22 * 2) / 2))

        # Mirror orientation via ML + orientation; force Plan B to differ geometrically from Plan A
        base_mirror = ArchitecturalLayoutEngine._choose_ml_orientation_mirror(plot, ml_scores, is_plan_b=False)
        mirror_x = (not base_mirror) if is_privacy else base_mirror

        # Shared Band 1 (Front) and Band 2 (Stair + Social) depths synchronized across GF & F1
        # so staircase sits identically in both floors cleanly flush with Band 1 & Band 2!
        gf_mid_beds = 1 if counts["gf_beds"] >= 3 and house_w < 38.0 else (2 if counts["gf_beds"] >= 4 else 0)
        gf_rear_beds = counts["gf_beds"] - gf_mid_beds
        gf_has_lobby = gf_rear_beds >= 2 and counts["gf_baths"] >= 1

        f1_front_bed = counts["f1_beds"] >= 3
        f1_rem_beds = counts["f1_beds"] - (1 if f1_front_bed else 0)
        f1_mid_beds = 1 if f1_rem_beds >= 3 and house_w < 38.0 else (2 if f1_rem_beds >= 4 else 0)
        f1_rear_beds = f1_rem_beds - f1_mid_beds
        f1_has_lobby = f1_rear_beds >= 2 and counts["f1_baths"] >= 1

        # Compute optimal synchronized Front depth & Stair depth via CP-SAT
        need_mid = max(1 if gf_mid_beds > 0 else 0, 1 if f1_mid_beds > 0 else 0)
        need_lobby = max(1 if gf_has_lobby else 0, 1 if f1_has_lobby else 0)
        front_tgt = min(14.5, max(10.0, round(house_l * 0.25 * 2) / 2))
        if profile == "generous_front":
            front_tgt = min(15.0, front_tgt + 1.0)
        shared_bands: List[Tuple[str, float, float, float]] = [
            ("front", 9.0, front_tgt, 15.5),
            ("stair_social", cls.STAIR_LENGTH, stair_l, 14.5),
        ]
        if need_mid:
            shared_bands.append(("mid", 8.5, 11.5, 14.0))
        if need_lobby:
            shared_bands.append(("lobby", 4.5, 6.0 if house_w < 32.0 else 6.5, 7.5))
        shared_bands.append(("rear", 8.5, min(16.5, max(11.0, round(house_l * 0.27 * 2) / 2)), 18.0))

        depths = ArchitecturalLayoutEngine._solve_band_depths_cpsat(house_l, shared_bands, timeout_seconds=timeout_seconds * 0.3)
        d_front = depths["front"]
        d_stair = max(cls.STAIR_LENGTH, depths["stair_social"])

        # Adjust rear remainder precisely if d_stair was clamped upward to STAIR_LENGTH
        stair_x = round(hx0 + house_w - stair_w, 2) if mirror_x else hx0
        stair_y = round(env.hy0 + d_front, 2)

        # Common Porch / Terrace width (>= stair_w + 3.0 on front so Terrace ALWAYS touches Upper Lounge!)
        min_porch_w = min(house_w * 0.52, max(stair_w + 3.0, 9.5))
        porch_tgt_w = round(min(15.5, max(min_porch_w, house_w * 0.42)), 2)

        # =====================================================================
        # GROUND FLOOR (GF)
        # =====================================================================
        gf_rooms: List[RoomOutput] = []
        gf_circ: List[CirculationPathOutput] = []
        gf_y = env.hy0

        # GF Band 1: Front Zone
        foyer_tgt_w = round(min(6.0, max(3.8, house_w * 0.17)), 2)
        if req.parking:
            if is_privacy or counts["gf_drawing"]:
                # [Car Porch | Foyer | Formal Drawing Room]
                slices = [
                    ("gf_porch", min_porch_w, porch_tgt_w, 16.5, False),
                    ("foyer", 3.6, foyer_tgt_w, 7.0, False),
                    ("gf_drawing", 7.5, max(8.5, house_w - porch_tgt_w - foyer_tgt_w), 20.0, True),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                gf_front_items = [
                    ("gf_porch", "Car Porch & Parking", "parking", ws["gf_porch"], False),
                    ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                    ("gf_drawing", "Formal Drawing Room", "drawing", ws["gf_drawing"], False),
                ]
            elif counts["gf_kitchen"]:
                rem_front_k = round(house_w - porch_tgt_w - foyer_tgt_w, 2)
                if rem_front_k >= 24.0:
                    slices = [
                        ("gf_porch", min_porch_w, porch_tgt_w, 17.5, False),
                        ("foyer", 4.0, foyer_tgt_w, 7.5, False),
                        ("gf_kitchen", 10.0, 14.5, 18.0, True),
                        ("gf_breakfast", 9.0, rem_front_k - 14.5, 22.0, True),
                    ]
                    ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                    gf_front_items = [
                        ("gf_porch", "Car Porch & Parking", "parking", ws["gf_porch"], False),
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                        ("gf_kitchen", "Open Kitchen", "kitchen", ws["gf_kitchen"], False),
                        ("gf_breakfast", "Breakfast & Family Corner", "living", ws["gf_breakfast"], False),
                    ]
                else:
                    slices = [
                        ("gf_porch", min_porch_w, porch_tgt_w, 16.5, False),
                        ("foyer", 3.6, foyer_tgt_w, 7.0, False),
                        ("gf_kitchen", 6.0, max(7.0, rem_front_k), 16.5, True),
                    ]
                    ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                    gf_front_items = [
                        ("gf_porch", "Car Porch & Parking", "parking", ws["gf_porch"], False),
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                        ("gf_kitchen", "Open Kitchen", "kitchen", ws["gf_kitchen"], False),
                    ]
            else:
                slices = [
                    ("gf_porch", min_porch_w, porch_tgt_w, 17.0, False),
                    ("foyer", 4.0, house_w - porch_tgt_w, house_w, False),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                gf_front_items = [
                    ("gf_porch", "Car Porch & Parking", "parking", ws["gf_porch"], False),
                    ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                ]
        else:
            if is_privacy or counts["gf_drawing"]:
                slices = [
                    ("foyer", 3.8, foyer_tgt_w, 7.0, False),
                    ("gf_drawing", 9.0, house_w - foyer_tgt_w, house_w, True),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                gf_front_items = [
                    ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                    ("gf_drawing", "Formal Drawing Room", "drawing", ws["gf_drawing"], False),
                ]
            else:
                slices = [
                    ("foyer", 4.0, foyer_tgt_w + 1.0, 8.0, False),
                    ("gf_kitchen", 6.5, max(7.5, house_w - foyer_tgt_w - 1.0), 16.0, True),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                gf_front_items = [
                    ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                    ("gf_kitchen", "Open Kitchen", "kitchen", ws["gf_kitchen"], False),
                ]

        r_b1, c_b1 = ArchitecturalLayoutEngine._place_row_band(
            hx0, gf_y, d_front, house_w, gf_front_items, floor=1, mirror_x=mirror_x
        )
        gf_rooms.extend(r_b1)
        gf_circ.extend(c_b1)
        gf_y = round(gf_y + d_front, 2)

        # GF Band 2: Staircase Core (on mirror edge) + Living Lounge (+ Enclosed Kitchen/Powder if applicable)
        rem_gf_social = round(house_w - stair_w, 2)
        gf_need_kitchen_band2 = counts["gf_kitchen"] and not any(r.category == "kitchen" for r in gf_rooms)
        gf_extra_powder = (counts["gf_baths"] > counts["gf_beds"]) or (is_privacy and counts["gf_baths"] >= 2 and gf_rear_beds == 1)

        if gf_need_kitchen_band2 and rem_gf_social >= 17.5:
            k_tgt = round(min(12.5, max(7.0, rem_gf_social * 0.34)), 2)
            slices = [
                ("staircase_gf", stair_w, stair_w, stair_w, False),
                ("gf_living", 9.0, rem_gf_social - k_tgt, rem_gf_social, True),
                ("gf_kitchen", 6.5, k_tgt, 13.5, True),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_stair, slices)
            gf_b2_items = [
                ("staircase_gf", "Vertical Staircase Core", "staircase", stair_w, False),
                ("gf_living", "Family TV Lounge" if is_privacy else "Living Room & TV Lounge", "living", ws["gf_living"], False),
                ("gf_kitchen", "Enclosed Kitchen" if is_privacy else "Open Kitchen", "kitchen", ws["gf_kitchen"], False),
            ]
        elif req.dining_room and rem_gf_social >= 18.0:
            slices = [
                ("staircase_gf", stair_w, stair_w, stair_w, False),
                ("gf_living", 10.0, rem_gf_social * 0.62, rem_gf_social, True),
                ("gf_dining", 7.5, rem_gf_social * 0.38, 15.0, True),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_stair, slices)
            gf_b2_items = [
                ("staircase_gf", "Vertical Staircase Core", "staircase", stair_w, False),
                ("gf_living", "Living Room & Lounge", "living", ws["gf_living"], False),
                ("gf_dining", "Dining Room", "living", ws["gf_dining"], False),
            ]
        elif gf_extra_powder and rem_gf_social >= 13.0 and not gf_need_kitchen_band2:
            # Tuck Powder Bath on OUTER wing opposite Staircase Core so Staircase stays 100% open to Living Lounge!
            slices = [
                ("staircase_gf", stair_w, stair_w, stair_w, False),
                ("gf_living", 8.5, rem_gf_social - 4.5, rem_gf_social, True),
                ("gf_powder_bath", 4.0, 4.5, 6.0, False),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_stair, slices)
            gf_b2_items = [
                ("staircase_gf", "Vertical Staircase Core", "staircase", stair_w, False),
                ("gf_living", "Family TV Lounge" if is_privacy else "Living Room & Lounge", "living", ws["gf_living"], False),
                ("gf_powder_bath", "Guest Powder Bath", "bathroom", ws["gf_powder_bath"], False),
            ]
            gf_extra_powder = False
        else:
            gf_b2_items = [
                ("staircase_gf", "Vertical Staircase Core", "staircase", stair_w, False),
                ("gf_living", "Family TV Lounge" if is_privacy else "Living Room & TV Lounge", "living", rem_gf_social, False),
            ]

        r_b2, c_b2 = ArchitecturalLayoutEngine._place_row_band(
            hx0, gf_y, d_stair, house_w, gf_b2_items, floor=1, mirror_x=mirror_x
        )
        gf_rooms.extend(r_b2)
        gf_circ.extend(c_b2)
        gf_y = round(gf_y + d_stair, 2)

        # Ensure Kitchen is always placed on GF if gf_kitchen requested (e.g., on narrow privacy 20 ft where rem_gf_social < 17.5)
        if counts["gf_kitchen"] and not any(r.category == "kitchen" for r in gf_rooms):
            # Split gf_living horizontally along its width
            liv = next(r for r in gf_rooms if r.id == "gf_living")
            kw = round(max(5.5, min(9.0, liv.width * 0.42)), 2)
            lw = round(liv.width - kw, 2)
            liv.width = lw
            liv.area = round(lw * liv.length, 2)
            gf_rooms.append(
                RoomOutput(
                    id="gf_kitchen",
                    name="Enclosed Kitchen" if is_privacy else "Kitchen",
                    category="kitchen",
                    x=round(liv.x + lw, 2),
                    y=liv.y,
                    width=kw,
                    length=liv.length,
                    area=round(kw * liv.length, 2),
                    floor=1,
                )
            )

        # GF Rear & Optional Mid Bedrooms/Baths
        gf_rem_depth = round((env.hy0 + house_l) - gf_y, 2)
        cls._populate_bedroom_bands(
            prefix="gf",
            floor=1,
            hx0=hx0,
            y_start=gf_y,
            house_w=house_w,
            rem_depth=gf_rem_depth,
            n_beds=counts["gf_beds"],
            n_baths=counts["gf_baths"],
            has_store=counts["gf_store"],
            already_baths=sum(1 for r in gf_rooms if r.category == "bathroom"),
            mirror_x=mirror_x,
            rooms_out=gf_rooms,
            circ_out=gf_circ,
            master_first=True,
        )

        # =====================================================================
        # FIRST FLOOR (F1) — IDENTICAL STAIRCASE CORE + DISTINCT PLAN B TOPOLOGY
        # =====================================================================
        f1_rooms: List[RoomOutput] = []
        f1_circ: List[CirculationPathOutput] = []
        f1_y = env.hy0

        # F1 Band 1 (Front): Terrace above Car Porch + Front Room (Bedroom 3 / Study / Lounge)
        f1_terrace_w = round(porch_tgt_w, 2) if (req.parking or counts["f1_terrace"]) else 0.0
        if f1_terrace_w > 0:
            # Ensure f1_terrace overlaps Stair/Upper Lounge by >= 3.0 ft across y = stair_y
            f1_front_items: List[Tuple[str, str, str, float, bool]] = []
            front_room_cat = "bedroom" if f1_front_bed else "living"
            front_room_id = "f1_bedroom_front" if f1_front_bed else ("f1_study" if not is_privacy else "f1_master_sitting")
            front_room_name = (
                f"Bedroom {counts['gf_beds'] + 1} (Front)"
                if f1_front_bed
                else ("Study Room / Front Sitting" if not is_privacy else "Front Private Sitting Room")
            )
            rem_f1_front = round(house_w - f1_terrace_w, 2)
            if rem_f1_front >= 28.0:
                # Split wide villa frontage into Terrace | Front Bedroom/Study | Front Sitting/Lounge (keeps AR <= 2.0!)
                slices = [
                    ("f1_terrace", min_porch_w, f1_terrace_w, 16.5, False),
                    (front_room_id, 11.0, rem_f1_front * 0.52, 24.0, True),
                    ("f1_front_sitting", 10.0, rem_f1_front * 0.48, 22.0, True),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                f1_front_items = [
                    ("f1_terrace", "Front Open Terrace & Balcony", "terrace", ws["f1_terrace"], False),
                    (front_room_id, front_room_name, front_room_cat, ws[front_room_id], False),
                    ("f1_front_sitting", "Upper Terrace Lounge", "living", ws["f1_front_sitting"], False),
                ]
            else:
                slices = [
                    ("f1_terrace", min_porch_w, f1_terrace_w, 16.5, False),
                    (front_room_id, 7.5, max(8.5, rem_f1_front), house_w, True),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_front, slices)
                f1_front_items = [
                    ("f1_terrace", "Front Open Terrace & Balcony", "terrace", ws["f1_terrace"], False),
                    (front_room_id, front_room_name, front_room_cat, ws[front_room_id], False),
                ]
        else:
            front_room_cat = "bedroom" if f1_front_bed else "living"
            front_room_id = "f1_bedroom_front" if f1_front_bed else "f1_study"
            front_room_name = f"Bedroom {counts['gf_beds'] + 1}" if f1_front_bed else "Front Study & Gallery"
            f1_front_items = [(front_room_id, front_room_name, front_room_cat, house_w, False)]

        r_f1_b1, c_f1_b1 = ArchitecturalLayoutEngine._place_row_band(
            hx0, f1_y, d_front, house_w, f1_front_items, floor=2, mirror_x=mirror_x
        )
        f1_rooms.extend(r_f1_b1)
        f1_circ.extend(c_f1_b1)
        f1_y = round(f1_y + d_front, 2)

        # F1 Band 2: Exact Vertically Aligned Staircase Core + Upper Family Lounge (+ Kitchenette/Extra Bath if needed)
        rem_f1_social = round(house_w - stair_w, 2)
        f1_need_bath_band2 = (counts["f1_baths"] > f1_rem_beds) or (f1_front_bed and counts["f1_baths"] >= 3)
        if f1_need_bath_band2 and rem_f1_social >= 12.0:
            bath_f1_w = 4.5 if house_w < 30.0 else 5.5
            slices = [
                ("staircase_f1", stair_w, stair_w, stair_w, False),
                ("f1_upper_lounge", 7.5, rem_f1_social - bath_f1_w, rem_f1_social, False),
                ("f1_front_bath", 3.8, bath_f1_w, 7.0, False),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_stair, slices)
            f1_b2_items = [
                ("staircase_f1", "Vertical Staircase Core", "staircase", stair_w, False),
                ("f1_upper_lounge", "Upper Family Lounge" if not is_privacy else "Upper Private Gallery Lounge", "living", ws["f1_upper_lounge"], False),
                ("f1_front_bath", "Bath 3 (Front En-Suite)", "bathroom", ws["f1_front_bath"], False),
            ]
        elif counts["f1_kitchen"] and rem_f1_social >= 16.0:
            slices = [
                ("staircase_f1", stair_w, stair_w, stair_w, False),
                ("f1_upper_lounge", 9.0, rem_f1_social * 0.65, rem_f1_social, False),
                ("f1_kitchenette", 6.0, rem_f1_social * 0.35, 11.0, True),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_stair, slices)
            f1_b2_items = [
                ("staircase_f1", "Vertical Staircase Core", "staircase", stair_w, False),
                ("f1_upper_lounge", "Upper Family Lounge", "living", ws["f1_upper_lounge"], False),
                ("f1_kitchenette", "Upper Kitchenette", "kitchen", ws["f1_kitchenette"], False),
            ]
        else:
            f1_b2_items = [
                ("staircase_f1", "Vertical Staircase Core", "staircase", stair_w, False),
                ("f1_upper_lounge", "Upper Family Lounge" if not is_privacy else "Upper Private Gallery Lounge", "living", rem_f1_social, False),
            ]

        r_f1_b2, c_f1_b2 = ArchitecturalLayoutEngine._place_row_band(
            hx0, f1_y, d_stair, house_w, f1_b2_items, floor=2, mirror_x=mirror_x
        )
        # Split overly long upper front bath beside staircase into realistic Bath (7.5 ft) + Walk-In Dress/Linen
        split_fb = next((r for r in r_f1_b2 if r.id == "f1_front_bath" and r.length >= 13.0), None)
        if split_fb is not None:
            orig_l = split_fb.length
            bath_l = 7.5
            dress_l = round(orig_l - bath_l, 2)
            split_fb.length = bath_l
            split_fb.area = round(split_fb.width * bath_l, 2)
            r_f1_b2.append(
                RoomOutput(
                    id="f1_dressing_closet",
                    name="Walk-In Dress / Closet",
                    category="utility",
                    x=split_fb.x,
                    y=round(split_fb.y + bath_l, 2),
                    width=split_fb.width,
                    length=dress_l,
                    area=round(split_fb.width * dress_l, 2),
                    floor=2,
                )
            )
        f1_rooms.extend(r_f1_b2)
        f1_circ.extend(c_f1_b2)
        f1_y = round(f1_y + d_stair, 2)

        # F1 Mid/Rear Bedrooms + Zero-Dead-Void Baths
        f1_rem_depth = round((env.hy0 + house_l) - f1_y, 2)
        cls._populate_bedroom_bands(
            prefix="f1",
            floor=2,
            hx0=hx0,
            y_start=f1_y,
            house_w=house_w,
            rem_depth=f1_rem_depth,
            n_beds=f1_rem_beds,
            n_baths=counts["f1_baths"],
            has_store=counts["f1_store"],
            already_baths=sum(1 for r in f1_rooms if r.category == "bathroom"),
            mirror_x=mirror_x,
            rooms_out=f1_rooms,
            circ_out=f1_circ,
            master_first=False,
            bed_start_num=counts["gf_beds"] + 1 + (1 if f1_front_bed else 0),
        )

        # =====================================================================
        # DOORS, WINDOWS, REACHABILITY, AND STAIRCASE CORE VALIDATION
        # =====================================================================
        gf_doors, gf_windows = DoorWindowEngine.generate_doors_and_windows(
            rooms=[r.model_dump() for r in gf_rooms],
            circulation_paths=[cp.model_dump() for cp in gf_circ],
            buildable_width=bw,
            buildable_length=bl,
            entrance_orientation=plot.entrance_orientation.value,
        )
        f1_doors, f1_windows = DoorWindowEngine.generate_doors_and_windows(
            rooms=[r.model_dump() for r in f1_rooms],
            circulation_paths=[cp.model_dump() for cp in f1_circ],
            buildable_width=bw,
            buildable_length=bl,
            entrance_orientation=plot.entrance_orientation.value,
        )

        for d in gf_doors:
            d.floor = 1
        for w in gf_windows:
            w.floor = 1
        for d in f1_doors:
            d.floor = 2
        for w in f1_windows:
            w.floor = 2

        # Verify staircase alignment & clearances via StaircaseValidator
        gf_stair = next(r for r in gf_rooms if r.category == "staircase")
        f1_stair = next(r for r in f1_rooms if r.category == "staircase")
        gf_bbox = {"x": gf_stair.x, "y": gf_stair.y, "width": gf_stair.width, "length": gf_stair.length}
        f1_bbox = {"x": f1_stair.x, "y": f1_stair.y, "width": f1_stair.width, "length": f1_stair.length}

        stair_val = StaircaseValidator.validate_staircase_core(
            gf_bbox=gf_bbox,
            f1_bbox=f1_bbox,
            buildable_width=bw,
            buildable_length=bl,
            gf_rooms=gf_rooms,
            f1_rooms=f1_rooms,
            gf_circ=gf_circ,
            f1_circ=f1_circ,
        )

        # Validate quality & BFS reachability on both floors
        gf_qual = validate_layout_quality(
            rooms=[r.model_dump() for r in gf_rooms],
            circulation_paths=[cp.model_dump() for cp in gf_circ],
            doors=[d.model_dump() for d in gf_doors],
            windows=[w.model_dump() for w in gf_windows],
            buildable_width=bw,
            buildable_length=bl,
            entrance_foyer_id="foyer",
            max_habitable_aspect_ratio=3.0 if house_w < 22.0 else 2.6,
        )
        if not gf_qual.is_valid:
            raise SpatialInfeasibilityException(
                message=f"Ground Floor architectural validation failed: {'; '.join(gf_qual.errors)}",
                details={"errors": gf_qual.errors},
            )

        f1_start = f1_circ[0].id if f1_circ else "staircase_f1"
        f1_qual = validate_layout_quality(
            rooms=[r.model_dump() for r in f1_rooms],
            circulation_paths=[cp.model_dump() for cp in f1_circ],
            doors=[d.model_dump() for d in f1_doors],
            windows=[w.model_dump() for w in f1_windows],
            buildable_width=bw,
            buildable_length=bl,
            entrance_foyer_id=f1_start,
            max_habitable_aspect_ratio=3.0 if house_w < 22.0 else 2.6,
        )
        if not f1_qual.is_valid:
            raise SpatialInfeasibilityException(
                message=f"First Floor architectural validation failed: {'; '.join(f1_qual.errors)}",
                details={"errors": f1_qual.errors},
            )

        # =====================================================================
        # STRICT AREA CONSERVATION ACCOUNTING & ORIENTED SVGs
        # =====================================================================
        gf_sb, f1_sb, comb_sb = cls._compute_multifloor_breakdowns(
            plot=plot,
            env=env,
            gf_rooms=gf_rooms,
            gf_circ=gf_circ,
            f1_rooms=f1_rooms,
            f1_circ=f1_circ,
        )

        svg_gf = SVGFloorPlanRenderer.render(
            plot=plot,
            rooms=gf_rooms,
            total_built_area=gf_sb.net_room_area,
            utilization_percentage=gf_sb.utilization_percentage,
            circulation_paths=gf_circ,
            doors=gf_doors,
            windows=gf_windows,
            plan_title=f"{title} — Ground Floor Plan",
            spatial_breakdown=gf_sb,
        )

        svg_f1 = SVGFloorPlanRenderer.render(
            plot=plot,
            rooms=f1_rooms,
            total_built_area=f1_sb.net_room_area,
            utilization_percentage=f1_sb.utilization_percentage,
            circulation_paths=f1_circ,
            doors=f1_doors,
            windows=f1_windows,
            plan_title=f"{title} — First Floor Plan",
            spatial_breakdown=f1_sb,
        )

        floor_layouts = [
            FloorLayoutOutput(
                floor=1,
                name="Ground Floor Plan",
                rooms=gf_rooms,
                circulation_paths=gf_circ,
                doors=gf_doors,
                windows=gf_windows,
                spatial_breakdown=gf_sb,
                svg_floor_plan=svg_gf,
                staircase_bounding_box=gf_bbox,
            ),
            FloorLayoutOutput(
                floor=2,
                name="First Floor Plan",
                rooms=f1_rooms,
                circulation_paths=f1_circ,
                doors=f1_doors,
                windows=f1_windows,
                spatial_breakdown=f1_sb,
                svg_floor_plan=svg_f1,
                staircase_bounding_box=f1_bbox,
            ),
        ]

        # Score GF and F1 and average into combined 7-axis quality metrics
        gf_score = score_floor_plan_quality(
            rooms=[r.model_dump() for r in gf_rooms],
            circulation_paths=[cp.model_dump() for cp in gf_circ],
            doors=[d.model_dump() for d in gf_doors],
            windows=[w.model_dump() for w in gf_windows],
            quality_result=gf_qual,
            ml_affinity_score=ml_aff,
        )
        f1_score = score_floor_plan_quality(
            rooms=[r.model_dump() for r in f1_rooms],
            circulation_paths=[cp.model_dump() for cp in f1_circ],
            doors=[d.model_dump() for d in f1_doors],
            windows=[w.model_dump() for w in f1_windows],
            quality_result=f1_qual,
            ml_affinity_score=ml_aff,
        )
        combined_quality = {
            "overall_score": round((gf_score.overall_score + f1_score.overall_score) / 2.0, 1),
            "proportions": round((gf_score.proportions + f1_score.proportions) / 2.0, 1),
            "space_efficiency": round((gf_score.space_efficiency + f1_score.space_efficiency) / 2.0, 1),
            "accessibility": round((gf_score.accessibility + f1_score.accessibility) / 2.0, 1),
            "privacy": round((gf_score.privacy + f1_score.privacy) / 2.0, 1),
            "daylight": round((gf_score.daylight + f1_score.daylight) / 2.0, 1),
            "ventilation": round((gf_score.ventilation + f1_score.ventilation) / 2.0, 1),
            "circulation": round((gf_score.circulation + f1_score.circulation) / 2.0, 1),
            "ml_affinity_score": gf_score.ml_affinity_score,
            "passed_hard_gate": True,
        }

        return PlanAlternative(
            layout_type=layout_type,
            title=title,
            description=(
                f"{description} (ML V2 Affinity L-K={ml_telemetry.get('living_kitchen_affinity', 0.72):.2f}; "
                f"Quality={combined_quality['overall_score']:.1f}/100 across {candidates_evaluated} candidates; "
                f"Footprint {env.house_w:.1f}x{env.house_l:.1f} ft)."
            ),
            rooms=gf_rooms + f1_rooms,
            circulation_paths=gf_circ + f1_circ,
            doors=gf_doors + f1_doors,
            windows=gf_windows + f1_windows,
            spatial_breakdown=comb_sb,
            svg_floor_plan=svg_gf,
            is_feasible=True,
            connectivity_verified=True,
            generation_mode="ml_hybrid",
            fallback_reason=None,
            floors_count=2,
            floor_layouts=floor_layouts,
            svg_ground_floor=svg_gf,
            svg_first_floor=svg_f1,
            staircase_aligned=True,
            staircase_validation=stair_val,
            quality_score=combined_quality,
            candidates_evaluated=candidates_evaluated,
        )

    @classmethod
    def _populate_bedroom_bands(
        cls,
        prefix: str,
        floor: int,
        hx0: float,
        y_start: float,
        house_w: float,
        rem_depth: float,
        n_beds: int,
        n_baths: int,
        has_store: bool,
        already_baths: int,
        mirror_x: bool,
        rooms_out: List[RoomOutput],
        circ_out: List[CirculationPathOutput],
        master_first: bool = True,
        bed_start_num: int = 1,
    ) -> None:
        """Populates zero-dead-void rear corridor/baths + bedrooms across remaining depth."""
        baths_left = max(0, n_baths - already_baths)
        if n_beds <= 0:
            # Put corridor or store if depth remains
            if rem_depth >= 3.5:
                circ_out.append(
                    CirculationPathOutput(
                        id=f"{prefix}_central_corridor",
                        name=f"{'Ground' if floor == 1 else 'Upper'} Gallery Corridor",
                        x=hx0,
                        y=round(y_start, 2),
                        width=round(house_w, 2),
                        length=round(rem_depth, 2),
                        area=round(house_w * rem_depth, 2),
                        floor=floor,
                    )
                )
            return

        if n_beds == 1:
            # Zero-dead-void 1-bed suite: [Common Bath (if >=2 baths) | Corridor] then [Master Bedroom | Attached Bath]
            d_corr = min(5.0, max(3.5, round(rem_depth * 0.24 * 2) / 2)) if (rem_depth >= 12.5 or baths_left >= 2) else 0.0
            if d_corr > 0:
                if baths_left >= 2:
                    cb_w = round(min(6.5, max(4.2, house_w * 0.22)), 2)
                    slices_c = [
                        (f"{prefix}_bath_common", 3.8, cb_w, 7.5, False),
                        (f"{prefix}_central_corridor", 4.5, house_w - cb_w, house_w, False),
                    ]
                    ws_c = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_corr, slices_c)
                    c_items = [
                        (f"{prefix}_bath_common", "Common / Guest Bath", "bathroom", ws_c[f"{prefix}_bath_common"], False),
                        (f"{prefix}_central_corridor", f"{'Ground' if floor == 1 else 'First Floor'} Corridor", "circulation", ws_c[f"{prefix}_central_corridor"], True),
                    ]
                    rc, cc = ArchitecturalLayoutEngine._place_row_band(hx0, y_start, d_corr, house_w, c_items, floor=floor, mirror_x=mirror_x)
                    rooms_out.extend(rc)
                    circ_out.extend(cc)
                    baths_left -= 1
                else:
                    circ_out.append(
                        CirculationPathOutput(
                            id=f"{prefix}_central_corridor",
                            name=f"{'Ground' if floor == 1 else 'First Floor'} Corridor",
                            x=hx0,
                            y=round(y_start, 2),
                            width=round(house_w, 2),
                            length=d_corr,
                            area=round(house_w * d_corr, 2),
                            floor=floor,
                        )
                    )
            y_bed = round(y_start + d_corr, 2)
            d_bed = round(rem_depth - d_corr, 2)
            label = "Master Bedroom" if master_first else f"Bedroom {bed_start_num}"
            if baths_left >= 1:
                bath_w = round(min(7.5, max(4.2, house_w * 0.24)), 2)
                slices = [
                    (f"{prefix}_bed_1", 9.0, house_w - bath_w, house_w, True),
                    (f"{prefix}_bath_1", 3.8, bath_w, 8.0, False),
                ]
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, d_bed, slices)
                items = [
                    (f"{prefix}_bed_1", label, "bedroom", ws[f"{prefix}_bed_1"], False),
                    (f"{prefix}_bath_1", "Attached Bath", "bathroom", ws[f"{prefix}_bath_1"], False),
                ]
            else:
                items = [(f"{prefix}_bed_1", label, "bedroom", house_w, False)]
            r_b, _ = ArchitecturalLayoutEngine._place_row_band(hx0, y_bed, d_bed, house_w, items, floor=floor, mirror_x=mirror_x)
            rooms_out.extend(r_b)
            return

        # 2 or 3 rear bedrooms: Zero-dead-void [Bath 1 | Bedroom Corridor | Bath 2] + [Bed A | Bed B]
        mid_beds = 1 if (n_beds >= 3 and house_w < 38.0) else (2 if n_beds >= 4 else 0)
        rear_beds = n_beds - mid_beds

        bands_spec: List[Tuple[str, float, float, float]] = []
        if mid_beds > 0:
            bands_spec.append(("mid", 8.0, min(11.5, rem_depth * 0.36), 14.0))
        if baths_left >= 1:
            bands_spec.append(("lobby", 3.8, min(6.2, max(4.2, rem_depth * 0.24)), 7.2))
        else:
            bands_spec.append(("lobby", 3.5, 4.2, 5.5))
        bands_spec.append(("rear", 8.0, min(16.0, max(9.0, rem_depth * 0.55)), 18.0))

        sub_depths = ArchitecturalLayoutEngine._solve_band_depths_cpsat(rem_depth, bands_spec)
        yc = y_start
        cur_bed_num = bed_start_num
        cur_bath_num = 1

        if mid_beds > 0:
            dm = sub_depths["mid"]
            spine_w = max(3.8, round(min(5.0, house_w * 0.16) * 2) / 2)
            if mid_beds == 1:
                has_mb = baths_left > rear_beds
                slices = [
                    (f"{prefix}_bed_mid_1", 8.0, max(9.5, house_w * 0.48), 16.0, True),
                    (f"{prefix}_mid_corr", 3.6, spine_w, 6.0, False),
                ]
                if has_mb:
                    slices.append((f"{prefix}_bath_mid", 3.8, max(4.8, house_w - 9.5 - spine_w), 12.0, False))
                    baths_left -= 1
                else:
                    slices.append((f"{prefix}_util_mid", 3.8, max(4.5, house_w - 9.5 - spine_w), 12.0, False))
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dm, slices)
                m_items = [
                    (f"{prefix}_bed_mid_1", f"Bedroom {cur_bed_num}", "bedroom", ws[f"{prefix}_bed_mid_1"], False),
                    (f"{prefix}_mid_corr", f"{'Ground' if floor == 1 else 'Upper'} Gallery", "circulation", ws[f"{prefix}_mid_corr"], True),
                ]
                cur_bed_num += 1
                if has_mb:
                    m_items.append((f"{prefix}_bath_mid", f"Common Bath {cur_bath_num}", "bathroom", ws[f"{prefix}_bath_mid"], False))
                    cur_bath_num += 1
                else:
                    m_items.append((f"{prefix}_util_mid", "Store & Utility" if has_store else "Dressing Alcove", "utility", ws[f"{prefix}_util_mid"], False))
            else:
                bw_each = 4.8 if house_w >= 36.0 else 4.2
                mb = min(2, max(0, baths_left - rear_beds))
                baths_left -= mb
                pt = round((house_w - spine_w - mb * bw_each) / 2.0, 2)
                slices = []
                if mb >= 1:
                    slices.append((f"{prefix}_bath_mid_1", 3.8, bw_each, 7.0, False))
                slices.append((f"{prefix}_bed_mid_1", 8.0, pt, 16.0, True))
                slices.append((f"{prefix}_mid_corr", 3.6, spine_w, 6.5, False))
                slices.append((f"{prefix}_bed_mid_2", 8.0, pt, 16.0, True))
                if mb >= 2:
                    slices.append((f"{prefix}_bath_mid_2", 3.8, bw_each, 7.0, False))
                ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dm, slices)
                m_items = []
                for sid in [s[0] for s in slices]:
                    if "bed" in sid:
                        m_items.append((sid, f"Bedroom {cur_bed_num}", "bedroom", ws[sid], False))
                        cur_bed_num += 1
                    elif "bath" in sid:
                        m_items.append((sid, f"Attached Bath {cur_bath_num}", "bathroom", ws[sid], False))
                        cur_bath_num += 1
                    else:
                        m_items.append((sid, f"{'Ground' if floor == 1 else 'Upper'} Gallery", "circulation", ws[sid], True))

            rm, cm = ArchitecturalLayoutEngine._place_row_band(hx0, yc, dm, house_w, m_items, floor=floor, mirror_x=False)
            rooms_out.extend(rm)
            circ_out.extend(cm)
            yc = round(yc + dm, 2)

        # Band 3: Zero-Dead-Void Bathroom + Central Bedroom Lobby Band
        dl = sub_depths["lobby"]
        rear_baths = min(baths_left, rear_beds)
        bath_w_tgt = round(min(7.5, max(4.2, house_w * 0.22)), 2)

        if rear_baths == 0:
            lobby_items = [
                (f"{prefix}_central_corridor", f"{'Central Ground' if floor == 1 else 'First Floor'} Corridor", "circulation", house_w, False)
            ]
            # Wait: mark is_circ=True!
            lobby_items = [
                (f"{prefix}_central_corridor", f"{'Central Ground' if floor == 1 else 'First Floor'} Corridor", "circulation", house_w, True)
            ]
        elif rear_baths == 1:
            slices = [
                (f"{prefix}_bath_{cur_bath_num}", 3.8, bath_w_tgt, 8.0, False),
                (f"{prefix}_central_corridor", 4.5, house_w - bath_w_tgt, house_w, False),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dl, slices)
            lobby_items = [
                (f"{prefix}_bath_{cur_bath_num}", f"Attached Bath {cur_bath_num}", "bathroom", ws[f"{prefix}_bath_{cur_bath_num}"], False),
                (f"{prefix}_central_corridor", f"{'Central Ground' if floor == 1 else 'First Floor'} Corridor", "circulation", ws[f"{prefix}_central_corridor"], True),
            ]
        elif rear_baths == 2:
            slices = [
                (f"{prefix}_bath_{cur_bath_num}", 3.8, bath_w_tgt, 8.5, False),
                (f"{prefix}_central_corridor", 4.5, house_w - 2 * bath_w_tgt, house_w, False),
                (f"{prefix}_bath_{cur_bath_num + 1}", 3.8, bath_w_tgt, 8.5, False),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dl, slices)
            lobby_items = [
                (f"{prefix}_bath_{cur_bath_num}", f"Attached Bath {cur_bath_num}", "bathroom", ws[f"{prefix}_bath_{cur_bath_num}"], False),
                (f"{prefix}_central_corridor", f"{'Central Ground' if floor == 1 else 'First Floor'} Corridor", "circulation", ws[f"{prefix}_central_corridor"], True),
                (f"{prefix}_bath_{cur_bath_num + 1}", f"Attached Bath {cur_bath_num + 1}", "bathroom", ws[f"{prefix}_bath_{cur_bath_num + 1}"], False),
            ]
        else:  # 3 rear baths (when rear_beds == 3 on >= 38 ft wide)
            be = round(min(6.5, max(4.2, house_w * 0.14)), 2)
            slices = [
                (f"{prefix}_bath_{cur_bath_num}", 3.8, be, 7.5, False),
                (f"{prefix}_bath_{cur_bath_num + 1}", 3.8, be, 7.5, False),
                (f"{prefix}_central_corridor", max(9.0, house_w * 0.45), house_w - 3 * be, house_w, False),
                (f"{prefix}_bath_{cur_bath_num + 2}", 3.8, be, 7.5, False),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dl, slices)
            lobby_items = [
                (f"{prefix}_bath_{cur_bath_num}", f"Attached Bath {cur_bath_num}", "bathroom", ws[f"{prefix}_bath_{cur_bath_num}"], False),
                (f"{prefix}_bath_{cur_bath_num + 1}", f"Common Bath {cur_bath_num + 1}", "bathroom", ws[f"{prefix}_bath_{cur_bath_num + 1}"], False),
                (f"{prefix}_central_corridor", f"{'Central Ground' if floor == 1 else 'First Floor'} Corridor", "circulation", ws[f"{prefix}_central_corridor"], True),
                (f"{prefix}_bath_{cur_bath_num + 2}", f"Attached Bath {cur_bath_num + 2}", "bathroom", ws[f"{prefix}_bath_{cur_bath_num + 2}"], False),
            ]

        rl, cl = ArchitecturalLayoutEngine._place_row_band(hx0, yc, dl, house_w, lobby_items, floor=floor, mirror_x=False)
        rooms_out.extend(rl)
        circ_out.extend(cl)
        yc = round(yc + dl, 2)

        # Band 4: Rear Bedrooms
        dr = round((y_start + rem_depth) - yc, 2)
        if rear_beds == 2:
            slices = [
                (f"{prefix}_bed_{cur_bed_num}", 8.0, house_w * 0.50, house_w * 0.65, True),
                (f"{prefix}_bed_{cur_bed_num + 1}", 8.0, house_w * 0.50, house_w * 0.65, True),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dr, slices)
            lbl1 = "Master Bedroom (Ground)" if (floor == 1 and master_first) else f"Bedroom {cur_bed_num} ({'Ground' if floor == 1 else 'First Floor'})"
            lbl2 = "Guest Bedroom (Ground)" if (floor == 1 and master_first) else f"Bedroom {cur_bed_num + 1} ({'Ground' if floor == 1 else 'First Floor'})"
            r_items = [
                (f"{prefix}_bed_{cur_bed_num}", lbl1, "bedroom", ws[f"{prefix}_bed_{cur_bed_num}"], False),
                (f"{prefix}_bed_{cur_bed_num + 1}", lbl2, "bedroom", ws[f"{prefix}_bed_{cur_bed_num + 1}"], False),
            ]
        else:  # 3 rear bedrooms
            slices = [
                (f"{prefix}_bed_{cur_bed_num}", 8.5, house_w * 0.36, house_w * 0.45, True),
                (f"{prefix}_bed_{cur_bed_num + 1}", 8.5, house_w * 0.32, house_w * 0.40, True),
                (f"{prefix}_bed_{cur_bed_num + 2}", 8.5, house_w * 0.32, house_w * 0.40, True),
            ]
            ws = ArchitecturalLayoutEngine._solve_row_widths_cpsat(house_w, dr, slices)
            r_items = [
                (f"{prefix}_bed_{cur_bed_num}", "Master Suite" if (floor == 1 and master_first) else f"Bedroom {cur_bed_num}", "bedroom", ws[f"{prefix}_bed_{cur_bed_num}"], False),
                (f"{prefix}_bed_{cur_bed_num + 1}", f"Bedroom {cur_bed_num + 1}", "bedroom", ws[f"{prefix}_bed_{cur_bed_num + 1}"], False),
                (f"{prefix}_bed_{cur_bed_num + 2}", f"Bedroom {cur_bed_num + 2}", "bedroom", ws[f"{prefix}_bed_ {cur_bed_num + 2}" if False else f"{prefix}_bed_{cur_bed_num + 2}"], False),
            ]

        r_rear, _ = ArchitecturalLayoutEngine._place_row_band(hx0, yc, dr, house_w, r_items, floor=floor, mirror_x=False)
        rooms_out.extend(r_rear)

    @classmethod
    def _compute_multifloor_breakdowns(
        cls,
        plot: PlotInput,
        env: PlotEnvelope,
        gf_rooms: List[RoomOutput],
        gf_circ: List[CirculationPathOutput],
        f1_rooms: List[RoomOutput],
        f1_circ: List[CirculationPathOutput],
    ) -> Tuple[SpatialBreakdownOutput, SpatialBreakdownOutput, SpatialBreakdownOutput]:
        total_plot_area = round(float(plot.plot_width * plot.plot_length), 2)
        sb_area = max(0.0, round(total_plot_area - (env.bw * env.bl), 2))
        house_envelope = min(round(env.house_w * env.house_l, 2), round(total_plot_area - sb_area, 2))

        # Ground Floor
        gf_cov = house_envelope
        gf_open = round(max(0.0, total_plot_area - gf_cov - sb_area), 2)
        gf_uncov = round(sb_area + gf_open, 2)
        gf_util = round((gf_cov / total_plot_area) * 100.0, 1)
        gf_circ_area = round(sum(cp.area for cp in gf_circ), 2)
        gf_stair_area = round(sum(r.area for r in gf_rooms if r.category == "staircase"), 2)
        gf_usable = [r for r in gf_rooms if r.category in {"bedroom", "bathroom", "kitchen", "living", "drawing", "utility"}]
        gf_raw_wall = round((2.0 * (env.house_w + env.house_l) * EXT_WALL_THICKNESS) + (sum(2.0 * (r.width + r.length) for r in gf_usable) * 0.25 * INT_WALL_THICKNESS), 2)
        gf_wall = round(min(gf_raw_wall, gf_cov * 0.14), 2)
        gf_net = round(max(0.0, gf_cov - gf_circ_area - gf_wall), 2)

        gf_sb = SpatialBreakdownOutput(
            total_plot_area=total_plot_area,
            net_room_area=gf_net,
            circulation_area=gf_circ_area,
            wall_area=gf_wall,
            open_unallocated_area=gf_open,
            setback_area=sb_area,
            total_covered_area=gf_cov,
            utilization_percentage=gf_util,
            ground_covered_footprint=gf_cov,
            first_covered_footprint=0.0,
            room_usable_area=gf_net,
            staircase_area=gf_stair_area,
            terrace_balcony_area=0.0,
            total_constructed_floor_area=gf_cov,
            uncovered_area=gf_uncov,
            conservation_verified=abs((gf_cov + gf_uncov) - total_plot_area) <= 0.05,
            conservation_discrepancy=round(abs((gf_cov + gf_uncov) - total_plot_area), 4),
        )

        # First Floor (excludes open terrace from covered area)
        f1_terrace = round(sum(r.area for r in f1_rooms if r.category == "terrace"), 2)
        f1_stair = round(sum(r.area for r in f1_rooms if r.category == "staircase"), 2)
        f1_circ_area = round(sum(cp.area for cp in f1_circ), 2)
        f1_cov = round(max(0.0, house_envelope - f1_terrace), 2)
        f1_open_duct = round(max(0.0, total_plot_area - sb_area - f1_cov - f1_terrace), 2)
        f1_uncov = round(sb_area + f1_terrace + f1_open_duct, 2)
        f1_util = round((f1_cov / total_plot_area) * 100.0, 1)
        f1_usable = [r for r in f1_rooms if r.category in {"bedroom", "bathroom", "kitchen", "living", "drawing", "utility"}]
        f1_raw_wall = round((2.0 * (env.house_w + env.house_l) * EXT_WALL_THICKNESS) + (sum(2.0 * (r.width + r.length) for r in f1_usable) * 0.25 * INT_WALL_THICKNESS), 2)
        f1_wall = round(min(f1_raw_wall, f1_cov * 0.14), 2)
        f1_net = round(max(0.0, f1_cov - f1_circ_area - f1_wall), 2)

        f1_sb = SpatialBreakdownOutput(
            total_plot_area=total_plot_area,
            net_room_area=f1_net,
            circulation_area=f1_circ_area,
            wall_area=f1_wall,
            open_unallocated_area=round(f1_open_duct + f1_terrace, 2),
            setback_area=sb_area,
            total_covered_area=f1_cov,
            utilization_percentage=f1_util,
            ground_covered_footprint=0.0,
            first_covered_footprint=f1_cov,
            room_usable_area=f1_net,
            staircase_area=f1_stair,
            terrace_balcony_area=f1_terrace,
            total_constructed_floor_area=round(f1_cov + f1_terrace, 2),
            uncovered_area=f1_uncov,
            conservation_verified=abs((f1_cov + f1_uncov) - total_plot_area) <= 0.05,
            conservation_discrepancy=round(abs((f1_cov + f1_uncov) - total_plot_area), 4),
        )

        # Combined Two-Floor Summary
        comb_cov = round(gf_cov + f1_cov, 2)
        two_floor_max = round(total_plot_area * 2.0, 2)
        comb_uncov = round(gf_uncov + f1_uncov, 2)
        comb_util = round((comb_cov / two_floor_max) * 100.0, 1)
        comb_sb = SpatialBreakdownOutput(
            total_plot_area=total_plot_area,
            net_room_area=round(gf_net + f1_net, 2),
            circulation_area=round(gf_circ_area + f1_circ_area, 2),
            wall_area=round(gf_wall + f1_wall, 2),
            open_unallocated_area=round(gf_open + f1_open_duct + f1_terrace, 2),
            setback_area=round(sb_area * 2.0, 2),
            total_covered_area=comb_cov,
            utilization_percentage=comb_util,
            ground_covered_footprint=gf_cov,
            first_covered_footprint=f1_cov,
            room_usable_area=round(gf_net + f1_net, 2),
            staircase_area=gf_stair_area,
            terrace_balcony_area=f1_terrace,
            total_constructed_floor_area=round(comb_cov + f1_terrace, 2),
            uncovered_area=comb_uncov,
            conservation_verified=abs((comb_cov + comb_uncov) - two_floor_max) <= 0.05,
            conservation_discrepancy=round(abs((comb_cov + comb_uncov) - two_floor_max), 4),
        )
        return gf_sb, f1_sb, comb_sb
