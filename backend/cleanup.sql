DELETE FROM members
WHERE floor_id IN (
        SELECT id
        FROM floors
        WHERE project_id NOT IN ('f853e5d1-5e93-48c3-ad8b-f01363186f7e')
    );
DELETE FROM grids
WHERE floor_id IN (
        SELECT id
        FROM floors
        WHERE project_id NOT IN ('f853e5d1-5e93-48c3-ad8b-f01363186f7e')
    );
DELETE FROM floors
WHERE project_id NOT IN ('f853e5d1-5e93-48c3-ad8b-f01363186f7e');
DELETE FROM projects
WHERE id NOT IN ('f853e5d1-5e93-48c3-ad8b-f01363186f7e');