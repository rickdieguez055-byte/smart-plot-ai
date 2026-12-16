"""Hybrid Machine Learning + CP-SAT Constraint Optimization Spatial Solver.

Architecture:
  User Requirements
  -> Trained Random Forest V2 Predictor (RoomRelationshipPredictor)
  -> Category Adjacency & Door Connection Probabilities
  -> ArchitecturalLayoutEngine (OR-Tools CP-SAT + Zero-Dead-Void Zoning)
  -> Architectural Quality Gate (No Overlap, Aspect Ratio, Reachability, Door/Window Safety)
  -> SVG Architectural Renderer
"""
import logging
from typing import List

from backend.app.core.errors import SpatialInfeasibilityException
from backend.app.engine.architectural_layout_engine import ArchitecturalLayoutEngine
from backend.app.engine.dimension_estimator import DimensionEstimator
from backend.app.engine.spatial_solver import SpatialLayoutSolver
from backend.app.schemas.layout import LayoutRequirements
from backend.app.schemas.plot import PlotInput
from backend.app.schemas.response import PlanAlternative

logger = logging.getLogger("smartplot.ml.hybrid_solver")


class HybridSpatialSolver:
    """Combines trained Random Forest V2 priors with OR-Tools CP-SAT architectural optimization."""

    model_version = "v2"

    @classmethod
    def solve_alternatives(
        cls,
        plot: PlotInput,
        req: LayoutRequirements,
        timeout_seconds: float = 5.0,
    ) -> List[PlanAlternative]:
        """Generates Plan A (ML-Optimized Open Living) and Plan B (ML-Optimized Privacy Focused)."""
        rooms_specs, _ = DimensionEstimator.estimate_rooms(plot, req)

        alternatives: List[PlanAlternative] = []
        plan_specs = [
            (
                "open_living",
                "Plan A: ML-Optimized Open Living Concept",
                (
                    "ML-guided open-concept layout featuring direct kitchen-to-living sightlines, "
                    "zero dead-void rear suite zoning, exterior-only fenestration, and CP-SAT proportioned rooms."
                ),
            ),
            (
                "privacy_focused",
                "Plan B: ML-Optimized Privacy Focused",
                (
                    "Privacy-zoned layout with an acoustically separated Formal Drawing Room at the entrance, "
                    "enclosed kitchen, family TV lounge, and private rear sleeping quarters."
                ),
            ),
        ]

        try:
            for layout_type, title, base_desc in plan_specs:
                geom = ArchitecturalLayoutEngine.synthesize_single_floor(
                    plot=plot,
                    req=req,
                    specs=rooms_specs,
                    layout_type=layout_type,
                    timeout_seconds=timeout_seconds,
                )
                breakdown = ArchitecturalLayoutEngine.calculate_single_floor_breakdown(
                    plot=plot,
                    env=geom.envelope,
                    rooms=geom.rooms,
                    circulation_paths=geom.circulation_paths,
                )
                lk_score = geom.ml_telemetry.get("living_kitchen_affinity", 0.72)
                bb_score = geom.ml_telemetry.get("bedroom_bath_affinity", 0.80)
                q_score = geom.ml_telemetry.get("quality_score")
                cand_eval = int(geom.ml_telemetry.get("candidates_evaluated", 1))
                q_ovr = q_score.get("overall_score", 0.0) if isinstance(q_score, dict) else 0.0
                full_desc = (
                    f"{base_desc} (ML V2 Affinity L-K={lk_score:.2f}, Bed-Bath={bb_score:.2f}; "
                    f"Quality={q_ovr:.1f}/100 across {cand_eval} candidates; "
                    f"Footprint {geom.ml_telemetry.get('house_envelope', '')})."
                )

                alternatives.append(
                    PlanAlternative(
                        layout_type=layout_type,
                        title=title,
                        description=full_desc,
                        rooms=geom.rooms,
                        circulation_paths=geom.circulation_paths,
                        doors=geom.doors,
                        windows=geom.windows,
                        spatial_breakdown=breakdown,
                        svg_floor_plan="",
                        is_feasible=True,
                        connectivity_verified=True,
                        generation_mode="ml_hybrid",
                        fallback_reason=None,
                        quality_score=q_score,
                        candidates_evaluated=cand_eval,
                    )
                )

            return alternatives
        except SpatialInfeasibilityException:
            raise
        except Exception as exc:
            reason = f"Hybrid ML solver fallback triggered: {exc}"
            logger.warning(reason)
            fallback_plans = SpatialLayoutSolver.solve_alternatives(
                plot=plot, req=req, timeout_seconds=timeout_seconds
            )
            for p in fallback_plans:
                p.generation_mode = "baseline_fallback"
                p.fallback_reason = reason
            return fallback_plans
