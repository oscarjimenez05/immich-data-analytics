SELECT
    t.trip_name,
    ROUND(t.max_distance_km, 0) AS max_km_from_home,
    (t.end_date::DATE - t.start_date::DATE) + 1 AS trip_days,
    COUNT(DISTINCT a.asset_id) AS trip_photos,
    ROUND(100.0 * COUNT(DISTINCT a.asset_id) FILTER (WHERE a.is_favorite)
        / NULLIF(COUNT(DISTINCT a.asset_id), 0), 2) AS favorite_rate_pct,
    STRING_AGG(
        DISTINCT p.full_name,
        ', ' ORDER BY p.full_name
    ) FILTER (WHERE p.full_name IS NOT NULL AND p.is_hidden = FALSE) AS companions
FROM trips t
JOIN assets a ON t.trip_id = a.trip_id
LEFT JOIN faces f ON a.asset_id = f.asset_id
LEFT JOIN people p ON f.person_id = p.person_id
WHERE t.max_distance_km IS NOT NULL
GROUP BY t.trip_id, t.trip_name, t.max_distance_km, t.start_date, t.end_date
ORDER BY t.max_distance_km DESC
LIMIT 15;