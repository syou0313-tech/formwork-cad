# SFCGAL Strict Calculation Implementation Plan

## Overview

Implement strict 3D formwork calculation based on "Public Building Construction Quantity Accumulation Standards".
Replacing 2D approximation with **PostGIS SFCGAL (PolyhedralSurfaceZ)** boolean operations.

## 1. Database Infrastructure

### 1.1 Enable Extensions

High priority: Enable `postgis_sfcgal`.

```sql
CREATE EXTENSION IF NOT EXISTS postgis_sfcgal;
```

### 1.2 Schema Migration

Add 3D geometry columns to `members` table.

- `solid_geom`: GEOMETRY(PolyhedralSurfaceZ, 4326) - The detailed 3D solid representation.
- `effective_geom`: GEOMETRY(PolyhedralSurfaceZ, 4326) - The result after boolean subtractions.

> [!NOTE]
> We retain the original `geometry` column (Polygon/2D) for backward compatibility and 2D Plan View rendering.

## 2. Logic Implementation (SQL Functions)

We will encapsulate logic in PL/pgSQL functions for robustness and performance.

### 2.1 `generate_solid(member_id)`

- Input: `member_id`
- Logic: Takes `width`, `depth`, `height` and `pos_x/y/z` to create a `PolyhedralSurfaceZ`.
- Uses `ST_Extrude` on base polygon or direct construction.
- **Validation**: `ST_IsSolid` check.

### 2.2 `calculate_net_geometry(project_id)`

The core "Winning/Losing" logic.

- Order: COL > GIR > BEM > WAL > SLB.
- Logic:
  1. **Reset**: Clear `effective_geom`.
  2. **Columns**: `effective_geom` = `solid_geom`.
  3. **Girders**: `solid_geom` - `(Union of COL)` = `effective_geom`.
  4. **Beams**: `solid_geom` - `(Union of COL + GIR)` = `effective_geom`.
  5. **Walls/Slabs**: Cascade subtraction.
- Uses: `ST_3DDifference`.

### 2.3 `calculate_formwork_areas(project_id)`

Calculates precise areas from `net_geom`.

- **Explode**: `ST_Dump` solid into faces.
- **Normal Analysis**: Detect Top/Bottom/Side.
- **Intersections**: Detect touching faces (e.g., Slab touching Beam side).
- **Rule Application**:
  - Openings: Check 0.5m2 rule.
  - Return: Total Formwork Area per member.

## 3. Backend Service Integration

### 3.1 `CalculationService` Update

- Call `calculate_net_geometry` stored procedure.
- Call `calculate_formwork_areas` stored procedure.
- Fetch results and map to API response.

### 3.2 `Members` API Update

- When creating/updating members, trigger `generate_solid` (or do it in Python).
- *Recommendation*: Python calculates the initial logic, but let PostGIS handle the heavy lifting.

## 4. Workflows

### Phase 1: Infrastructure & Data Migration

- Add columns.
- Populate `solid_geom` for existing data (Backfill script).

### Phase 2: Core Logic

- Implement `ST_3DDifference` workflow.
- Verify basic "Column vs Beam" subtraction.

### Phase 3: Advanced Rules

- Face analysis (Normals).
- Contact detection.
- 0.5m2 rules.

## 5. Verification

- **Visual**: Export `effective_geom` as GeoJSON/GLTF and view in 3D.
- **Quantitative**: Compare simple case (1 Col + 1 Beam) against hand calculation.
