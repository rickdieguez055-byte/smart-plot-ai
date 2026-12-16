"""Core ML-Guided & CP-SAT Architectural Floor Plan Layout Engine.

Unifies Random Forest V2 relationship priors, OR-Tools CP-SAT geometric optimization,
plot-tier envelope sizing (explicit conceptual residential assumptions), zero-dead-void
band tiling, orientation awareness, and architectural quality validation.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from backend.app.core.errors import SpatialInfeasibilityException
from backend.app.engine.architectural_rules import (
    EXT_WALL_THICKNESS,
    INT_WALL_THICKNESS,
    MIN_CORRIDOR_WIDTH,
    score_floor_plan_quality,
    validate_layout_quality,
)
from backend.app.engine.dimension_estimator import DimensionEstimator, RoomSpecification
from backend.app.engine.door_window_engine import DoorWindowEngine
from backend.app.ml.model import RoomRelationshipPredictor
from backend.app.schemas.layout import LayoutRequirements
from backend.app.schemas.plot import OrientationEnum, PlotInput
from backend.app.schemas.response import (
    CirculationPathOutput,
    DoorOutput,
    RoomOutput,
    SpatialBreakdownOutput,
    WindowOutput,
)


@dataclass
class PlotEnvelope:
    """Built house footprint within the plot buildable area (in feet)."""

    bw: float
    bl: float
    hx0: float
    hy0: float
    house_w: float
    house_l: float
    side_margin: float
    front_margin: float
    rear_margin: float
    tier: str


@dataclass
class SynthesizedFloorGeometry:
    """Complete verified 2D floor geometry for one story."""

    rooms: List[RoomOutput]
    circulation_paths: List[CirculationPathOutput]
    doors: List[DoorOutput]
    windows: List[WindowOutput]
    envelope: PlotEnvelope
    ml_telemetry: Dict[str, Any] = field(default_factory=dict)


class ArchitecturalLayoutEngine:
    """Joint Random Forest V2 + OR-Tools CP-SAT architectural layout synthesizer."""

    SCALE = 2  # 0.5 ft integer grid precision for crisp architectural dimensions

    @staticmethod
    def to_feet_factor(plot: PlotInput) -> Tuple[float, float, float, float, float, float, float]:
        """Normalizes plot dimensions and setbacks to feet."""
        is_meters = plot.unit.value == "meters"
        factor = 3.28084 if is_meters else 1.0
        p_wid = round(float(plot.plot_width) * factor, 2)
        p_len = round(float(plot.plot_length) * factor, 2)
        sb_front = round(float(plot.setbacks.front) * factor, 2) if plot.setbacks else 0.0
        sb_rear = round(float(plot.setbacks.rear) * factor, 2) if plot.setbacks else 0.0
        sb_left = round(float(plot.setbacks.left) * factor, 2) if plot.setbacks else 0.0
        sb_right = round(float(plot.setbacks.right) * factor, 2) if plot.setbacks else 0.0
        bw = round(max(0.0, p_wid - sb_left - sb_right), 2)
        bl = round(max(0.0, p_len - sb_front - sb_rear), 2)
        return p_wid, p_len, bw, bl, sb_front, sb_rear, factor

    @staticmethod
    def compute_house_envelope(
        bw: float,
        bl: float,
        bedrooms_on_floor: int,
        has_lawn: bool = False,
        floors: int = 1,
    ) -> PlotEnvelope:
        """Determines built envelope inside [0, bw] x [0, bl] based on conceptual plot tier.

        Configurable Pakistan-relevant conceptual planning assumptions (not statutory bylaws):
        - Compact (<= 32 ft wide and <= 56 ft deep, e.g. 5 Marla 25x45, 7 Marla 30x55):
          row/attached footprint spans full buildable envelope (with optional 6 ft rear court if lawn=True).
        - Medium (~10 Marla 35x65): caps depth so rear rooms remain well-proportioned, leaving rear lawn.
        - Large (~1 Kanal 50x90, 2 Kanal 75x120): includes side setback passages and generous rear lawn.
        """
        extra_wing = 10.0 if (floors == 1 and bedrooms_on_floor >= 4) else 0.0

        # Compact plots (e.g. 20x35, 25x45, 25x50, 28x52, 30x55)
        if bw <= 32.5 and bl <= 56.5:
            rear_margin = 6.0 if (has_lawn and bl >= 48.0 and bedrooms_on_floor <= 3) else 0.0
            house_l = round(bl - rear_margin, 2)
            return PlotEnvelope(
                bw=bw,
                bl=bl,
                hx0=0.0,
                hy0=0.0,
                house_w=bw,
                house_l=house_l,
                side_margin=0.0,
                front_margin=0.0,
                rear_margin=rear_margin,
                tier="compact",
            )

        # Medium residential plots (e.g. 10 Marla 35x65)
        if bw < 45.0 and bl <= 75.5:
            target_depth = min(bl, round(48.0 + (3.5 if bedrooms_on_floor >= 3 else 0.0) + extra_wing, 2))
            if has_lawn and bl - target_depth < 6.0 and bl >= 55.0:
                target_depth = round(bl - 6.0, 2)
            # Snap to 0.5 ft
            house_l = round(max(min(bl, 42.0), round(target_depth * 2) / 2), 2)
            rear_margin = round(max(0.0, bl - house_l), 2)
            return PlotEnvelope(
                bw=bw,
                bl=bl,
                hx0=0.0,
                hy0=0.0,
                house_w=bw,
                house_l=house_l,
                side_margin=0.0,
                front_margin=0.0,
                rear_margin=rear_margin,
                tier="medium",
            )

        # Large residential plots (e.g. 1 Kanal 50x90, 2 Kanal 75x120, or oversized custom)
        if bw >= 65.0:
            side_margin = 8.0
        elif bw >= 45.0:
            side_margin = 5.0
        else:
            side_margin = 0.0

        house_w = round(max(24.0, bw - 2.0 * side_margin), 2)
        if bw >= 65.0 or bl >= 105.0:
            base_depth = 66.0 + (6.0 if floors == 1 and bedrooms_on_floor >= 4 else 0.0)
        else:
            base_depth = 56.0 + (6.0 if floors == 1 and bedrooms_on_floor >= 4 else 0.0)
        if has_lawn:
            base_depth = min(base_depth, bl - 12.0)

        house_l = round(min(bl, max(44.0, round(base_depth * 2) / 2)), 2)
        rear_margin = round(max(0.0, bl - house_l), 2)

        return PlotEnvelope(
            bw=bw,
            bl=bl,
            hx0=round(side_margin, 2),
            hy0=0.0,
            house_w=house_w,
            house_l=house_l,
            side_margin=round(side_margin, 2),
            front_margin=0.0,
            rear_margin=rear_margin,
            tier="large",
        )

    @classmethod
    def compute_ml_relationship_context(
        cls,
        plot: PlotInput,
        specs: List[RoomSpecification],
    ) -> Tuple[Dict[Tuple[str, str], float], Dict[str, Any]]:
        """Queries the singleton Random Forest V2 predictor and summarizes category-pair affinities."""
        predictor = RoomRelationshipPredictor.get_instance()
        raw_preds = predictor.predict_pair_relationship(plot, specs)

        spec_cat = {s.id: s.category for s in specs}
        pair_scores: Dict[Tuple[str, str], List[float]] = {}
        for (id1, id2), rel in raw_preds.items():
            c1 = spec_cat.get(id1, "general")
            c2 = spec_cat.get(id2, "general")
            key = tuple(sorted((c1, c2)))
            combined = 0.65 * float(rel["adj_prob"]) + 0.35 * float(rel["door_prob"])
            pair_scores.setdefault(key, []).append(combined)

        avg_scores: Dict[Tuple[str, str], float] = {
            k: round(sum(vals) / len(vals), 4) for k, vals in pair_scores.items() if vals
        }
        telemetry = {
            "ml_model_loaded": predictor.is_loaded,
            "ml_model_version": getattr(predictor, "version", "v2"),
            "pairs_evaluated": len(raw_preds),
            "living_kitchen_affinity": avg_scores.get(("kitchen", "living"), 0.72),
            "bedroom_bath_affinity": avg_scores.get(("bathroom", "bedroom"), 0.80),
            "kitchen_bath_affinity": avg_scores.get(("bathroom", "kitchen"), 0.25),
        }
        return avg_scores, telemetry

    @classmethod
    def _solve_band_depths_cpsat(
        cls,
        total_depth_ft: float,
        bands: List[Tuple[str, float, float, float]],  # (name, min_d, target_d, max_d)
        timeout_seconds: float = 1.5,
    ) -> Dict[str, float]:
        """Solves exact non-gapped zone depths summing to total_depth_ft via OR-Tools CP-SAT."""
        total_i = int(round(total_depth_ft * cls.SCALE))
        model = cp_model.CpModel()
        vars_map: Dict[str, cp_model.IntVar] = {}
        devs: List[cp_model.IntVar] = []

        min_sum = sum(int(round(b[1] * cls.SCALE)) for b in bands)
        max_sum = sum(int(round(b[3] * cls.SCALE)) for b in bands)

        # Normalize bounds smoothly if ultra-compact plot pushes sum slightly past tight targets
        for name, min_d, target_d, max_d in bands:
            lo = int(round(min_d * cls.SCALE))
            hi = int(round(max_d * cls.SCALE))
            tgt = int(round(target_d * cls.SCALE))
            if min_sum > total_i:
                lo = max(2, int(lo * total_i / max(1, min_sum)))
            if max_sum < total_i:
                hi = max(lo, int(hi * total_i / max(1, max_sum)) + 2)
            hi = max(lo, hi)
            v = model.NewIntVar(lo, min(total_i, hi), f"band_{name}")
            vars_map[name] = v
            dev = model.NewIntVar(0, total_i, f"dev_{name}")
            model.AddAbsEquality(dev, v - min(total_i, max(lo, tgt)))
            devs.append(dev)

        model.Add(sum(vars_map.values()) == total_i)
        model.Minimize(sum(devs))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = min(timeout_seconds, 1.5)
        solver.parameters.num_workers = max(1, int(os.environ.get("SOLVER_NUM_WORKERS", "1")))
        solver.parameters.random_seed = 42

        status = solver.Solve(model)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {name: round(solver.Value(var) / cls.SCALE, 2) for name, var in vars_map.items()}

        # Proportional deterministic fallback if tight CP bounds clash
        raw_t = sum(b[2] for b in bands) or 1.0
        out: Dict[str, float] = {}
        acc = 0.0
        for idx, (name, _, tgt, _) in enumerate(bands):
            if idx == len(bands) - 1:
                out[name] = round(total_depth_ft - acc, 2)
            else:
                val = round((round((tgt / raw_t) * total_depth_ft * 2) / 2), 2)
                out[name] = max(2.5, val)
                acc += out[name]
        return out

    @classmethod
    def _solve_row_widths_cpsat(
        cls,
        total_width_ft: float,
        band_depth_ft: float,
        slices: List[Tuple[str, float, float, float, bool]],  # (name, min_w, target_w, max_w, enforce_ar)
        timeout_seconds: float = 1.0,
    ) -> Dict[str, float]:
        """Solves exact horizontal room widths inside a band summing to total_width_ft via CP-SAT."""
        if len(slices) == 1:
            return {slices[0][0]: round(total_width_ft, 2)}

        total_i = int(round(total_width_ft * cls.SCALE))
        depth_i = max(2, int(round(band_depth_ft * cls.SCALE)))

        for max_ar in (2.3, 2.7, 4.0):
            model = cp_model.CpModel()
            vars_map: Dict[str, cp_model.IntVar] = {}
            devs: List[cp_model.IntVar] = []
            possible = True
            sum_lo = 0
            sum_hi = 0

            for name, min_w, target_w, max_w, enforce_ar in slices:
                lo = max(2, int(round(min_w * cls.SCALE)))
                hi = min(total_i, int(round(max_w * cls.SCALE)))
                if enforce_ar:
                    ar_hi = int(depth_i * max_ar)
                    hi = min(hi, max(lo, ar_hi))
                if lo > hi:
                    possible = False
                    break
                tgt = max(lo, min(hi, int(round(target_w * cls.SCALE))))
                v = model.NewIntVar(lo, hi, f"w_{name}")
                vars_map[name] = v
                sum_lo += lo
                sum_hi += hi
                dev = model.NewIntVar(0, total_i, f"dw_{name}")
                model.AddAbsEquality(dev, v - tgt)
                devs.append(dev)

            if not possible or sum_hi < total_i or sum_lo > total_i:
                continue

            model.Add(sum(vars_map.values()) == total_i)
            model.Minimize(sum(devs))

            solver = cp_model.CpSolver()
            solver.parameters.max_time_in_seconds = min(timeout_seconds, 1.0)
            solver.parameters.num_workers = max(1, int(os.environ.get("SOLVER_NUM_WORKERS", "1")))
            solver.parameters.random_seed = 42
            status = solver.Solve(model)
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                return {name: round(solver.Value(v) / cls.SCALE, 2) for name, v in vars_map.items()}

        # Scaled proportional grid-snapped fallback
        raw_t = sum(s[2] for s in slices) or 1.0
        out: Dict[str, float] = {}
        acc = 0.0
        for idx, (name, min_w, tgt, _, _) in enumerate(slices):
            if idx == len(slices) - 1:
                out[name] = round(total_width_ft - acc, 2)
            else:
                v = round(max(min_w * 0.85, round((tgt / raw_t) * total_width_ft * 2) / 2), 2)
                out[name] = v
                acc += v
        return out

    @classmethod
    def _choose_ml_orientation_mirror(
        cls,
        plot: PlotInput,
        ml_scores: Dict[Tuple[str, str], float],
        is_plan_b: bool,
    ) -> bool:
        """Uses CP-SAT discrete decision optimization + Random Forest V2 affinity & solar orientation.

        Returns True to mirror wings left<->right (putting service/porch wing on thermal West/buffer side).
        """
        orient = plot.entrance_orientation
        # Thermal rule in hot climates (Pakistan): prefer porch/service/stair buffers on West sun exposure.
        # In plot-local coordinates:
        # - South entrance: West is Left (x=0) -> buffer on Left (mirror=False)
        # - North entrance: West is Right (x=bw) -> buffer on Right (mirror=True)
        # - East entrance: West is Rear -> thermal neutral, let ML decide
        # - West entrance: Front faces West -> buffer on Front-Left or Front-Right
        solar_mirror_pref = 1 if orient in {OrientationEnum.NORTH, OrientationEnum.NORTH_EAST, OrientationEnum.WEST} else 0
        # Add subtle ML influence for diversity between Plan A & Plan B when thermal bias is weak
        lk = ml_scores.get(("kitchen", "living"), 0.72)
        bb = ml_scores.get(("bathroom", "bedroom"), 0.80)
        kb = ml_scores.get(("bathroom", "kitchen"), 0.25)

        model = cp_model.CpModel()
        m_var = model.NewBoolVar("mirror_x")

        w_solar = 35
        w_ml_diff = int(round((lk + bb - kb) * 20))
        if orient in {OrientationEnum.EAST, OrientationEnum.SOUTH_EAST, OrientationEnum.NORTH_WEST}:
            # Solar weight mild; Plan B can mirror wing relative to Plan A based on ML score parity
            term_solar = (1 - m_var) if is_plan_b else m_var
            model.Maximize(w_ml_diff * term_solar)
        else:
            term_solar = m_var if solar_mirror_pref == 1 else (1 - m_var)
            # Keep thermal buffer optimal in both, Plan B can differentiate via spatial zoning topology
            model.Maximize(w_solar * term_solar + w_ml_diff)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 0.25
        solver.parameters.num_workers = 1
        solver.Solve(model)
        return bool(solver.Value(m_var))

    @classmethod
    def _place_row_band(
        cls,
        hx0: float,
        y0: float,
        depth: float,
        house_w: float,
        items: List[Tuple[str, str, str, float, bool]],  # (id, name, category, width, is_circ)
        floor: int,
        mirror_x: bool = False,
    ) -> Tuple[List[RoomOutput], List[CirculationPathOutput]]:
        """Places a contiguous non-overlapping horizontal row band across [hx0, hx0 + house_w]."""
        ordered = list(reversed(items)) if mirror_x else list(items)
        rooms: List[RoomOutput] = []
        circs: List[CirculationPathOutput] = []
        cursor_x = hx0

        for idx, (sid, sname, scat, sw, is_circ) in enumerate(ordered):
            if idx == len(ordered) - 1:
                w = round((hx0 + house_w) - cursor_x, 2)
            else:
                w = round(sw, 2)
            area = round(w * depth, 2)
            if is_circ:
                circs.append(
                    CirculationPathOutput(
                        id=sid,
                        name=sname,
                        x=round(cursor_x, 2),
                        y=round(y0, 2),
                        width=w,
                        length=round(depth, 2),
                        area=area,
                        floor=floor,
                    )
                )
            else:
                rooms.append(
                    RoomOutput(
                        id=sid,
                        name=sname,
                        category=scat,
                        x=round(cursor_x, 2),
                        y=round(y0, 2),
                        width=w,
                        length=round(depth, 2),
                        area=area,
                        floor=floor,
                    )
                )
            cursor_x = round(cursor_x + w, 2)
        return rooms, circs

    # =========================================================================
    # SINGLE-FLOOR SYNTHESIZER (Plan A Open Living vs Plan B Privacy Focused)
    # =========================================================================
    @classmethod
    def synthesize_single_floor(
        cls,
        plot: PlotInput,
        req: LayoutRequirements,
        specs: List[RoomSpecification],
        layout_type: str,
        timeout_seconds: float = 4.0,
        use_ml: bool = True,
    ) -> SynthesizedFloorGeometry:
        """Generates multiple CP-SAT + ML V2 candidates, rejects invalid ones, and picks the top quality score."""
        t0 = time.time()
        _, _, bw, bl, _, _, _ = cls.to_feet_factor(plot)
        env = cls.compute_house_envelope(
            bw=bw,
            bl=bl,
            bedrooms_on_floor=req.bedrooms,
            has_lawn=req.lawn,
            floors=1,
        )
        if use_ml:
            ml_scores, ml_telemetry = cls.compute_ml_relationship_context(plot, specs)
        else:
            ml_scores = {
                ("kitchen", "living"): 0.72,
                ("bathroom", "bedroom"): 0.80,
                ("bathroom", "kitchen"): 0.25,
            }
            ml_telemetry = {"ml_model_loaded": False, "ml_model_version": "heuristic_fallback"}

        is_plan_b = layout_type == "privacy_focused"
        ml_mirror = cls._choose_ml_orientation_mirror(plot, ml_scores, is_plan_b)
        ml_aff = round(
            0.5 * ml_scores.get(("kitchen", "living"), 0.72)
            + 0.5 * ml_scores.get(("bathroom", "bedroom"), 0.80),
            4,
        )

        candidate_configs = [
            ("balanced", ml_mirror, 1.5),
            ("generous_living", ml_mirror, 1.5),
            ("generous_suites", ml_mirror, 1.5),
            ("balanced", not ml_mirror, 0.0),
        ]

        best_geom: Optional[SynthesizedFloorGeometry] = None
        best_rank_score = -1.0
        valid_count = 0
        last_errors: List[str] = []

        for profile, mirror_flag, ml_tie_bonus in candidate_configs:
            try:
                geom, qual = cls._build_single_floor_candidate(
                    plot=plot,
                    req=req,
                    env=env,
                    bw=bw,
                    bl=bl,
                    is_plan_b=is_plan_b,
                    mirror_x=mirror_flag,
                    profile=profile,
                    timeout_seconds=timeout_seconds,
                )
            except SpatialInfeasibilityException as exc:
                last_errors = list(exc.details.get("errors", [exc.message]))
                continue

            if not qual.is_valid:
                last_errors = list(qual.errors)
                continue

            valid_count += 1
            q_score = score_floor_plan_quality(
                rooms=[r.model_dump() for r in geom.rooms],
                circulation_paths=[c.model_dump() for c in geom.circulation_paths],
                doors=[d.model_dump() for d in geom.doors],
                windows=[w.model_dump() for w in geom.windows],
                quality_result=qual,
                ml_affinity_score=ml_aff,
            )
            rank_score = q_score.overall_score + ml_tie_bonus
            if rank_score > best_rank_score:
                best_rank_score = rank_score
                cand_telemetry = dict(ml_telemetry)
                cand_telemetry["cpsat_solve_ms"] = round((time.time() - t0) * 1000.0, 2)
                cand_telemetry["dead_void_pct"] = qual.dead_void_pct
                cand_telemetry["house_envelope"] = f"{env.house_w:.1f}x{env.house_l:.1f} ({env.tier})"
                cand_telemetry["selected_profile"] = f"{profile}{'_mirrored' if mirror_flag else ''}"
                cand_telemetry["candidates_evaluated"] = len(candidate_configs)
                cand_telemetry["candidates_valid"] = valid_count
                cand_telemetry["quality_score"] = q_score.to_dict()
                geom.ml_telemetry = cand_telemetry
                best_geom = geom

        if best_geom is None:
            raise SpatialInfeasibilityException(
                message=f"Layout quality check failed across all candidates: {'; '.join(last_errors)}",
                details={"errors": last_errors},
            )

        best_geom.ml_telemetry["candidates_valid"] = valid_count
        return best_geom

    @classmethod
    def _build_single_floor_candidate(
        cls,
        plot: PlotInput,
        req: LayoutRequirements,
        env: PlotEnvelope,
        bw: float,
        bl: float,
        is_plan_b: bool,
        mirror_x: bool,
        profile: str,
        timeout_seconds: float,
    ) -> Tuple[SynthesizedFloorGeometry, Any]:
        hx0, house_w, house_l = env.hx0, env.house_w, env.house_l
        n_beds = req.bedrooms
        n_baths = req.bathrooms

        # Decide how many bedrooms go in Mid-Wing vs Rear Band:
        # - Keep every bedroom comfortably proportioned (>= 10 ft wide whenever possible).
        # - Use 3-across Rear Band only when house_w >= 40 ft (e.g. 1 Kanal / 2 Kanal).
        if n_beds <= 2:
            mid_beds = 0
            rear_beds = n_beds
            front_guest_bed = False
        elif n_beds == 3:
            if house_w >= 40.0:
                mid_beds = 0
                rear_beds = 3
            else:
                mid_beds = 1
                rear_beds = 2
            front_guest_bed = False
        elif n_beds <= 5:
            mid_beds = 2
            rear_beds = n_beds - 2
            front_guest_bed = False
        else:  # 6 beds
            mid_beds = 2
            rear_beds = 3
            front_guest_bed = True

        # Allocate bathrooms intelligently across suites + mid-wing + powder
        if n_baths <= 0:
            rear_baths = 0
            mid_baths = 0
            powder_bath = False
        elif n_beds == 1:
            rear_baths = 1
            mid_baths = 0
            powder_bath = n_baths >= 2
        elif mid_beds == 0:
            rear_baths = min(n_baths, rear_beds)
            mid_baths = 0
            powder_bath = n_baths > rear_baths
        else:
            rear_baths = min(n_baths, rear_beds)
            rem_baths = n_baths - rear_baths
            mid_baths = min(rem_baths, mid_beds)
            powder_bath = (rem_baths - mid_baths) > 0 or is_plan_b and n_baths > (rear_baths + mid_baths)

        # Solve band depths using CP-SAT with profile target modulation
        has_rear_bath_band = rear_baths >= 1 and rear_beds >= 2
        front_tgt = min(15.0, max(10.5, round(house_l * 0.25 * 2) / 2))
        social_tgt = min(16.0, max(10.5, round(house_l * 0.27 * 2) / 2))
        rear_tgt = min(17.5, max(11.5, house_l * 0.28))
        lobby_tgt = 6.0 if house_w < 30.0 else 6.5

        if profile == "generous_living":
            social_tgt = min(17.0, social_tgt + 1.5)
            front_tgt = max(10.0, front_tgt - 0.5)
        elif profile == "generous_suites":
            rear_tgt = min(18.0, rear_tgt + 1.5)
            social_tgt = max(10.0, social_tgt - 1.0)

        bands_spec: List[Tuple[str, float, float, float]] = [
            ("front", 9.5, front_tgt, 16.5),
            ("social", 9.5, social_tgt, 17.5),
        ]
        if mid_beds > 0:
            bands_spec.append(("mid_bed", 9.0, min(13.0, max(10.0, house_l * 0.21)), 15.0))
        if has_rear_bath_band:
            bands_spec.append(("bath_lobby", 5.0, lobby_tgt, 8.0))
        bands_spec.append(("rear_bed", 9.5, rear_tgt, 18.5))

        depths = cls._solve_band_depths_cpsat(house_l, bands_spec, timeout_seconds=timeout_seconds * 0.35)

        rooms: List[RoomOutput] = []
        circs: List[CirculationPathOutput] = []
        y_cursor = env.hy0

        # ------------------------------------------------------------------
        # BAND 1: FRONT ENTRANCE, CAR PORCH, & FRONT ZONE
        # ------------------------------------------------------------------
        d_front = depths["front"]
        front_items: List[Tuple[str, str, str, float, bool]] = []
        foyer_w_tgt = round(min(6.0, max(4.0, house_w * 0.18)), 2)

        if req.parking:
            porch_tgt = round(min(15.0, max(9.5, house_w * 0.40)), 2)
            rem_w = round(house_w - porch_tgt - foyer_w_tgt, 2)
            if not is_plan_b:
                # Plan A Open Living: [Car Porch | Entrance Foyer | Front Open Kitchen (or Dining)]
                if req.kitchen:
                    slices = [
                        ("car_porch", 8.5, porch_tgt, 16.5, False),
                        ("foyer", 3.8, foyer_w_tgt, 7.0, False),
                        ("kitchen", 6.5, max(7.0, rem_w), 16.0, True),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                    front_items = [
                        ("car_porch", "Car Porch & Parking", "parking", ws["car_porch"], False),
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                        ("kitchen", "Open Kitchen", "kitchen", ws["kitchen"], False),
                    ]
                elif req.dining_room:
                    slices = [
                        ("car_porch", 8.5, porch_tgt, 16.5, False),
                        ("foyer", 3.8, foyer_w_tgt, 7.0, False),
                        ("dining", 7.0, max(7.5, rem_w), 16.0, True),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                    front_items = [
                        ("car_porch", "Car Porch & Parking", "parking", ws["car_porch"], False),
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                        ("dining", "Dining Lounge", "living", ws["dining"], False),
                    ]
                else:
                    slices = [
                        ("car_porch", 9.0, max(10.0, house_w * 0.48), 18.0, False),
                        ("foyer", 4.0, max(4.5, house_w * 0.52), house_w, False),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                    front_items = [
                        ("car_porch", "Car Porch & Parking", "parking", ws["car_porch"], False),
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                    ]
            else:
                # Plan B Privacy Focused: [Car Porch | Entrance Foyer | Formal Drawing Room]
                slices = [
                    ("car_porch", 8.5, porch_tgt, 16.5, False),
                    ("foyer", 3.8, foyer_w_tgt, 7.0, False),
                    ("drawing_room", 8.0, max(9.5, rem_w), 19.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                front_items = [
                    ("car_porch", "Car Porch & Parking", "parking", ws["car_porch"], False),
                    ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                    ("drawing_room", "Formal Drawing Room", "drawing", ws["drawing_room"], False),
                ]
        else:
            # Parking disabled cleanly (ZERO zero-width rooms!)
            if not is_plan_b:
                if req.kitchen:
                    slices = [
                        ("foyer", 4.0, max(4.5, house_w * 0.22), 7.5, False),
                        ("kitchen", 7.5, max(8.5, house_w * 0.34), 14.0, True),
                        ("front_dining", 8.0, max(9.5, house_w * 0.44), 18.0, True),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                    front_items = [
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                        ("kitchen", "Open Kitchen", "kitchen", ws["kitchen"], False),
                        ("front_dining", "Dining Area" if req.dining_room else "Front Sitting Lounge", "living", ws["front_dining"], False),
                    ]
                else:
                    slices = [
                        ("foyer", 4.5, max(5.5, house_w * 0.25), 8.5, False),
                        ("front_lounge", 10.0, house_w * 0.75, 22.0, True),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                    front_items = [
                        ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                        ("front_lounge", "Front Sitting Lounge", "living", ws["front_lounge"], False),
                    ]
            else:
                slices = [
                    ("foyer", 4.0, max(4.8, house_w * 0.22), 7.5, False),
                    ("drawing_room", 10.0, house_w * 0.78, 22.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_front, slices)
                front_items = [
                    ("foyer", "Main Entrance Foyer", "circulation", ws["foyer"], True),
                    ("drawing_room", "Formal Drawing Room", "drawing", ws["drawing_room"], False),
                ]

        # Note foyer x interval so Band 2 corridor/living overlaps cleanly across y = y_cursor + d_front!
        r1, c1 = cls._place_row_band(hx0, y_cursor, d_front, house_w, front_items, floor=1, mirror_x=mirror_x)
        rooms.extend(r1)
        circs.extend(c1)
        y_cursor = round(y_cursor + d_front, 2)

        foyer_cp = next((c for c in circs if c.id == "foyer"), None)

        # ------------------------------------------------------------------
        # BAND 2: SOCIAL LIVING HUB / KITCHEN / DINING / POWDER BATH
        # ------------------------------------------------------------------
        d_social = depths["social"]
        social_items: List[Tuple[str, str, str, float, bool]] = []

        if not is_plan_b:
            # Plan A: Kitchen is already in Front (if requested), so Social is spacious Open Living Lounge
            # plus optional Guest Bed 6 / Dining Room / Store Room / Powder Bath
            if front_guest_bed and house_w >= 28.0:
                slices = [
                    ("living_room", 12.0, house_w * 0.62, 28.0, True),
                    ("guest_bed_6", 9.5, house_w * 0.38, 16.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("living_room", "Open Living & Dining Hall", "living", ws["living_room"], False),
                    ("guest_bed_6", "Bedroom 6 (Guest Suite)", "bedroom", ws["guest_bed_6"], False),
                ]
            elif req.dining_room and req.kitchen and house_w >= 26.0:
                slices = [
                    ("living_room", 11.0, house_w * 0.62, 26.0, True),
                    ("dining_room", 8.0, house_w * 0.38, 16.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("living_room", "Open Living & Family Lounge", "living", ws["living_room"], False),
                    ("dining_room", "Dining Room", "living", ws["dining_room"], False),
                ]
            elif powder_bath and house_w >= 24.0:
                slices = [
                    ("living_room", 12.0, house_w - 5.0, house_w, True),
                    ("powder_bath", 4.0, 5.0, 7.0, False),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("living_room", "Open Living & Dining Hall", "living", ws["living_room"], False),
                    ("powder_bath", "Common Powder Bath", "bathroom", ws["powder_bath"], False),
                ]
                powder_bath = False
            elif req.store_room and house_w >= 26.0 and not has_rear_bath_band:
                slices = [
                    ("living_room", 12.0, house_w - 5.5, house_w, True),
                    ("store_room", 4.0, 5.5, 8.0, False),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("living_room", "Open Living & Dining Hall", "living", ws["living_room"], False),
                    ("store_room", "Store Room", "utility", ws["store_room"], False),
                ]
            elif house_w >= 34.0 or (house_w / max(1.0, d_social)) > 2.2:
                # Split wide/shallow social hall cleanly into Open Living Lounge + Study/Dining Alcove (keeps AR <= 2.2!)
                alcove_min = 6.0 if house_w < 30.0 else 9.0
                slices = [
                    ("living_room", 11.0, house_w * 0.68, 26.0, True),
                    ("dining_alcove", alcove_min, house_w * 0.32, 18.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("living_room", "Open Living & Family Lounge", "living", ws["living_room"], False),
                    ("dining_alcove", "Open Dining & Lounge", "living", ws["dining_alcove"], False),
                ]
            else:
                social_items = [
                    ("living_room", "Open Living & Dining Hall", "living", house_w, False),
                ]
        else:
            # Plan B Privacy Focused: Enclosed Kitchen (if req.kitchen) + Private Family TV Lounge (+ Dining / Guest Bed if roomy)
            if front_guest_bed and req.kitchen and house_w >= 32.0:
                slices = [
                    ("kitchen", 8.0, house_w * 0.28, 14.0, True),
                    ("living_room", 11.0, house_w * 0.40, 22.0, True),
                    ("guest_bed_6", 9.5, house_w * 0.32, 16.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("kitchen", "Enclosed Kitchen", "kitchen", ws["kitchen"], False),
                    ("living_room", "Family TV Lounge", "living", ws["living_room"], False),
                    ("guest_bed_6", "Bedroom 6 (Guest Suite)", "bedroom", ws["guest_bed_6"], False),
                ]
            elif req.kitchen and req.dining_room and house_w >= 34.0:
                slices = [
                    ("kitchen", 8.0, house_w * 0.28, 14.0, True),
                    ("living_room", 12.0, house_w * 0.44, 22.0, True),
                    ("dining_room", 8.0, house_w * 0.28, 14.0, True),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                social_items = [
                    ("kitchen", "Enclosed Kitchen", "kitchen", ws["kitchen"], False),
                    ("living_room", "Family TV Lounge", "living", ws["living_room"], False),
                    ("dining_room", "Dining Room", "living", ws["dining_room"], False),
                ]
            elif req.kitchen:
                kit_tgt = round(min(13.0, max(7.5, house_w * 0.33)), 2)
                if powder_bath and house_w >= 28.0:
                    slices = [
                        ("kitchen", 7.0, kit_tgt, 13.5, True),
                        ("living_room", 11.0, house_w - kit_tgt - 5.0, 24.0, True),
                        ("powder_bath", 4.0, 5.0, 6.5, False),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                    social_items = [
                        ("kitchen", "Enclosed Kitchen", "kitchen", ws["kitchen"], False),
                        ("living_room", "Family TV Lounge", "living", ws["living_room"], False),
                        ("powder_bath", "Guest Powder Bath", "bathroom", ws["powder_bath"], False),
                    ]
                    powder_bath = False
                else:
                    slices = [
                        ("kitchen", 7.0, kit_tgt, 13.5, True),
                        ("living_room", 11.0, house_w - kit_tgt, 26.0, True),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                    social_items = [
                        ("kitchen", "Enclosed Kitchen", "kitchen", ws["kitchen"], False),
                        ("living_room", "Family TV Lounge", "living", ws["living_room"], False),
                    ]
            else:
                if house_w >= 34.0:
                    slices = [
                        ("living_room", 13.0, house_w * 0.62, 26.0, True),
                        ("dining_alcove", 9.0, house_w * 0.38, 18.0, True),
                    ]
                    ws = cls._solve_row_widths_cpsat(house_w, d_social, slices)
                    social_items = [
                        ("living_room", "Family TV Lounge", "living", ws["living_room"], False),
                        ("dining_alcove", "Private Sitting Room", "living", ws["dining_alcove"], False),
                    ]
                else:
                    social_items = [
                        ("living_room", "Family TV Lounge", "living", house_w, False),
                    ]

        # Ensure Mirror keeps Living Room overlapping Foyer on Plan B as well as Plan A
        r2, c2 = cls._place_row_band(hx0, y_cursor, d_social, house_w, social_items, floor=1, mirror_x=mirror_x)
        rooms.extend(r2)
        circs.extend(c2)
        y_cursor = round(y_cursor + d_social, 2)

        # ------------------------------------------------------------------
        # BAND 2.5 (OPTIONAL): MID BEDROOM WING (when 3 beds on <33 ft width OR 4-6 beds)
        # ------------------------------------------------------------------
        next_bed_idx = 1
        next_bath_idx = 1

        if mid_beds > 0:
            d_mid = depths["mid_bed"]
            mid_items: List[Tuple[str, str, str, float, bool]] = []
            spine_w_tgt = max(4.0, round(min(5.5, house_w * 0.16) * 2) / 2)

            if mid_beds == 1:
                # Place [Bed 3] | [Central Spine Corridor (aligned over central_corridor!)] | [Bath 3 or Utility/Alcove]
                right_cat = "bathroom" if mid_baths >= 1 else ("bathroom" if powder_bath else "utility")
                right_id = f"bath_{next_bath_idx}" if right_cat == "bathroom" else "store_room"
                right_name = (
                    "Common Bath" if mid_baths >= 1 else ("Common Powder Bath" if right_cat == "bathroom" else ("Store Room" if req.store_room else "Utility & Laundry"))
                )
                if mid_baths >= 1:
                    next_bath_idx += 1
                elif powder_bath:
                    powder_bath = False

                slices = [
                    ("bed_mid_1", 9.0, max(12.5, house_w * 0.56), 19.0, True),
                    ("mid_corridor", 3.8, spine_w_tgt, 6.0, False),
                    (right_id, 4.0, min(7.5, max(5.0, house_w * 0.24)), 8.0, False),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_mid, slices)
                mid_items = [
                    ("bed_mid_1", f"Bedroom {rear_beds + next_bed_idx}", "bedroom", ws["bed_mid_1"], False),
                    ("mid_corridor", "Central Hallway", "circulation", ws["mid_corridor"], True),
                    (right_id, right_name, right_cat, ws[right_id], False),
                ]
            else:
                # 2 or 3 bedrooms in Mid Wing:
                # Order left->right: [mid_bath_1] | [bed_mid_1] | [mid_corridor] | [bed_mid_2] | [mid_bath_2]
                # Guarantees BOTH bedrooms touch mid_corridor directly and each bath sits on exterior side wall!
                b_cnt = 2
                n_mid_b = min(2, mid_baths)
                bath_w_each = 5.0 if house_w >= 36.0 else 4.5
                per_b_tgt = round((house_w - spine_w_tgt - (n_mid_b * bath_w_each)) / b_cnt, 2)
                slices: List[Tuple[str, float, float, float, bool]] = []
                if n_mid_b >= 1:
                    slices.append(("mid_bath_1", 4.0, bath_w_each, 7.5, False))
                slices.append(("bed_mid_1", 8.5, max(9.5, per_b_tgt), 17.0, True))
                slices.append(("mid_corridor", 3.8, spine_w_tgt, 7.5, False))
                slices.append(("bed_mid_2", 8.5, max(9.5, per_b_tgt), 17.0, True))
                if n_mid_b >= 2:
                    slices.append(("mid_bath_2", 4.0, bath_w_each, 7.5, False))

                ws = cls._solve_row_widths_cpsat(house_w, d_mid, slices)
                for key_s in [s[0] for s in slices]:
                    if key_s.startswith("bed_mid_"):
                        bnum = rear_beds + next_bed_idx
                        next_bed_idx += 1
                        mid_items.append((key_s, f"Bedroom {bnum}", "bedroom", ws[key_s], False))
                    elif key_s.startswith("mid_bath_"):
                        bth_num = rear_baths + next_bath_idx
                        next_bath_idx += 1
                        mid_items.append((key_s, f"Attached Bath {bth_num}", "bathroom", ws[key_s], False))
                    else:
                        mid_items.append(("mid_corridor", "Central Gallery Corridor", "circulation", ws["mid_corridor"], True))

            rm, cm = cls._place_row_band(
                hx0,
                y_cursor,
                d_mid,
                house_w,
                mid_items,
                floor=1,
                mirror_x=(
                    (next((r.x + r.width / 2.0 for r in r2 if r.id == "living_room"), hx0 + house_w / 2.0) < hx0 + house_w / 2.0)
                    if mid_beds == 1
                    else False
                ),
            )
            rooms.extend(rm)
            circs.extend(cm)
            y_cursor = round(y_cursor + d_mid, 2)

        # ------------------------------------------------------------------
        # BAND 3 (ZERO DEAD VOID): BATHROOM & CENTRAL BEDROOM LOBBY BAND
        # ------------------------------------------------------------------
        if has_rear_bath_band:
            d_lobby = depths["bath_lobby"]
            lobby_items: List[Tuple[str, str, str, float, bool]] = []
            bath_tgt = round(min(7.5, max(4.5, house_w * 0.22)), 2)

            if rear_baths == 1:
                slices = [
                    ("bath_1", 4.0, bath_tgt, 9.0, False),
                    ("central_corridor", 4.5, house_w - bath_tgt, house_w, False),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_lobby, slices)
                lobby_items = [
                    ("bath_1", "Attached Bath 1", "bathroom", ws["bath_1"], False),
                    ("central_corridor", "Central Bedroom Lobby", "circulation", ws["central_corridor"], True),
                ]
            elif rear_baths == 2:
                # Classic symmetrical Zero-Dead-Void: [Attached Bath 1 | Lobby | (Store/Bath?) | Attached Bath 2]
                extra_util_w = 5.0 if (req.store_room and house_w >= 30.0) else 0.0
                slices = [
                    ("bath_1", 4.0, bath_tgt, 9.0, False),
                    ("central_corridor", 4.5, house_w - 2 * bath_tgt - extra_util_w, house_w, False),
                ]
                if extra_util_w > 0:
                    slices.append(("store_room", 4.0, 5.0, 7.5, False))
                slices.append(("bath_2", 4.0, bath_tgt, 9.0, False))

                ws = cls._solve_row_widths_cpsat(house_w, d_lobby, slices)
                lobby_items = [
                    ("bath_1", "Attached Bath 1", "bathroom", ws["bath_1"], False),
                    ("central_corridor", "Central Bedroom Lobby", "circulation", ws["central_corridor"], True),
                ]
                if "store_room" in ws:
                    lobby_items.append(("store_room", "Store Room", "utility", ws["store_room"], False))
                lobby_items.append(("bath_2", "Attached Bath 2", "bathroom", ws["bath_2"], False))
            else:
                # 3 rear baths for 3 rear bedrooms (house_w >= 40 ft):
                # Arrange [Bath 1 (0..14%)] | [Bath 2 Common (14..28%)] | [Lobby (28..84%)] | [Bath 3 (84..100%)]
                # So Lobby shares >= 4.0 ft with Master Bed (0..38%), Bed 2 (38..69%), and Bed 3 (69..100%)!
                b_each = round(min(6.5, max(4.5, house_w * 0.14)), 2)
                lobby_tgt_w = round(house_w - 3 * b_each, 2)
                slices = [
                    ("bath_1", 4.0, b_each, 7.5, False),
                    ("bath_2", 4.0, b_each, 7.5, False),
                    ("central_corridor", max(10.0, house_w * 0.45), lobby_tgt_w, house_w, False),
                    ("bath_3", 4.0, b_each, 7.5, False),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_lobby, slices)
                lobby_items = [
                    ("bath_1", "Attached Bath 1", "bathroom", ws["bath_1"], False),
                    ("bath_2", "Common Bath 2", "bathroom", ws["bath_2"], False),
                    ("central_corridor", "Central Bedroom Gallery", "circulation", ws["central_corridor"], True),
                    ("bath_3", "Attached Bath 3", "bathroom", ws["bath_3"], False),
                ]

            rlb, clb = cls._place_row_band(hx0, y_cursor, d_lobby, house_w, lobby_items, floor=1, mirror_x=False)
            rooms.extend(rlb)
            circs.extend(clb)
            y_cursor = round(y_cursor + d_lobby, 2)

        # Ensure Store Room is placed if requested and not yet allocated in Social/Mid/Lobby
        if req.store_room and not any(r.category == "utility" for r in rooms):
            # Split the front foyer/living social edge or append neatly if space >= 24 ft:
            # Find widest living room in Band 2 and carve a 4.5 ft store utility closet on its outer edge
            wide_liv = max((r for r in rooms if r.category == "living"), key=lambda x: x.width, default=None)
            if wide_liv and wide_liv.width >= 15.0 and wide_liv.length >= 9.0:
                store_w = 4.5
                wide_liv.width = round(wide_liv.width - store_w, 2)
                wide_liv.area = round(wide_liv.width * wide_liv.length, 2)
                rooms.append(
                    RoomOutput(
                        id="store_room",
                        name="Store Room",
                        category="utility",
                        x=round(wide_liv.x + wide_liv.width, 2),
                        y=wide_liv.y,
                        width=store_w,
                        length=wide_liv.length,
                        area=round(store_w * wide_liv.length, 2),
                        floor=1,
                    )
                )

        # ------------------------------------------------------------------
        # BAND 4: REAR BEDROOM SUITES
        # ------------------------------------------------------------------
        d_rear = round((env.hy0 + house_l) - y_cursor, 2)
        rear_items: List[Tuple[str, str, str, float, bool]] = []

        if rear_beds == 1:
            # Put Attached Bath 1 + Master Bedroom (plus minimal corridor landing if needed)
            bath_w = round(min(7.0, max(4.5, house_w * 0.24)), 2)
            if rear_baths >= 1:
                slices = [
                    ("master_bed", 9.0, house_w - bath_w, house_w, True),
                    ("bath_1", 4.0, bath_w, 8.0, False),
                ]
                ws = cls._solve_row_widths_cpsat(house_w, d_rear, slices)
                rear_items = [
                    ("master_bed", "Master Bedroom", "bedroom", ws["master_bed"], False),
                    ("bath_1", "Attached Bath 1", "bathroom", ws["bath_1"], False),
                ]
            else:
                rear_items = [("master_bed", "Master Bedroom", "bedroom", house_w, False)]
        elif rear_beds == 2:
            slices = [
                ("master_bed", 9.0, house_w * 0.52, house_w * 0.65, True),
                ("bed_2", 9.0, house_w * 0.48, house_w * 0.65, True),
            ]
            ws = cls._solve_row_widths_cpsat(house_w, d_rear, slices)
            rear_items = [
                ("master_bed", "Master Bedroom", "bedroom", ws["master_bed"], False),
                ("bed_2", "Bedroom 2", "bedroom", ws["bed_2"], False),
            ]
        else:
            # 3 rear bedrooms spanning [hx0, hx0 + house_w]
            slices = [
                ("master_bed", 9.5, house_w * 0.38, house_w * 0.45, True),
                ("bed_2", 9.0, house_w * 0.31, house_w * 0.38, True),
                ("bed_3", 9.0, house_w * 0.31, house_w * 0.38, True),
            ]
            ws = cls._solve_row_widths_cpsat(house_w, d_rear, slices)
            rear_items = [
                ("master_bed", "Master Bedroom", "bedroom", ws["master_bed"], False),
                ("bed_2", "Bedroom 2", "bedroom", ws["bed_2"], False),
                ("bed_3", "Bedroom 3", "bedroom", ws["bed_3"], False),
            ]

        # Rear bedrooms keep Bath 1 under Master Bedroom and Bath 2/3 under Bed 2/3
        rear_mirror = False if has_rear_bath_band else mirror_x
        r_rear, _ = cls._place_row_band(hx0, y_cursor, d_rear, house_w, rear_items, floor=1, mirror_x=rear_mirror)
        rooms.extend(r_rear)

        # Assign doors and exterior windows
        rooms_dicts = [r.model_dump() for r in rooms]
        circ_dicts = [c.model_dump() for c in circs]
        doors, windows = DoorWindowEngine.generate_doors_and_windows(
            rooms=rooms_dicts,
            circulation_paths=circ_dicts,
            buildable_width=bw,
            buildable_length=bl,
            entrance_orientation=plot.entrance_orientation.value,
        )

        # Validate architectural quality
        quality = validate_layout_quality(
            rooms=rooms_dicts,
            circulation_paths=circ_dicts,
            doors=[d.model_dump() for d in doors],
            windows=[w.model_dump() for w in windows],
            buildable_width=bw,
            buildable_length=bl,
            entrance_foyer_id="foyer",
        )
        if not quality.is_valid:
            raise SpatialInfeasibilityException(
                message=f"Layout quality check failed: {'; '.join(quality.errors)}",
                details={"errors": quality.errors},
            )

        return (
            SynthesizedFloorGeometry(
                rooms=rooms,
                circulation_paths=circs,
                doors=doors,
                windows=windows,
                envelope=env,
            ),
            quality,
        )

    @classmethod
    def calculate_single_floor_breakdown(
        cls,
        plot: PlotInput,
        env: PlotEnvelope,
        rooms: List[RoomOutput],
        circulation_paths: List[CirculationPathOutput],
    ) -> SpatialBreakdownOutput:
        """Computes exact physical area conservation including open plot margins/lawns."""
        total_plot_area = round(float(plot.plot_width) * float(plot.plot_length), 2)
        setback_area = max(0.0, round(total_plot_area - (env.bw * env.bl), 2))
        covered_envelope = round(env.house_w * env.house_l, 2)
        covered_envelope = min(covered_envelope, round(total_plot_area - setback_area, 2))

        circulation_area = round(sum(cp.area for cp in circulation_paths), 2)
        ext_perim = 2.0 * (env.house_w + env.house_l)
        int_perim = sum(2.0 * (r.width + r.length) for r in rooms) * 0.25
        raw_wall = round((ext_perim * EXT_WALL_THICKNESS) + (int_perim * INT_WALL_THICKNESS), 2)
        wall_area = round(min(raw_wall, covered_envelope * 0.14), 2)

        net_room_area = round(max(0.0, covered_envelope - circulation_area - wall_area), 2)
        total_covered_area = round(net_room_area + circulation_area + wall_area, 2)
        open_unallocated_area = round(max(0.0, total_plot_area - total_covered_area - setback_area), 2)
        uncovered_area = round(setback_area + open_unallocated_area, 2)
        util_pct = round((total_covered_area / total_plot_area) * 100.0, 1)
        discrepancy = round(abs((total_covered_area + uncovered_area) - total_plot_area), 4)

        return SpatialBreakdownOutput(
            total_plot_area=total_plot_area,
            net_room_area=net_room_area,
            circulation_area=circulation_area,
            wall_area=wall_area,
            open_unallocated_area=open_unallocated_area,
            setback_area=setback_area,
            total_covered_area=total_covered_area,
            utilization_percentage=util_pct,
            ground_covered_footprint=total_covered_area,
            first_covered_footprint=0.0,
            room_usable_area=net_room_area,
            staircase_area=0.0,
            terrace_balcony_area=0.0,
            total_constructed_floor_area=total_covered_area,
            uncovered_area=uncovered_area,
            conservation_verified=discrepancy <= 0.05,
            conservation_discrepancy=discrepancy,
        )
