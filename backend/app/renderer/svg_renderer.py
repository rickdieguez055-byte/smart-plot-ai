"""Scalable Vector Graphics (SVG) 2D Architectural Floor Plan Renderer.

Produces flutter_svg 2.x compatible conceptual architectural drawings with:
- True compass-oriented plot rotation (North always UP; Road on South/North/East/West)
- Heavy 9" exterior masonry walls vs 4.5" interior partitions
- Geometrically accurate 90-degree door swing arcs across all wall orientations
- Clear exterior glazed windows without wall/door overlap
- Subtle vector architectural fixtures (beds, kitchen counters, baths, dog-leg stairs, car bay)
- Landscaped lawn/setback rendering for larger plot tiers (10 Marla, 1 Kanal, 2 Kanal)
- Outer dimensions, graphic scale bar, oriented North compass, and mandatory SP-AI-10 notice
"""
import html
import math
from typing import Dict, List, Optional, Tuple
from backend.app.schemas.plot import OrientationEnum, PlotInput
from backend.app.schemas.response import (
    CirculationPathOutput,
    DoorOutput,
    MANDATORY_DISCLAIMER,
    RoomOutput,
    SpatialBreakdownOutput,
    WindowOutput,
)


class SVGFloorPlanRenderer:
    """Renders architectural 2D vector floor plans with structural walls, doors, windows, corridors, and disclaimer."""

    CATEGORY_COLORS = {
        "bedroom": {"fill": "#F8FAFC", "tint": "#EEF2FF", "stroke": "#334155", "text": "#0F172A", "sub": "#475569"},
        "bathroom": {"fill": "#F0FDFA", "tint": "#CCFBF1", "stroke": "#334155", "text": "#134E4A", "sub": "#0F766E"},
        "kitchen": {"fill": "#FFFBEB", "tint": "#FEF3C7", "stroke": "#334155", "text": "#78350F", "sub": "#92400E"},
        "living": {"fill": "#F0F9FF", "tint": "#E0F2FE", "stroke": "#334155", "text": "#0C4A6E", "sub": "#0369A1"},
        "drawing": {"fill": "#FAF5FF", "tint": "#F3E8FF", "stroke": "#334155", "text": "#4C1D95", "sub": "#6D28D9"},
        "parking": {"fill": "#F1F5F9", "tint": "#E2E8F0", "stroke": "#475569", "text": "#1E293B", "sub": "#475569"},
        "utility": {"fill": "#F9FAFB", "tint": "#F3F4F6", "stroke": "#334155", "text": "#1F2937", "sub": "#4B5563"},
        "circulation": {"fill": "#F8FAFC", "tint": "#F1F5F9", "stroke": "#CBD5E1", "text": "#475569", "sub": "#64748B"},
        "staircase": {"fill": "#FFF7ED", "tint": "#FFEDD5", "stroke": "#C2410C", "text": "#7C2D12", "sub": "#9A3412"},
        "terrace": {"fill": "#ECFDF5", "tint": "#D1FAE5", "stroke": "#15803D", "text": "#14532D", "sub": "#166534"},
    }

    @classmethod
    def _orientation_mode(cls, orientation: OrientationEnum) -> Tuple[str, float]:
        """Returns canonical cardinal road side ('south','north','east','west') and compass twist angle."""
        val = orientation.value.lower()
        mapping = {
            "south": ("south", 0.0),
            "south-east": ("south", -45.0),
            "south-west": ("south", 45.0),
            "north": ("north", 0.0),
            "north-east": ("north", 45.0),
            "north-west": ("north", -45.0),
            "east": ("east", 0.0),
            "west": ("west", 0.0),
        }
        return mapping.get(val, ("south", 0.0))

    @classmethod
    def _build_transform(
        cls,
        p_wid: float,
        p_len: float,
        road_side: str,
        plot_ox: float,
        plot_oy: float,
        scale: float,
    ):
        """Creates pure orthogonal coordinate mappers preserving True North UP."""

        def pt(px: float, py: float) -> Tuple[float, float]:
            if road_side == "south":
                # Front (y=0) at Bottom; West (x=0) at Left
                return plot_ox + px * scale, plot_oy + (p_len - py) * scale
            if road_side == "north":
                # Front (y=0) at Top; 180 deg rotation keeps East/West consistent
                return plot_ox + (p_wid - px) * scale, plot_oy + py * scale
            if road_side == "east":
                # Front (y=0) at Right edge; North is Up (-90 deg rotation)
                return plot_ox + (p_len - py) * scale, plot_oy + (p_wid - px) * scale
            # west: Front (y=0) at Left edge; North is Up (+90 deg rotation)
            return plot_ox + py * scale, plot_oy + px * scale

        def rect(px: float, py: float, pw: float, pl: float) -> Tuple[float, float, float, float]:
            x1, y1 = pt(px, py)
            x2, y2 = pt(px + pw, py + pl)
            vx = min(x1, x2)
            vy = min(y1, y2)
            vw = abs(x2 - x1)
            vh = abs(y2 - y1)
            return vx, vy, vw, vh

        def wall_axis(local_wall: str) -> str:
            """Maps plot-local wall ('south'=front,'north'=rear,'west'=left,'east'=right) to view wall ('top','bottom','left','right')."""
            lw = local_wall.lower()
            if road_side == "south":
                return {"south": "bottom", "north": "top", "west": "left", "east": "right"}.get(lw, "bottom")
            if road_side == "north":
                return {"south": "top", "north": "bottom", "west": "right", "east": "left"}.get(lw, "top")
            if road_side == "east":
                return {"south": "right", "north": "left", "west": "bottom", "east": "top"}.get(lw, "right")
            return {"south": "left", "north": "right", "west": "top", "east": "bottom"}.get(lw, "left")

        return pt, rect, wall_axis

    @classmethod
    def render(
        cls,
        plot: PlotInput,
        rooms: List[RoomOutput],
        total_built_area: float,
        utilization_percentage: float,
        circulation_paths: Optional[List[CirculationPathOutput]] = None,
        doors: Optional[List[DoorOutput]] = None,
        windows: Optional[List[WindowOutput]] = None,
        plan_title: str = "SmartPlot — 2D Architectural Layout",
        spatial_breakdown: Optional[SpatialBreakdownOutput] = None,
    ) -> str:
        circulation_paths = circulation_paths or []
        doors = doors or []
        windows = windows or []

        p_width = float(plot.plot_width)
        p_length = float(plot.plot_length)
        unit = "ft" if plot.unit.value == "feet" else "m"
        factor = 3.28084 if plot.unit.value == "meters" else 1.0

        sb_front = float(plot.setbacks.front) if plot.setbacks else 0.0
        sb_left = float(plot.setbacks.left) if plot.setbacks else 0.0
        sb_right = float(plot.setbacks.right) if plot.setbacks else 0.0
        sb_rear = float(plot.setbacks.rear) if plot.setbacks else 0.0
        bw = max(1.0, p_width - sb_left - sb_right)
        bl = max(1.0, p_length - sb_front - sb_rear)

        road_side, compass_twist = cls._orientation_mode(plot.entrance_orientation)
        is_landscape = road_side in {"east", "west"}

        # Canvas geometry
        margin = 76.0
        header_h = 84.0
        footer_h = 114.0

        view_plot_w_ft = p_length if is_landscape else p_width
        view_plot_l_ft = p_width if is_landscape else p_length

        target_w = 820.0 if not is_landscape else 900.0
        scale = target_w / max(1.0, view_plot_w_ft)
        # Prevent excessively tall vertical sheets for skinny plots
        if view_plot_l_ft * scale > 1350.0:
            scale = 1350.0 / view_plot_l_ft

        render_w = view_plot_w_ft * scale
        render_h = view_plot_l_ft * scale

        vb_w = max(720.0, render_w + margin * 2.0)
        vb_h = render_h + header_h + footer_h + margin * 2.0

        plot_ox = (vb_w - render_w) / 2.0
        plot_oy = margin + header_h

        # Plot-local coords inside buildable offset (shifted by sb_left, sb_front relative to outer lot)
        to_pt, to_rect, map_wall = cls._build_transform(bw, bl, road_side, plot_ox + (sb_left * scale if road_side == "south" else 0.0), plot_oy, scale)
        # Re-anchor directly in full plot [0..p_width, 0..p_length] coordinates so setbacks show accurately!
        full_pt, full_rect, _ = cls._build_transform(p_width, p_length, road_side, plot_ox, plot_oy, scale)

        def b_pt(lx: float, ly: float) -> Tuple[float, float]:
            return full_pt(lx + sb_left, ly + sb_front)

        def b_rect(lx: float, ly: float, lw: float, ll: float) -> Tuple[float, float, float, float]:
            return full_rect(lx + sb_left, ly + sb_front, lw, ll)

        def b_wall(local_wall: str, x: float, y: float) -> str:
            # Determine actual geometric side even if door.wall string was set to entrance direction
            return map_wall(local_wall)

        svg: List[str] = []
        svg.append(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" '
            f'width="100%" height="100%" style="font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Helvetica, Arial, sans-serif; background-color: #FFFFFF;">'
        )

        # Patterns (flutter_svg compatible pure defs)
        svg.append("<defs>")
        svg.append(
            '<pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">'
            '<path d="M 24 0 L 0 0 0 24" fill="none" stroke="#F1F5F9" stroke-width="0.9"/>'
            "</pattern>"
        )
        svg.append(
            '<pattern id="corridor_pattern" width="10" height="10" patternUnits="userSpaceOnUse">'
            '<rect width="10" height="10" fill="#F8FAFC" />'
            '<path d="M 0 10 L 10 0 M 5 10 L 10 5 M 0 5 L 5 0" fill="none" stroke="#E2E8F0" stroke-width="0.7" />'
            "</pattern>"
        )
        svg.append(
            '<pattern id="lawn_pattern" width="16" height="16" patternUnits="userSpaceOnUse">'
            '<rect width="16" height="16" fill="#ECFDF5" />'
            '<circle cx="4" cy="5" r="0.9" fill="#86EFAC" />'
            '<circle cx="12" cy="12" r="0.9" fill="#86EFAC" />'
            "</pattern>"
        )
        svg.append(
            '<pattern id="porch_hatch" width="14" height="14" patternUnits="userSpaceOnUse">'
            '<rect width="14" height="14" fill="#F1F5F9" />'
            '<path d="M 0 0 L 14 0 L 14 14" fill="none" stroke="#E2E8F0" stroke-width="0.7" />'
            "</pattern>"
        )
        svg.append("</defs>")

        # Paper Background
        svg.append(f'<rect width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#FFFFFF" />')
        svg.append(f'<rect width="{vb_w:.1f}" height="{vb_h:.1f}" fill="url(#grid)" />')

        # ------------------------------------------------------------------
        # 1. ARCHITECTURAL TITLE BLOCK
        # ------------------------------------------------------------------
        clean_title = html.escape(plan_title)
        title_fs = 17.0 if render_w < 750.0 else 19.0
        sub_fs = 9.5 if render_w < 750.0 else 10.5
        svg.append(
            f'<text x="{margin:.1f}" y="35" font-size="{title_fs:.1f}" font-weight="800" fill="#0F172A" letter-spacing="-0.2">{clean_title}</text>'
        )
        cov_info = f"Coverage: {utilization_percentage:.1f}%"
        if spatial_breakdown:
            cov_info = (
                f"Rooms: {spatial_breakdown.net_room_area:.1f} {unit}² | "
                f"Circ: {spatial_breakdown.circulation_area:.1f} {unit}² | "
                f"Walls: {spatial_breakdown.wall_area:.1f} {unit}² | "
                f"Open: {spatial_breakdown.uncovered_area or spatial_breakdown.open_unallocated_area:.1f} {unit}²"
            )
        svg.append(
            f'<text x="{margin:.1f}" y="56" font-size="{sub_fs:.1f}" font-weight="500" fill="#475569">'
            f'Plot: {p_width:.1f} × {p_length:.1f} {unit} ({p_width * p_length:.0f} {unit}²) | '
            f'{html.escape(cov_info)} | Road Facing: {html.escape(plot.entrance_orientation.value)}'
            f"</text>"
        )
        svg.append(
            f'<line x1="{margin:.1f}" y1="72" x2="{vb_w - margin:.1f}" y2="72" stroke="#E2E8F0" stroke-width="1.2" />'
        )

        # Oriented North Compass (Top Right)
        svg.append(cls._render_compass(vb_w - margin - 30, 42, compass_twist, plot.entrance_orientation))

        # ------------------------------------------------------------------
        # 2. OUTER PROPERTY BOUNDARY & OPEN LANDSCAPED ZONES (LAWNS / SETBACKS)
        # ------------------------------------------------------------------
        svg.append(
            f'<rect x="{plot_ox:.1f}" y="{plot_oy:.1f}" width="{render_w:.1f}" height="{render_h:.1f}" '
            f'fill="#F8FAFC" stroke="#64748B" stroke-width="1.8" stroke-dasharray="7,4" />'
        )

        all_built = list(rooms) + list(circulation_paths)
        if all_built:
            hx0 = min(r.x for r in all_built)
            hy0 = min(r.y for r in all_built)
            hx1 = max(r.x + r.width for r in all_built)
            hy1 = max(r.y + r.length for r in all_built)
        else:
            hx0, hy0, hx1, hy1 = 0.0, 0.0, bw, bl

        # Render explicit Side Passages and Rear Lawn / Courtyard when house envelope is inset inside buildable plot
        open_zones: List[Tuple[float, float, float, float, str]] = []
        if hy1 < bl - 1.5:
            open_zones.append((0.0, hy1, bw, bl - hy1, "OPEN LAWN / REAR GARDEN"))
        if hx0 > 1.5:
            open_zones.append((0.0, 0.0, hx0, hy1, "SIDE SETBACK"))
        if hx1 < bw - 1.5:
            open_zones.append((hx1, 0.0, bw - hx1, hy1, "SIDE SETBACK"))

        for ox_l, oy_l, ow_l, ol_l, olabel in open_zones:
            vx, vy, vw, vh = b_rect(ox_l, oy_l, ow_l, ol_l)
            svg.append(
                f'<rect x="{vx:.1f}" y="{vy:.1f}" width="{vw:.1f}" height="{vh:.1f}" '
                f'fill="url(#lawn_pattern)" stroke="#86EFAC" stroke-width="1.0" />'
            )
            # Subtle shrub/tree circle accents at corners of large lawns
            if min(vw, vh) >= 38.0:
                tr = min(14.0, min(vw, vh) * 0.22)
                for cx_off, cy_off in [(vx + tr + 8, vy + tr + 8), (vx + vw - tr - 8, vy + vh - tr - 8)]:
                    svg.append(
                        f'<circle cx="{cx_off:.1f}" cy="{cy_off:.1f}" r="{tr:.1f}" '
                        f'fill="#BBF7D0" fill-opacity="0.65" stroke="#22C55E" stroke-width="1.0" stroke-dasharray="3,2" />'
                    )
            if vh > vw * 1.6 and vh >= 90.0:
                cx_o, cy_o = vx + vw / 2.0, vy + vh / 2.0
                lbl_s = html.escape(f"{olabel} ({ow_l:.0f}×{ol_l:.0f} {unit})")
                svg.append(
                    f'<text x="{cx_o:.1f}" y="{cy_o:.1f}" font-size="8.5" font-weight="700" '
                    f'fill="#166534" text-anchor="middle" transform="rotate(-90 {cx_o:.1f} {cy_o:.1f})">{lbl_s}</text>'
                )
            elif vw >= 65.0 and vh >= 24.0:
                svg.append(
                    f'<text x="{vx + vw / 2:.1f}" y="{vy + vh / 2 + 3:.1f}" font-size="9.5" font-weight="700" '
                    f'fill="#166534" text-anchor="middle" letter-spacing="0.6">{html.escape(olabel)} ({ow_l:.1f}×{ol_l:.1f} {unit})</text>'
                )

        # ------------------------------------------------------------------
        # 3. CIRCULATION CORRIDORS & FOYERS
        # ------------------------------------------------------------------
        for cp in circulation_paths:
            vx, vy, vw, vh = b_rect(cp.x, cp.y, cp.width, cp.length)
            svg.append(
                f'<rect x="{vx:.1f}" y="{vy:.1f}" width="{vw:.1f}" height="{vh:.1f}" '
                f'fill="url(#corridor_pattern)" stroke="#CBD5E1" stroke-width="1.2" />'
            )
            short_key = (
                "FOYER" if "foyer" in cp.id.lower()
                else "LOBBY" if "lobby" in cp.name.lower()
                else "HALLWAY" if "hall" in cp.name.lower()
                else "CORRIDOR"
            )
            label_text = html.escape(f"{cp.name} ({cp.width:.1f}'×{cp.length:.1f}')".upper())
            if vw >= 42.0 and vh >= 18.0:
                f_sz = 8.5 if vw >= 110.0 else 7.2
                # Rotate label vertically if tall skinny spine corridor
                if vh > vw * 1.6 and vw < 68.0:
                    cx, cy = vx + vw / 2.0, vy + vh / 2.0
                    short_lbl = html.escape(cp.name.upper())
                    if len(short_lbl) * 4.6 > vh - 12:
                        short_lbl = short_key
                    svg.append(
                        f'<text x="{cx:.1f}" y="{cy:.1f}" font-size="{f_sz:.1f}" font-weight="600" fill="#64748B" '
                        f'text-anchor="middle" transform="rotate(-90 {cx:.1f} {cy:.1f})">{short_lbl}</text>'
                    )
                else:
                    disp = label_text if vw >= len(label_text) * 4.8 else html.escape(cp.name.upper())
                    if len(disp) * (f_sz * 0.55) > vw - 8:
                        disp = short_key
                    svg.append(
                        f'<text x="{vx + vw / 2:.1f}" y="{vy + vh / 2 + 3:.1f}" font-size="{f_sz:.1f}" font-weight="600" '
                        f'fill="#64748B" text-anchor="middle">{disp}</text>'
                    )

        # Pre-compute view door positions so kitchen counters never overlap doorway arcs
        view_door_pts: List[Tuple[float, float]] = [b_pt(d.x, d.y) for d in doors]

        # ------------------------------------------------------------------
        # 4. ROOMS, FIXTURES, STRUCTURAL WALLS & ADAPTIVE LABELS
        # ------------------------------------------------------------------
        for room in rooms:
            vx, vy, vw, vh = b_rect(room.x, room.y, room.width, room.length)
            cx = vx + vw / 2.0
            cy = vy + vh / 2.0
            cat = str(room.category).lower()
            theme = cls.CATEGORY_COLORS.get(cat, cls.CATEGORY_COLORS["living"])

            fill_val = "url(#porch_hatch)" if cat == "parking" else theme["fill"]
            svg.append(
                f'<rect x="{vx:.1f}" y="{vy:.1f}" width="{vw:.1f}" height="{vh:.1f}" '
                f'fill="{fill_val}" stroke="#334155" stroke-width="2.0" />'
            )

            # Architectural interior vector cues (drawn lightly behind typography)
            svg.append(cls._render_room_fixtures(cat, room, vx, vy, vw, vh, road_side, view_door_pts))

            # Typography with adaptive overflow protection & door/fixture avoidance
            cls._append_room_labels(svg, room, cat, theme, vx, vy, vw, vh, unit, view_door_pts)

        # Heavy 9" Exterior Structural Masonry Envelope Outline around built rooms/corridors
        if all_built:
            ex_vx, ex_vy, ex_vw, ex_vh = b_rect(hx0, hy0, hx1 - hx0, hy1 - hy0)
            svg.append(
                f'<rect x="{ex_vx:.1f}" y="{ex_vy:.1f}" width="{ex_vw:.1f}" height="{ex_vh:.1f}" '
                f'fill="none" stroke="#0F172A" stroke-width="4.5" />'
            )

        # ------------------------------------------------------------------
        # 5. EXTERIOR WINDOWS (White wall cutout + Glazed Blue Frame)
        # ------------------------------------------------------------------
        for win in windows:
            wx_v, wy_v = b_pt(win.x, win.y)
            view_w = map_wall(win.wall)
            w_half = max(6.0, (win.width * scale) / 2.0)

            if view_w in {"top", "bottom"}:
                svg.append(
                    f'<line x1="{wx_v - w_half:.1f}" y1="{wy_v:.1f}" x2="{wx_v + w_half:.1f}" y2="{wy_v:.1f}" '
                    f'stroke="#FFFFFF" stroke-width="5.2" />'
                )
                svg.append(
                    f'<line x1="{wx_v - w_half:.1f}" y1="{wy_v:.1f}" x2="{wx_v + w_half:.1f}" y2="{wy_v:.1f}" '
                    f'stroke="#0284C7" stroke-width="3.2" stroke-linecap="butt" />'
                )
                svg.append(
                    f'<line x1="{wx_v - w_half:.1f}" y1="{wy_v:.1f}" x2="{wx_v + w_half:.1f}" y2="{wy_v:.1f}" '
                    f'stroke="#E0F2FE" stroke-width="1.0" />'
                )
            else:
                svg.append(
                    f'<line x1="{wx_v:.1f}" y1="{wy_v - w_half:.1f}" x2="{wx_v:.1f}" y2="{wy_v + w_half:.1f}" '
                    f'stroke="#FFFFFF" stroke-width="5.2" />'
                )
                svg.append(
                    f'<line x1="{wx_v:.1f}" y1="{wy_v - w_half:.1f}" x2="{wx_v:.1f}" y2="{wy_v + w_half:.1f}" '
                    f'stroke="#0284C7" stroke-width="3.2" stroke-linecap="butt" />'
                )
                svg.append(
                    f'<line x1="{wx_v:.1f}" y1="{wy_v - w_half:.1f}" x2="{wx_v:.1f}" y2="{wy_v + w_half:.1f}" '
                    f'stroke="#E0F2FE" stroke-width="1.0" />'
                )

        # ------------------------------------------------------------------
        # 6. ARCHITECTURAL DOORS WITH TRUE 90° QUARTER-CIRCLE SWINGS
        # ------------------------------------------------------------------
        # Build lookup for view-space centers of rooms/corridors so door swings always open INTO target room
        view_centers: Dict[str, Tuple[float, float]] = {}
        for sp in all_built:
            svx, svy, svw, svh = b_rect(sp.x, sp.y, sp.width, sp.length)
            view_centers[sp.id] = (svx + svw / 2.0, svy + svh / 2.0)

        for door in doors:
            dx_v, dy_v = b_pt(door.x, door.y)
            # Determine actual wall direction in view coords
            d_view_wall = cls._infer_door_view_wall(door, all_built, road_side, b_pt, b_rect, map_wall)
            d_rad = max(10.0, min(door.width * scale, 26.0))
            target_center = view_centers.get(door.to_room)

            if d_view_wall in {"top", "bottom"}:
                # Opening lies horizontally along x axis around (dx_v, dy_v)
                hx_left = dx_v - d_rad / 2.0
                hx_right = dx_v + d_rad / 2.0
                # Mask masonry wall opening
                svg.append(
                    f'<line x1="{hx_left:.1f}" y1="{dy_v:.1f}" x2="{hx_right:.1f}" y2="{dy_v:.1f}" '
                    f'stroke="#FFFFFF" stroke-width="5.2" />'
                )
                # Open direction (+y downward or -y upward toward target room)
                if target_center is not None:
                    open_dir = 1.0 if target_center[1] >= dy_v else -1.0
                else:
                    open_dir = 1.0 if d_view_wall == "top" else -1.0

                tip_y = dy_v + (open_dir * d_rad)
                # Hinge at hx_left, leaf vertical to (hx_left, tip_y), arc sweeps to closed tip (hx_right, dy_v)
                sweep = 0 if open_dir > 0 else 1
                svg.append(
                    f'<line x1="{hx_left:.1f}" y1="{dy_v:.1f}" x2="{hx_left:.1f}" y2="{tip_y:.1f}" '
                    f'stroke="#0F172A" stroke-width="1.6" />'
                )
                svg.append(
                    f'<path d="M {hx_left:.1f} {tip_y:.1f} A {d_rad:.1f} {d_rad:.1f} 0 0 {sweep} {hx_right:.1f} {dy_v:.1f}" '
                    f'fill="none" stroke="#64748B" stroke-width="1.0" stroke-dasharray="2,2" />'
                )
            else:
                # Opening lies vertically along y axis around (dx_v, dy_v)
                hy_top = dy_v - d_rad / 2.0
                hy_bot = dy_v + d_rad / 2.0
                svg.append(
                    f'<line x1="{dx_v:.1f}" y1="{hy_top:.1f}" x2="{dx_v:.1f}" y2="{hy_bot:.1f}" '
                    f'stroke="#FFFFFF" stroke-width="5.2" />'
                )
                if target_center is not None:
                    open_dir = 1.0 if target_center[0] >= dx_v else -1.0
                else:
                    open_dir = 1.0 if d_view_wall == "left" else -1.0

                tip_x = dx_v + (open_dir * d_rad)
                sweep = 1 if open_dir > 0 else 0
                svg.append(
                    f'<line x1="{dx_v:.1f}" y1="{hy_top:.1f}" x2="{tip_x:.1f}" y2="{hy_top:.1f}" '
                    f'stroke="#0F172A" stroke-width="1.6" />'
                )
                svg.append(
                    f'<path d="M {tip_x:.1f} {hy_top:.1f} A {d_rad:.1f} {d_rad:.1f} 0 0 {sweep} {dx_v:.1f} {hy_bot:.1f}" '
                    f'fill="none" stroke="#64748B" stroke-width="1.0" stroke-dasharray="2,2" />'
                )

        # ------------------------------------------------------------------
        # 7. DIMENSION CHAINS & GRAPHIC SCALE BAR
        # ------------------------------------------------------------------
        dim_y = plot_oy - 14.0
        if road_side == "north":
            dim_y = plot_oy + render_h + 16.0  # Keep away from top road!
        svg.append(
            f'<line x1="{plot_ox:.1f}" y1="{dim_y:.1f}" x2="{plot_ox + render_w:.1f}" y2="{dim_y:.1f}" '
            f'stroke="#475569" stroke-width="1.2" />'
        )
        svg.append(
            f'<line x1="{plot_ox:.1f}" y1="{dim_y - 4:.1f}" x2="{plot_ox:.1f}" y2="{dim_y + 4:.1f}" stroke="#475569" stroke-width="1.2" />'
        )
        svg.append(
            f'<line x1="{plot_ox + render_w:.1f}" y1="{dim_y - 4:.1f}" x2="{plot_ox + render_w:.1f}" y2="{dim_y + 4:.1f}" stroke="#475569" stroke-width="1.2" />'
        )
        dim_txt_y = dim_y - 5.0 if dim_y < plot_oy else dim_y + 13.0
        svg.append(
            f'<text x="{plot_ox + render_w / 2:.1f}" y="{dim_txt_y:.1f}" font-size="11" font-weight="700" fill="#334155" text-anchor="middle">'
            f'{view_plot_w_ft:.1f} {unit}</text>'
        )

        dim_x = plot_ox - 16.0
        if road_side == "west":
            dim_x = plot_ox + render_w + 16.0  # Keep away from left road!
        svg.append(
            f'<line x1="{dim_x:.1f}" y1="{plot_oy:.1f}" x2="{dim_x:.1f}" y2="{plot_oy + render_h:.1f}" '
            f'stroke="#475569" stroke-width="1.2" />'
        )
        svg.append(
            f'<line x1="{dim_x - 4:.1f}" y1="{plot_oy:.1f}" x2="{dim_x + 4:.1f}" y2="{plot_oy:.1f}" stroke="#475569" stroke-width="1.2" />'
        )
        svg.append(
            f'<line x1="{dim_x - 4:.1f}" y1="{plot_oy + render_h:.1f}" x2="{dim_x + 4:.1f}" y2="{plot_oy + render_h:.1f}" stroke="#475569" stroke-width="1.2" />'
        )
        dim_lbl_x = dim_x - 6.0 if dim_x < plot_ox else dim_x + 12.0
        svg.append(
            f'<text x="{dim_lbl_x:.1f}" y="{plot_oy + render_h / 2:.1f}" font-size="11" font-weight="700" fill="#334155" '
            f'text-anchor="middle" transform="rotate(-90 {dim_lbl_x:.1f} {plot_oy + render_h / 2:.1f})">{view_plot_l_ft:.1f} {unit}</text>'
        )

        # ------------------------------------------------------------------
        # 8. TRUE-ORIENTATION MAIN ACCESS ROAD STRIP
        # ------------------------------------------------------------------
        svg.append(
            cls._render_access_road(
                plot_ox, plot_oy, render_w, render_h, road_side, plot.entrance_orientation.value.upper()
            )
        )

        # ------------------------------------------------------------------
        # 9. GRAPHIC SCALE BAR & MANDATORY SP-AI-10 FOOTER
        # ------------------------------------------------------------------
        footer_top = vb_h - footer_h + 14.0
        # Compact graphic scale bar (10 ft or 5 m) + symbol legend
        bar_units = 10.0 if unit == "ft" else 4.0
        bar_px = min(140.0, bar_units * scale)
        actual_bar_units = bar_px / scale
        sb_x = margin
        svg.append(
            f'<line x1="{sb_x:.1f}" y1="{footer_top:.1f}" x2="{sb_x + bar_px:.1f}" y2="{footer_top:.1f}" stroke="#0F172A" stroke-width="2" />'
        )
        svg.append(
            f'<rect x="{sb_x:.1f}" y="{footer_top - 4:.1f}" width="{bar_px / 2:.1f}" height="4" fill="#0F172A" />'
        )
        svg.append(
            f'<rect x="{sb_x + bar_px / 2:.1f}" y="{footer_top - 4:.1f}" width="{bar_px / 2:.1f}" height="4" fill="#CBD5E1" />'
        )
        svg.append(
            f'<text x="{sb_x:.1f}" y="{footer_top + 11:.1f}" font-size="8.5" fill="#475569">0</text>'
        )
        svg.append(
            f'<text x="{sb_x + bar_px:.1f}" y="{footer_top + 11:.1f}" font-size="8.5" fill="#475569" text-anchor="end">{actual_bar_units:.0f} {unit}</text>'
        )
        svg.append(
            f'<text x="{sb_x + bar_px + 18:.1f}" y="{footer_top + 6:.1f}" font-size="8.5" fill="#475569">'
            f'■ Exterior Wall (9")   ▢ Door Swing   ▬ Window Glazing   ░ Lawn/Setback'
            f'</text>'
        )

        disc_y = footer_top + 20.0
        disc_w = vb_w - (margin * 2.0)
        svg.append(
            f'<rect x="{margin:.1f}" y="{disc_y:.1f}" width="{disc_w:.1f}" height="64" '
            f'fill="#FEF2F2" stroke="#EF4444" stroke-width="1" rx="4" />'
        )
        svg.append(
            f'<text x="{margin + 12:.1f}" y="{disc_y + 18:.1f}" font-size="10" font-weight="700" fill="#991B1B">'
            f'⚠️ MANDATORY PRELIMINARY NOTICE (SP-AI-10)</text>'
        )
        svg.append(
            f'<text x="{margin + 12:.1f}" y="{disc_y + 34:.1f}" font-size="9" fill="#7F1D1D">'
            f'This layout is an AI-assisted conceptual preliminary plan based on configurable residential assumptions and does not constitute a'
            f'</text>'
        )
        svg.append(
            f'<text x="{margin + 12:.1f}" y="{disc_y + 48:.1f}" font-size="9" fill="#7F1D1D">'
            f'certified architectural or structural drawing. Professional review by a licensed architect &amp; statutory bylaw check is required.'
            f'</text>'
        )

        svg.append("</svg>")
        return "".join(svg)

    @classmethod
    def _infer_door_view_wall(cls, door, all_built, road_side, b_pt, b_rect, map_wall) -> str:
        """Uses shared-wall orientation in view coords so rotated East/West doors draw properly."""
        if door.is_exterior:
            return {"south": "bottom", "north": "top", "east": "right", "west": "left"}[road_side]
        return map_wall(door.wall)

    @staticmethod
    def _edge_has_door(
        edge: str,
        vx: float,
        vy: float,
        vw: float,
        vh: float,
        view_door_pts: List[Tuple[float, float]],
    ) -> bool:
        """Checks whether any door sits on a specific view-space wall of a room box."""
        tol = 5.5
        if edge == "top":
            return any(abs(dy - vy) < tol and (vx - 2.0 <= dx <= vx + vw + 2.0) for dx, dy in view_door_pts)
        if edge == "bottom":
            return any(abs(dy - (vy + vh)) < tol and (vx - 2.0 <= dx <= vx + vw + 2.0) for dx, dy in view_door_pts)
        if edge == "left":
            return any(abs(dx - vx) < tol and (vy - 2.0 <= dy <= vy + vh + 2.0) for dx, dy in view_door_pts)
        return any(abs(dx - (vx + vw)) < tol and (vy - 2.0 <= dy <= vy + vh + 2.0) for dx, dy in view_door_pts)

    @classmethod
    def _render_room_fixtures(
        cls,
        cat: str,
        room: RoomOutput,
        vx: float,
        vy: float,
        vw: float,
        vh: float,
        road_side: str,
        view_door_pts: Optional[List[Tuple[float, float]]] = None,
    ) -> str:
        """Draws clean subtle architectural furniture & fixture symbols strictly clear of doors."""
        parts: List[str] = []
        view_door_pts = view_door_pts or []
        if cat == "staircase":
            # Dog-leg two-flight stair treads + center dividing wall + directional arrow + UP/DN pill
            is_gf = room.floor == 1 or "gf" in room.id.lower() or "ground" in room.name.lower()
            dir_text = "UP ↑" if is_gf else "DN ↓"
            if vw >= vh:
                # Horizontal stair run (East/West plot view)
                mid_y = vy + vh / 2.0
                parts.append(
                    f'<line x1="{vx + 4:.1f}" y1="{mid_y:.1f}" x2="{vx + vw * 0.72:.1f}" y2="{mid_y:.1f}" '
                    f'stroke="#C2410C" stroke-width="1.5" />'
                )
                n_treads = 7
                step_dx = (vw * 0.68) / (n_treads + 1)
                for i in range(1, n_treads + 1):
                    tx = vx + 4 + i * step_dx
                    parts.append(
                        f'<line x1="{tx:.1f}" y1="{vy + 3:.1f}" x2="{tx:.1f}" y2="{mid_y - 2:.1f}" stroke="#EA580C" stroke-width="0.9" stroke-opacity="0.55" />'
                    )
                    parts.append(
                        f'<line x1="{tx:.1f}" y1="{mid_y + 2:.1f}" x2="{tx:.1f}" y2="{vy + vh - 3:.1f}" stroke="#EA580C" stroke-width="0.9" stroke-opacity="0.55" />'
                    )
                pill_x = vx + vw * 0.82
                pill_y = vy + 15.0
            else:
                # Vertical stair run (South/North plot view)
                mid_x = vx + vw / 2.0
                parts.append(
                    f'<line x1="{mid_x:.1f}" y1="{vy + vh * 0.28:.1f}" x2="{mid_x:.1f}" y2="{vy + vh - 4:.1f}" '
                    f'stroke="#C2410C" stroke-width="1.5" />'
                )
                n_treads = 7
                step_dy = (vh * 0.68) / (n_treads + 1)
                for i in range(1, n_treads + 1):
                    ty = vy + vh * 0.28 + i * step_dy
                    parts.append(
                        f'<line x1="{vx + 3:.1f}" y1="{ty:.1f}" x2="{mid_x - 2:.1f}" y2="{ty:.1f}" stroke="#EA580C" stroke-width="0.9" stroke-opacity="0.55" />'
                    )
                    parts.append(
                        f'<line x1="{mid_x + 2:.1f}" y1="{ty:.1f}" x2="{vx + vw - 3:.1f}" y2="{ty:.1f}" stroke="#EA580C" stroke-width="0.9" stroke-opacity="0.55" />'
                    )
                pill_x = mid_x
                pill_y = vy + 15.0

            parts.append(
                f'<rect x="{pill_x - 22:.1f}" y="{pill_y - 8:.1f}" width="44" height="15" '
                f'fill="#FFEDD5" stroke="#C2410C" stroke-width="1" rx="7" />'
            )
            parts.append(
                f'<text x="{pill_x:.1f}" y="{pill_y + 2.5:.1f}" font-size="8.5" font-weight="800" fill="#7C2D12" text-anchor="middle">{dir_text}</text>'
            )
            return "".join(parts)

        if cat == "terrace":
            parts.append(
                f'<rect x="{vx + 4:.1f}" y="{vy + 4:.1f}" width="{max(2.0, vw - 8):.1f}" height="{max(2.0, vh - 8):.1f}" '
                f'fill="none" stroke="#16A34A" stroke-width="1.2" stroke-dasharray="4,3" />'
            )
            return "".join(parts)

        has_top = cls._edge_has_door("top", vx, vy, vw, vh, view_door_pts)
        has_bot = cls._edge_has_door("bottom", vx, vy, vw, vh, view_door_pts)
        has_left = cls._edge_has_door("left", vx, vy, vw, vh, view_door_pts)
        has_right = cls._edge_has_door("right", vx, vy, vw, vh, view_door_pts)

        if cat == "parking" and vw >= 65.0 and vh >= 65.0:
            # Architectural top-down sedan outline centered inside parking bay
            if vh >= vw:
                cw = min(vw * 0.54, 62.0)
                ch = min(vh * 0.66, 112.0)
                cx0 = vx + (vw - cw) / 2.0
                cy0 = vy + (vh - ch) / 2.0
                parts.append(
                    f'<rect x="{cx0:.1f}" y="{cy0:.1f}" width="{cw:.1f}" height="{ch:.1f}" '
                    f'fill="#FFFFFF" fill-opacity="0.55" stroke="#94A3B8" stroke-width="1.1" rx="10" />'
                )
                # Windshield & rear glass architectural cues
                parts.append(
                    f'<rect x="{cx0 + 5:.1f}" y="{cy0 + ch * 0.24:.1f}" width="{cw - 10:.1f}" height="{ch * 0.44:.1f}" '
                    f'fill="none" stroke="#CBD5E1" stroke-width="0.9" rx="5" />'
                )
            else:
                cw = min(vw * 0.66, 112.0)
                ch = min(vh * 0.54, 62.0)
                cx0 = vx + (vw - cw) / 2.0
                cy0 = vy + (vh - ch) / 2.0
                parts.append(
                    f'<rect x="{cx0:.1f}" y="{cy0:.1f}" width="{cw:.1f}" height="{ch:.1f}" '
                    f'fill="#FFFFFF" fill-opacity="0.55" stroke="#94A3B8" stroke-width="1.1" rx="10" />'
                )
                parts.append(
                    f'<rect x="{cx0 + cw * 0.24:.1f}" y="{cy0 + 5:.1f}" width="{cw * 0.44:.1f}" height="{ch - 10:.1f}" '
                    f'fill="none" stroke="#CBD5E1" stroke-width="0.9" rx="5" />'
                )
        elif cat == "kitchen" and vw >= 60.0 and vh >= 55.0:
            # Counter + sink + burner circles strictly along door-free walls (L-shaped on large kitchens)
            c_depth = min(13.0, min(vw, vh) * 0.16)
            horiz_bar_top = not has_top
            horiz_bar_bot = has_top and not has_bot
            cy_bar = (vy + 2.5) if horiz_bar_top else ((vy + vh - c_depth - 2.5) if horiz_bar_bot else None)
            if cy_bar is not None:
                parts.append(
                    f'<rect x="{vx + 3:.1f}" y="{cy_bar:.1f}" width="{vw - 6:.1f}" height="{c_depth:.1f}" '
                    f'fill="#FDE68A" fill-opacity="0.45" stroke="#D97706" stroke-width="0.8" />'
                )
                parts.append(f'<circle cx="{vx + 16:.1f}" cy="{cy_bar + c_depth / 2:.1f}" r="3.0" fill="none" stroke="#B45309" stroke-width="0.8" />')
                parts.append(f'<circle cx="{vx + 25:.1f}" cy="{cy_bar + c_depth / 2:.1f}" r="3.0" fill="none" stroke="#B45309" stroke-width="0.8" />')
                parts.append(f'<rect x="{vx + vw - 24:.1f}" y="{cy_bar + 2:.1f}" width="14" height="{max(4.0, c_depth - 4):.1f}" fill="#FFFBEB" stroke="#B45309" stroke-width="0.7" rx="1" />')
                # L-return along door-free side wall on spacious kitchens
                if vw >= 95.0 and vh >= 85.0:
                    side_h = vh - c_depth - 7.0
                    sy_side = (vy + 2.5 + c_depth) if horiz_bar_top else (vy + 3.0)
                    if not has_left:
                        parts.append(
                            f'<rect x="{vx + 2.5:.1f}" y="{sy_side:.1f}" width="{c_depth:.1f}" height="{side_h:.1f}" '
                            f'fill="#FDE68A" fill-opacity="0.38" stroke="#D97706" stroke-width="0.7" />'
                        )
                    elif not has_right:
                        parts.append(
                            f'<rect x="{vx + vw - c_depth - 2.5:.1f}" y="{sy_side:.1f}" width="{c_depth:.1f}" height="{side_h:.1f}" '
                            f'fill="#FDE68A" fill-opacity="0.38" stroke="#D97706" stroke-width="0.7" />'
                        )
            elif not has_left:
                parts.append(
                    f'<rect x="{vx + 2.5:.1f}" y="{vy + 3:.1f}" width="{c_depth:.1f}" height="{vh - 6:.1f}" '
                    f'fill="#FDE68A" fill-opacity="0.45" stroke="#D97706" stroke-width="0.8" />'
                )
            elif not has_right:
                parts.append(
                    f'<rect x="{vx + vw - c_depth - 2.5:.1f}" y="{vy + 3:.1f}" width="{c_depth:.1f}" height="{vh - 6:.1f}" '
                    f'fill="#FDE68A" fill-opacity="0.45" stroke="#D97706" stroke-width="0.8" />'
                )
        elif cat == "bathroom" and vw >= 38.0 and vh >= 38.0:
            # WC cistern+bowl on door-free corner, vanity basin opposite, and shower bay if roomy
            wc_x = vx + 5.0 if not has_left else vx + vw - 17.0
            wc_y = vy + 5.0 if not has_top else vy + vh - 16.0
            parts.append(f'<rect x="{wc_x:.1f}" y="{wc_y:.1f}" width="11" height="5" rx="1.5" fill="#CCFBF1" stroke="#0F766E" stroke-width="0.7" />')
            parts.append(f'<ellipse cx="{wc_x + 5.5:.1f}" cy="{wc_y + 9.0:.1f}" rx="4.2" ry="4.8" fill="#FFFFFF" stroke="#0F766E" stroke-width="0.7" />')
            sb_x = vx + vw - 11.0 if wc_x < vx + vw / 2.0 else vx + 11.0
            sb_y = vy + vh - 10.0 if wc_y < vy + vh / 2.0 else vy + 10.0
            parts.append(f'<circle cx="{sb_x:.1f}" cy="{sb_y:.1f}" r="4.5" fill="#FFFFFF" stroke="#0F766E" stroke-width="0.7" />')
            if vw >= 52.0 and vh >= 52.0:
                sh_sz = min(22.0, min(vw, vh) * 0.34)
                sh_x = vx + vw - sh_sz - 3.0 if wc_x < vx + vw / 2.0 else vx + 3.0
                sh_y = vy + 3.0 if wc_y > vy + vh / 2.0 else (vy + vh - sh_sz - 3.0)
                if abs(sh_x - sb_x) > 8.0 or abs(sh_y - sb_y) > 8.0:
                    parts.append(
                        f'<rect x="{sh_x:.1f}" y="{sh_y:.1f}" width="{sh_sz:.1f}" height="{sh_sz:.1f}" '
                        f'fill="#FFFFFF" fill-opacity="0.45" stroke="#0F766E" stroke-width="0.7" stroke-dasharray="3,2" rx="2" />'
                    )
        elif cat == "bedroom" and vw >= 90.0 and vh >= 88.0:
            # Double bed against a door-free wall with headboard, pillows & bedside tables
            bw_px = min(44.0, vw * 0.34)
            bh_px = min(46.0, vh * 0.34)
            if not has_top:
                bx0 = vx + (vw - bw_px) / 2.0
                by0 = vy + 5.0
                pill_y = by0 + 4.0
            elif not has_bot:
                bx0 = vx + (vw - bw_px) / 2.0
                by0 = vy + vh - bh_px - 5.0
                pill_y = by0 + bh_px - 11.0
            else:
                bx0 = vx + 6.0 if not has_left else vx + vw - bw_px - 6.0
                by0 = vy + 6.0
                pill_y = by0 + 4.0
            parts.append(
                f'<rect x="{bx0:.1f}" y="{by0:.1f}" width="{bw_px:.1f}" height="{bh_px:.1f}" '
                f'fill="#FFFFFF" fill-opacity="0.72" stroke="#CBD5E1" stroke-width="0.9" rx="2" />'
            )
            parts.append(
                f'<rect x="{bx0 + 3:.1f}" y="{pill_y:.1f}" width="{(bw_px - 8) / 2:.1f}" height="7" '
                f'fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.6" rx="1" />'
            )
            parts.append(
                f'<rect x="{bx0 + bw_px / 2 + 1:.1f}" y="{pill_y:.1f}" width="{(bw_px - 8) / 2:.1f}" height="7" '
                f'fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.6" rx="1" />'
            )
            # Subtle bedside tables
            if bw_px + 24.0 < vw - 12.0:
                parts.append(f'<rect x="{bx0 - 11:.1f}" y="{pill_y:.1f}" width="8" height="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="0.6" rx="1" />')
                parts.append(f'<rect x="{bx0 + bw_px + 3:.1f}" y="{pill_y:.1f}" width="8" height="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="0.6" rx="1" />')
        elif cat in {"living", "drawing"} and vw >= 95.0 and vh >= 85.0:
            rname_low = room.name.lower()
            if "dining" in rname_low and "living" not in rname_low and "open" not in rname_low:
                # Dining table + 4 perimeter chairs in upper/lower half clear of center text
                tw = min(38.0, vw * 0.36)
                th = min(20.0, vh * 0.22)
                tx0 = vx + (vw - tw) / 2.0
                ty0 = vy + 10.0 if not has_top else (vy + vh - th - 10.0)
                parts.append(f'<rect x="{tx0:.1f}" y="{ty0:.1f}" width="{tw:.1f}" height="{th:.1f}" fill="#FFFFFF" fill-opacity="0.7" stroke="#CBD5E1" stroke-width="0.9" rx="2" />')
                for cx_ch in (tx0 + tw * 0.25 - 3, tx0 + tw * 0.75 - 3):
                    parts.append(f'<rect x="{cx_ch:.1f}" y="{ty0 - 5:.1f}" width="6" height="4" fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.6" rx="1" />')
                    parts.append(f'<rect x="{cx_ch:.1f}" y="{ty0 + th + 1:.1f}" width="6" height="4" fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.6" rx="1" />')
            else:
                # Architectural L-sofa or 3-seat sofa + coffee table strictly inward inside room bounds
                sw_px = min(62.0, vw * 0.36)
                sd_px = 13.0
                if not has_left:
                    sx0 = vx + 8.0
                    sy0 = vy + 10.0 if not has_top else (vy + vh - sd_px - 10.0)
                elif not has_right:
                    sx0 = vx + vw - sw_px - 8.0
                    sy0 = vy + 10.0 if not has_top else (vy + vh - sd_px - 10.0)
                elif not has_top:
                    sx0 = vx + (vw - sw_px) / 2.0
                    sy0 = vy + 7.0
                elif not has_bot:
                    sx0 = vx + (vw - sw_px) / 2.0
                    sy0 = vy + vh - sd_px - 7.0
                else:
                    sx0, sy0 = vx + 12.0, vy + 12.0

                is_bottom_sofa = sy0 > (vy + vh / 2.0)
                parts.append(f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sw_px:.1f}" height="{sd_px:.1f}" fill="#FFFFFF" fill-opacity="0.78" stroke="#CBD5E1" stroke-width="0.9" rx="2" />')
                back_y = (sy0 + sd_px - 5.0) if is_bottom_sofa else (sy0 + 1.5)
                parts.append(f'<rect x="{sx0 + 2:.1f}" y="{back_y:.1f}" width="{sw_px - 4:.1f}" height="3.5" fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.5" rx="1" />')
                # L-return wing & coffee table ALWAYS project inward toward room center
                if vw >= 145.0 and vh >= 95.0:
                    wing_x = sx0 if sx0 < vx + vw / 2.0 else (sx0 + sw_px - sd_px)
                    wing_y = (sy0 - 22.0) if is_bottom_sofa else (sy0 + sd_px)
                    parts.append(f'<rect x="{wing_x:.1f}" y="{wing_y:.1f}" width="{sd_px:.1f}" height="22" fill="#FFFFFF" fill-opacity="0.78" stroke="#CBD5E1" stroke-width="0.9" rx="2" />')
                tbl_y = (sy0 - 14.0) if is_bottom_sofa else (sy0 + sd_px + 5.0)
                parts.append(f'<rect x="{sx0 + sw_px * 0.25:.1f}" y="{tbl_y:.1f}" width="{sw_px * 0.50:.1f}" height="9" fill="#FFFFFF" fill-opacity="0.65" stroke="#CBD5E1" stroke-width="0.7" rx="1.5" />')

                # Add 4-seat Dining corner in opposite end when Open Living & Dining Hall is spacious
                if "dining" in rname_low and vw >= 185.0 and vh >= 115.0:
                    d_tw, d_th = 34.0, 20.0
                    d_tx = (vx + vw - d_tw - 14.0) if sx0 < vx + vw / 2.0 else (vx + 14.0)
                    d_ty = vy + vh - d_th - 14.0 if has_top else vy + 14.0
                    parts.append(f'<rect x="{d_tx:.1f}" y="{d_ty:.1f}" width="{d_tw:.1f}" height="{d_th:.1f}" fill="#FFFFFF" fill-opacity="0.7" stroke="#CBD5E1" stroke-width="0.9" rx="2" />')
                    for cx_ch in (d_tx + 7, d_tx + d_tw - 13):
                        parts.append(f'<rect x="{cx_ch:.1f}" y="{d_ty - 5:.1f}" width="6" height="4" fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.6" rx="1" />')
                        parts.append(f'<rect x="{cx_ch:.1f}" y="{d_ty + d_th + 1:.1f}" width="6" height="4" fill="#E2E8F0" stroke="#CBD5E1" stroke-width="0.6" rx="1" />')

        return "".join(parts)

    @classmethod
    def _append_room_labels(
        cls,
        svg: List[str],
        room: RoomOutput,
        cat: str,
        theme: Dict[str, str],
        vx: float,
        vy: float,
        vw: float,
        vh: float,
        unit: str,
        view_door_pts: Optional[List[Tuple[float, float]]] = None,
    ) -> None:
        """Renders crisp multi-line room labels without overlapping fixtures or doors."""
        view_door_pts = view_door_pts or []
        cx = vx + vw / 2.0
        cy = vy + vh / 2.0 + (8.0 if cat == "staircase" and vh > vw else 0.0)

        # Shift label center slightly clear of door swing or compact fixture band
        has_top = cls._edge_has_door("top", vx, vy, vw, vh, view_door_pts)
        has_bot = cls._edge_has_door("bottom", vx, vy, vw, vh, view_door_pts)
        if cat == "bedroom" and vw >= 90.0 and vh >= 88.0 and vh < 135.0:
            if not has_top:
                cy += 12.0  # bed on top edge -> push label downward
            elif not has_bot:
                cy -= 12.0  # bed on bottom edge -> push label upward
        elif cat in {"bathroom", "utility"} and vw <= 62.0 and vh >= 65.0:
            if has_top and not has_bot:
                cy += 8.0
            elif has_bot and not has_top:
                cy -= 8.0

        pad_w = max(12.0, vw - 8.0)
        font_name = 10.0 if vw >= 100.0 and vh >= 55.0 else (8.5 if vw >= 62.0 else 7.0)
        font_dim = max(6.4, font_name - 1.2)

        name = room.name
        max_chars = max(7, int(pad_w / (font_name * 0.56)))
        lines: List[str] = []
        if len(name) <= max_chars:
            lines = [name]
        else:
            words = name.split()
            line1 = ""
            line2 = ""
            for w in words:
                cand = f"{line1} {w}".strip()
                if len(cand) <= max_chars or not line1:
                    line1 = cand
                else:
                    line2 = f"{line2} {w}".strip()
            lines = [line1] + ([line2] if line2 else [])

        y_offset = -((len(lines) * 10) / 2.0) - (5.0 if vh >= 48.0 else 0.0)
        if cat == "staircase":
            bg_w = min(vw - 6.0, max(58.0, max(len(l) for l in lines) * font_name * 0.60 + 12.0))
            bg_h = len(lines[:2]) * (font_name + 2) + (28.0 if vh >= 45.0 else 14.0)
            svg.append(
                f'<rect x="{cx - bg_w / 2:.1f}" y="{cy + y_offset - font_name - 2:.1f}" width="{bg_w:.1f}" height="{bg_h:.1f}" '
                f'fill="#FFF7ED" fill-opacity="0.96" stroke="#FED7AA" stroke-width="0.6" rx="4" />'
            )
        for idx, line in enumerate(lines[:2]):
            svg.append(
                f'<text x="{cx:.1f}" y="{cy + y_offset + idx * (font_name + 2):.1f}" '
                f'font-size="{font_name:.1f}" font-weight="700" fill="{theme["text"]}" text-anchor="middle">'
                f'{html.escape(line)}</text>'
            )

        dim_y = cy + y_offset + len(lines[:2]) * (font_name + 2) + 1.0
        if vh >= 34.0 and vw >= 38.0:
            svg.append(
                f'<text x="{cx:.1f}" y="{dim_y:.1f}" font-size="{font_dim:.1f}" font-weight="600" fill="{theme["sub"]}" text-anchor="middle">'
                f'{room.width:.1f} × {room.length:.1f} {unit}</text>'
            )
        if vh >= 56.0 and vw >= 54.0:
            svg.append(
                f'<text x="{cx:.1f}" y="{dim_y + font_dim + 3:.1f}" font-size="{max(6.5, font_dim - 0.8):.1f}" fill="#64748B" text-anchor="middle">'
                f'({room.area:.0f} {unit}²)</text>'
            )

    @classmethod
    def _render_access_road(
        cls,
        ox: float,
        oy: float,
        rw: float,
        rh: float,
        road_side: str,
        orient_label: str,
    ) -> str:
        """Draws the street road strip outside the ACTUAL compass-oriented entrance side."""
        parts: List[str] = []
        txt = html.escape(f"MAIN ACCESS ROAD / ENTRANCE ({orient_label})")
        if road_side == "bottom" or road_side == "south":
            ry = oy + rh + 14.0
            parts.append(f'<rect x="{ox:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="24" fill="#E2E8F0" rx="2" />')
            parts.append(
                f'<line x1="{ox:.1f}" y1="{ry + 12:.1f}" x2="{ox + rw:.1f}" y2="{ry + 12:.1f}" '
                f'stroke="#0284C7" stroke-width="2" stroke-dasharray="10,6" />'
            )
            parts.append(
                f'<text x="{ox + rw / 2:.1f}" y="{ry + 37:.1f}" font-size="11" font-weight="800" fill="#0369A1" text-anchor="middle">{txt}</text>'
            )
        elif road_side == "top" or road_side == "north":
            ry = oy - 38.0
            parts.append(f'<rect x="{ox:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="24" fill="#E2E8F0" rx="2" />')
            parts.append(
                f'<line x1="{ox:.1f}" y1="{ry + 12:.1f}" x2="{ox + rw:.1f}" y2="{ry + 12:.1f}" '
                f'stroke="#0284C7" stroke-width="2" stroke-dasharray="10,6" />'
            )
            parts.append(
                f'<text x="{ox + rw / 2:.1f}" y="{ry - 5:.1f}" font-size="11" font-weight="800" fill="#0369A1" text-anchor="middle">{txt}</text>'
            )
        elif road_side == "right" or road_side == "east":
            rx = ox + rw + 14.0
            cy = oy + rh / 2.0
            parts.append(f'<rect x="{rx:.1f}" y="{oy:.1f}" width="24" height="{rh:.1f}" fill="#E2E8F0" rx="2" />')
            parts.append(
                f'<line x1="{rx + 12:.1f}" y1="{oy:.1f}" x2="{rx + 12:.1f}" y2="{oy + rh:.1f}" '
                f'stroke="#0284C7" stroke-width="2" stroke-dasharray="10,6" />'
            )
            tx = rx + 39.0
            parts.append(
                f'<text x="{tx:.1f}" y="{cy:.1f}" font-size="11" font-weight="800" fill="#0369A1" text-anchor="middle" '
                f'transform="rotate(90 {tx:.1f} {cy:.1f})">{txt}</text>'
            )
        else:  # left / west
            rx = ox - 38.0
            cy = oy + rh / 2.0
            parts.append(f'<rect x="{rx:.1f}" y="{oy:.1f}" width="24" height="{rh:.1f}" fill="#E2E8F0" rx="2" />')
            parts.append(
                f'<line x1="{rx + 12:.1f}" y1="{oy:.1f}" x2="{rx + 12:.1f}" y2="{oy + rh:.1f}" '
                f'stroke="#0284C7" stroke-width="2" stroke-dasharray="10,6" />'
            )
            tx = rx - 8.0
            parts.append(
                f'<text x="{tx:.1f}" y="{cy:.1f}" font-size="11" font-weight="800" fill="#0369A1" text-anchor="middle" '
                f'transform="rotate(-90 {tx:.1f} {cy:.1f})">{txt}</text>'
            )
        return "".join(parts)

    @classmethod
    def _render_compass(
        cls, cx: float, cy: float, twist_deg: float, orientation: OrientationEnum
    ) -> str:
        """Draws a crisp oriented North Compass Rose (True North arrow always indicates North)."""
        return (
            f'<g transform="translate({cx:.1f},{cy:.1f}) rotate({twist_deg:.1f})">'
            f'<circle cx="0" cy="0" r="20" fill="#F8FAFC" stroke="#94A3B8" stroke-width="1.4"/>'
            f'<polygon points="0,-14 4.5,-2 -4.5,-2" fill="#DC2626"/>'
            f'<polygon points="0,14 4.5,2 -4.5,2" fill="#94A3B8"/>'
            f'<circle cx="0" cy="0" r="2" fill="#0F172A"/>'
            f'<text x="0" y="-15" font-size="8.5" font-weight="800" fill="#DC2626" text-anchor="middle">N</text>'
            f'</g>'
        )
