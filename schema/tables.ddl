-- ============================================================================
-- 1:N Dimension & Enrichment Tables
-- ============================================================================

CREATE TABLE cameras (
    camera_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    make VARCHAR(64) NOT NULL DEFAULT 'Unknown',
    model VARCHAR(64) NOT NULL DEFAULT 'Unknown',
    device_category VARCHAR(32) NOT NULL DEFAULT 'Other',
    UNIQUE (make, model) -- We assume one camera per model because we cannot distinguish
);

CREATE TABLE stacks (
    stack_id UUID PRIMARY KEY,
    stack_type VARCHAR(32) NOT NULL DEFAULT 'OTHER',
    created_at TIMESTAMPTZ NOT NULL,
    CHECK (stack_type IN ('MOBILE_EDIT', 'RAW_PLUS_JPEG', 'BURST', 'MANUAL', 'OTHER'));
);

CREATE TABLE cities (
    city_id SERIAL PRIMARY KEY,
    city_name VARCHAR(100) NOT NULL,
    state_province VARCHAR(100) NOT NULL DEFAULT '',
    country_code CHAR(2) NOT NULL, -- ISO 3166-1 alpha-2
    population INTEGER CHECK (population >= 0),
    UNIQUE (city_name, state_province, country_code)
);

CREATE TABLE places (
    place_id SERIAL PRIMARY KEY,
    city_id INTEGER NOT NULL REFERENCES cities(city_id) ON DELETE RESTRICT,
    poi_name VARCHAR(128) NOT NULL DEFAULT 'Unnamed Location',
    poi_category VARCHAR(64),
    home_distance_km NUMERIC(7, 2) CHECK (home_distance_km >= 0),
    UNIQUE NULLS NOT DISTINCT (city_id, poi_name, poi_category) -- So we have all unknown places as the same
);

CREATE TABLE trips (
    trip_id SERIAL PRIMARY KEY,
    trip_name VARCHAR(128) NOT NULL,
    start_date TIMESTAMPTZ NOT NULL,
    end_date TIMESTAMPTZ NOT NULL,
    primary_country CHAR(2), -- ISO 3166-1 alpha-2
    max_distance_km NUMERIC(7, 2) CHECK (max_distance_km >= 0),
    CHECK (end_date >= start_date)
);

CREATE TABLE weather_observations (
    weather_id SERIAL PRIMARY KEY,
    observed_hour TIMESTAMPTZ NOT NULL,
    grid_lat NUMERIC(5, 2) NOT NULL CHECK (grid_lat BETWEEN -90 AND 90),
    grid_lon NUMERIC(5, 2) NOT NULL CHECK (grid_lon BETWEEN -180 AND 180),
    condition_label VARCHAR(32),
    temp_celsius NUMERIC(4, 1),
    precipitation_mm NUMERIC(5, 2) CHECK (precipitation_mm >= 0),
    is_golden_hour BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (observed_hour, grid_lat, grid_lon)
);

-- ============================================================================
-- Central Fact Table
-- ============================================================================

CREATE TABLE assets (
    asset_id UUID PRIMARY KEY,
    camera_id UUID REFERENCES cameras(camera_id) ON DELETE SET NULL,
    stack_id UUID REFERENCES stacks(stack_id) ON DELETE SET NULL,
    place_id INTEGER REFERENCES places(place_id) ON DELETE SET NULL,
    trip_id INTEGER REFERENCES trips(trip_id) ON DELETE SET NULL,
    weather_id INTEGER REFERENCES weather_observations(weather_id) ON DELETE SET NULL,
    original_file_name VARCHAR(255) NOT NULL,
    mime_type VARCHAR(64) NOT NULL,
    file_size_bytes BIGINT NOT NULL CHECK (file_size_bytes >= 0),
    width INTEGER CHECK (width > 0),
    height INTEGER CHECK (height > 0),
    duration_ms INTEGER CHECK (duration_ms > 0),
    captured_at TIMESTAMPTZ NOT NULL,
    latitude NUMERIC(9, 6) CHECK (latitude BETWEEN -90 AND 90),
    longitude NUMERIC(9, 6) CHECK (longitude BETWEEN -180 AND 180),
    focal_length_mm NUMERIC(5, 1) CHECK (focal_length_mm > 0),
    f_number NUMERIC(4, 2) CHECK (f_number > 0),
    iso INTEGER CHECK (iso > 0),
    exposure_time_sec NUMERIC(10, 6) CHECK (exposure_time_sec > 0),
    is_favorite BOOLEAN NOT NULL DEFAULT FALSE,
    visibility VARCHAR(16) NOT NULL DEFAULT 'timeline',
    -- Coordinates must either both be present or both be null
    CHECK ((latitude IS NULL) = (longitude IS NULL)),
    -- Non-video assets cannot have a duration (allows NULL for corrupted/unparsed videos)
    CHECK (mime_type LIKE 'video/%' OR duration_ms IS NULL)
);

-- ============================================================================
-- People, Faces & Target Entity Tables
-- ============================================================================

CREATE TABLE people (
    person_id UUID PRIMARY KEY,
    person_group_id UUID,
    full_name VARCHAR(128),
    birth_date DATE,
    relationship_tier VARCHAR(32) NOT NULL DEFAULT 'Unclassified',
    is_shared BOOLEAN NOT NULL DEFAULT FALSE,
    is_hidden BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE faces (
    face_id UUID PRIMARY KEY,
    asset_id UUID NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
    person_id UUID REFERENCES people(person_id) ON DELETE SET NULL,
    box_width INTEGER NOT NULL CHECK (box_width > 0),
    box_height INTEGER NOT NULL CHECK (box_height > 0),
    is_foreground BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE memories (
    memory_id UUID PRIMARY KEY,
    celebrated_person_id UUID REFERENCES people(person_id) ON DELETE SET NULL,
    memory_type VARCHAR(32) NOT NULL,
    title VARCHAR(128),
    memory_date DATE NOT NULL,
    is_saved BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE tags (
    tag_id SERIAL PRIMARY KEY,
    tag_name VARCHAR(64) NOT NULL,
    parent_category VARCHAR(64),
    tag_source VARCHAR(32) NOT NULL DEFAULT 'USER',
    UNIQUE (tag_name, tag_source)
);

CREATE TABLE ocr_entities (
    ocr_entity_id SERIAL PRIMARY KEY,
    entity_text VARCHAR(255) NOT NULL,
    entity_type VARCHAR(32) NOT NULL,
    UNIQUE (entity_text, entity_type)
);

-- ============================================================================
-- M:N Junction Tables
-- ============================================================================

CREATE TABLE memory_assets (
    memory_id UUID NOT NULL REFERENCES memories(memory_id) ON DELETE CASCADE,
    asset_id UUID NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
    is_cover_asset BOOLEAN NOT NULL DEFAULT FALSE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (memory_id, asset_id)
);

-- Enforces at most one cover asset per memory
CREATE UNIQUE INDEX uq_memory_single_cover
    ON memory_assets (memory_id)
    WHERE is_cover_asset = TRUE;

CREATE TABLE asset_tags (
    asset_id UUID NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
    confidence_score NUMERIC(4, 3) CHECK (confidence_score BETWEEN 0 AND 1), -- We will keep this so script can still potentially tag
    tagged_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (asset_id, tag_id)
);

CREATE TABLE asset_ocr_mentions (
    asset_id UUID NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
    ocr_entity_id INTEGER NOT NULL REFERENCES ocr_entities(ocr_entity_id) ON DELETE CASCADE,
    raw_snippet TEXT,
    ocr_confidence NUMERIC(4, 3) CHECK (ocr_confidence BETWEEN 0 AND 1),
    PRIMARY KEY (asset_id, ocr_entity_id)
);