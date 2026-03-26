-- Create Spatial Graph tables if they don't exist
CREATE TABLE IF NOT EXISTS spatial_nodes (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL,
    x FLOAT NOT NULL,
    y FLOAT NOT NULL,
    z FLOAT NOT NULL,
    is_fixed BOOLEAN DEFAULT FALSE,
    floor VARCHAR,
    geometry GEOMETRY(POINTZ, 4326),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS spatial_edges (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL,
    start_node_id UUID NOT NULL,
    end_node_id UUID NOT NULL,
    type VARCHAR NOT NULL,
    properties JSONB DEFAULT '{}',
    geometry GEOMETRY(LINESTRINGZ, 4326),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_start_node FOREIGN KEY (start_node_id) REFERENCES spatial_nodes(id),
    CONSTRAINT fk_end_node FOREIGN KEY (end_node_id) REFERENCES spatial_nodes(id)
);
-- Index for spatial queries
CREATE INDEX IF NOT EXISTS idx_spatial_nodes_geometry ON spatial_nodes USING GIST(geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_edges_geometry ON spatial_edges USING GIST(geometry);
CREATE INDEX IF NOT EXISTS idx_spatial_nodes_project_id ON spatial_nodes(project_id);
CREATE INDEX IF NOT EXISTS idx_spatial_edges_project_id ON spatial_edges(project_id);