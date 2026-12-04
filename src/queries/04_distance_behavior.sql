WITH asset_faces_agg AS (
    SELECT
        asset_id,
        COUNT(*) AS face_count
    FROM faces
    GROUP BY asset_id
),
distance_banded AS (
    SELECT
        a.asset_id,
        a.captured_at,
        a.is_favorite,
        a.focal_length_mm,
        a.duration_ms,
        pl.home_distance_km,
        c.device_category,
        COALESCE(afa.face_count, 0) AS face_count,
        CASE
            WHEN pl.home_distance_km < 5     THEN '1. Neighborhood (< 5 km)'
            WHEN pl.home_distance_km < 50    THEN '2. Local / Metro (5-50 km)'
            WHEN pl.home_distance_km < 250   THEN '3. Regional Day/Weekend (50-250 km)'
            WHEN pl.home_distance_km < 1500  THEN '4. Domestic Flight (250-1,500 km)'
            ELSE                                  '5. Long-Haul / International (1,500+ km)'
        END AS distance_band
    FROM assets a
    JOIN places pl ON a.place_id = pl.place_id
    LEFT JOIN cameras c ON a.camera_id = c.camera_id
    LEFT JOIN asset_faces_agg afa ON a.asset_id = afa.asset_id
    WHERE pl.home_distance_km IS NOT NULL
)
SELECT
    distance_band,
    COUNT(*) AS total_photos,
    ROUND(
        100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (), 0),
        1
    ) AS share_of_library_pct,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE face_count = 0) / NULLIF(COUNT(*), 0),
        1
    ) AS people_free_scenery_pct,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE device_category = 'Dedicated Camera')
        / NULLIF(COUNT(*) FILTER (WHERE device_category IS NOT NULL), 0),
        1
    ) AS dedicated_camera_pct,
    ROUND(AVG(focal_length_mm), 1) AS avg_focal_length_mm,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE duration_ms IS NOT NULL) / NULLIF(COUNT(*), 0),
        1
    ) AS video_share_pct,
    ROUND(100.0 * AVG(is_favorite::INT), 2) AS favorite_rate_pct
FROM distance_banded
GROUP BY distance_band
ORDER BY distance_band;