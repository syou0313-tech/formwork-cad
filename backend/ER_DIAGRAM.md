# AtomicSFA / Formwork CAD - ER Diagram

This document outlines the Entity-Relationship (ER) diagram for the application based on `backend/src/db/models.py`.

## Core Relationships

- **Multi-tenancy**: `Organization` is the root entity. `User`s and `Project`s belong to an `Organization`.
- **Project Structure**: `Project` -> `Floor` -> `Member`.
- **Geometry & Calculation**: `Member`s have `Geometry` (PostGIS) and `CalculationResult`s.
- **Audit**: `CalculationReason` tracks the logic behind every calculation.

## Mermaid Diagram

```mermaid
erDiagram
    %% Identity & Access Management
    Organization ||--o{ User : "has members"
    Organization ||--o{ Project : "owns"
    Organization ||--o{ Invitation : "issues"
    
    User ||--o{ RefreshToken : "has"
    User ||--o{ Project : "creates"
    User ||--o{ Invitation : "sends"
    
    %% Project Structure
    Project ||--o{ Floor : "contains"
    Project ||--o{ Snapshot : "has"
    Project ||--o{ Anchor : "defined by"
    Project ||--o{ CalculationHistory : "logs history"
    Project ||--o{ CalculationReason : "audit logs"

    Floor ||--o{ Grid : "has"
    Floor ||--o{ Member : "contains"

    %% Member Relationships
    Member ||--o{ Opening : "has"
    Member ||--o{ Rebar : "reinforced by"
    Member ||--o{ Member : "parent-child (hierarchy)"
    
    %% Grid References
    Member }|--|| Grid : "snaps to X"
    Member }|--|| Grid : "snaps to Y"

    %% Detailed Entity Attributes

    Organization {
        UUID id PK
        String name
        String slug "Unique URL identifier"
        Boolean is_active
    }

    User {
        UUID id PK
        UUID organization_id FK
        String email
        String role "member, admin"
        String hashed_password
    }

    Project {
        UUID id PK
        UUID organization_id FK
        String name
        JSONB settings "Safety factors, status"
    }

    Floor {
        UUID id PK
        UUID project_id FK
        String name
        Float elevation
    }

    Grid {
        UUID id PK
        UUID floor_id FK
        String axis_type "X or Y"
        String label
        Float coordinate
    }

    Member {
        UUID id PK
        UUID floor_id FK
        UUID grid_id_x FK
        UUID grid_id_y FK
        String type "Column, Beam, Wall, Slab"
        String name
        Float width
        Float height
        Float depth
        Float pos_x
        Float pos_y
        Float pos_z
        UUID parent_member_id FK "For openings/features"
        Geometry geometry "2D Polygon"
        Geometry solid_geometry "3D PolyhedralSurface"
        Float concrete_volume
        Float formwork_area
    }

    Opening {
        UUID id PK
        UUID member_id FK
        String type "Window, Door"
        Float width
        Float height
        Float area
        Boolean is_deducted
    }

    Rebar {
        UUID id PK
        UUID member_id FK
        String position "Main, Stirrup"
        Integer diameter
        Integer quantity
        Float length
        Float weight
    }

    Anchor {
        UUID id PK
        UUID project_id FK
        String type "WIDTH, DEPTH"
        Float length
        Float start_x
        Float start_y
        Float end_x
        Float end_y
    }

    CalculationHistory {
        UUID id PK
        UUID project_id FK
        Float total_formwork_area
        Float total_concrete_volume
        JSONB detail_json
    }

    CalculationReason {
        UUID id PK
        UUID project_id FK
        UUID member_id FK
        String calculation_type
        String rule_applied
        Float output_value
        String reasoning
    }
```
