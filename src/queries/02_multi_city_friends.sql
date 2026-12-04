SELECT
    p.full_name,
    p.relationship_tier,
    COUNT(DISTINCT c.city_id) AS distinct_cities,
    COUNT(DISTINCT c.country_code) AS distinct_countries,
    COUNT(DISTINCT a.asset_id) AS geotagged_photos,
    STRING_AGG( -- So we get cities as csv
        DISTINCT c.city_name || ', ' || c.country_code,
        '; ' ORDER BY c.city_name || ', ' || c.country_code
    ) AS cities_photographed
FROM people p
JOIN faces f ON p.person_id = f.person_id
JOIN assets a ON f.asset_id = a.asset_id
JOIN places pl ON a.place_id = pl.place_id
JOIN cities c ON pl.city_id = c.city_id
WHERE p.full_name IS NOT NULL
  AND p.is_hidden = FALSE
  AND c.city_name <> 'Unknown City'
GROUP BY p.person_id, p.full_name, p.relationship_tier
HAVING COUNT(DISTINCT c.city_id) > 1
ORDER BY distinct_countries DESC, distinct_cities DESC, geotagged_photos DESC \gx