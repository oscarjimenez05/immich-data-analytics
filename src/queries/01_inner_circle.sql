WITH asset_face_counts AS ( -- How many faces per asset
    SELECT asset_id, COUNT(*) AS face_count
    FROM faces
    GROUP BY asset_id
),
person_metrics AS (
    SELECT
        p.person_id,
        p.full_name,
        p.relationship_tier,
        COUNT(DISTINCT a.asset_id) AS total_photos,
        COUNT(DISTINCT a.asset_id) FILTER (
            WHERE f.is_foreground AND afc.face_count <= 2
        ) AS intimate_portrait_photos,
        ROUND(
            COUNT(DISTINCT a.asset_id) FILTER (
                WHERE f.is_foreground AND afc.face_count <= 2
            )::NUMERIC / NULLIF(COUNT(DISTINCT a.asset_id), 0), -- So we don't divide by zero
            3
        ) AS foreground_portrait_share,
        ROUND(
            COUNT(DISTINCT a.asset_id) FILTER (WHERE a.is_favorite)::NUMERIC
            / NULLIF(COUNT(DISTINCT a.asset_id), 0),
            3
        ) AS favorite_rate,
        COUNT(DISTINCT a.trip_id) AS distinct_trips_shared
    FROM people p
    JOIN faces f ON p.person_id = f.person_id
    JOIN assets a ON f.asset_id = a.asset_id
    JOIN asset_face_counts afc ON a.asset_id = afc.asset_id
    WHERE p.full_name IS NOT NULL
      AND p.is_hidden = FALSE
    GROUP BY p.person_id, p.full_name, p.relationship_tier
    HAVING COUNT(DISTINCT a.asset_id) >= 5
),
scored AS (
    SELECT
        *,
        ROUND(( -- Percent rank returns the relative rank scored over everyone
            PERCENT_RANK() OVER (ORDER BY foreground_portrait_share) * 0.35 +
            PERCENT_RANK() OVER (ORDER BY favorite_rate) * 0.30 +
            PERCENT_RANK() OVER (ORDER BY distinct_trips_shared) * 0.35
        )::NUMERIC, 3) AS closeness_score
    FROM person_metrics
)
SELECT
    full_name,
    relationship_tier,
    total_photos,
    intimate_portrait_photos,
    foreground_portrait_share,
    favorite_rate,
    distinct_trips_shared,
    closeness_score
FROM scored
ORDER BY closeness_score DESC, total_photos DESC
LIMIT 25;
