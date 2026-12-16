"""Door and Window positioning engine with geometric wall-adjacency, collision avoidance, and exterior exposure checks."""
from typing import Dict, List, Optional, Set, Tuple
from backend.app.engine.architectural_rules import (
    BATH_DOOR_WIDTH,
    BATH_WINDOW_WIDTH,
    BED_DOOR_WIDTH,
    BED_WINDOW_WIDTH,
    KITCHEN_DOOR_WIDTH,
    KITCHEN_WINDOW_WIDTH,
    LIVING_WINDOW_WIDTH,
    MAIN_DOOR_WIDTH,
)
from backend.app.schemas.response import DoorOutput, WindowOutput


class DoorWindowEngine:
    """Computes exact doorway and exterior window positions on shared or exposed exterior walls."""

    OPEN_CATEGORIES = {"parking", "terrace", "lawn", "courtyard"}

    @classmethod
    def generate_doors_and_windows(
        cls,
        rooms: List[Dict],
        circulation_paths: List[Dict],
        buildable_width: float,
        buildable_length: float,
        entrance_orientation: str = "South",
    ) -> Tuple[List[DoorOutput], List[WindowOutput]]:
        doors: List[DoorOutput] = []
        windows: List[WindowOutput] = []

        door_id_counter = 0
        window_id_counter = 0

        all_spaces: List[Dict] = list(rooms) + list(circulation_paths)
        all_blocks: Dict[str, Dict] = {s["id"]: s for s in all_spaces}

        def _is_slot_free(dx: float, dy: float, d_w: float, wall: str) -> bool:
            is_h = wall in {"north", "south"}
            for existing in doors:
                ex_h = existing.wall in {"north", "south"}
                if is_h != ex_h:
                    continue
                if is_h and abs(existing.y - dy) < 0.35:
                    if abs(existing.x - dx) < (d_w / 2.0 + existing.width / 2.0 + 0.35):
                        return False
                elif (not is_h) and abs(existing.x - dx) < 0.35:
                    if abs(existing.y - dy) < (d_w / 2.0 + existing.width / 2.0 + 0.35):
                        return False
            return True

        def _add_door(
            from_room: str,
            to_room: str,
            dx: float,
            dy: float,
            d_w: float,
            wall: str,
            is_exterior: bool = False,
        ) -> bool:
            nonlocal door_id_counter
            if not _is_slot_free(dx, dy, d_w, wall):
                return False
            door_id_counter += 1
            doors.append(
                DoorOutput(
                    id=f"door_{door_id_counter}",
                    from_room=from_room,
                    to_room=to_room,
                    x=round(dx, 2),
                    y=round(dy, 2),
                    width=round(d_w, 2),
                    wall=wall,
                    is_exterior=is_exterior,
                    swing="inward",
                )
            )
            return True

        # ------------------------------------------------------------------
        # 1. Main Entrance Exterior Door
        # ------------------------------------------------------------------
        front_passage = next(
            (cp for cp in circulation_paths if "foyer" in cp["id"].lower()),
            None,
        )
        if not front_passage:
            # Prefer a ground-floor circulation block near y=min_y
            front_candidates = [
                cp for cp in circulation_paths if "corridor" in cp["id"].lower() or "hall" in cp["id"].lower()
            ] or circulation_paths
            if front_candidates:
                front_passage = min(front_candidates, key=lambda c: float(c["y"]))

        if front_passage:
            # Only place ground-floor exterior entrance if front_passage is actually on floor 1 / near front
            is_upper = "upper" in front_passage["id"].lower() or front_passage.get("floor", 1) == 2
            if not is_upper:
                main_door_w = min(MAIN_DOOR_WIDTH, max(2.8, float(front_passage["width"]) - 0.6))
                main_door_x = round(float(front_passage["x"]) + (float(front_passage["width"]) / 2.0), 2)
                main_door_y = round(float(front_passage["y"]), 2)
                orient_low = entrance_orientation.lower()
                ext_wall = (
                    "south" if "south" in orient_low
                    else "north" if "north" in orient_low
                    else "east" if "east" in orient_low
                    else "west"
                )
                _add_door(
                    from_room="exterior",
                    to_room=front_passage["id"],
                    dx=main_door_x,
                    dy=main_door_y,
                    d_w=main_door_w,
                    wall=ext_wall,
                    is_exterior=True,
                )

        # ------------------------------------------------------------------
        # 2. Circulation Path Interconnections (e.g., Foyer <-> Central Corridor)
        # ------------------------------------------------------------------
        for i in range(len(circulation_paths)):
            for j in range(i + 1, len(circulation_paths)):
                cp1 = circulation_paths[i]
                cp2 = circulation_paths[j]
                door_pos = cls._find_shared_wall_door(cp1, cp2, 3.0)
                if door_pos:
                    dx, dy, wall, span_len = door_pos
                    opening_w = min(3.5, max(2.8, span_len - 0.4))
                    _add_door(cp1["id"], cp2["id"], dx, dy, opening_w, wall, is_exterior=False)

        # Connect staircases first to living/corridors cleanly (never to bathrooms)
        stair_rooms = [r for r in rooms if r.get("category") == "staircase"]
        circ_and_living = list(circulation_paths) + [
            r for r in rooms if r.get("category") in {"living", "drawing"}
        ]
        connected_rooms: Set[str] = set()
        for sr in stair_rooms:
            for target in circ_and_living:
                door_pos = cls._find_shared_wall_door(target, sr, 2.8)
                if door_pos:
                    dx, dy, wall, _ = door_pos
                    if _add_door(target["id"], sr["id"], dx, dy, 3.0, wall, is_exterior=False):
                        connected_rooms.add(sr["id"])
                        break

        # ------------------------------------------------------------------
        # 3. Interior Room Doors
        # ------------------------------------------------------------------
        bedrooms = [r for r in rooms if r.get("category") == "bedroom"]
        for r in rooms:
            rid = r["id"]
            if rid in connected_rooms:
                continue
            rcat = str(r.get("category", "")).lower()
            rname = str(r.get("name", "")).lower()

            target_door_width = BED_DOOR_WIDTH
            if rcat == "bathroom":
                target_door_width = BATH_DOOR_WIDTH
            elif rcat == "kitchen":
                target_door_width = KITCHEN_DOOR_WIDTH
            elif rcat in {"living", "drawing"}:
                target_door_width = MAIN_DOOR_WIDTH
            elif rcat == "parking":
                target_door_width = 3.0

            # Attached / En-suite bathroom: connect to the adjacent parent bedroom sharing the longest wall
            if rcat == "bathroom" and ("attached" in rname or "suite" in rname or "ensuite" in rname):
                best_bed: Optional[Dict] = None
                best_door: Optional[Tuple[float, float, str, float]] = None
                best_span = -1.0

                # Rank bedrooms that prefer matching suffix number if present (e.g. bath_2 -> bed_2)
                for bed in bedrooms:
                    door_pos = cls._find_shared_wall_door(bed, r, target_door_width)
                    if door_pos:
                        span = door_pos[3]
                        if (
                            ("1" in rid and ("1" in bed["id"] or "master" in bed.get("name", "").lower()))
                            or ("2" in rid and "2" in bed["id"])
                            or ("3" in rid and "3" in bed["id"])
                            or ("4" in rid and "4" in bed["id"])
                            or ("5" in rid and "5" in bed["id"])
                        ):
                            span += 100.0
                        if span > best_span:
                            best_span = span
                            best_bed = bed
                            best_door = door_pos

                if best_bed and best_door:
                    dx, dy, wall, _ = best_door
                    if _add_door(best_bed["id"], rid, dx, dy, target_door_width, wall, is_exterior=False):
                        connected_rooms.add(rid)
                        continue

            # Standard connection to adjacent circulation paths (pick widest shared wall first!)
            circ_matches: List[Tuple[float, Dict, Tuple[float, float, str, float]]] = []
            for cp in circulation_paths:
                door_pos = cls._find_shared_wall_door(cp, r, target_door_width)
                if door_pos:
                    circ_matches.append((door_pos[3], cp, door_pos))
            circ_matches.sort(key=lambda item: item[0], reverse=True)

            connected = False
            for _, cp, door_pos in circ_matches:
                dx, dy, wall, _ = door_pos
                if _add_door(cp["id"], rid, dx, dy, target_door_width, wall, is_exterior=False):
                    connected = True
                    connected_rooms.add(rid)
                    # Non-living rooms need one primary circulation access door
                    if rcat not in {"living", "drawing"}:
                        break

            # Secondary logical residential links when not touching a corridor directly:
            # - Dining / Kitchen <-> Living / Lounge
            # - Kitchen / Utility <-> Living
            # - Terrace <-> Upper Lounge / Adjacent Living or Master Bedroom
            # - Drawing Room <-> Foyer / Living
            if not connected or rcat == "kitchen":
                preferred_cats = (
                    ["living", "drawing"] if rcat in {"kitchen", "parking", "terrace", "utility"}
                    else ["living"] if rcat in {"bedroom", "drawing"}
                    else ["living", "drawing"]
                )
                if rcat == "terrace":
                    preferred_cats = ["living", "bedroom", "drawing"]

                for target_cat in preferred_cats:
                    for other in rooms:
                        if other["id"] == rid or other.get("category") != target_cat:
                            continue
                        # Do not bridge a random bedroom through another bedroom unless terrace
                        door_pos = cls._find_shared_wall_door(other, r, target_door_width)
                        if door_pos:
                            dx, dy, wall, _ = door_pos
                            # Avoid adding multiple redundant kitchen->living doors if already reached unless desired
                            already_linked = any(
                                {d.from_room, d.to_room} == {other["id"], rid} for d in doors
                            )
                            if not already_linked and _add_door(
                                other["id"], rid, dx, dy, target_door_width, wall, is_exterior=False
                            ):
                                connected = True
                                connected_rooms.add(rid)
                                break
                    if connected and rcat != "kitchen":
                        break

            # Fallback for non-attached bathroom touching a bedroom (when corridor doesn't touch it)
            if not connected and rcat == "bathroom":
                for bed in bedrooms:
                    door_pos = cls._find_shared_wall_door(bed, r, target_door_width)
                    if door_pos:
                        dx, dy, wall, _ = door_pos
                        if _add_door(bed["id"], rid, dx, dy, target_door_width, wall, is_exterior=False):
                            connected = True
                            connected_rooms.add(rid)
                            break

            # Fallback for any remaining room (e.g. Dining -> Living, Store -> Kitchen/Corridor, Porch -> Drawing)
            if not connected:
                for other_id, other in all_blocks.items():
                    if other_id == rid or other.get("category") in {"bedroom", "bathroom"}:
                        continue
                    door_pos = cls._find_shared_wall_door(other, r, max(2.4, target_door_width - 0.3))
                    if door_pos:
                        dx, dy, wall, _ = door_pos
                        dw = min(target_door_width, max(2.4, door_pos[3] - 0.3))
                        if _add_door(other_id, rid, dx, dy, dw, wall, is_exterior=False):
                            connected = True
                            connected_rooms.add(rid)
                            break

        # ------------------------------------------------------------------
        # 4. Smart Exterior Windows (Exposed Walls Only + Zero Door Overlap)
        # ------------------------------------------------------------------
        enclosed_spaces = [
            s for s in all_spaces
            if str(s.get("category", "")).lower() not in {"lawn", "courtyard", "terrace"}
        ]
        # Treat enclosed rooms, corridors, and covered car porch as internal wall blockers
        # so interior kitchen/living walls backing onto a car porch do not emit exterior windows.
        blocking_spaces = enclosed_spaces

        # Build perimeter door index for strict non-overlap checks
        def _clear_window_center(
            wall_axis: str,
            fixed_coord: float,
            seg_start: float,
            seg_end: float,
            desired_w: float,
        ) -> Optional[Tuple[float, float]]:
            """Finds the best window (center, width) along [seg_start, seg_end] avoiding doors."""
            pad = 0.65
            avail_a = seg_start + pad
            avail_b = seg_end - pad
            if avail_b - avail_a < 1.8:
                return None

            is_h = wall_axis in {"north", "south"}
            blocked_intervals: List[Tuple[float, float]] = []
            for d in doors:
                d_h = d.wall in {"north", "south"}
                if d_h != is_h:
                    continue
                if is_h and abs(d.y - fixed_coord) < 0.45:
                    blocked_intervals.append((d.x - d.width / 2.0 - 0.6, d.x + d.width / 2.0 + 0.6))
                elif (not is_h) and abs(d.x - fixed_coord) < 0.45:
                    blocked_intervals.append((d.y - d.width / 2.0 - 0.6, d.y + d.width / 2.0 + 0.6))

            # Subtract blocked door intervals from [avail_a, avail_b]
            free_spans: List[Tuple[float, float]] = [(avail_a, avail_b)]
            for b0, b1 in blocked_intervals:
                next_spans: List[Tuple[float, float]] = []
                for s0, s1 in free_spans:
                    if b1 <= s0 or b0 >= s1:
                        next_spans.append((s0, s1))
                    else:
                        if b0 - s0 >= 1.8:
                            next_spans.append((s0, b0))
                        if s1 - b1 >= 1.8:
                            next_spans.append((b1, s1))
                free_spans = next_spans

            if not free_spans:
                return None

            best_s0, best_s1 = max(free_spans, key=lambda sp: sp[1] - sp[0])
            span_len = best_s1 - best_s0
            actual_w = round(min(desired_w, span_len - 0.2), 2)
            if actual_w < 1.6:
                return None
            return round((best_s0 + best_s1) / 2.0, 2), actual_w

        def _segment_exposed(
            wall_axis: str,
            fixed_coord: float,
            seg_start: float,
            seg_end: float,
            owner_id: str,
        ) -> bool:
            """Returns True if an exterior probe 1.0 ft outside the wall is not inside another enclosed space."""
            probe_offset = 1.0
            n_samples = 3
            exposed_samples = 0
            for k in range(n_samples):
                t = seg_start + (seg_end - seg_start) * ((k + 1) / (n_samples + 1))
                if wall_axis == "south":
                    px, py = t, fixed_coord - probe_offset
                elif wall_axis == "north":
                    px, py = t, fixed_coord + probe_offset
                elif wall_axis == "west":
                    px, py = fixed_coord - probe_offset, t
                else:
                    px, py = fixed_coord + probe_offset, t

                inside_other = False
                for blk in blocking_spaces:
                    if blk["id"] == owner_id:
                        continue
                    bx, by = float(blk["x"]), float(blk["y"])
                    bw_b, bl_b = float(blk["width"]), float(blk["length"])
                    if bx < px < (bx + bw_b) and by < py < (by + bl_b):
                        inside_other = True
                        break
                if not inside_other:
                    exposed_samples += 1
            return exposed_samples >= 2

        for r in rooms:
            rid = r["id"]
            rcat = str(r.get("category", "")).lower()
            # Never put windows on car porch / parking, terrace, lawn, staircase shaft interior, or store
            if rcat in cls.OPEN_CATEGORIES:
                continue

            rx, ry = float(r["x"]), float(r["y"])
            rw, rl = float(r["width"]), float(r["length"])

            if rcat in {"living", "drawing"}:
                w_width = LIVING_WINDOW_WIDTH
            elif rcat == "bedroom":
                w_width = BED_WINDOW_WIDTH
            elif rcat == "kitchen":
                w_width = KITCHEN_WINDOW_WIDTH
            elif rcat == "bathroom":
                w_width = BATH_WINDOW_WIDTH
            elif rcat == "staircase":
                w_width = 2.5
            else:
                w_width = 2.5

            placed_front_or_rear = False

            # Primary facades: Front (south in plot-local y) & Rear (north in plot-local y)
            if _segment_exposed("south", ry, rx, rx + rw, rid):
                res = _clear_window_center("south", ry, rx, rx + rw, w_width)
                if res:
                    cx, aw = res
                    window_id_counter += 1
                    windows.append(
                        WindowOutput(
                            id=f"win_{window_id_counter}",
                            room_id=rid,
                            x=cx,
                            y=round(ry, 2),
                            width=aw,
                            wall="south",
                            exterior_facing="front",
                        )
                    )
                    placed_front_or_rear = True

            if _segment_exposed("north", ry + rl, rx, rx + rw, rid):
                res = _clear_window_center("north", ry + rl, rx, rx + rw, w_width)
                if res:
                    cx, aw = res
                    window_id_counter += 1
                    windows.append(
                        WindowOutput(
                            id=f"win_{window_id_counter}",
                            room_id=rid,
                            x=cx,
                            y=round(ry + rl, 2),
                            width=aw,
                            wall="north",
                            exterior_facing="rear",
                        )
                    )
                    placed_front_or_rear = True

            # Side facades (west/east in plot-local x):
            # Place side windows if exposed by an actual side setback/courtyard (rx > 0.5 or rx+rw < bw-0.5)
            # OR if the room is on the plot edge and needs ventilation (did not already get front/rear OR corner room)
            allow_west = _segment_exposed("west", rx, ry, ry + rl, rid) and (
                rx > 0.5 or (not placed_front_or_rear) or rcat in {"bedroom", "living", "drawing", "kitchen"}
            )
            if allow_west:
                res = _clear_window_center("west", rx, ry, ry + rl, min(w_width, rl * 0.55))
                if res:
                    cy, aw = res
                    window_id_counter += 1
                    windows.append(
                        WindowOutput(
                            id=f"win_{window_id_counter}",
                            room_id=rid,
                            x=round(rx, 2),
                            y=cy,
                            width=aw,
                            wall="west",
                            exterior_facing="left",
                        )
                    )

            allow_east = _segment_exposed("east", rx + rw, ry, ry + rl, rid) and (
                (rx + rw) < (buildable_width - 0.5) or (not placed_front_or_rear) or rcat in {"bedroom", "living", "drawing", "kitchen"}
            )
            if allow_east:
                res = _clear_window_center("east", rx + rw, ry, ry + rl, min(w_width, rl * 0.55))
                if res:
                    cy, aw = res
                    window_id_counter += 1
                    windows.append(
                        WindowOutput(
                            id=f"win_{window_id_counter}",
                            room_id=rid,
                            x=round(rx + rw, 2),
                            y=cy,
                            width=aw,
                            wall="east",
                            exterior_facing="right",
                        )
                    )

        return doors, windows

    @classmethod
    def _find_shared_wall_door(
        cls, r1: Dict, r2: Dict, door_width: float, tol: float = 0.5
    ) -> Optional[Tuple[float, float, str, float]]:
        """
        Determines if r1 and r2 share a physical wall segment long enough to fit a door.
        Returns: (door_x, door_y, wall_orientation_from_r1_perspective, shared_segment_length)
        """
        x1, y1, w1, l1 = float(r1["x"]), float(r1["y"]), float(r1["width"]), float(r1["length"])
        x2, y2, w2, l2 = float(r2["x"]), float(r2["y"]), float(r2["width"]), float(r2["length"])

        best: Optional[Tuple[float, float, str, float]] = None
        best_span = 0.0

        # Case 1: R1's East wall touches R2's West wall
        if abs((x1 + w1) - x2) <= tol:
            s0, s1 = max(y1, y2), min(y1 + l1, y2 + l2)
            span = s1 - s0
            if span >= door_width and span > best_span:
                best_span = span
                best = (round(x2, 2), round((s0 + s1) / 2.0, 2), "east", round(span, 2))

        # Case 2: R1's West wall touches R2's East wall
        if abs(x1 - (x2 + w2)) <= tol:
            s0, s1 = max(y1, y2), min(y1 + l1, y2 + l2)
            span = s1 - s0
            if span >= door_width and span > best_span:
                best_span = span
                best = (round(x1, 2), round((s0 + s1) / 2.0, 2), "west", round(span, 2))

        # Case 3: R1's North wall touches R2's South wall
        if abs((y1 + l1) - y2) <= tol:
            s0, s1 = max(x1, x2), min(x1 + w1, x2 + w2)
            span = s1 - s0
            if span >= door_width and span > best_span:
                best_span = span
                best = (round((s0 + s1) / 2.0, 2), round(y2, 2), "north", round(span, 2))

        # Case 4: R1's South wall touches R2's North wall
        if abs(y1 - (y2 + l2)) <= tol:
            s0, s1 = max(x1, x2), min(x1 + w1, x2 + w2)
            span = s1 - s0
            if span >= door_width and span > best_span:
                best_span = span
                best = (round((s0 + s1) / 2.0, 2), round(y1, 2), "south", round(span, 2))

        return best
