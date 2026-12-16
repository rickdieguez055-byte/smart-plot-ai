# SmartPlot AI — Architectural Floor Plan Quality Upgrade Report

**Project:** Smart Plot (Project Number 22) — Phase 10 Floor Plan Quality & Rendering Upgrade  
**Repository:** `https://github.com/rickdieguez055-byte/smart-plot-ai.git` (`master`)  
**Scope:** Backend Spatial Solver, ML V2 + CP-SAT Integration, Door/Window Engine, Multi-Floor Coordination, and 2D Architectural SVG Renderer (Mobile binaries dynamically render backend SVGs via `flutter_svg`, preserving zero breaking mobile UI changes and leaving the separate AR module untouched).

---

## 1. Confirmed Root Causes in Baseline Floor Plans

Visual rasterization and programmatic audit (`scratch/before_audit/`) identified five systemic defects in the prior floor-plan pipeline:

1. **XML/SVG Entity Syntax Crash (`backend/app/renderer/svg_renderer.py`)**: Calling `.upper()` after `html.escape()` turned `&amp;` inside corridor names (e.g., `"Main Entrance Foyer & Verandah"`) into `&AMP;`, causing strict SVG/XML parsers to abort rendering on single-floor plans (`Entity 'AMP' not defined`).
2. **ML V2 & OR-Tools CP-SAT Bypassed in Production Solvers**: `HybridSpatialSolver` and `MultiFloorSpatialSolver` computed `ml_relationships` / `ml_priors` without passing them into CP-SAT layout optimization, while Plan B (`privacy_focused`) delegated verbatim to rule-based splits and Plan A/B First Floor layouts were identical.
3. **Dead Unallocated Voids & Bowling-Alley Proportions**:
   - Attached bathrooms (`6×6 ft`) left **3.2%–7.4%** dead unallocated floor rectangles beside rear bedrooms.
   - Fixed front/social depths forced leftover plot length into rear bedrooms (`17.5×29 ft` on 10 Marla, `16×58.5 ft` on 1 Kanal, `37.5×84 ft` = `3,150 ft²` on 2 Kanal) and oversized corridors (`63×14 ft`).
   - Disabling `parking=False` on `28×52 ft` produced a degenerate **`0.0×13.0 ft`** room (`AR = 130.0`).
   - Requested `dining_room`, `store_room`, `lawn`, and 4–6 bedroom requests were dropped or ignored.
4. **Door, Window & Multi-Floor Accessibility Defects (`door_window_engine.py`, `multifloor_solver.py`)**:
   - Exterior windows were placed directly on open **Car Porches** (`2` windows per plan with parking).
   - No collision guard prevented doors and windows from overlapping on shared walls.
   - Ground-floor staircase doors could open into `gf_powder_bath`, while upper-floor `Study` / `Terrace` zones lacked explicit lounge/corridor connections.
5. **Broken Orientation & Door-Swing Graphics**:
   - `North`, `East`, and `West` orientations ignored road position visually (hardcoding `"MAIN ACCESS ROAD"` at bottom with a fixed upward North arrow).
   - Vertical walls rendered doors floating diagonally at 45° rather than true 90° architectural arcs swinging into rooms.

---

## 2. Architectural & Engineering Improvements Implemented

1. **Joint Random Forest V2 + OR-Tools CP-SAT Engine (`backend/app/engine/architectural_layout_engine.py`)**:
   - Pre-warmed singleton `RoomRelationshipPredictor` (V2 `adj_model.joblib` + `door_model.joblib`) feeds category-pair adjacency weights into deterministic CP-SAT `CpModel` optimization (`SCALE=2` / `0.5 ft` precision).
   - CP-SAT jointly selects optimal thermal/solar handedness (`mirror_x` buffering bedrooms from West afternoon sun), exact zero-gap band depths, and exact room widths under aspect-ratio constraints.
   - **Zero-Dead-Void Bathroom + Lobby Zoning**: Arranges `[Attached Bath 1 | Central Bedroom Lobby | Attached Bath 2]` inline across 100% of buildable house width (`0.0%` dead void).
   - **Explicit Configurable Plot-Tier Envelope Assumptions (Pakistan Context)**:
     - Distinguishes conceptual residential planning defaults (mutable in `compute_house_envelope`) from statutory municipal bylaws (CDA/LDA/DHA verification required before construction).
     - **Compact Tier** (e.g., 5 Marla `25×45`/`25×50`, Custom `28×52`, 7 Marla `30×55`): utilizes compact footprint edge-to-edge (with optional 6 ft rear garden when `lawn=True`).
     - **Medium Tier** (10 Marla `35×65`): caps built house depth cleanly (`~48–56 ft`), converting surplus depth into explicit **Open Lawn / Rear Garden**.
     - **Large Villa Tier** (1 Kanal `50×90`, 2 Kanal `75×120`): adds open side setback passages (`5–8 ft`) and generous landscaped rear garden (`~28–54 ft`), capping kitchen/bedroom widths to balanced proportions and splitting 4–6 bedroom wings cleanly without bowling alleys.
   - Supports Plan A (**Open Living Concept**) vs Plan B (**Privacy Focused** with segregated `Formal Drawing Room`, enclosed kitchen, TV lounge, and distinct upper-floor zoning).
2. **Pre-Return Quality Validation Gate (`backend/app/engine/architectural_rules.py::validate_layout_quality`)**:
   - Rejects any plan with room/corridor overlaps (`> 0.05 ft²`), boundary protrusions, degenerate dimensions, habitable aspect ratio `> 2.6`, porch windows (`> 0`), door-window collisions, privacy violations, or unreachable rooms.
3. **Geometric Door & Window Engine (`backend/app/engine/door_window_engine.py`)**:
   - Outward exposure probes place exterior windows only on truly exposed exterior walls (`parking`, `terrace`, `lawn` excluded -> **0 porch windows**).
   - Matched attached-bath pairing connects each en-suite bath to its shared-wall bedroom.
   - Interval subtraction guarantees doors and windows never collide on shared walls.
4. **Professional 2D Architectural SVG Renderer (`backend/app/renderer/svg_renderer.py`)**:
   - Fixes XML escaping (`html.escape` applied *after* `.upper()`) — 100% valid XML (`ET.fromstring`) and `flutter_svg` 2.x compatible.
   - True rigid compass rotation aligns the plot to **North UP**, placing `"MAIN ACCESS ROAD / ENTRANCE"` physically on the Top (`North`), Bottom (`South`), Right (`East`), or Left (`West`) edge with properly rotated compass needle.
   - Heavy 9" exterior masonry envelope walls vs 4.5" partitions, true 90° inward-swinging circular door arcs across all 4 wall directions, door-free kitchen counters, dog-leg stair treads with legible `UP ↑` / `DN ↓` badges, adaptive wrapped typography, outer dimension chains, graphic scale bar, and mandatory SP-AI-10 preliminary notice.

---

## 3. Before vs. After Quantitative Benchmark & 7-Axis Quality Scores

All cases use explicit plot dimensions (no implicit fixed Marla-to-sq-ft assumptions):

| Test Scenario (Explicit Plot) | Metric | BEFORE Baseline | AFTER Upgrade (`7-Axis Score / Cands`) |
| :--- | :--- | :---: | :---: |
| **5 Marla** (`25×45 ft`, 1F, South) | XML Valid / Overlaps / Dead Void / Porch Wins / Quality | Invalid XML (`&AMP;`), `0` ov, `3.7%–7.4%` void, **2** porch wins | **Plan A: `100.0/100` (`4` cands), Plan B: `99.8/100` (`4` cands)**; Valid XML, **`0.0%`** void, **`0`** porch wins |
| **5 Marla** (`25×50 ft`, 2F, North) | Stair Alignment / Void / F2 Divergence / Quality | Stair aligned (`gf_powder` door bug), `4%–6%` void, F2 A==B | **Plan A: `99.5/100` (`2` cands), Plan B: `97.2/100` (`2` cands)**; Aligned, **`0.0%`** void, distinct A & B |
| **7 Marla** (`30×55 ft`, 1F, North, 3B/3B + Dining) | Dining Honored / Dead Void / Porch Wins / Quality | Dining dropped, `3.3%–6.2%` void, **2** porch wins | **Plan A: `99.0/100`, Plan B: `98.7/100`** (`4` cands each); All rooms placed, **`0.0%`** void, **Top road** |
| **10 Marla** (`35×65 ft`, 1F, South, 3B/3B + Dining) | Void / Proportions / Rear Lawn / Quality | Giant bedrooms, `4%–6%` void | **Plan A: `98.1/100`, Plan B: `96.9/100`** (`4` cands each); `35×13.5` rear lawn, **`0.0%`** void |
| **10 Marla** (`35×65 ft`, 2F, East, 4B/4B) | Dead Void / F2 Plan Divergence / Rear Lawns / Quality | `6.1%–6.6%` void, F2 Plan A == B, `29 ft` beds, **2** porch wins | **Plan A: `98.9/100`, Plan B: `97.8/100`**; Distinct A & B on GF+F1, `35×17` rear lawn, **Right (East) road** |
| **1 Kanal** (`50×90 ft`, 1F, West, 4B/4B + Dining + Store + Lawn) | Beds Placed / Max Habitable AR / Void / Quality | Dropped Bed 4, **`3.66`** (`16×58.5 ft`), `3.2%–4.6%` void, **2** porch wins | **Plan A: `95.7/100`, Plan B: `94.4/100`** (`4` cands); **All 4 Beds/4 Baths/Dining/Store/Lawn**, **`0.0%`** void |
| **1 Kanal** (`50×90 ft`, 2F, South, 5B/5B + Dining + Lawn) | Proportions / Stair Alignment / Setbacks / Quality | Oversized rooms, no side setbacks | **Plan A: `95.2/100`, Plan B: `95.2/100`**; `5 ft` side setbacks, `50×34 ft` rear garden, distinct GF+F1 |
| **2 Kanal** (`75×120 ft`, 2F, North, 5B/5B + Dining + Store + Lawn) | Max Habitable AR / Dead Void / Side Setbacks / Quality | **`5.96`** (`68.5×11.5 ft`), `4.5%` void, `37.5×84 ft` bed (`3,150 ft²`) | **Plan A: `96.0/100`, Plan B: `95.0/100`**; `8 ft` side setbacks & `75×54 ft` rear garden, **`0.0%`** void |
| **Custom** (`28×52 ft`, 1F, East, `parking=False`, Store) | Degenerate Zero-Width Room / Store Room / Quality | **`room_2` = `0.0×13.0 ft`** (`AR 130.0`), `6.0%` void, Invalid XML | **Plan A: `100.0/100`, Plan B: `96.5/100`**; No degenerate rooms, Store placed, **`0.0%`** void |

*(Weighted 7-axis scorer: Proportions `20%`, Space Efficiency `15%`, Accessibility `15%`, Privacy `15%`, Daylight `15%`, Ventilation `10%`, Circulation `10%`; exposed in API response `metadata.quality_score` and per-alternative `quality_score`. All `BEFORE_*` and `AFTER_*` comparison PNGs are archived in the session artifact directory `quality_comparison/`.)*

---

## 4. Automated Test & Verification Summary

- **Python Backend (`python -m pytest tests/ -v`)**: **112 passed, 1 skipped** (`test_e2e` requires running local gateway; `0` failures), including 18 new matrix (`25×45`, `25×50`, `35×65`, `50×90` in 1F & 2F plus `7M`/`2K`/Custom), orientation, 6-bed, edit round-trip, quality-score & infeasibility checks in [`tests/test_architectural_quality.py`](file:///C:/Users/Mueed/Desktop/smart%20plot_ai/tests/test_architectural_quality.py).
- **Node.js API Gateway (`node tests/test_gateway.js` vs local `:8000` FastAPI)**: **10/10 passed** (FastAPI Working Set RAM measured at **`311.2 MB`**, `ml_loaded: true`, `ml_version: v2`; multi-floor gateway generation latency `401 ms`).
- **Flutter Analysis & Tests**: `flutter analyze` **0 issues**; `flutter test` **34/34 passed**, including `svg_render_compatibility_test.dart` verifying `flutter_svg` 2.x renders the upgraded SVGs and furniture symbols without exceptions.
- **Total Verified Local Checks**: **156 passed, 0 failed**.

---

## 5. Conceptual Planning & Bylaw Disclaimer

All floor plans remain **preliminary AI-assisted conceptual architectural designs** based on configurable residential planning assumptions (zoning depths, setbacks, staircase Blondel parameters `2R + T = 25.0 in`, and furniture clearances). They **do not constitute construction-ready structural or municipal-certified blueprints** and require formal review by a licensed architect, structural engineer, and local building authority (CDA, LDA, DHA, KDA, or applicable municipality) prior to construction.
