"""Architectural Standards, Wall Thicknesses, Door/Window Sizing, and Connectivity Verification."""
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

# Physical wall thickness standards in feet
EXT_WALL_THICKNESS = 0.75   # 9 inches (exterior brick/masonry wall)
INT_WALL_THICKNESS = 0.375  # 4.5 inches (interior partition brick wall)
MIN_CORRIDOR_WIDTH = 3.5    # 42 inches (standard minimum residential hallway)

# Door width standards in feet
MAIN_DOOR_WIDTH = 3.5       # 42 inches
BED_DOOR_WIDTH = 3.0        # 36 inches
BATH_DOOR_WIDTH = 2.5       # 30 inches
KITCHEN_DOOR_WIDTH = 3.0    # 36 inches

# Window width standards in feet
LIVING_WINDOW_WIDTH = 5.0
BED_WINDOW_WIDTH = 4.0
KITCHEN_WINDOW_WIDTH = 3.5
BATH_WINDOW_WIDTH = 2.0


@dataclass
class ConnectivityGraphResult:
    is_valid: bool
    reachable_rooms: Set[str]
    unreachable_rooms: Set[str]
    privacy_violations: List[str]
    error_message: Optional[str] = None


@dataclass
class LayoutQualityResult:
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    overlap_pairs: List[Tuple[str, str, float]] = field(default_factory=list)
    oob_rooms: List[str] = field(default_factory=list)
    bad_aspect_ratios: List[Tuple[str, float]] = field(default_factory=list)
    dead_void_pct: float = 0.0
    door_window_collisions: List[Tuple[str, str]] = field(default_factory=list)
    porch_window_count: int = 0


def verify_floor_plan_reachability(
    rooms: List[Dict],
    circulation_paths: List[Dict],
    doors: List[Dict],
    entrance_foyer_id: str = "foyer",
) -> ConnectivityGraphResult:
    """
    Verifies that every habitable room and bathroom is reachable from the entrance
    through valid circulation paths without passing through private rooms (unless reaching
    an attached en-suite bath).

    Graph Nodes:
      - Circulation paths / Foyers (public circulation)
      - Rooms
    Graph Edges:
      - Doors connecting (from_room, to_room)
    """
    # Build adjacency list
    adj: Dict[str, List[Tuple[str, str]]] = {}  # node -> [(neighbor, door_id)]

    all_nodes = set()
    for cp in circulation_paths:
        cid = cp["id"]
        adj[cid] = []
        all_nodes.add(cid)

    private_rooms: Set[str] = set()
    attached_baths: Dict[str, str] = {}  # bath_id -> parent_bedroom_id

    for r in rooms:
        rid = r["id"]
        adj[rid] = []
        all_nodes.add(rid)
        if r.get("category") == "bedroom":
            private_rooms.add(rid)
        elif r.get("category") == "bathroom" and "attached" in r.get("name", "").lower():
            # Will associate with parent bedroom via door
            pass

    for d in doors:
        u = d["from_room"]
        v = d["to_room"]
        if u not in adj:
            adj[u] = []
        if v not in adj:
            adj[v] = []
        adj[u].append((v, d["id"]))
        adj[v].append((u, d["id"]))

        # Check if this door connects a bedroom to an attached bath
        u_room = next((r for r in rooms if r["id"] == u), None)
        v_room = next((r for r in rooms if r["id"] == v), None)
        if u_room and v_room:
            if u_room.get("category") == "bedroom" and (v_room.get("category") == "bathroom" or "attached" in v_room.get("name", "").lower()):
                attached_baths[v] = u
            elif v_room.get("category") == "bedroom" and (u_room.get("category") == "bathroom" or "attached" in u_room.get("name", "").lower()):
                attached_baths[u] = v

    # Perform BFS from entrance_foyer_id or any circulation path
    start_node = entrance_foyer_id if entrance_foyer_id in adj else (
        circulation_paths[0]["id"] if circulation_paths else None
    )

    if not start_node:
        return ConnectivityGraphResult(
            is_valid=False,
            reachable_rooms=set(),
            unreachable_rooms={r["id"] for r in rooms},
            privacy_violations=[],
            error_message="No entrance foyer or circulation path defined.",
        )

    # Queue stores: (current_node, path_nodes_visited)
    queue = deque([(start_node, [start_node])])
    visited_nodes: Set[str] = {start_node}
    privacy_violations: List[str] = []

    while queue:
        curr, path = queue.popleft()

        for neighbor, door_id in adj.get(curr, []):
            if neighbor not in visited_nodes:
                # Privacy check: If we are traversing through a private bedroom
                # to reach anything other than its own attached bath, record violation!
                if curr in private_rooms:
                    if neighbor != attached_baths.get(neighbor) and attached_baths.get(neighbor) != curr:
                        # Traversing through bedroom to reach a non-attached room
                        privacy_violations.append(
                            f"Room '{neighbor}' is accessed by walking through private bedroom '{curr}'."
                        )

                visited_nodes.add(neighbor)
                queue.append((neighbor, path + [neighbor]))

    required_rooms = {r["id"] for r in rooms}
    reachable_rooms = visited_nodes.intersection(required_rooms)
    unreachable_rooms = required_rooms - reachable_rooms

    is_valid = (len(unreachable_rooms) == 0) and (len(privacy_violations) == 0)
    err = None
    if unreachable_rooms:
        err = f"Unreachable rooms without valid door/corridor connection: {unreachable_rooms}"
    elif privacy_violations:
        err = f"Privacy violations: {'; '.join(privacy_violations)}"

    return ConnectivityGraphResult(
        is_valid=is_valid,
        reachable_rooms=reachable_rooms,
        unreachable_rooms=unreachable_rooms,
        privacy_violations=privacy_violations,
        error_message=err,
    )


@dataclass
class ArchitecturalQualityScore:
    overall_score: float
    proportions: float
    space_efficiency: float
    accessibility: float
    privacy: float
    daylight: float
    ventilation: float
    circulation: float
    ml_affinity_score: float = 0.0
    passed_hard_gate: bool = True

    def to_dict(self) -> Dict[str, float | bool]:
        return {
            "overall_score": self.overall_score,
            "proportions": self.proportions,
            "space_efficiency": self.space_efficiency,
            "accessibility": self.accessibility,
            "privacy": self.privacy,
            "daylight": self.daylight,
            "ventilation": self.ventilation,
            "circulation": self.circulation,
            "ml_affinity_score": self.ml_affinity_score,
            "passed_hard_gate": self.passed_hard_gate,
        }


def score_floor_plan_quality(
    rooms: List[Dict],
    circulation_paths: List[Dict],
    doors: List[Dict],
    windows: List[Dict],
    quality_result: LayoutQualityResult,
    ml_affinity_score: float = 0.78,
) -> ArchitecturalQualityScore:
    """Computes a weighted 0-100 architectural quality score across 7 spatial criteria."""
    if not rooms or not quality_result.is_valid:
        return ArchitecturalQualityScore(
            overall_score=0.0,
            proportions=0.0,
            space_efficiency=0.0,
            accessibility=0.0,
            privacy=0.0,
            daylight=0.0,
            ventilation=0.0,
            circulation=0.0,
            ml_affinity_score=round(ml_affinity_score * 100.0, 1),
            passed_hard_gate=False,
        )

    # 1. Proportions (20%): ideal habitable aspect ratios <= 1.7, strong up to 2.2
    habitable_cats = {"bedroom", "living", "drawing", "dining", "kitchen"}
    ar_scores: List[float] = []
    for r in rooms:
        w, l = float(r["width"]), float(r["length"])
        if w > 0.1 and l > 0.1 and str(r.get("category", "")).lower() in habitable_cats:
            ar = max(w / l, l / w)
            if ar <= 1.65:
                ar_scores.append(100.0)
            elif ar <= 2.3:
                ar_scores.append(max(65.0, 100.0 - (ar - 1.65) * 45.0))
            else:
                ar_scores.append(max(30.0, 65.0 - (ar - 2.3) * 40.0))
    proportions = round(sum(ar_scores) / len(ar_scores), 1) if ar_scores else 85.0

    # 2. Space Efficiency (15%): dead void = 0 -> 100
    space_efficiency = round(max(0.0, min(100.0, 100.0 - (quality_result.dead_void_pct * 12.0))), 1)

    # 3. Accessibility (15%): corridor min dim >= 3.5 ft + door connectivity
    narrow_corrs = sum(
        1 for cp in circulation_paths if min(float(cp["width"]), float(cp["length"])) < MIN_CORRIDOR_WIDTH - 0.1
    )
    accessibility = round(max(40.0, 100.0 - (narrow_corrs * 20.0)), 1)

    # 4. Privacy (15%): private bedrooms placed cleanly behind public social zone & zero pass-throughs
    front_ys = [float(r["y"]) for r in rooms if str(r.get("category", "")).lower() in {"parking", "drawing", "living"}]
    bed_ys = [float(r["y"]) for r in rooms if str(r.get("category", "")).lower() == "bedroom"]
    stratified = (min(bed_ys) >= min(front_ys)) if (front_ys and bed_ys) else True
    # Reward attached baths connected directly to bedrooms
    bath_ids = {r["id"] for r in rooms if str(r.get("category", "")).lower() == "bathroom"}
    bed_ids = {r["id"] for r in rooms if str(r.get("category", "")).lower() == "bedroom"}
    attached_ok = sum(
        1 for d in doors
        if (d["from_room"] in bed_ids and d["to_room"] in bath_ids)
        or (d["to_room"] in bed_ids and d["from_room"] in bath_ids)
    )
    privacy_base = 92.0 if stratified else 76.0
    if bath_ids and attached_ok > 0:
        privacy_base = min(100.0, privacy_base + min(8.0, attached_ok * 4.0))
    privacy = round(privacy_base, 1)

    # 5. Daylight (15%): ratio of habitable rooms with exterior windows
    hab_rooms = [r for r in rooms if str(r.get("category", "")).lower() in habitable_cats]
    win_room_ids = {w["room_id"] for w in windows}
    lit_count = sum(1 for r in hab_rooms if r["id"] in win_room_ids)
    daylight = round((lit_count / len(hab_rooms)) * 100.0, 1) if hab_rooms else 100.0

    # 6. Ventilation (10%): multi-facade window spread + kitchen/bath exhaust
    facades = {str(w.get("wall", "")).lower() for w in windows}
    bath_kit = [r for r in rooms if str(r.get("category", "")).lower() in {"kitchen", "bathroom"}]
    vented_service = sum(1 for r in bath_kit if r["id"] in win_room_ids)
    facade_pts = min(60.0, len(facades) * 20.0)
    service_pts = ((vented_service / len(bath_kit)) * 40.0) if bath_kit else 40.0
    ventilation = round(min(100.0, facade_pts + service_pts), 1)

    # 7. Circulation efficiency (10%): corridor area vs total occupied area
    room_area = sum(float(r["width"]) * float(r["length"]) for r in rooms)
    circ_area = sum(float(cp["width"]) * float(cp["length"]) for cp in circulation_paths)
    total_occ = max(1.0, room_area + circ_area)
    circ_pct = (circ_area / total_occ) * 100.0
    if 7.0 <= circ_pct <= 22.0:
        circulation = 100.0
    elif circ_pct < 7.0:
        circulation = round(max(70.0, 100.0 - (7.0 - circ_pct) * 5.0), 1)
    else:
        circulation = round(max(55.0, 100.0 - (circ_pct - 22.0) * 2.5), 1)

    overall = round(
        0.20 * proportions
        + 0.15 * space_efficiency
        + 0.15 * accessibility
        + 0.15 * privacy
        + 0.15 * daylight
        + 0.10 * ventilation
        + 0.10 * circulation,
        1,
    )

    return ArchitecturalQualityScore(
        overall_score=overall,
        proportions=proportions,
        space_efficiency=space_efficiency,
        accessibility=accessibility,
        privacy=privacy,
        daylight=daylight,
        ventilation=ventilation,
        circulation=circulation,
        ml_affinity_score=round(ml_affinity_score * 100.0, 1),
        passed_hard_gate=True,
    )


def validate_layout_quality(
    rooms: List[Dict],
    circulation_paths: List[Dict],
    doors: List[Dict],
    windows: List[Dict],
    buildable_width: float,
    buildable_length: float,
    entrance_foyer_id: str = "foyer",
    max_habitable_aspect_ratio: float = 2.6,
    max_dead_void_pct: float = 3.0,
) -> LayoutQualityResult:
    """Comprehensive pre-return architectural and geometric quality gate."""
    errors: List[str] = []
    warnings: List[str] = []
    overlap_pairs: List[Tuple[str, str, float]] = []
    oob_rooms: List[str] = []
    bad_aspect_ratios: List[Tuple[str, float]] = []
    dw_collisions: List[Tuple[str, str]] = []

    if not rooms:
        return LayoutQualityResult(is_valid=False, errors=["Layout contains no rooms."])

    # 1. Bounds & minimum dimension checks
    all_spaces = list(rooms) + list(circulation_paths)
    for r in all_spaces:
        rid = r["id"]
        x, y, w, l = float(r["x"]), float(r["y"]), float(r["width"]), float(r["length"])
        if w <= 0.1 or l <= 0.1:
            errors.append(f"Degenerate zero/tiny dimension in '{rid}': {w:.2f}x{l:.2f} ft.")
        if x < -0.05 or y < -0.05 or (x + w) > (buildable_width + 0.05) or (y + l) > (buildable_length + 0.05):
            oob_rooms.append(rid)
            errors.append(
                f"Space '{rid}' [{x:.2f},{y:.2f} -> {x+w:.2f},{y+l:.2f}] exceeds buildable "
                f"bounds {buildable_width:.2f}x{buildable_length:.2f}."
            )

    # 2. Habitable aspect ratio & minimum size check
    habitable_cats = {"bedroom", "living", "drawing", "dining", "kitchen"}
    for r in rooms:
        cat = str(r.get("category", "")).lower()
        w, l = float(r["width"]), float(r["length"])
        if w > 0.1 and l > 0.1 and cat in habitable_cats:
            ar = max(w / l, l / w)
            if ar > max_habitable_aspect_ratio:
                bad_aspect_ratios.append((r["id"], round(ar, 2)))
                errors.append(f"Room '{r['id']}' has elongated aspect ratio {ar:.2f} ({w:.1f}x{l:.1f} ft).")

    # 3. Pairwise 2D overlap check across ALL spaces (rooms + corridors)
    for i in range(len(all_spaces)):
        r1 = all_spaces[i]
        x1, y1, w1, l1 = float(r1["x"]), float(r1["y"]), float(r1["width"]), float(r1["length"])
        for j in range(i + 1, len(all_spaces)):
            r2 = all_spaces[j]
            x2, y2, w2, l2 = float(r2["x"]), float(r2["y"]), float(r2["width"]), float(r2["length"])
            ox = max(0.0, min(x1 + w1, x2 + w2) - max(x1, x2))
            oy = max(0.0, min(y1 + l1, y2 + l2) - max(y1, y2))
            ov = ox * oy
            if ov > 0.05:
                overlap_pairs.append((r1["id"], r2["id"], round(ov, 2)))
                errors.append(f"Spatial overlap between '{r1['id']}' and '{r2['id']}' ({ov:.2f} sq ft).")

    # 4. Dead unallocated void inside the covered built envelope box
    # Note: Open spaces outside the house bounding box represent front/rear/side lawns or setbacks.
    min_hx = min(float(s["x"]) for s in all_spaces)
    min_hy = min(float(s["y"]) for s in all_spaces)
    max_hx = max(float(s["x"]) + float(s["width"]) for s in all_spaces)
    max_hy = max(float(s["y"]) + float(s["length"]) for s in all_spaces)
    house_box_area = max(1.0, (max_hx - min_hx) * (max_hy - min_hy))
    occupied_sum = sum(float(s["width"]) * float(s["length"]) for s in all_spaces)
    dead_void_pct = max(0.0, round(((house_box_area - occupied_sum) / house_box_area) * 100.0, 2))
    if dead_void_pct > max_dead_void_pct:
        # Check whether the open area inside bounding box is just L-shaped front lawn next to porch
        # Only flag if dead void exceeds threshold
        warnings.append(f"House bounding box has {dead_void_pct:.1f}% unbuilt gap.")

    # 5. Zero exterior windows on car porch / open spaces
    non_window_room_ids = {
        r["id"]
        for r in rooms
        if str(r.get("category", "")).lower() in {"parking", "terrace", "lawn", "courtyard"}
    }
    porch_wins = [w for w in windows if w.get("room_id") in non_window_room_ids]
    if porch_wins:
        errors.append(f"Found {len(porch_wins)} window(s) on open/non-enclosed zone(s) (e.g., car porch/terrace).")

    # 6. Door-window same-wall overlap check
    for d in doors:
        dx, dy, dw = float(d["x"]), float(d["y"]), float(d.get("width", 3.0))
        horiz_d = d.get("wall", "").lower() in {"north", "south"}
        for w in windows:
            wx, wy, ww = float(w["x"]), float(w["y"]), float(w.get("width", 3.0))
            horiz_w = w.get("wall", "").lower() in {"north", "south"}
            if horiz_d != horiz_w:
                continue
            if horiz_d and abs(dy - wy) < 0.35:
                if abs(dx - wx) < (dw / 2.0 + ww / 2.0 - 0.05):
                    dw_collisions.append((d["id"], w["id"]))
                    errors.append(f"Door '{d['id']}' overlaps window '{w['id']}' on wall y={dy:.2f}.")
            elif (not horiz_d) and abs(dx - wx) < 0.35:
                if abs(dy - wy) < (dw / 2.0 + ww / 2.0 - 0.05):
                    dw_collisions.append((d["id"], w["id"]))
                    errors.append(f"Door '{d['id']}' overlaps window '{w['id']}' on wall x={dx:.2f}.")

    # 7. Reachability & privacy check
    reach = verify_floor_plan_reachability(
        rooms=rooms,
        circulation_paths=circulation_paths,
        doors=doors,
        entrance_foyer_id=entrance_foyer_id,
    )
    if not reach.is_valid and reach.error_message:
        errors.append(reach.error_message)

    return LayoutQualityResult(
        is_valid=(len(errors) == 0),
        errors=errors,
        warnings=warnings,
        overlap_pairs=overlap_pairs,
        oob_rooms=oob_rooms,
        bad_aspect_ratios=bad_aspect_ratios,
        dead_void_pct=dead_void_pct,
        door_window_collisions=dw_collisions,
        porch_window_count=len(porch_wins),
    )
