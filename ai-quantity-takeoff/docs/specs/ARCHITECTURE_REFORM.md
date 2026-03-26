# Web-based CAD Construction Estimation Software: Architecture Backend Migration and Frontend Modernization Report

## 1. Executive Summary

This report analyzes and proposes a strategic migration from a "Thick Backend" to a modern "Thick Client" and "Rich Internet Application (RIA)" model for web-based CAD construction estimation software.

### Core Pillars of Success

1. **Frontend Sovereignty**: Shift from server-side rendering to "Thick Client" using object-oriented canvas libraries (Fabric.js).
2. **Database-Centric Processing**: Offload heavy geometric Boolean operations (Difference, Union, Intersection) from Application Layer (Python/Shapely) to Data Layer (PostGIS).
3. **Auditable State Management**: Hybrid model of client-side Command Pattern for immediate feedback and server-side Event Sourcing (PostgreSQL JSONB) for auditability.

## 2. Architecture Paradigm Shift

### 2.1 Legacy: Thick Backend

* **Bottleneck**: Server handles logic, geometry, and rendering.
* **Issues**: High latency, poor scalability, no offline capability.

### 2.2 Target: Thick Client (RIA)

* **Structure**: Server = Data persistence + Batch calc. Client = UI/Logic/Rendering.
* **Benefits**: GPU acceleration, low latency, distributed processing.

### 2.3 Comparison

| Feature | Thick Backend | Thick Client |
| :--- | :--- | :--- |
| Processing | Server (CPU) | Client (Browser/GPU) |
| Rendering | Server (Image/HTML) | Client (Canvas/WebGL) |
| Latency | High (Roundtrip) | Low (Local) |

### 2.4 BFF (Backend for Frontend)

* **Role**: Abstract different frontends (Desktop, Mobile) and convert implementation-efficient formats (WKB) to frontend-friendly formats (GeoJSON/MVT).

## 3. Frontend Engineering

### 3.1 Rendering Engine: Fabric.js vs MapLibre

* **Fabric.js**: Best for Indoor/Floor plans (high interaction, object-oriented).
* **MapLibre**: Best for Site plans/GIS (large scale, vector tiles).
* **Hybrid Strategy**: Fabric.js for editing, MapLibre for referencing.

### 3.2 Optimization for >10,000 Objects

* **Viewport Culling**: Render only what intersects the viewport.
* **Client-side QuadTree**: Spatial index for fast culling queries.
* **Virtualization**: Virtualize DOM lists (layers, sheets).
* **Fabric.js Tuning**: `renderOnAddRemove = false`, `enlivenObjects`, Smart `objectCaching`.

### 3.3 React Architecture

* **Uncontrolled Component**: Do not manage Canvas state in React State. Use refs and custom hooks (`useFabricCanvas`).

## 4. Backend Spatial Processing: PostGIS

### 4.1 Performance: DB vs App

* **Benchmark**: PostGIS (86s) vs Shapely (417s) - ~5x faster.
* **Why**: No data serialization overhead, native C++ (GEOS), spatial indexing (GiST).

### 4.2 Optimization Strategies

* **ST_Difference**: Use set-based SQL for deducting columns/walls from rooms.
* **Bulk Updates**: Use correlated subqueries for mass updates.

### 4.3 Data Transfer

* **Editing**: GeoJSON (via `ST_AsGeoJSON`) for full fidelity.
* **Viewing**: Vector Tiles (MVT via `ST_AsMVT`) for performance.

## 5. State Management & Persistence

### 5.1 Client: Command Pattern

* Immediate Undo/Redo in browser memory.

### 5.2 Server: Event Sourcing

* Store "Events" (WALL_MOVED, WALL_CREATED) in PostgreSQL JSONB.
* Ensures auditability and crash recovery.

## 6. Migration Strategy

### 6.1 SQLAlchemy & GeoAlchemy2

* Use `Geometry` type for transparent WKB handling.
* Use `Core API` for bulk inserts/updates to bypass ORM overhead.

## 7. Conclusion

Shift "Gravity" from Server to Client.

* **Thick Client**: Fabric.js + MapLibre.
* **DB Calculation**: PostGIS.
* **Event Persistence**: Command Pattern + Event Sourcing.
