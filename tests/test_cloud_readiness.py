"""Cloud readiness, non-blocking concurrency, and ML V2 fidelity regression tests."""
from concurrent.futures import ThreadPoolExecutor
import os
import joblib
from fastapi.testclient import TestClient

from backend.app.engine.dimension_estimator import DimensionEstimator
from backend.app.main import app
from backend.app.ml.model import ARTIFACTS_DIR, RoomRelationshipPredictor
from backend.app.schemas.layout import LayoutRequirements, PlanGenerateRequest
from backend.app.schemas.plot import OrientationEnum, PlotInput, PlotUnit
from backend.app.services.plan_service import PlanGenerationService

client = TestClient(app)


def test_health_exposes_ml_readiness():
    """GET /health must report loaded V2 ML status for cloud orchestrator probes."""
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["ml_loaded"] is True
    assert data["ml_version"] == "v2"


def test_concurrent_plan_generation_and_health_nonblocking():
    """Concurrent 1F/2F generations and health probes succeed safely via FastAPI threadpool."""
    payload_1f = {
        "plot": {
            "plot_length": 45.0,
            "plot_width": 25.0,
            "front_width": 25.0,
            "entrance_orientation": "South",
            "unit": "feet",
        },
        "requirements": {
            "bedrooms": 2,
            "bathrooms": 2,
            "floors": 1,
            "kitchen": True,
            "living_room": True,
            "parking": True,
        },
    }
    payload_2f = {
        "plot": {
            "plot_length": 65.0,
            "plot_width": 35.0,
            "front_width": 35.0,
            "entrance_orientation": "East",
            "unit": "feet",
        },
        "requirements": {
            "bedrooms": 3,
            "bathrooms": 3,
            "floors": 2,
            "kitchen": True,
            "living_room": True,
            "parking": True,
        },
    }

    def run_gen(payload):
        with TestClient(app) as local_client:
            return local_client.post("/api/v1/plans/generate", json=payload)

    def run_health():
        with TestClient(app) as local_client:
            return local_client.get("/health")

    with ThreadPoolExecutor(max_workers=6) as pool:
        gen_futures = [
            pool.submit(run_gen, payload_1f if i % 2 == 0 else payload_2f)
            for i in range(4)
        ]
        health_futures = [pool.submit(run_health) for _ in range(2)]

    for h_fut in health_futures:
        h_resp = h_fut.result()
        assert h_resp.status_code == 200
        assert h_resp.json()["status"] == "ok"

    for idx, g_fut in enumerate(gen_futures):
        g_resp = g_fut.result()
        assert g_resp.status_code == 200
        body = g_resp.json()
        assert body["status"] == "success"
        assert len(body["alternatives"]) == 2
        for alt in body["alternatives"]:
            assert "<svg" in alt["svg_floor_plan"]
            assert alt["generation_mode"] == "ml_hybrid"
        if idx % 2 == 1:
            assert body["alternatives"][0]["staircase_aligned"] is True


def test_single_worker_solver_mode(monkeypatch):
    """SOLVER_NUM_WORKERS=1 still solves valid 1F and 2F architectural layouts."""
    monkeypatch.setenv("SOLVER_NUM_WORKERS", "1")
    plot_1f = PlotInput(
        plot_width=25.0,
        plot_length=45.0,
        front_width=25.0,
        entrance_orientation=OrientationEnum.NORTH,
        unit=PlotUnit.FEET,
    )
    req_1f = LayoutRequirements(
        bedrooms=2, bathrooms=2, floors=1, kitchen=True, living_room=True, parking=True
    )
    res_1f = PlanGenerationService.generate_plan(PlanGenerateRequest(plot=plot_1f, requirements=req_1f))
    assert len(res_1f.alternatives) == 2
    assert res_1f.alternatives[0].generation_mode == "ml_hybrid"

    plot_2f = PlotInput(
        plot_width=35.0,
        plot_length=65.0,
        front_width=35.0,
        entrance_orientation=OrientationEnum.EAST,
        unit=PlotUnit.FEET,
    )
    req_2f = LayoutRequirements(
        bedrooms=3, bathrooms=3, floors=2, kitchen=True, living_room=True, parking=True
    )
    res_2f = PlanGenerationService.generate_plan(PlanGenerateRequest(plot=plot_2f, requirements=req_2f))
    assert len(res_2f.alternatives) == 2
    assert res_2f.alternatives[0].generation_mode == "ml_hybrid"
    assert res_2f.alternatives[0].staircase_aligned is True


def test_mmap_njobs1_preserves_exact_v2_predictions():
    """Memory-mapped single-thread V2 Random Forest inference matches standard un-mmapped predictions."""
    predictor = RoomRelationshipPredictor.get_instance()
    assert predictor.is_loaded
    assert predictor.model_version == "v2"

    plot = PlotInput(
        plot_width=25.0,
        plot_length=45.0,
        front_width=25.0,
        entrance_orientation=OrientationEnum.NORTH,
        unit=PlotUnit.FEET,
    )
    req = LayoutRequirements(
        bedrooms=2, bathrooms=2, floors=1, kitchen=True, living_room=True, parking=True
    )
    specs, _ = DimensionEstimator.estimate_rooms(plot, req)
    mmap_preds = predictor.predict_pair_relationship(plot, specs)

    orig_door, orig_adj = predictor.rf_door, predictor.rf_adj
    try:
        predictor.rf_door = joblib.load(os.path.join(ARTIFACTS_DIR, "rf_door_v2.joblib"))
        predictor.rf_adj = joblib.load(os.path.join(ARTIFACTS_DIR, "rf_adj_v2.joblib"))
        std_preds = predictor.predict_pair_relationship(plot, specs)
    finally:
        predictor.rf_door, predictor.rf_adj = orig_door, orig_adj

    assert len(mmap_preds) > 0
    max_door_diff = max(abs(mmap_preds[k]["door_prob"] - std_preds[k]["door_prob"]) for k in mmap_preds)
    max_adj_diff = max(abs(mmap_preds[k]["adj_prob"] - std_preds[k]["adj_prob"]) for k in mmap_preds)
    assert max_door_diff == 0.0
    assert max_adj_diff == 0.0
