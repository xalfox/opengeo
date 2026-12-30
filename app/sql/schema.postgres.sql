-- PostgreSQL schema for OpenGEO (production / VPS)

CREATE OR REPLACE FUNCTION aeo_week(d TEXT) RETURNS TEXT AS $$
  -- True ISO week (IYYY-WIW). Matches Python date.isocalendar() / convention A labels.
  SELECT to_char(d::date, 'IYYY-"W"IW');
$$ LANGUAGE sql IMMUTABLE STRICT;

CREATE OR REPLACE FUNCTION aeo_month(d TEXT) RETURNS TEXT AS $$
  SELECT to_char(d::date, 'YYYY-MM');
$$ LANGUAGE sql IMMUTABLE STRICT;

CREATE TABLE IF NOT EXISTS domain_roles (
  pattern TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  note TEXT,
  updated_at TEXT
);

CREATE OR REPLACE FUNCTION aeo_map_citation_domain(raw_domain TEXT, raw_url TEXT)
RETURNS TEXT
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
  d TEXT := lower(btrim(coalesce(raw_domain, '')));
  u TEXT := lower(coalesce(raw_url, ''));
  rec RECORD;
BEGIN
  IF d = '' AND u = '' THEN
    RETURN NULL;
  END IF;
  IF d LIKE 'www.%' THEN
    d := substring(d from 5);
  END IF;
  -- 'acme.example' is the placeholder owned domain; init_db() substitutes BRAND_DOMAIN.
  IF d = 'acme.example' OR d LIKE '%.acme.example' OR position('acme.example' in u) > 0 THEN
    RETURN 'acme.example';
  END IF;
  FOR rec IN SELECT pattern, role FROM domain_roles WHERE role = 'owned' LOOP
    IF position(lower(rec.pattern) in u) > 0
       OR d = lower(rec.pattern)
       OR d LIKE '%.' || lower(rec.pattern) THEN
      RETURN 'acme.example';
    END IF;
  END LOOP;
  IF d = '' THEN
    RETURN NULL;
  END IF;
  RETURN d;
END;
$$;

-- No seeded owned profiles: add them from the dashboard (domain_roles) per brand.

CREATE TABLE IF NOT EXISTS schema_migrations (
  version TEXT PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS prompts (
  prompt_id TEXT PRIMARY KEY,
  cluster TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  source TEXT,
  ai_search_volume INTEGER,
  google_search_volume INTEGER,
  source_keyword TEXT,
  research_session_id TEXT,
  intent TEXT,
  icp TEXT,
  business_weight REAL,
  cohort TEXT NOT NULL DEFAULT 'd2_base',
  country TEXT,
  market_id TEXT NOT NULL DEFAULT 'es',
  origin_prompt_id TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_prompts_cluster_status ON prompts(cluster, status);
CREATE INDEX IF NOT EXISTS idx_prompts_research_session ON prompts(research_session_id);
CREATE INDEX IF NOT EXISTS idx_prompts_cohort_status ON prompts(cohort, status);

CREATE TABLE IF NOT EXISTS research_sessions (
    session_id TEXT PRIMARY KEY,
    seed_keyword TEXT NOT NULL,
    cluster TEXT NOT NULL,
    strategy TEXT NOT NULL DEFAULT 'focused',
    candidates_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    cost_usd REAL,
    location_code INTEGER,
    language_code TEXT,
    status TEXT DEFAULT 'ok',
    job_kind TEXT,
    started_at TEXT,
    finished_at TEXT,
    last_progress_at TEXT,
    cancel_requested_at TEXT,
    phase TEXT,
    n_planned INTEGER,
    n_done INTEGER,
    error_summary TEXT,
    request_json JSONB,
    research_raw_json JSONB,
    created_at TEXT,
    updated_at TEXT,
    market_id TEXT NOT NULL DEFAULT 'es'
);
CREATE INDEX IF NOT EXISTS idx_research_sessions_cluster ON research_sessions(cluster, created_at DESC);
-- idx_research_sessions_status is created in _ensure_research_job_columns after additive ALTERs

CREATE TABLE IF NOT EXISTS clusters (
  cluster_id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  terms_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  sort_order INTEGER NOT NULL DEFAULT 0,
  market_id TEXT NOT NULL DEFAULT 'es',
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  started_at TEXT,
  finished_at TEXT,
  n_prompts INTEGER,
  n_serp_calls INTEGER,
  n_llm_calls INTEGER,
  cost_estimated_usd REAL,
  cost_actual_usd REAL,
  status TEXT,
  mode TEXT,
  n_serp_planned INTEGER,
  n_llm_planned INTEGER,
  scope TEXT,
  scope_cluster TEXT,
  last_progress_at TEXT,
  error_summary TEXT,
  planned_prompt_ids JSONB,
  source_run_id TEXT,
  api_error_count INTEGER,
  cancel_requested_at TEXT,
  cadence TEXT,
  status_reason TEXT,
  cost_estimated_usd_original REAL,
  cost_actual_usd_original REAL,
  actor TEXT,
  origin TEXT,
  market_id TEXT NOT NULL DEFAULT 'es',
  data_class TEXT NOT NULL DEFAULT 'live'
);

CREATE TABLE IF NOT EXISTS runs_hidden (
  run_id TEXT PRIMARY KEY,
  hidden_at TEXT
);

CREATE TABLE IF NOT EXISTS run_prompt_errors (
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT NOT NULL,
  prompt_id TEXT NOT NULL,
  phase TEXT NOT NULL,
  engine TEXT,
  error_type TEXT,
  dfs_status_code INTEGER,
  message TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_run_prompt_errors_run ON run_prompt_errors(run_id);

CREATE TABLE IF NOT EXISTS run_events (
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT NOT NULL,
  at TEXT NOT NULL,
  event TEXT NOT NULL,
  detail JSONB
);
CREATE INDEX IF NOT EXISTS idx_run_events_run ON run_events(run_id, at);

CREATE TABLE IF NOT EXISTS audit_log (
  id BIGSERIAL PRIMARY KEY,
  at TEXT NOT NULL,
  actor TEXT,
  action TEXT NOT NULL,
  detail JSONB
);

CREATE TABLE IF NOT EXISTS system_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_users (
  user_id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'viewer',
  active SMALLINT NOT NULL DEFAULT 1,
  created_at TEXT,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_app_users_email ON app_users(email);

CREATE TABLE IF NOT EXISTS app_sessions (
  session_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES app_users(user_id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_app_sessions_user ON app_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_app_sessions_expires ON app_sessions(expires_at);

CREATE TABLE IF NOT EXISTS serp_aio (
  run_id TEXT NOT NULL,
  prompt_id TEXT NOT NULL,
  cluster TEXT,
  keyword TEXT,
  snapshot_date TEXT,
  aio_present SMALLINT,
  aio_rank_absolute INTEGER,
  aio_text TEXT,
  references_json JSONB,
  brand_cited SMALLINT,
  competitors_json JSONB,
  aio_content_status TEXT,
  cohort TEXT,
  country TEXT,
  geo_applied SMALLINT,
  market_id TEXT NOT NULL DEFAULT 'es',
  ingested_at TEXT,
  PRIMARY KEY (run_id, prompt_id)
);
CREATE INDEX IF NOT EXISTS idx_serp_cluster_date ON serp_aio(cluster, snapshot_date);

CREATE TABLE IF NOT EXISTS serp_organic (
  run_id TEXT NOT NULL,
  prompt_id TEXT NOT NULL,
  cluster TEXT,
  keyword TEXT,
  snapshot_date TEXT,
  domain TEXT NOT NULL,
  url TEXT,
  rank_absolute INTEGER,
  rank_group INTEGER,
  serp_feature TEXT,
  ai_search_volume INTEGER,
  cohort TEXT,
  country TEXT,
  geo_applied SMALLINT,
  market_id TEXT NOT NULL DEFAULT 'es',
  ingested_at TEXT,
  PRIMARY KEY (run_id, prompt_id, domain, rank_absolute)
);
CREATE INDEX IF NOT EXISTS idx_serp_org_cluster_date ON serp_organic(cluster, snapshot_date);
CREATE INDEX IF NOT EXISTS idx_serp_org_domain ON serp_organic(domain);

CREATE TABLE IF NOT EXISTS llm_responses (
  run_id TEXT NOT NULL,
  prompt_id TEXT NOT NULL,
  cluster TEXT,
  engine TEXT NOT NULL,
  model TEXT,
  prompt TEXT,
  snapshot_date TEXT,
  response_text TEXT,
  sources_json JSONB,
  brand_mentioned SMALLINT,
  brand_cited SMALLINT,
  mention_signal TEXT,
  competitors_json JSONB,
  cohort TEXT,
  country TEXT,
  geo_applied SMALLINT,
  market_id TEXT NOT NULL DEFAULT 'es',
  ingested_at TEXT,
  PRIMARY KEY (run_id, prompt_id, engine)
);
CREATE INDEX IF NOT EXISTS idx_llm_cluster_engine_date ON llm_responses(cluster, engine, snapshot_date);

CREATE TABLE IF NOT EXISTS competitors (
  market_id TEXT NOT NULL DEFAULT 'es',
  domain TEXT NOT NULL,
  name TEXT,
  status TEXT DEFAULT 'discovered',
  competitor_type TEXT,
  first_seen TEXT,
  last_seen TEXT,
  clusters_json JSONB DEFAULT '[]'::jsonb,
  PRIMARY KEY (market_id, domain)
);

CREATE TABLE IF NOT EXISTS opportunities (
  opportunity_id TEXT PRIMARY KEY,
  prompt_id TEXT NOT NULL,
  cluster TEXT,
  engine TEXT NOT NULL,
  rival_domain TEXT,
  impact_score REAL,
  cited_url TEXT,
  owner TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  notes TEXT,
  source_gap_week TEXT,
  source_run_id TEXT,
  opportunity_type TEXT,
  title TEXT,
  action TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_opp_status ON opportunities(status, impact_score DESC);
CREATE INDEX IF NOT EXISTS idx_opp_prompt ON opportunities(prompt_id, engine);
CREATE INDEX IF NOT EXISTS idx_opp_type ON opportunities(opportunity_type, status);

CREATE TABLE IF NOT EXISTS run_insights (
  insight_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  previous_run_id TEXT,
  metric_key TEXT NOT NULL,
  delta REAL,
  direction TEXT,
  conclusion TEXT NOT NULL,
  actionables_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  rank INTEGER NOT NULL DEFAULT 0,
  confidence TEXT,
  created_at TEXT,
  UNIQUE (run_id, metric_key)
);
CREATE INDEX IF NOT EXISTS idx_run_insights_run ON run_insights(run_id, rank);

DROP VIEW IF EXISTS sov_weekly CASCADE;
CREATE VIEW sov_weekly AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
weekly_labels AS (
  SELECT DISTINCT period_week FROM run_kind WHERE kind = 'weekly' AND period_week IS NOT NULL
),
serp_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(sa.snapshot_date)) AS week,
         sa.cluster, sa.prompt_id, COALESCE(sa.cohort, 'd2_base') AS cohort,
         sa.brand_cited AS visible, sa.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND sa.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM serp_aio sa
  JOIN run_kind rk ON rk.run_id = sa.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(sa.snapshot_date))
  WHERE COALESCE(sa.aio_content_status, 'ok') != 'async_pending'
    AND sa.brand_cited IS NOT NULL
    AND rk.kind != 'monthly'
),
serp_latest AS (
  SELECT week, cluster, cohort, 'google_aio' AS engine, prompt_id, visible FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1 AND prio < 99
),
llm_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(lr.snapshot_date)) AS week,
         lr.cluster, COALESCE(lr.cohort, 'd2_base') AS cohort, lr.engine, lr.prompt_id,
         CASE WHEN lr.brand_cited = 1 OR lr.brand_mentioned = 1 THEN 1 ELSE 0 END AS visible,
         lr.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND lr.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM llm_responses lr
  JOIN run_kind rk ON rk.run_id = lr.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(lr.snapshot_date))
  WHERE rk.kind != 'monthly'
),
llm_latest AS (
  SELECT week, cluster, cohort, engine, prompt_id, visible FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, engine, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM llm_src
  ) t WHERE rn = 1 AND prio < 99
),
unified AS (
  SELECT week, cluster, cohort, engine, prompt_id, visible FROM serp_latest
  UNION ALL
  SELECT week, cluster, cohort, engine, prompt_id, visible FROM llm_latest
)
SELECT week, cluster, cohort, engine,
       COUNT(DISTINCT prompt_id) AS prompts,
       SUM(visible) AS prompts_visible,
       CAST(SUM(visible) AS REAL) / COUNT(DISTINCT prompt_id) AS presence_rate
FROM unified GROUP BY week, cluster, cohort, engine;

DROP VIEW IF EXISTS sov_weekly_prefix CASCADE;
CREATE VIEW sov_weekly_prefix AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
weekly_labels AS (
  SELECT DISTINCT period_week FROM run_kind WHERE kind = 'weekly' AND period_week IS NOT NULL
),
serp_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(sa.snapshot_date)) AS week,
         sa.cluster, sa.prompt_id, COALESCE(sa.cohort, 'd2_base') AS cohort,
         sa.brand_cited AS visible, sa.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND sa.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM serp_aio sa
  JOIN run_kind rk ON rk.run_id = sa.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(sa.snapshot_date))
  WHERE COALESCE(sa.aio_content_status, 'ok') != 'async_pending'
    AND sa.brand_cited IS NOT NULL
    AND rk.kind != 'monthly'
),
serp_latest AS (
  SELECT week, cluster, cohort, 'google_aio' AS engine, prompt_id, visible FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1 AND prio < 99
),
llm_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(lr.snapshot_date)) AS week,
         lr.cluster, COALESCE(lr.cohort, 'd2_base') AS cohort, lr.engine, lr.prompt_id,
         CASE WHEN lr.brand_cited = 1 OR lr.brand_mentioned = 1 THEN 1 ELSE 0 END AS visible,
         lr.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND lr.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM llm_responses lr
  JOIN run_kind rk ON rk.run_id = lr.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(lr.snapshot_date))
  WHERE rk.kind != 'monthly'
),
llm_latest AS (
  SELECT week, cluster, cohort, engine, prompt_id, visible FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, engine, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM llm_src
  ) t WHERE rn = 1 AND prio < 99
),
unified AS (
  SELECT week, cluster, cohort, engine, prompt_id, visible FROM serp_latest
  UNION ALL
  SELECT week, cluster, cohort, engine, prompt_id, visible FROM llm_latest
)
SELECT week, cohort, engine,
       CASE
         WHEN prompt_id LIKE 'ai_res%' THEN 'ai_res'
         WHEN prompt_id LIKE 'ai_rev%' THEN 'ai_rev'
         WHEN prompt_id LIKE 'h2%' THEN 'h2'
         WHEN prompt_id LIKE 'br%' THEN 'br'
         WHEN prompt_id LIKE 'ge%' THEN 'ge'
         WHEN prompt_id LIKE 'live%' THEN 'live'
         ELSE 'other'
       END AS prefix,
       CASE WHEN cluster = 'brand' THEN 1 ELSE 0 END AS is_brand,
       cluster,
       COUNT(DISTINCT prompt_id) AS prompts,
       SUM(visible) AS prompts_visible
FROM unified
GROUP BY 1, 2, 3, 4, 5, 6;

DROP VIEW IF EXISTS competitor_sov_weekly CASCADE;
CREATE VIEW competitor_sov_weekly AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
weekly_labels AS (
  SELECT DISTINCT period_week FROM run_kind WHERE kind = 'weekly' AND period_week IS NOT NULL
),
serp_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(sa.snapshot_date)) AS week,
         sa.cluster, sa.prompt_id, COALESCE(sa.cohort, 'd2_base') AS cohort,
         sa.references_json, sa.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND sa.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM serp_aio sa
  JOIN run_kind rk ON rk.run_id = sa.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(sa.snapshot_date))
  WHERE rk.kind != 'monthly'
),
serp_latest AS (
  SELECT week, cluster, cohort, prompt_id, references_json FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1 AND prio < 99
),
llm_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(lr.snapshot_date)) AS week,
         lr.cluster, COALESCE(lr.cohort, 'd2_base') AS cohort, lr.engine, lr.prompt_id,
         lr.sources_json, lr.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND lr.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM llm_responses lr
  JOIN run_kind rk ON rk.run_id = lr.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(lr.snapshot_date))
  WHERE rk.kind != 'monthly'
),
llm_latest AS (
  SELECT week, cluster, cohort, engine, prompt_id, sources_json FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, engine, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM llm_src
  ) t WHERE rn = 1 AND prio < 99
),
cited AS (
  SELECT week, cluster, cohort, 'google_aio' AS engine,
         (ref.value)->>'domain' AS raw_domain,
         COALESCE((ref.value)->>'url', (ref.value)->>'link', '') AS raw_url
  FROM serp_latest
  CROSS JOIN LATERAL jsonb_array_elements(COALESCE(references_json, '[]'::jsonb)) AS ref(value)
  UNION ALL
  SELECT week, cluster, cohort, engine,
         (src.value)->>'domain' AS raw_domain,
         COALESCE((src.value)->>'url', (src.value)->>'link', '') AS raw_url
  FROM llm_latest
  CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sources_json, '[]'::jsonb)) AS src(value)
),
normalized AS (
  SELECT week, cluster, cohort, engine,
         aeo_map_citation_domain(raw_domain, COALESCE(raw_url, '')) AS domain
  FROM cited
  WHERE raw_domain IS NOT NULL
)
SELECT week, cluster, cohort, engine, domain,
       COUNT(*) AS citations,
       CAST(COUNT(*) AS REAL) / SUM(COUNT(*)) OVER (PARTITION BY week, cluster, cohort, engine) AS share
FROM normalized
GROUP BY week, cluster, cohort, engine, domain;

DROP VIEW IF EXISTS serp_sov_weekly CASCADE;
CREATE VIEW serp_sov_weekly AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
weekly_labels AS (
  SELECT DISTINCT period_week FROM run_kind WHERE kind = 'weekly' AND period_week IS NOT NULL
),
serp_src AS (
  SELECT COALESCE(rk.period_week, aeo_week(so.snapshot_date)) AS week,
         so.cluster, so.prompt_id, COALESCE(so.cohort, 'd2_base') AS cohort,
         so.domain, so.rank_absolute, COALESCE(so.ai_search_volume, 1) AS vol,
         so.snapshot_date,
         CASE
           WHEN rk.kind = 'weekly' AND so.run_id = rk.period_week THEN 0
           WHEN rk.kind = 'weekly' THEN 1
           WHEN rk.kind = 'orphan' AND wl.period_week IS NULL THEN 1
           ELSE 99
         END AS prio
  FROM serp_organic so
  JOIN run_kind rk ON rk.run_id = so.run_id
  LEFT JOIN weekly_labels wl ON wl.period_week = COALESCE(rk.period_week, aeo_week(so.snapshot_date))
  WHERE so.rank_absolute IS NOT NULL AND so.rank_absolute <= 20
    AND rk.kind != 'monthly'
),
latest AS (
  SELECT week, cluster, cohort, domain, rank_absolute, vol FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY week, prompt_id, domain, rank_absolute, cohort
      ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1 AND prio < 99
),
scored AS (
  SELECT week, cluster, cohort, domain,
         SUM((21 - rank_absolute) * vol) AS visibility_score
  FROM latest
  GROUP BY week, cluster, cohort, domain
)
SELECT week, cluster, cohort, domain, visibility_score,
       CAST(visibility_score AS REAL)
         / SUM(visibility_score) OVER (PARTITION BY week, cluster, cohort) AS sov
FROM scored;
DROP VIEW IF EXISTS aio_organic_overlap CASCADE;
CREATE VIEW aio_organic_overlap AS
WITH aio AS (
  SELECT aeo_week(snapshot_date) AS week, cluster,
         (ref.value)->>'domain' AS domain, COUNT(*) AS aio_citations
  FROM serp_aio
  CROSS JOIN LATERAL jsonb_array_elements(COALESCE(references_json, '[]'::jsonb)) AS ref(value)
  WHERE (ref.value)->>'domain' IS NOT NULL
  GROUP BY week, cluster, (ref.value)->>'domain'
),
org AS (
  SELECT aeo_week(snapshot_date) AS week, cluster, domain,
         AVG(rank_absolute) AS avg_organic_rank
  FROM serp_organic
  WHERE serp_feature = 'organic'
  GROUP BY week, cluster, domain
)
SELECT a.week, a.cluster, a.domain, a.aio_citations, o.avg_organic_rank
FROM aio a LEFT JOIN org o
  ON a.week=o.week AND a.cluster=o.cluster AND a.domain=o.domain;

DROP VIEW IF EXISTS sov_monthly CASCADE;
CREATE VIEW sov_monthly AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
serp_src AS (
  SELECT COALESCE(rk.period_month, aeo_month(sa.snapshot_date)) AS month,
         sa.cluster, sa.prompt_id, COALESCE(sa.cohort, 'd2_base') AS cohort,
         sa.brand_cited AS visible, sa.snapshot_date,
         CASE
           WHEN rk.kind = 'monthly' AND sa.run_id = 'monthly-' || rk.period_month THEN 0
           WHEN rk.kind = 'monthly' THEN 1
           ELSE 2
         END AS prio
  FROM serp_aio sa
  JOIN run_kind rk ON rk.run_id = sa.run_id
  WHERE COALESCE(sa.aio_content_status, 'ok') != 'async_pending'
    AND sa.brand_cited IS NOT NULL
),
serp_latest AS (
  SELECT month, cluster, cohort, 'google_aio' AS engine, prompt_id, visible FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY month, prompt_id, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1
),
llm_src AS (
  SELECT COALESCE(rk.period_month, aeo_month(lr.snapshot_date)) AS month,
         lr.cluster, COALESCE(lr.cohort, 'd2_base') AS cohort, lr.engine, lr.prompt_id,
         CASE WHEN lr.brand_cited = 1 OR lr.brand_mentioned = 1 THEN 1 ELSE 0 END AS visible,
         lr.snapshot_date,
         CASE
           WHEN rk.kind = 'monthly' AND lr.run_id = 'monthly-' || rk.period_month THEN 0
           WHEN rk.kind = 'monthly' THEN 1
           ELSE 2
         END AS prio
  FROM llm_responses lr
  JOIN run_kind rk ON rk.run_id = lr.run_id
),
llm_latest AS (
  SELECT month, cluster, cohort, engine, prompt_id, visible FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY month, prompt_id, engine, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM llm_src
  ) t WHERE rn = 1
),
unified AS (
  SELECT month, cluster, cohort, engine, prompt_id, visible FROM serp_latest
  UNION ALL
  SELECT month, cluster, cohort, engine, prompt_id, visible FROM llm_latest
)
SELECT month, cluster, cohort, engine,
       COUNT(DISTINCT prompt_id) AS prompts,
       SUM(visible) AS prompts_visible,
       CAST(SUM(visible) AS REAL) / COUNT(DISTINCT prompt_id) AS presence_rate
FROM unified GROUP BY month, cluster, cohort, engine;

DROP VIEW IF EXISTS competitor_sov_monthly CASCADE;
CREATE VIEW competitor_sov_monthly AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
serp_src AS (
  SELECT COALESCE(rk.period_month, aeo_month(sa.snapshot_date)) AS month,
         sa.cluster, sa.prompt_id, COALESCE(sa.cohort, 'd2_base') AS cohort,
         sa.references_json, sa.snapshot_date,
         CASE
           WHEN rk.kind = 'monthly' AND sa.run_id = 'monthly-' || rk.period_month THEN 0
           WHEN rk.kind = 'monthly' THEN 1
           ELSE 2
         END AS prio
  FROM serp_aio sa
  JOIN run_kind rk ON rk.run_id = sa.run_id
),
serp_latest AS (
  SELECT month, cluster, cohort, prompt_id, references_json FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY month, prompt_id, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1
),
llm_src AS (
  SELECT COALESCE(rk.period_month, aeo_month(lr.snapshot_date)) AS month,
         lr.cluster, COALESCE(lr.cohort, 'd2_base') AS cohort, lr.engine, lr.prompt_id,
         lr.sources_json, lr.snapshot_date,
         CASE
           WHEN rk.kind = 'monthly' AND lr.run_id = 'monthly-' || rk.period_month THEN 0
           WHEN rk.kind = 'monthly' THEN 1
           ELSE 2
         END AS prio
  FROM llm_responses lr
  JOIN run_kind rk ON rk.run_id = lr.run_id
),
llm_latest AS (
  SELECT month, cluster, cohort, engine, prompt_id, sources_json FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY month, prompt_id, engine, cohort ORDER BY prio, snapshot_date DESC) AS rn
    FROM llm_src
  ) t WHERE rn = 1
),
cited AS (
  SELECT month, cluster, cohort, 'google_aio' AS engine,
         (ref.value)->>'domain' AS raw_domain,
         COALESCE((ref.value)->>'url', (ref.value)->>'link', '') AS raw_url
  FROM serp_latest
  CROSS JOIN LATERAL jsonb_array_elements(COALESCE(references_json, '[]'::jsonb)) AS ref(value)
  UNION ALL
  SELECT month, cluster, cohort, engine,
         (src.value)->>'domain' AS raw_domain,
         COALESCE((src.value)->>'url', (src.value)->>'link', '') AS raw_url
  FROM llm_latest
  CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sources_json, '[]'::jsonb)) AS src(value)
),
normalized AS (
  SELECT month, cluster, cohort, engine,
         aeo_map_citation_domain(raw_domain, COALESCE(raw_url, '')) AS domain
  FROM cited
  WHERE raw_domain IS NOT NULL
)
SELECT month, cluster, cohort, engine, domain,
       COUNT(*) AS citations,
       CAST(COUNT(*) AS REAL) / SUM(COUNT(*)) OVER (PARTITION BY month, cluster, cohort, engine) AS share
FROM normalized
GROUP BY month, cluster, cohort, engine, domain;

DROP VIEW IF EXISTS serp_sov_monthly CASCADE;
CREATE VIEW serp_sov_monthly AS
WITH run_cls AS (
  SELECT r.run_id, COALESCE(NULLIF(r.source_run_id, ''), r.run_id) AS root_id, r.status FROM runs r
  WHERE COALESCE(r.status, '') NOT IN ('aborted', 'error')
    AND COALESCE(r.market_id, 'es') = 'es'
),
run_kind AS (
  SELECT rc.run_id,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' OR rc.root_id LIKE '20__-W__' THEN 'weekly'
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN 'monthly'
      ELSE 'orphan'
    END AS kind,
    CASE
      WHEN rc.root_id LIKE 'llm-20__-W__' THEN SUBSTR(rc.root_id, LENGTH(rc.root_id) - 7, 8)
      WHEN rc.root_id LIKE '20__-W__' THEN SUBSTR(rc.root_id, 1, 8)
      ELSE NULL
    END AS period_week,
    CASE
      WHEN rc.root_id LIKE 'monthly-20__-__%' THEN SUBSTR(rc.root_id, 9, 7)
      ELSE NULL
    END AS period_month
  FROM run_cls rc
),
serp_src AS (
  SELECT COALESCE(rk.period_month, aeo_month(so.snapshot_date)) AS month,
         so.cluster, so.prompt_id, COALESCE(so.cohort, 'd2_base') AS cohort,
         so.domain, so.rank_absolute, COALESCE(so.ai_search_volume, 1) AS vol,
         so.snapshot_date,
         CASE
           WHEN rk.kind = 'monthly' AND so.run_id = rk.period_month THEN 0
           WHEN rk.kind = 'monthly' THEN 1
           ELSE 2
         END AS prio
  FROM serp_organic so
  JOIN run_kind rk ON rk.run_id = so.run_id
  WHERE so.rank_absolute IS NOT NULL AND so.rank_absolute <= 20
),
latest AS (
  SELECT month, cluster, cohort, domain, rank_absolute, vol FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY month, prompt_id, domain, rank_absolute, cohort
      ORDER BY prio, snapshot_date DESC) AS rn
    FROM serp_src
  ) t WHERE rn = 1
),
scored AS (
  SELECT month, cluster, cohort, domain,
         SUM((21 - rank_absolute) * vol) AS visibility_score
  FROM latest
  GROUP BY month, cluster, cohort, domain
)
SELECT month, cluster, cohort, domain, visibility_score,
       CAST(visibility_score AS REAL)
         / SUM(visibility_score) OVER (PARTITION BY month, cluster, cohort) AS sov
FROM scored;

CREATE TABLE IF NOT EXISTS brand_citation_snapshots (
  id BIGSERIAL PRIMARY KEY,
  week TEXT NOT NULL,
  market_id TEXT NOT NULL DEFAULT 'es',
  platform TEXT NOT NULL DEFAULT 'google',
  location_code INTEGER,
  language_code TEXT,
  target_domain TEXT NOT NULL,
  total_mentions INTEGER,
  ai_search_volume INTEGER,
  rows_stored INTEGER NOT NULL DEFAULT 0,
  detail_total INTEGER,
  truncated INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  error TEXT,
  run_id TEXT,
  captured_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_brand_citation_snapshots_key
  ON brand_citation_snapshots(week, market_id, platform, target_domain);
CREATE INDEX IF NOT EXISTS idx_brand_citation_snapshots_market
  ON brand_citation_snapshots(market_id, week);

CREATE TABLE IF NOT EXISTS brand_citation_events (
  id BIGSERIAL PRIMARY KEY,
  snapshot_id BIGINT NOT NULL,
  question TEXT,
  answer TEXT,
  ai_search_volume INTEGER,
  model_name TEXT,
  language_code TEXT,
  platform TEXT
);
CREATE INDEX IF NOT EXISTS idx_brand_citation_events_snapshot
  ON brand_citation_events(snapshot_id);

CREATE TABLE IF NOT EXISTS brand_citation_sources (
  id BIGSERIAL PRIMARY KEY,
  event_id BIGINT NOT NULL,
  snapshot_id BIGINT NOT NULL,
  domain TEXT,
  url TEXT,
  title TEXT,
  snippet TEXT,
  rank INTEGER,
  source_name TEXT,
  is_owned INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_brand_citation_sources_domain
  ON brand_citation_sources(snapshot_id, is_owned, domain);
CREATE INDEX IF NOT EXISTS idx_brand_citation_sources_url
  ON brand_citation_sources(snapshot_id, url);

INSERT INTO schema_migrations (version) VALUES ('001_initial')
ON CONFLICT (version) DO NOTHING;
