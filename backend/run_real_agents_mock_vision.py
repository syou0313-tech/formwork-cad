
import sys
import os
import asyncio
import json
import uuid
import logging
from unittest.mock import MagicMock
from datetime import datetime


# Set up path to allow imports from src
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

# --- ENV VAR SETUP ---
os.environ["GEMINI_API_KEY"] = "dummy_for_mock_test"

# Import Real Agents
from src.agents.beam_agent import BeamAgent
from src.agents.column_agent import ColumnAgent
from src.agents.doma_agent import DomaAgent
from src.agents.foundation_agent import FoundationAgent
from src.agents.foundation_beam_agent import FoundationBeamAgent
from src.agents.girder_agent import GirderAgent
from src.agents.grid_agent import GridAgent
from src.agents.parapet_agent import ParapetAgent
from src.agents.slab_agent import SlabAgent
from src.agents.stair_agent import StairAgent
from src.agents.wall_agent import WallAgent


from src.db.session import async_session_maker
from src.db.models import Project, Floor, Member

# Setup Logging
logging.basicConfig(level=logging.INFO)

# Mock Gemini Response Object
class MockGenerateContentResponse:
    def __init__(self, text_content):
        self.text = text_content
        self.usage_metadata = MagicMock()
        self.usage_metadata.total_token_count = 100

# Database Writer
class RealAgentDatabaseWriter:
    def __init__(self, project_name):
        self.project_name = project_name

    async def save_floor_results(self, floor_name, grid_result, agent_results):
        print(f"\n[DB] Saving Floor: {floor_name}...")
        async with async_session_maker() as db:
            try:
                # 1. Project
                from sqlalchemy import select
                from src.db.models import User


                # Fetch Test User
                stmt_u = select(User).where(User.email == "test@example.com")
                res_u = await db.execute(stmt_u)
                user = res_u.scalars().first()

                org_id = user.organization_id if user else None
                user_id = user.id if user else None

                stmt = select(Project).where(Project.name == self.project_name)
                res = await db.execute(stmt)
                project = res.scalars().first()
                if not project:
                    project = Project(
                        id=str(uuid.uuid4()),
                        name=self.project_name,
                        organization_id=org_id,
                        created_by=user_id
                    )
                    db.add(project)
                    await db.commit()
                    await db.refresh(project)
                else:
                    # Update existing project (in case it exists but unlinked)
                    if not project.organization_id and org_id:
                        project.organization_id = org_id
                        project.created_by = user_id
                        await db.commit()

                # 2. Floor
                elevations = {"Foundation": 0, "2F": 3500, "RF": 14000}
                elev = elevations.get(floor_name, 3500)
                stmt_f = select(Floor).where(Floor.project_id == project.id, Floor.name == floor_name)
                floor_obj = (await db.execute(stmt_f)).scalars().first()
                if not floor_obj:
                    floor_obj = Floor(id=str(uuid.uuid4()), project_id=project.id, name=floor_name, elevation=elev)
                    db.add(floor_obj)
                    await db.commit()
                    await db.refresh(floor_obj)

                # 3. Clear existing members on floor
                from sqlalchemy import delete
                await db.execute(delete(Member).where(Member.floor_id == floor_obj.id))

                # 4. Save Members
                count = 0
                scale = 100.0  # Fixed scale for mock

                all_results = [grid_result] + agent_results
                saved_labels = set()

                for agent_res in all_results:
                    if not agent_res: continue
                    print(f"  > Processing {agent_res.agent_name}: {len(agent_res.members)} members")

                    for m in agent_res.members:
                        if m.label in saved_labels: continue

                        cx = m.center[0] * scale
                        cy = m.center[1] * scale * -1 # Y-flip

                        if m.geometry:
                             scaled_coords = [(p[0]*scale, p[1]*scale * -1) for p in m.geometry]
                             if scaled_coords[0] != scaled_coords[-1]:
                                 scaled_coords.append(scaled_coords[0])
                             wkt_pairs = [f"{c[0]} {c[1]}" for c in scaled_coords]
                             wkt = f"POLYGON(({', '.join(wkt_pairs)}))"
                        else:
                             w, d = (m.width_mm or 500), (m.depth_mm or 500)
                             coords = [
                                 (cx-w/2, cy+d/2), (cx+w/2, cy+d/2),
                                 (cx+w/2, cy-d/2), (cx-w/2, cy-d/2), (cx-w/2, cy+d/2)
                             ]
                             wkt_pairs = [f"{c[0]} {c[1]}" for c in coords]
                             wkt = f"POLYGON(({', '.join(wkt_pairs)}))"

                        a_name = agent_res.agent_name
                        db_type = "OTH"
                        if "Grid" in a_name:
                            db_type = "grid_line"
                        elif "Column" in a_name:
                            db_type = "COL"
                        elif "Girder" in a_name:
                            db_type = "GIR"
                        elif "Beam" in a_name:
                            db_type = "BEM"
                        elif "Slab" in a_name:
                            db_type = "SLB"
                        elif "Wall" in a_name:
                            db_type = "WAL"
                        elif "FoundationBeam" in a_name:
                            db_type = "FGB"
                        elif "Foundation" in a_name:
                            db_type = "FND"
                        elif "Doma" in a_name:
                            db_type = "DOM"
                        elif "Stair" in a_name:
                            db_type = "STR"
                        elif "Parapet" in a_name:
                            db_type = "PAR"

                        if db_type == "grid_line":
                            from src.db.models import Grid
                            axis = "X" if m.label.startswith("X") else "Y"
                            # cx and cy are already scaled.
                            coord = cx if axis == "X" else cy

                            new_grid = Grid(
                                id=str(uuid.uuid4()),
                                floor_id=floor_obj.id,
                                axis_type=axis,
                                label=m.label,
                                coordinate=coord,
                                geometry=None
                            )
                            db.add(new_grid)
                            saved_labels.add(m.label)
                            count += 1
                            continue

                        new_member = Member(
                            id=str(uuid.uuid4()),
                            floor_id=floor_obj.id,
                            type=db_type,
                            name=m.label,
                            geometry=wkt,
                            width=m.width_mm or 0,
                            depth=m.depth_mm or 0,
                            height=3500,
                            pos_x=cx,
                            pos_y=cy,
                            pos_z=elev,
                            confidence_score=getattr(m, 'confidence', 0.0)
                        )
                        db.add(new_member)
                        saved_labels.add(m.label)
                        count += 1

                await db.commit()
                print(f"[DB] Saved {count} members for {floor_name}")

            except Exception as e:
                print(f"[Error] DB Save failed: {e}")
                await db.rollback()
                raise e

# --- Simulated Agent Brains ---

class SimulatedBrainBase:
    def generate(self, agent_name, context):
        raise NotImplementedError

class GridBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        members = []
        # Generate X Grids (X1 - X10)
        # Inteval 100
        for i in range(1, 11):
            x = i * 100
            label = f"X{i}"
            geom = [[x, 50], [x, 650]]  # Scan range Y: 50~650
            members.append({
                "label": label,
                "center": [x, 350],
                "geometry": geom,
                "confidence": 0.99
            })

        # Generate Y Grids (Y1 - Y6)
        # Interval 100
        for i in range(1, 7):
            y = i * 100
            label = f"Y{i}"
            geom = [[50, y], [1050, y]]  # Scan range X: 50~1050
            members.append({
                "label": label,
                "center": [550, y],
                "geometry": geom,
                "confidence": 0.99
            })

        return {"reasoning": {}, "members": members}

class ColumnBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        grid_res = context.get('grids')
        if not grid_res or not hasattr(grid_res, 'members'):
            return {"reasoning": {}, "members": []}

        x_lines = [m for m in grid_res.members if m.label.startswith("X")]
        y_lines = [m for m in grid_res.members if m.label.startswith("Y")]

        members = []
        count = 0
        for xg in x_lines:
            gx = xg.center[0]
            for yg in y_lines:
                gy = yg.center[1]
                count += 1
                label = f"C{count}"
                geom = [[gx-3, gy-3], [gx+3, gy-3], [gx+3, gy+3], [gx-3, gy+3], [gx-3, gy-3]]
                members.append({
                    "type": "COLUMN",
                    "label": label, "center": [gx, gy], "geometry": geom,
                    "width_mm": 600, "depth_mm": 600, "confidence": 0.99
                })
        return {"reasoning": {"step3": f"Placed {len(members)} columns"}, "members": members}

class GirderBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        cols = context.get('columns', [])
        cols_by_y = {}
        cols_by_x = {}
        for c in cols:
            cx, cy = c.center
            ry, rx = int(round(cy)), int(round(cx))
            if ry not in cols_by_y:
                cols_by_y[ry] = []
            cols_by_y[ry].append(c)
            if rx not in cols_by_x:
                cols_by_x[rx] = []
            cols_by_x[rx].append(c)

        members = []
        # X Girders
        for ry, row in cols_by_y.items():
            row.sort(key=lambda x: x.center[0])
            for i in range(len(row)-1):
                c1, c2 = row[i], row[i+1]
                if (c2.center[0] - c1.center[0]) > 150:
                    continue
                sx, ex = c1.center[0] + 3.0, c2.center[0] - 3.0
                geom = [[sx, ry-2.0], [ex, ry-2.0], [ex, ry+2.0], [sx, ry+2.0], [sx, ry-2.0]]
                label = f"Gx{len(members)+1}"
                members.append({
                    "type": "GIRDER",
                    "label": label,
                    "center": [(sx+ex)/2, ry],
                    "geometry": geom,
                    "width_mm": 400,
                    "depth_mm": 800,
                    "confidence": 0.95
                })
        # Y Girders
        for rx, row in cols_by_x.items():
            row.sort(key=lambda x: x.center[1])
            for i in range(len(row)-1):
                c1, c2 = row[i], row[i+1]
                if (c2.center[1]-c1.center[1]) > 150:
                    continue
                sy, ey = c1.center[1]+3.0, c2.center[1]-3.0
                geom = [[rx-2.0, sy], [rx+2.0, sy], [rx+2.0, ey], [rx-2.0, ey], [rx-2.0, sy]]
                label = f"Gy{len(members)+1}"
                members.append({
                    "type": "GIRDER",
                    "label": label,
                    "center": [rx, (sy+ey)/2],
                    "geometry": geom,
                    "width_mm": 400,
                    "depth_mm": 800,
                    "confidence": 0.95
                })
        return {"reasoning": {}, "members": members}

class BeamBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Place a beam in the middle of standard bays
        # Need Girders to define Y-bounds
        girders = context.get('girders', [])
        if not girders:
            return {"reasoning": {}, "members": []}

        # Group girders by Y (Row)
        rows = sorted(list(set([g.center[1] for g in girders])))
        if len(rows) < 2:
            return {"reasoning": {}, "members": []}

        # Define X-bays based on assumed column span (every 100 unit = 10m)
        # Mock logic: Place beam at X=150, 250, 350... (Midpoints of 100, 200, 300...)
        # We can scan X range from min to max X of girders
        # min_x = min([g.center[0] for g in girders])
        max_x = max([g.center[0] for g in girders])

        members = []
        count = 0

        # Iterate Row Gaps (Y intervals)
        for i in range(len(rows)-1):
            y_start = rows[i]
            y_end = rows[i+1]
            mid_y = (y_start + y_end) / 2

            # Iterate X Bays (e.g. 100-200, 200-300...)
            # Assuming grids are at 100, 200, 300... so beams at 150, 250...
            current_x = 150 # Start midpoint
            while current_x < max_x:
                # Beam Geometry
                bx = current_x
                sy = y_start + 2.0 # Clear girder width
                ey = y_end - 2.0

                geom = [[bx-1.5, sy], [bx+1.5, sy], [bx+1.5, ey], [bx-1.5, ey], [bx-1.5, sy]]
                count += 1
                label = f"B{count}"
                members.append({
                    "type": "BEAM",
                    "label": label,
                    "center": [bx, mid_y],
                    "geometry": geom,
                    "width_mm": 300,
                    "depth_mm": 600,
                    "confidence": 0.90
                })

                current_x += 100 # Next bay

        return {"reasoning": {}, "members": members}

class SlabBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # DYNAMIC SLAB GENERATION (TRUTH MODE)
        # Previously hardcoded x_bounds were a "lie" (assumption).
        # Now, we strictly calculate available bays from the Context (Columns + Beams).

        # 1. Inspect Context
        cols = context.get('columns', []) # Defines main grid lines
        beams = context.get('beams', [])   # Defines sub-dividers
        girders = context.get('girders', []) # Defines Y-bounds

        if not cols or not girders:
            return {
                "reasoning": {
                    "error": "Insufficient structure (missing cols/girders) to form slabs"
                },
                "members": []
            }

        # 2. Determine Y-Bounds (Floor Depth) from Girders
        # Group girders by Y to find Top/Bottom lines
        ys = sorted(list(set([g.center[1] for g in girders])))
        # simplistic strategy: fill between sequential girder lines?
        # Simulation has girders at Y=100 and Y=200 for simplicity.
        # We need pairs.
        y_intervals = []
        for i in range(len(ys)-1):
            y_intervals.append((ys[i], ys[i+1]))

        if not y_intervals:
            # Fallback if only 1 girder line? Unlikely in this mock 2x1 span.
            # Mock structure is Y=100, Y=200.
            y_intervals = [(100.0, 200.0)]

        members = []
        slab_count = 0

        # 3. Determine X-Intervals for each Y-band
        for (y_start, y_end) in y_intervals:
            # Find all vertical dividers (Cols and Beams) in this Y-band
            # Cols are at Y=100 and 200... essentially they bound the Y-band.
            # Beams are inside the Y-band.

            # X Coordinates
            x_coords = []

            # Add Columns (Main Structure) - Assume they bound the slab X
            for c in cols:
                # Filter cols that are relevant to this Y-band (on the edges)
                # Simple Logic: All columns define the Grid X.
                x_coords.append({"x": c.center[0], "type": "COL", "width": c.width_mm or 600})

            # Add Beams (Sub Structure)
            for b in beams:
                # Check if beam is within this Y-interval
                if y_start < b.center[1] < y_end: # Usually beams span the Y-interval
                    x_coords.append({"x": b.center[0], "type": "BEM", "width": b.width_mm or 300})

            # Sort and De-duplicate by X
            # Use dictionary to dedup by int(x)
            unique_x = {}
            for item in x_coords:
                k = int(round(item["x"]))
                if k not in unique_x:
                    unique_x[k] = item

            sorted_x = sorted(unique_x.values(), key=lambda v: v["x"])

            # Generate Slabs in intervals
            for i in range(len(sorted_x)-1):
                left_item = sorted_x[i]
                right_item = sorted_x[i+1]

                start_x = left_item["x"]
                end_x = right_item["x"]

                # Check Span
                span = end_x - start_x
                if span < 10.0:
                    continue  # Too small (<1m)

                # Calculate Clear Span (Geometric Integrity)
                # Convert mm width to coordinate units (1 unit = 100mm)
                # Left Offset = Half width of left item
                l_offset = (left_item["width"] / 100.0) / 2
                # Right Offset = Half width of right item
                r_offset = (right_item["width"] / 100.0) / 2

                # Girder Offset for Y (Top/Bottom)
                # Assumed Girder Width 400mm -> 2.0 unit half-width
                y_offset = 2.0

                real_sx = start_x + l_offset
                real_ex = end_x - r_offset
                real_sy = y_start + y_offset
                real_ey = y_end - y_offset

                slab_count += 1
                label = f"S{slab_count}"

                geom = [
                    [real_sx, real_sy], [real_ex, real_sy],
                    [real_ex, real_ey], [real_sx, real_ey],
                    [real_sx, real_sy]
                ]

                members.append({
                    "type": "SLAB",
                    "label": label,
                    "center": [(real_sx+real_ex)/2, (real_sy+real_ey)/2],
                    "geometry": geom,
                    "width_mm": 0, "depth_mm": 150, "confidence": 0.98
                })

        return {
            "reasoning": {
                "step1": f"Found {len(cols)} Cols, {len(beams)} Beams",
                "step2": "Sorted X-coordinates to define bays",
                "step3": "Generated Slabs fitting available gaps"
            },
            "members": members
        }

class AuditBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        all_members = []
        for v in context.values():
            if isinstance(v, list):
                all_members.extend(v)
            elif hasattr(v, 'members'):
                all_members.extend(v.members)

        report = []
        report.append(f"AUDIT REPORT: {len(all_members)} members total.")

        # Verify Slab Clearance
        slabs = [m for m in all_members if hasattr(m, 'label') and m.label.startswith("S")]
        if len(slabs) > 0:
            report.append(f"  [OK] Slab Coverage: {len(slabs)} Slabs found.")
        else:
            report.append("  [WARN] Slab Coverage mismatch: No slabs found.")

        print("\n\033[93m[AuditAgent Log]\033[0m")  # Yellow
        for line in report:
            print(f"  {line}")

        return {"reasoning": {"report": report}, "members": []}

class WallBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Generate walls along Y1 and Y-Max grid lines
        grid_res = context.get('grids', {})
        if not grid_res:
            return {"reasoning": {}, "members": []}

        y_lines = [m for m in grid_res.members if m.label.startswith("Y")]
        if not y_lines:
            return {"reasoning": {}, "members": []}

        min_y = min([m.center[1] for m in y_lines])
        max_y = max([m.center[1] for m in y_lines])

        # X range
        x_lines = [m for m in grid_res.members if m.label.startswith("X")]
        if not x_lines:
            return {"reasoning": {}, "members": []}
        min_x = min([m.center[0] for m in x_lines])
        max_x = max([m.center[0] for m in x_lines])

        members = []

        # Wall 1: Bottom (Y1)
        w1_geom = [
            [min_x, min_y-10], [max_x, min_y-10],
            [max_x, min_y+10], [min_x, min_y+10],
            [min_x, min_y-10]
        ]
        members.append({
            "type": "WALL",
            "label": "W1",
            "center": [(min_x+max_x)/2, min_y],
            "geometry": w1_geom,
            "width_mm": 200,
            "depth_mm": 0,
            "confidence": 0.95
        })

        # Wall 2: Top (Y-Max)
        w2_geom = [
            [min_x, max_y-10], [max_x, max_y-10],
            [max_x, max_y+10], [min_x, max_y+10],
            [min_x, max_y-10]
        ]
        members.append({
            "type": "WALL",
            "label": "W2",
            "center": [(min_x+max_x)/2, max_y],
            "geometry": w2_geom,
            "width_mm": 200,
            "depth_mm": 0,
            "confidence": 0.95
        })

        return { "reasoning": {}, "members": members }

class FoundationBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        cols = context.get('columns', [])
        members = []
        for c in cols:
            cx, cy = c.center
            geom = [[cx-6, cy-6], [cx+6, cy-6], [cx+6, cy+6], [cx-6, cy+6], [cx-6, cy-6]]
            members.append({
                "type": "FOUNDATION",
                "label": f"F{c.label[1:]}",
                "center": [cx, cy],
                "geometry": geom,
                "width_mm": 1200,
                "depth_mm": 1200,
                "confidence": 0.95
            })
        return {"reasoning": {}, "members": members}

class FoundationBeamBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Similar to Girder but FG
        cols = context.get('columns', [])
        cols_by_y = {}
        for c in cols:
             ry = int(round(c.center[1]))
             if ry not in cols_by_y:
                 cols_by_y[ry] = []
             cols_by_y[ry].append(c)
        members = []
        for ry, row in cols_by_y.items():
            row.sort(key=lambda x: x.center[0])
            for i in range(len(row)-1):
                c1, c2 = row[i], row[i+1]
                if (c2.center[0] - c1.center[0]) > 200:
                    continue
                sx, ex = c1.center[0], c2.center[0]
                geom = [[sx, ry-2.25], [ex, ry-2.25], [ex, ry+2.25], [sx, ry+2.25], [sx, ry-2.25]]
                members.append({
                    "type": "FOUNDATION_BEAM",
                    "label": f"FGx{len(members)+1}",
                    "center": [(sx+ex)/2, ry],
                    "geometry": geom,
                    "width_mm": 450,
                    "depth_mm": 900,
                    "confidence": 0.9
                })
        return {"reasoning": {}, "members": members}

class DomaBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        members = [{
            "type": "DOMA",
            "label": "DOM1",
            "center": [200, 150],
            "geometry": [[100, 100], [300, 100], [300, 200], [100, 200], [100, 100]],
            "width_mm": 0,
            "depth_mm": 200,
            "confidence": 0.9
        }]
        return {"reasoning": {}, "members": members}

class StairBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        cx, cy = 280, 120
        geom = [[cx-15, cy-30], [cx+15, cy-30], [cx+15, cy+30], [cx-15, cy+30], [cx-15, cy-30]]
        members = [{
            "type": "STAIR",
            "label": "STR1",
            "center": [cx, cy],
            "geometry": geom,
            "width_mm": 3000,
            "depth_mm": 6000,
            "confidence": 0.95
        }]
        return {"reasoning": {}, "members": members}

class ParapetBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        geom = [[90, 90], [310, 90], [310, 210], [90, 210], [90, 90]]
        members = [{
            "type": "PARAPET",
            "label": "PAR1",
            "center": [200, 150],
            "geometry": geom,
            "width_mm": 150,
            "depth_mm": 1200,
            "confidence": 0.9
        }]
        return {"reasoning": {}, "members": members}


class PitBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Pit typically near foundation
        members = [{
            "type": "PIT",
            "label": "PIT1",
            "center": [150, 150],
            "geometry": [[140, 140], [160, 140], [160, 160], [140, 160], [140, 140]],
            "width_mm": 2000,
            "depth_mm": 2000,
            "confidence": 0.85
        }]
        return {"reasoning": {}, "members": members}


class EaveBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Eave (庇) - horizontal projection from wall
        members = [{
            "type": "EAVE",
            "label": "EVE1",
            "center": [200, 90],
            "geometry": [[100, 85], [300, 85], [300, 95], [100, 95], [100, 85]],
            "width_mm": 1000,
            "depth_mm": 200,
            "confidence": 0.85
        }]
        return {"reasoning": {}, "members": members}


class HandrailWallBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Handrail wall (手摺壁) - low wall on balcony/stairs
        members = [{
            "type": "HANDRAIL_WALL",
            "label": "HRW1",
            "center": [250, 180],
            "geometry": [[200, 175], [300, 175], [300, 185], [200, 185], [200, 175]],
            "width_mm": 150,
            "depth_mm": 1100,
            "confidence": 0.85
        }]
        return {"reasoning": {}, "members": members}


class WallOpeningBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Wall openings (doors, windows) - these become Opening records
        members = [{
            "type": "WALL_OPENING",
            "label": "AW1",
            "center": [200, 100],
            "geometry": [[195, 95], [205, 95], [205, 105], [195, 105], [195, 95]],
            "opening_type": "AW",
            "width_mm": 1000,
            "height_mm": 2000,
            "confidence": 0.9
        }]
        return {"reasoning": {}, "members": members}


class SlabOpeningBrain(SimulatedBrainBase):
    def generate(self, agent_name, context):
        # Slab openings (floor penetrations)
        members = [{
            "type": "SLAB_OPENING",
            "label": "SO1",
            "center": [180, 140],
            "geometry": [[175, 135], [185, 135], [185, 145], [175, 145], [175, 135]],
            "opening_type": "SLAB",
            "width_mm": 500,
            "height_mm": 500,
            "confidence": 0.85
        }]
        return {"reasoning": {}, "members": members}


def get_brain(agent_name):
    if "Grid" in agent_name:
        return GridBrain()
    if "Column" in agent_name:
        return ColumnBrain()
    if "Girder" in agent_name:
        return GirderBrain()
    if "Beam" in agent_name:
        return BeamBrain()
    if "SlabOpening" in agent_name:
        return SlabOpeningBrain()
    if "Slab" in agent_name:
        return SlabBrain()
    if "WallOpening" in agent_name:
        return WallOpeningBrain()
    if "HandrailWall" in agent_name:
        return HandrailWallBrain()
    if "Wall" in agent_name:
        return WallBrain()
    if "FoundationBeam" in agent_name:
        return FoundationBeamBrain()
    if "Foundation" in agent_name:
        return FoundationBrain()
    if "Doma" in agent_name:
        return DomaBrain()
    if "Stair" in agent_name:
        return StairBrain()
    if "Parapet" in agent_name:
        return ParapetBrain()
    if "Pit" in agent_name:
        return PitBrain()
    if "Eave" in agent_name:
        return EaveBrain()
    if "Audit" in agent_name:
        return AuditBrain()
    return SimulatedBrainBase()


class BrainAdapterModel:
    def __init__(self, agent_name, context):
        self.agent_name = agent_name
        self.context = context
        self.brain = get_brain(agent_name)
    def generate_content(self, contents, **kwargs):
        result_data = self.brain.generate(self.agent_name, self.context)
        response_text = f"```json\n{json.dumps(result_data, ensure_ascii=False)}\n```"
        return MockGenerateContentResponse(response_text)

async def main():
    print("=== Real Agent Integration Test (Perfect Estimation Ready) ===")
    floors = ["Foundation", "2F", "RF"]
    writer = RealAgentDatabaseWriter("新栄1丁目 (Perfect Agent Simulation)")
    dummy_img = "backend/uploads/dummy.png"
    if not os.path.exists(dummy_img):
        os.makedirs("backend/uploads", exist_ok=True)
        open(dummy_img, "wb").write(b"dummy")
    from src.agents.audit_agent import AuditAgent

    for floor in floors:
        print(f"\n--- Testing Agents on Floor: {floor} ---")
        grid_agent = GridAgent()
        col_agent = ColumnAgent()
        wall_agent = WallAgent()
        gir_agent = GirderAgent()
        beam_agent = BeamAgent()
        slab_agent = SlabAgent()
        fdn_agent = FoundationAgent()
        fg_agent = FoundationBeamAgent()
        doma_agent = DomaAgent()
        stair_agent = StairAgent()
        par_agent = ParapetAgent()
        audit_agent = AuditAgent()

        context_store = {"grids": None, "columns": [], "girders": [], "beams": [], "slabs": []}

        # Inject Brains
        grid_agent.model = BrainAdapterModel("GridAgent", context_store)
        col_agent.model = BrainAdapterModel("ColumnAgent", context_store)
        wall_agent.model = BrainAdapterModel("WallAgent", context_store)
        gir_agent.model = BrainAdapterModel("GirderAgent", context_store)
        beam_agent.model = BrainAdapterModel("BeamAgent", context_store)
        slab_agent.model = BrainAdapterModel("SlabAgent", context_store)
        fdn_agent.model = BrainAdapterModel("FoundationAgent", context_store)
        fg_agent.model = BrainAdapterModel("FoundationBeamAgent", context_store)
        doma_agent.model = BrainAdapterModel("DomaAgent", context_store)
        stair_agent.model = BrainAdapterModel("StairAgent", context_store)
        par_agent.model = BrainAdapterModel("ParapetAgent", context_store)
        audit_agent.model = BrainAdapterModel("AuditAgent", context_store)

        # 1. Grid
        print("  > Running GridBrain...")
        grid_res = await grid_agent.analyze_image(dummy_img)
        context_store["grids"] = grid_res
        grid_dict = {}
        if grid_res and hasattr(grid_res, 'members'):
            grid_dict = {"grids": {"X": [m.label for m in grid_res.members if m.label.startswith("X")], "Y": [m.label for m in grid_res.members if m.label.startswith("Y")]}}

        # 2. Structure
        print("  > Running ColumnBrain...")
        col_res = await col_agent.analyze_image(dummy_img, context=grid_dict)
        context_store["columns"] = col_res.members if col_res else []
        col_labels = [m.label for m in context_store["columns"]]

        print("  > Running WallBrain...")
        wall_res = await wall_agent.analyze_image(dummy_img)

        # 3. Floor Logic
        gir_res = None
        beam_res = None
        slab_res = None
        fdn_res = None
        fg_res = None
        doma_res = None
        par_res = None

        upper_context = grid_dict.copy()
        upper_context["columns"] = col_labels

        if floor == "Foundation":
            print("  > Running FoundationBrain...")
            fdn_res = await fdn_agent.analyze_image(dummy_img, context={"columns": col_labels})
            print("  > Running FoundationBeamBrain...")
            fg_res = await fg_agent.analyze_image(dummy_img, context={"columns": col_labels})
            print("  > Running DomaBrain...")
            doma_res = await doma_agent.analyze_image(dummy_img)

        else:
            print("  > Running GirderBrain...")
            gir_res = await gir_agent.analyze_image(dummy_img, context=upper_context)
            context_store["girders"] = gir_res.members if gir_res else []

            if floor != "RF":
                print("  > Running BeamBrain...")
                beam_res = await beam_agent.analyze_image(dummy_img, context={"girders": [m.label for m in context_store["girders"]]})
                context_store["beams"] = beam_res.members if beam_res else []

            print("  > Running SlabBrain...")
            # Use RAW members for calc
            slab_context = {"girders": context_store["girders"], "beams": context_store.get("beams", [])}
            slab_res = await slab_agent.analyze_image(dummy_img, context=slab_context)
            context_store["slabs"] = slab_res.members if slab_res else []

            if floor == "RF":
                 print("  > Running ParapetBrain...")
                 par_res = await par_agent.analyze_image(dummy_img)

        print("  > Running StairBrain...")
        stair_res = await stair_agent.analyze_image(dummy_img)

        # 4. Audit
        print("  > Running AuditBrain...")
        audit_context = {
            "Grid": grid_res, "Column": col_res, "Girder": gir_res, "Beam": beam_res, "Slab": slab_res,
            "Foundation": fdn_res, "FG": fg_res, "Doma": doma_res, "Stair": stair_res, "Parapet": par_res
        }
        await audit_agent.analyze_image(dummy_img, context=audit_context)

        results_map = {
            "Grid": grid_res, "Column": col_res, "Wall": wall_res,
            "Girder": gir_res, "Beam": beam_res, "Slab": slab_res,
            "Foundation": fdn_res, "FoundationBeam": fg_res, "Doma": doma_res,
            "Stair": stair_res, "Parapet": par_res
        }
        final_members = []
        for v in results_map.values():
            if v and hasattr(v, 'members') and v.members: final_members.append(v)

        await writer.save_floor_results(floor, grid_res, [r for r in final_members if r != grid_res])

if __name__ == "__main__":
    asyncio.run(main())
