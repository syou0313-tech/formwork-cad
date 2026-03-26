UPDATE projects
SET settings = jsonb_set(
        COALESCE(settings, '{}'),
        '{floor_images}',
        '{"defe0cfe-6e9f-4638-b05c-e124bae3b95b": "/uploads/新栄1丁目　構造図_page_10.png"}'
    )
WHERE id = 'f853e5d1-5e93-48c3-ad8b-f01363186f7e';