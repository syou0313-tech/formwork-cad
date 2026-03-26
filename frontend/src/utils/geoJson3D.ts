import * as THREE from 'three';

interface GeoJSONGeometry {
    type: string;
    coordinates?: unknown;
    geometries?: GeoJSONGeometry[];
}

/**
 * Parses a GeoJSON 3D Geometry (Polygon/MultiPolygon/GeometryCollection) into a Three.js BufferGeometry.
 * Expected to be used with ST_Tesselate results (Triangles).
 */
export function parseGeoJSONToBufferGeometry(geojson: unknown): THREE.BufferGeometry | null {
    if (!geojson) return null;

    const vertices: number[] = [];

    // Recursive parser for different geometry types
    function parseGeometry(geom: GeoJSONGeometry) {
        if (!geom) return;

        if (geom.type === 'GeometryCollection' && geom.geometries) {
            geom.geometries.forEach(parseGeometry);
        } else if (geom.type === 'MultiPolygon' && Array.isArray(geom.coordinates)) {
            (geom.coordinates as number[][][][]).forEach(parsePolygon);
        } else if (geom.type === 'Polygon' && Array.isArray(geom.coordinates)) {
            parsePolygon(geom.coordinates as number[][][]);
        }
    }

    function parsePolygon(coordinates: number[][][]) {
        if (coordinates.length === 0) return;

        const ring = coordinates[0];
        if (ring.length < 3) return;

        if (ring.length === 4) {
            addVertex(ring[0]);
            addVertex(ring[1]);
            addVertex(ring[2]);
        } else if (ring.length > 4) {
            const center = ring[0];
            for (let i = 1; i < ring.length - 2; i++) {
                addVertex(center);
                addVertex(ring[i]);
                addVertex(ring[i + 1]);
            }
        }
    }

    function addVertex(coord: number[]) {
        vertices.push(coord[0], coord[1], coord[2] ?? 0);
    }

    parseGeometry(geojson as GeoJSONGeometry);

    if (vertices.length === 0) return null;

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
    geometry.computeVertexNormals();

    return geometry;
}
