export type ClusterEngine = {
  week: string;
  cluster: string;
  engine: string;
  presence_rate: number;
  citation_share?: number;
  prompts?: number;
  prompts_visible?: number;
};

export type GapRow = {
  week: string;
  cluster: string;
  engine: string;
  presence_rate: number;
  top_competitor?: string;
  top_competitor_share?: number;
  top_competitor_status?: "tracked" | "discovered" | "unknown" | string | null;
  organic_rank?: number | null;
  aeo_divergence?: boolean;
};

export type OpportunityType =
  | "mejorar_contenido"
  | "pr_lb_medios"
  | "replicar_estrategia"
  | "recuperar_caida"
  | "gap_visibilidad"
  | "format_signal"
  | "cubrir_gap_rival"
  | "dominio_emergente";

export type OpportunityStatus = "open" | "in_progress" | "done" | "dismissed";

export type OpportunitySummary = {
  open: number;
  in_progress: number;
  done: number;
  dismissed: number;
  resolved: number;
  total: number;
  avg_impact_open: number | null;
  last_source_run_id?: string | null;
  last_generated_at?: string | null;
  open_latest_run?: number;
  open_older?: number;
  cadence?: string;
  source_run_id?: string | null;
  latest_run?: boolean;
  by_type?: Record<string, number>;
};

export type Opportunity = {
  opportunity_id: string;
  prompt_id: string;
  text?: string | null;
  cluster?: string | null;
  engine: string;
  rival_domain?: string | null;
  rival_status?: string | null;
  impact_score?: number | null;
  cited_url?: string | null;
  owner?: string | null;
  status: OpportunityStatus | string;
  notes?: string | null;
  source_gap_week?: string | null;
  source_run_id?: string | null;
  opportunity_type?: OpportunityType | string | null;
  title?: string | null;
  action?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  priority_score?: number | null;
  effort?: "low" | "medium" | "high" | string | null;
  is_latest_run?: boolean;
  quick_win_score?: number | null;
  baseline_metric?: number | null;
  baseline_at?: string | null;
  baseline_run_id?: string | null;
  after_metric?: number | null;
  after_at?: string | null;
  after_run_id?: string | null;
};

export type SavedView = {
  id: string;
  name: string;
  scope: "prompts" | "gaps" | "competitors" | string;
  filters: Record<string, unknown>;
  created_by?: string;
  created_at?: string;
};

export type GapPrompts = {
  run_id: string | null;
  cluster: string;
  engine: string;
  total: number;
  missing: number;
  prompts: Array<{
    prompt_id: string;
    text: string;
    type: string;
    missing_row: number;
    visible: number;
  }>;
};

export type ClusterSummary = {
  id: string;
  label?: string;
  engines: ClusterEngine[];
  classic_sov?: number;
  prompt_count?: number;
};

export type SerpSovRow = {
  week: string;
  cluster: string;
  domain: string;
  visibility_score: number;
  sov: number;
};

export type AioOverlapRow = {
  week: string;
  cluster: string;
  domain: string;
  aio_citations: number;
  avg_organic_rank: number | null;
  is_brand?: boolean;
};

export type Competitor = {
  domain: string;
  name?: string;
  status: string;
  citations?: number;
  avg_share?: number;
  share_period?: string | null;
  clusters?: string[];
  first_seen?: string;
  last_seen?: string;
};

export type CompetitorSeriesPoint = {
  week: string;
  cluster: string;
  engine: string;
  citations: number;
  share: number;
};

export type CompetitorMention = {
  prompt_id: string;
  text: string;
  cluster?: string;
  engine?: string;
  snapshot_date?: string;
  source_type: "aio" | "llm" | string;
};

export type CompetitorDetail = {
  competitor: Competitor;
  series: CompetitorSeriesPoint[];
  mentions: CompetitorMention[];
};

export type DiscoverCandidate = {
  domain: string;
  citations: number;
  sources: string[];
  clusters: string[];
};

export type DiscoverResult = {
  candidates: DiscoverCandidate[];
  cost_usd: number;
  include_external: boolean;
  cluster?: string | null;
  seed_keyword?: string | null;
};

export type DiscoverEstimate = {
  include_external: boolean;
  n_keywords: number;
  estimated_cost_usd: number;
  serp_unit_cost: number;
};

export type CompetitorKpiRival = {
  domain: string;
  name?: string;
  citations: number;
  share: number;
};

export type CompetitorKpis = {
  week: string | null;
  prev_week?: string | null;
  brand_share: number;
  brand_share_delta?: number | null;
  brand_citations: number;
  total_citations: number;
  top_rival: CompetitorKpiRival | null;
  gap_pp: number;
  gap_vs_tracked_rival_pp?: number;
  gap_pp_delta?: number | null;
  tracked_ahead: number;
  tracked_count: number;
  discovered_count: number;
  leaderboard: Array<{
    domain: string;
    name?: string;
    citations: number;
    share: number;
    share_delta?: number | null;
    is_brand?: boolean;
  }>;
};

export type ClusterCatalog = {
  id: string;
  label: string;
  terms: string[];
  sort_order?: number;
  prompt_count?: number;
  virtual?: boolean;
};

export type Prompt = {
  prompt_id: string;
  cluster: string;
  cluster_label?: string;
  text: string;
  type: "serp" | "chat" | "both";
  status: "active" | "candidate" | "archived";
  source?: string;
  ai_search_volume?: number | null;
  google_search_volume?: number | null;
  source_keyword?: string | null;
  intent?: string | null;
  research_session_id?: string | null;
};

export type ResearchCandidate = {
  keyword: string;
  google_volume: number;
  ai_volume: number;
  intent?: string | null;
  relevance: number;
  score: number;
  sources: string[];
  sample_questions: string[];
};

export type ResearchLandscapeAd = {
  domain: string;
  title: string;
  description?: string;
  url?: string;
  rank_absolute?: number | null;
};

export type ResearchLandscapeOrganic = {
  domain: string;
  title: string;
  url?: string;
  rank_absolute?: number | null;
};

export type ResearchLandscape = {
  keyword: string;
  paid: ResearchLandscapeAd[];
  organic: ResearchLandscapeOrganic[];
  paa: string[];
  related_searches: string[];
  aio_present: boolean;
  aio_citations: { domain: string; url?: string; title?: string }[];
  competitor_domains: string[];
  deep?: ResearchLandscape[];
};

export type ResearchPromptSuggestion = {
  kind: "catalog" | "proposed";
  role?: string;
  prompt_id?: string | null;
  cluster?: string | null;
  text: string;
  chat?: string | null;
  serp?: string | null;
  type?: string;
  status?: string;
  source_keyword?: string | null;
  rationale?: string;
  relevance?: number;
  score: number;
  duplicate_of?: string | null;
  similar_to?: string | null;
  ai_volume?: number;
  google_volume?: number;
  intent?: string | null;
  sample_questions?: string[];
  recommendation?: "track" | "tracked" | "duplicate" | "review";
  recommendation_reason?: string;
};

export type UnitCosts = {
  serp_usd: number;
  llm_usd: number;
  llm_engines: number;
};

export type MetricImpact = {
  now: { active_catalog_delta: number };
  next_weekly: {
    serp_prompts_delta: number;
    llm_responses_delta: number;
    cost_delta_usd: number;
    overlap_if_added: number | null;
    comparable_if_added: boolean | null;
  };
  manual_execute: {
    enters_headline_kpis: false;
    enters_week_sov: "only_if_no_weekly_run" | "no";
  };
};

export type CandidatePair = {
  pair_id: string;
  research_session_id?: string | null;
  chat: Prompt | null;
  serp: Prompt | null;
  recommendation: "promote" | "review";
  recommendation_reason: string;
  metric_impact: MetricImpact;
  source_keyword?: string | null;
  seed_keyword?: string | null;
  session_cost_usd?: number | null;
  has_raw?: boolean;
  intent?: string | null;
  sources?: string[];
  sample_questions?: string[];
  source_counts?: Record<string, number>;
};

export type CandidateInbox = {
  prompts: Prompt[];
  pairs: CandidatePair[];
  unit_costs: UnitCosts;
};

export type ResearchRawPhase = {
  phase: string;
  ok: boolean;
  cost_usd: number;
  error?: string | null;
  body?: unknown;
};

export type ResearchRaw = {
  phases: ResearchRawPhase[];
  openrouter?: {
    ok?: boolean;
    error?: string | null;
    model?: string | null;
    content?: string | null;
    usage?: unknown;
    messages?: unknown;
  } | null;
};

export type ResearchDiscoverResult = {
  session_id: string;
  seed: string;
  seed_keyword?: string;
  cluster: string;
  strategy: string;
  candidates: ResearchCandidate[];
  landscape?: ResearchLandscape;
  prompt_suggestions?: ResearchPromptSuggestion[];
  source_counts?: Record<string, number>;
  cost_usd: number;
  count: number;
  deep_serp?: boolean;
  status?: string;
  job_kind?: string | null;
  phase?: string | null;
  progress?: number;
  in_progress?: boolean;
  n_planned?: number | null;
  n_done?: number | null;
  error_summary?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  has_raw?: boolean;
};

export type ResearchJobStarted = {
  status: string;
  session_id: string;
  cluster: string;
  seed?: string;
  in_progress: boolean;
};

export type ResearchSessionSummary = {
  session_id: string;
  seed_keyword: string;
  cluster: string;
  strategy: string;
  cost_usd?: number;
  status?: string;
  job_kind?: string | null;
  phase?: string | null;
  created_at?: string;
  finished_at?: string | null;
};

export type RunEstimate = {
  mode: string;
  scope: string;
  cluster?: string | null;
  prompt_ids: string[];
  n_prompts: number;
  n_serp_calls: number;
  n_llm_calls: number;
  cost_estimated_usd: number;
  run_id_preview: string;
  within_daily_budget: boolean;
  within_weekly_budget: boolean;
  within_monthly_budget: boolean;
  monthly_spent_usd: number;
  monthly_budget_usd: number;
  monthly_remaining_usd: number;
  daily_budget_usd: number;
  weekly_budget_usd: number;
  can_start: boolean;
};

export type ScheduleGap = {
  kind: "weekly" | "monthly-primary" | "monthly-fallback";
  period: string;
  run_id: string;
  label: string;
  status: string;
  run_status?: string | null;
  suggested_action: string;
  error_summary?: string | null;
  api_error_count?: number;
};

export type ScheduleGapsResponse = {
  status: string;
  crons: Record<string, string>;
  gaps: ScheduleGap[];
  weeks: number;
  months: number;
};

export type RunRecord = {
  run_id: string;
  started_at?: string;
  finished_at?: string | null;
  n_prompts?: number;
  n_serp_calls?: number;
  n_llm_calls?: number;
  n_serp_planned?: number;
  n_llm_planned?: number;
  cost_estimated_usd?: number;
  cost_actual_usd?: number;
  status?: string;
  mode?: string;
  actor?: string | null;
  origin?: string | null;
  scope?: string;
  scope_cluster?: string;
  progress?: number;
  serp_progress?: number | null;
  llm_progress?: number | null;
  in_progress?: boolean;
  coverage_rate?: number;
  is_partial?: boolean;
  hidden?: boolean;
  source_run_id?: string | null;
  error_summary?: string | null;
  status_reason?: string | null;
  api_error_count?: number;
  last_progress_at?: string | null;
  cancel_requested_at?: string | null;
  planned_prompt_ids?: string[];
  errors?: RunPromptError[];
};

export type RunPromptError = {
  prompt_id: string;
  phase: string;
  engine?: string | null;
  error_type?: string | null;
  dfs_status_code?: number | null;
  message?: string | null;
  created_at?: string | null;
};

export type RunErrorAggregate = {
  dfs_status_code?: number | null;
  engine?: string | null;
  error_type: string;
  count: number;
  sample_message?: string | null;
};

export type KpiEngine = {
  engine: string;
  prompts: number;
  visible: number;
  presence_rate: number;
  share_of_voice: number;
};

export type KpiPromptSet = {
  serp_observed: number;
  llm_observed: number;
  active_catalog: number;
};

export type LlmDenominator = {
  measured: number;
  eligible: number;
  catalog: number;
  ratio_label: string;
  week?: string | null;
  note?: string | null;
};

export type DataHealth = {
  serp_run_id: string | null;
  llm_run_id: string | null;
  serp_status: string | null;
  llm_status: string | null;
  serp_coverage: { done: number; planned: number; rate: number };
  llm_coverage: { done: number; planned: number; rate: number };
  active_catalog: number;
  using_partial: boolean;
  comparable_to_previous: boolean;
  freshness_hours: number | null;
};

export type Kpis = {
  scope?: "week" | "month" | "run";
  week: string | null;
  month?: string | null;
  run_id?: string | null;
  /** When scope is latest_run hybrid: LLM metrics come from this run (may differ from run_id). */
  llm_run_id?: string | null;
  engines: KpiEngine[];
  prompt_set?: KpiPromptSet;
  data_health?: DataHealth | null;
  totals: {
    serp_prompts: number;
    aio_present: number;
    aio_present_rate: number;
    serp_cited: number;
    serp_citation_rate: number;
    llm_responses: number;
    llm_mentioned: number;
    llm_mention_rate: number;
    llm_cited: number;
    llm_citation_rate: number;
    share_of_voice: number;
    citation_own?: number;
    citation_universe?: number;
    /** Alias explícito de share_of_voice (citaciones). */
    citation_share_of_voice?: number;
    /** % visible (mención∨cita) pooled across engines. */
    brand_visibility_rate?: number;
    /** Menciones de la marca / (marca + competidores). */
    mention_share_of_voice?: number;
    classic_sov: number;
    gap_vs_rival_pp?: number;
    /** Dominio rival canónico (solo competidor tracked/discovered). */
    rival_domain?: string | null;
    rival_share?: number;
  };
};

export type KpiCompareLikeForLike = {
  serp_shared: number;
  llm_shared: number;
  only_in_a: number;
  only_in_b: number;
  a: Kpis["totals"];
  b: Kpis["totals"];
};

export type KpiCompare = {
  run_a?: string | null;
  run_b?: string | null;
  period_a?: string | null;
  period_b?: string | null;
  grain?: "week" | "month";
  a: Kpis | null;
  b: Kpis;
  compatible?: boolean;
  confidence?: "comparable" | "weak" | "incomparable";
  overlap_rate?: number;
  composition?: "lfl" | "full";
  effects?: Record<string, { repeated?: number | null; added?: number | null }>;
  citations?: { own: number; universe: number };
  /** Like-for-like deltas (default for UI). Null when incomparable. */
  deltas: Record<string, number | null>;
  /** Full-set deltas (composition-sensitive). */
  deltas_full?: Record<string, number | null>;
  like_for_like?: KpiCompareLikeForLike;
};

export type ExecutiveReport = {
  grain: "week" | "month";
  period?: string | null;
  week?: string | null;
  month?: string | null;
  previous_period?: string | null;
  period_closed?: boolean;
  partial?: boolean;
  run_id?: string | null;
  kind?: "global" | "market" | string;
  market?: { market_id?: string; label?: string };
  markets?: { market_id: string; label?: string; is_base?: boolean; kpis?: Kpis | null }[];
  paired?: {
    origin_prompt_id?: string;
    base_text?: string;
    market_id?: string;
    prompt_id?: string;
    text?: string;
    engines?: { engine?: string; mentioned?: number; cited?: number }[];
  }[];
  kpis?: Kpis | null;
  llm_denominator?: LlmDenominator | null;
  compare?: KpiCompare | null;
  composition?: "lfl" | "full";
  promotions?: { batch_id?: string; at?: string; actor?: string | null; n: number; label: string }[];
  spark_series?: Partial<Record<string, number[]>>;
  prompt_movers?: {
    gains?: { prompt_id?: string; text?: string; delta?: number | null }[];
    drops?: { prompt_id?: string; text?: string; delta?: number | null }[];
  } | null;
  snapshot?: "latest_run" | "period";
  narrative?: {
    headline?: string;
    tldr?: string;
    wins?: string[];
    losses?: string[];
    actions?: string[];
  };
  brand_citations?: BrandCitationSummary | null;
  owned_citations?: {
    url?: string;
    domain?: string;
    engine?: string;
    prompt_id?: string;
    text?: string;
    ownership?: string;
    title?: string;
    snapshot_date?: string;
  }[];
  markdown?: string;
  /** Hub-facing structured export (aeo-export-v1). Present for grain=month. */
  export?: Record<string, unknown> | null;
  targets?: {
    citation_sov?: number;
    citation_sov_extra_mile?: number;
    brand_visibility?: number;
    window_weeks?: number;
  } | null;
  forecast?: {
    actual?: { citation_sov?: number | null; brand_visibility?: number | null };
    gap_to_target?: { citation_sov?: number | null; brand_visibility?: number | null };
    forecast?: { citation_sov?: number[]; brand_visibility?: number[] };
    history?: { citation_sov?: number[]; brand_visibility?: number[] };
    targets?: ExecutiveReport["targets"];
  } | null;
};

export type BrandCitationSummary = {
  available: boolean;
  status?: string;
  grain?: string;
  period?: string | null;
  week?: string | null;
  market_id?: string;
  platform?: string;
  label?: string;
  note?: string;
  weeks?: string[];
  total_mentions?: number | null;
  ai_search_volume?: number | null;
  unique_owned_urls?: number | null;
  rows_stored?: number | null;
  detail_total?: number | null;
  truncated?: boolean;
  coverage_text?: string | null;
  delta_mentions?: number | null;
  new_urls?: number | null;
  lost_urls?: number | null;
  previous_week?: string | null;
  cost_usd?: number | null;
  captured_at?: string | null;
};

export type BrandCitationDomain = {
  domain: string;
  citations: number;
  urls: number;
  best_rank?: number | null;
  ai_search_volume?: number;
};

export type BrandCitationPage = {
  url: string;
  title?: string;
  citations: number;
  best_rank?: number | null;
  ai_search_volume?: number;
};

export type BrandCitationEvent = {
  id: number;
  question?: string;
  answer?: string;
  ai_search_volume?: number | null;
  model_name?: string;
  language_code?: string;
  platform?: string;
  rank?: number | null;
  snippet?: string;
  title?: string;
  url?: string;
  domain?: string;
};

export type CompetitorMultiSeries = {
  weeks: number;
  domains: string[];
  labels: Record<string, string>;
  chart: Array<Record<string, string | number | null>>;
};

export type RivalPlaybook = {
  rival_domain?: string | null;
  week?: string | null;
  gap_vs_rival_pp?: number | null;
  rival_citations?: number | null;
  brand_citations?: number | null;
  top_rival?: { domain?: string; name?: string; citations?: number; share?: number } | null;
  gaps_where_rival_wins: Array<{
    cluster?: string;
    engine?: string;
    week?: string;
    presence_rate?: number;
    rival_domain?: string;
    rival_share?: number;
    action?: string;
  }>;
  mentions?: Array<Record<string, unknown>>;
  count: number;
};

export type CitationOwnership = "own" | "competitor" | "earned" | "other" | "all";

export type CitationRow = {
  url?: string;
  domain?: string;
  title?: string | null;
  ownership: "own" | "competitor";
  engine?: string;
  cluster?: string | null;
  prompt_id?: string;
  prompt_text?: string;
  text?: string;
  snapshot_date?: string | null;
  run_id?: string | null;
  competitor_status?: string | null;
};

export type CitationsListResponse = {
  grain: "week" | "month";
  period?: string | null;
  items: CitationRow[];
  total: number;
  limit: number;
  offset: number;
};

export type CitationInsight = {
  type: string;
  title: string;
  detail?: string;
  metric?: number | string | null;
  href?: string | null;
  prompt_id?: string;
  domain?: string;
};

export type CitationsSummary = {
  grain: "week" | "month";
  period?: string | null;
  previous_period?: string | null;
  partial?: boolean;
  period_closed?: boolean;
  owned_citation_count: number;
  competitor_citation_count: number;
  total_citation_count: number;
  owned_citation_share: number;
  owned_unique_urls: number;
  citation_share_of_voice: number;
  serp_own?: number;
  serp_universe?: number;
  llm_own?: number;
  llm_universe?: number;
  serp_citation_rate: number;
  llm_citation_rate: number;
  mention_share_of_voice?: number;
  owned_delta?: number | null;
  top_owned_urls: {
    url: string;
    domain?: string;
    title?: string | null;
    citations: number;
    engines: string[];
    clusters: string[];
  }[];
  top_competitor_domains: {
    domain: string;
    citations: number;
    share: number;
    competitor_status?: string | null;
  }[];
  insights: CitationInsight[];
};

export type InsightActionable = {
  id: string;
  title: string;
  detail?: string;
  prompt_id?: string | null;
  engine?: string | null;
  href?: string | null;
  opportunity_id?: string | null;
  cluster?: string | null;
};

export type RunInsight = {
  insight_id: string;
  run_id?: string;
  previous_run_id?: string | null;
  metric_key: string;
  delta: number | null;
  direction?: string;
  conclusion: string;
  actionables: InsightActionable[];
  rank?: number;
  confidence?: string | null;
};

export type WhatChanged = {
  available: boolean;
  current_run_id: string | null;
  previous_run_id: string | null;
  compare: KpiCompare | null;
  insights?: RunInsight[];
};

export type PromptMover = {
  prompt_id: string;
  text: string;
  presence_rate: number;
  previous_presence_rate: number;
  delta: number | null;
  change_label?: "nuevo" | "sin datos" | null;
};

export type PromptMovers = {
  available: boolean;
  current_serp_run_id: string | null;
  current_llm_run_id: string | null;
  previous_serp_run_id: string | null;
  previous_llm_run_id: string | null;
  gains: PromptMover[];
  drops: PromptMover[];
  using_partial?: boolean;
  shared_prompts?: number;
};

export type RunCoverage = {
  run_id: string;
  found: boolean;
  status?: string;
  mode?: string;
  source_run_id?: string | null;
  error_summary?: string | null;
  api_error_count?: number;
  errors?: RunPromptError[];
  error_aggregates?: RunErrorAggregate[];
  permanent_errors_only?: boolean;
  serp_coverage?: { done: number; planned: number; rate: number };
  llm_coverage?: { done: number; planned: number; rate: number };
  missing_prompt_ids?: string[];
  missing_serp_prompt_ids?: string[];
  missing_llm_prompt_ids?: string[];
  missing_llm_pairs?: { prompt_id: string; engine: string }[];
  missing_llm_pair_count?: number;
  missing_count?: number;
  planned_prompt_ids?: string[];
  plan_source?: string;
  note?: string;
};

export type CompetitorPage = {
  items: Competitor[];
  total: number;
  limit: number;
  offset: number;
};

export type LiveAnalysisOpportunity = {
  opportunity_id: string;
  prompt_id: string;
  cluster?: string | null;
  engine: string;
  rival_domain?: string | null;
  impact_score?: number | null;
  cited_url?: string | null;
  status?: string | null;
  notes?: string | null;
  source_run_id?: string | null;
  opportunity_type?: string | null;
  title?: string | null;
  action?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type LiveAnalysis = {
  presence: "present" | "absent" | "partial";
  diagnosis: string[];
  opportunities: LiveAnalysisOpportunity[];
  cached?: boolean;
  error?: boolean;
};

export type LiveTestPoll = {
  run_id: string;
  prompt_id: string | null;
  in_progress: boolean;
  status: string | null;
  run: RunRecord & { progress?: number; serp_progress?: number | null; llm_progress?: number | null };
  result: PromptDetail | null;
  analysis?: LiveAnalysis | null;
};

export type PromptLlmSignal = {
  engine: string;
  mentioned: boolean;
  cited: boolean;
  signal: string;
};

export type PromptVisibility = {
  prompt_id: string;
  cluster: string;
  cluster_label?: string;
  text: string;
  type: "serp" | "chat" | "both";
  serp: { aio_present: boolean; aio_rank: number | null; brand_cited: boolean } | null;
  llm: PromptLlmSignal[];
};

export type SourceRef = { domain?: string; url?: string; title?: string };

export type PromptDetail = {
  prompt: Prompt;
  week: string | null;
  run_id?: string | null;
  serp: {
    run_id: string;
    keyword: string;
    snapshot_date: string;
    aio_present: number;
    aio_rank_absolute: number | null;
    aio_text: string | null;
    references: SourceRef[];
    brand_cited: number;
    competitors: string[];
  } | null;
  llm: Array<{
    run_id: string;
    engine: string;
    model: string | null;
    snapshot_date: string;
    response_text: string | null;
    sources: SourceRef[];
    brand_mentioned: number;
    brand_cited: number;
    mention_signal: string;
    competitors: string[];
  }>;
};

export type AuthUser = {
  user_id: string;
  email: string;
  role: "admin" | "viewer";
  active: boolean;
  must_change_password?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export type SetupStatus = {
  complete: boolean;
  steps: {
    credentials: boolean;
    brand: boolean;
    market: boolean;
    competitors: boolean;
    dfs: boolean;
  };
  brand: {
    brand_id: string;
    name?: string | null;
    domain?: string | null;
    setup_confirmed_at?: string | null;
  };
  market: {
    market_id: string;
    label?: string | null;
    country_iso?: string | null;
    language_code?: string | null;
    language_name?: string | null;
    location_name?: string | null;
    location_code?: number | null;
    setup_confirmed_at?: string | null;
  };
  competitors_tracked: number;
};


export type IntegrationEndpoint = {
  method: string;
  path: string;
  description: string;
};

export type IntegrationMcpTool = {
  name: string;
  description: string;
  args: string[];
};

export type IntegrationCatalog = {
  api_version: string;
  mcp: {
    transport: string;
    path: string;
    url: string;
    read_only: boolean;
    auth: string[];
    tools: IntegrationMcpTool[];
  };
  rest: {
    base_path: string;
    url: string;
    auth: string[];
    note: string;
    read: IntegrationEndpoint[];
    write: IntegrationEndpoint[];
  };
  snippets: {
    cursor_mcp: {
      mcpServers: Record<
        string,
        { url: string; headers: Record<string, string> }
      >;
    };
    curl_health: string;
    curl_kpis: string;
    curl_mcp_initialize: string;
  };
};

export type AdminStatus = {
  system: {
    api_version: string;
    db_backend: string;
    db_status: string;
    admin_key_mode: string;
    api_key_set: boolean;
    admin_key_set: boolean;
    api_key?: {
      configured: boolean;
      masked: string;
      source: string;
      length: number;
      env_still_active?: boolean;
    };
  };
  prompts: {
    active: number;
    candidate: number;
    archived: number;
    clusters: number;
  };
  pending_queues?: {
    llm_expansion_to_add: number;
    llm_eligible: number;
    llm_catalog?: number;
    llm_measured?: number;
    llm_measured_week?: string | null;
    llm_measured_run_id?: string | null;
    llm_coverage_ok?: boolean;
    aio_async_pending: number;
    total: number;
  };
  executions: {
    running: RunRecord | null;
    last_run: RunRecord | null;
    recent: RunRecord[];
  };
  costs: {
    monthly_spent_usd: number;
    monthly_budget_usd: number;
    monthly_remaining_usd: number;
    daily_budget_eur: number;
    weekly_budget_eur: number;
    runs_this_month: { count: number; estimated_usd: number; actual_usd: number };
    research_this_month: { count: number; spent_usd: number };
    unit_costs: { serp_usd: number; llm_usd: number; serp_method: string };
  };
  dataforseo: {
    configured: boolean;
    login_masked: string;
    source: string;
    auth_ok?: boolean;
    balance_usd?: number | null;
    auth_error?: string;
  };
  cron: {
    weekly?: string;
    monthly_primary?: string;
    monthly_fallback?: string;
    serp?: string;
    llm?: string;
    requires_restart: boolean;
    hot_reload?: boolean;
  };
  backup: {
    configured: boolean;
    cron: string;
    last_success?: string | null;
    last_error?: string | null;
    last_target?: string | null;
    last_restore_ok?: string | null;
    last_restore_rows?: Record<string, number> | null;
    last_restore_error?: string | null;
  };
  alerts?: { slack: boolean; email: boolean; configured: boolean };
  monitoring?: {
    latest_complete_week: string | null;
    coverage: number | null;
    huecos: number | null;
    error_events: number | null;
    threshold: number | null;
    status: string | null;
    reason?: string | null;
  };
};

export type ConfigField<T = string | number> = {
  value?: T;
  configured?: boolean;
  source?: string;
};

export type AdminConfig = {
  config: Record<string, ConfigField>;
  admin_key_mode: string;
  cron_requires_restart: boolean;
  cron_hot_reload?: boolean;
};

import { asArray, normalizeCompetitorPage, warnMalformed } from "./normalize";

function shapeKeysOfSafe(value: unknown): string[] {
  if (value == null) return ["null"];
  if (Array.isArray(value)) return ["array"];
  if (typeof value === "object") return Object.keys(value as object).slice(0, 12);
  return [typeof value];
}

const uiHeaders = { "X-AEO-Origin": "ui" };
const MARKET_KEY = "aeo.market";

function readStoredMarket(): string {
  try {
    return localStorage.getItem(MARKET_KEY) || "es";
  } catch {
    return "es";
  }
}

let activeMarket = readStoredMarket();

export function getActiveMarket(): string {
  return activeMarket;
}

export function setActiveMarket(id: string): void {
  activeMarket = id || "es";
  try {
    localStorage.setItem(MARKET_KEY, activeMarket);
  } catch {
    /* private mode */
  }
}

function withMarket(path: string): string {
  if (!path.startsWith("/api/") || /[?&]market=/.test(path)) return path;
  const join = path.includes("?") ? "&" : "?";
  return `${path}${join}market=${encodeURIComponent(activeMarket)}`;
}

export class ApiError extends Error {
  status: number;
  retryAfterMs: number;

  constructor(message: string, status: number, retryAfterMs = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterMs = retryAfterMs;
  }
}

function retryAfterMsFrom(res: Response): number {
  const raw = Number(res.headers.get("Retry-After"));
  if (Number.isFinite(raw) && raw >= 0) return Math.max(2000, Math.round(raw * 1000));
  return 2000;
}

export function isColdBuildError(e: unknown): boolean {
  if (e instanceof ApiError && (e.status === 504 || e.retryAfterMs > 0)) return true;
  const msg = e instanceof Error ? e.message : String(e);
  return (
    msg.includes("504") ||
    msg.includes("calculándose") ||
    msg.includes("tardó demasiado")
  );
}

async function get<T>(path: string, timeoutMs?: number): Promise<T> {
  const ctrl = timeoutMs ? new AbortController() : undefined;
  const timer = timeoutMs ? window.setTimeout(() => ctrl?.abort(), timeoutMs) : undefined;
  try {
  const res = await fetch(withMarket(path), { credentials: "include", headers: uiHeaders, signal: ctrl?.signal });
  if (!res.ok) {
    let detail = `${path} -> ${res.status}`;
    try {
      const j = await res.json();
      if (j?.detail) detail = String(j.detail);
    } catch {
      /* keep status */
    }
    const retryAfterMs = res.status === 504 ? retryAfterMsFrom(res) : 0;
    throw new ApiError(detail, res.status, retryAfterMs);
  }
  return res.json();
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") {
      throw new ApiError("La petición tardó demasiado. Reintenta en unos segundos.", 504, 2000);
    }
    throw e;
  } finally {
    if (timer) window.clearTimeout(timer);
  }
}

/** Retry on 504 / cold-cache builds and client timeouts. */
async function getRetry<T>(
  path: string,
  opts?: { timeoutMs?: number; retries?: number; delayMs?: number },
): Promise<T> {
  const retries = opts?.retries ?? 2;
  const delayMs = opts?.delayMs ?? 2000;
  let last: unknown;
  for (let i = 0; i <= retries; i++) {
    try {
      return await get<T>(path, opts?.timeoutMs);
    } catch (e) {
      last = e;
      const retriable = isColdBuildError(e);
      if (i < retries && retriable) {
        const hinted = e instanceof ApiError && e.retryAfterMs > 0 ? e.retryAfterMs : delayMs;
        await new Promise((r) => setTimeout(r, hinted));
        continue;
      }
      throw e;
    }
  }
  throw last instanceof Error ? last : new Error(String(last));
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(withMarket(path), {
    method: "POST",
    credentials: "include",
    headers: body ? { "Content-Type": "application/json", ...uiHeaders } : uiHeaders,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

async function put<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(withMarket(path), {
    method: "PUT",
    credentials: "include",
    headers: body ? { "Content-Type": "application/json", ...uiHeaders } : uiHeaders,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

async function patch<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(withMarket(path), {
    method: "PATCH",
    credentials: "include",
    headers: body ? { "Content-Type": "application/json", ...uiHeaders } : uiHeaders,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

async function del<T>(path: string): Promise<T> {
  const res = await fetch(withMarket(path), { method: "DELETE", credentials: "include", headers: uiHeaders });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

function adminHeaders(adminKey?: string): HeadersInit {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (adminKey) headers["X-Admin-Key"] = adminKey;
  return headers;
}

async function getAdmin<T>(path: string, adminKey?: string): Promise<T> {
  const headers: Record<string, string> = {};
  if (adminKey) headers["X-Admin-Key"] = adminKey;
  const res = await fetch(path, { credentials: "include", headers });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

async function patchAdmin<T>(path: string, body: unknown, adminKey?: string): Promise<T> {
  const res = await fetch(path, {
    method: "PATCH",
    credentials: "include",
    headers: adminHeaders(adminKey),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

async function postAdmin<T>(path: string, body: unknown, adminKey?: string): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    credentials: "include",
    headers: adminHeaders(adminKey),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = j.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${path} -> ${detail}`);
  }
  return res.json();
}

export type LoginHints = {
  needs_setup?: boolean;
  must_change_password?: boolean;
  prefill_defaults: boolean;
  recovery_available?: boolean;
  demo_mode?: boolean;
  setup_requires_token?: boolean;
};

export const authApi = {
  login: (email: string, password: string) =>
    post<{ status: string; user: AuthUser }>("/api/auth/login", { email, password }),
  setupAdmin: (body: { email: string; password: string; install_token: string }) =>
    post<{ status: string; user: AuthUser; recovery_code?: string }>("/api/auth/setup", body),
  logout: () => post<{ status: string }>("/api/auth/logout"),
  loginHints: () => get<LoginHints>("/api/auth/login-hints"),
  changeCredentials: (body: {
    current_password: string;
    email: string;
    password: string;
  }) =>
    post<{ status: string; user: AuthUser; recovery_code?: string }>(
      "/api/auth/change-credentials",
      body,
    ),
  acknowledgeRecoveryCode: () => post<{ status: string }>("/api/auth/ack-recovery-code", {}),
  recoverAccess: (body: { recovery_code: string; email: string; password: string }) =>
    post<{ status: string; user: AuthUser; recovery_code?: string }>("/api/auth/recovery", body),
  me: async () => {
    // Hardening: never block the shell for minutes on a hung /me (outage lesson).
    let last: unknown;
    for (let i = 0; i < 2; i++) {
      try {
        return await get<{ user: AuthUser }>("/api/auth/me", 8_000);
      } catch (e) {
        last = e;
        const msg = e instanceof Error ? e.message : "";
        // 401 = logged out; do not retry.
        if (msg.includes("401") || msg.includes("Unauthorized")) throw e;
        if (i === 0) await new Promise((r) => setTimeout(r, 500));
      }
    }
    throw last instanceof Error ? last : new Error("No se pudo cargar la sesión");
  },
};

export const adminApi = {
  status: () => get<AdminStatus>("/api/admin/status"),
  config: () => get<AdminConfig>("/api/admin/config"),
  setupStatus: () => get<SetupStatus>("/api/admin/setup-status"),
  patchBrand: (body: { name: string; domain: string; brand_id?: string }) =>
    patch<{ status: string; brand: Record<string, unknown> }>("/api/admin/brand", body),
  confirmBaseMarket: (body: {
    label: string;
    country_iso: string;
    language_code: string;
    language_name: string;
    location_name: string;
    location_code?: number;
  }) =>
    patch<{ status: string; market: Record<string, unknown> }>("/api/admin/markets/base", body),
  listUsers: () => get<{ users: AuthUser[] }>("/api/admin/users"),
  createUser: (body: {
    email: string;
    password: string;
    role: "admin" | "viewer";
    active?: boolean;
  }) => post<{ status: string; user: AuthUser }>("/api/admin/users", body),
  updateUser: (
    userId: string,
    body: {
      email?: string;
      password?: string;
      role?: "admin" | "viewer";
      active?: boolean;
    },
  ) => patch<{ status: string; user: AuthUser }>(`/api/admin/users/${encodeURIComponent(userId)}`, body),
  deleteUser: (userId: string) =>
    del<{ status: string; user_id: string }>(`/api/admin/users/${encodeURIComponent(userId)}`),
  testAlert: () =>
    post<{ ok: boolean; slack: boolean; email: boolean; error?: string | null }>(
      "/api/admin/test/alert",
      {},
    ),
  testDfs: (body?: { login?: string; password?: string }) =>
    post<{ ok: boolean; login_masked?: string; balance_usd?: number | null; error?: string }>(
      "/api/admin/test/dfs",
      body ?? {},
    ),
  patchConfig: (
    body: Record<string, string | number | string[] | undefined>,
    adminKey?: string,
  ) =>
    patchAdmin<{
      status: string;
      updated: string[];
      requires_restart: boolean;
      schedule_reloaded?: boolean;
      schedule_error?: string | null;
      config: AdminConfig["config"];
    }>(
      "/api/admin/config",
      body,
      adminKey,
    ),
  updateDfsCredentials: (body: { login: string; password: string }, adminKey?: string) =>
    postAdmin<{ status: string; login_masked: string; balance_usd?: number | null }>(
      "/api/admin/secrets/dfs",
      body,
      adminKey,
    ),
  apiKeyStatus: (adminKey?: string) =>
    getAdmin<{
      configured: boolean;
      masked: string;
      source: string;
      length: number;
      env_still_active?: boolean;
    }>("/api/admin/secrets/api-key", adminKey),
  setApiKey: (
    body: { api_key?: string; generate?: boolean },
    adminKey?: string,
  ) =>
    postAdmin<{
      status: string;
      generated: boolean;
      api_key: string;
      masked: string;
      source: string;
      env_file_synced: boolean;
      needs_web_restart: boolean;
    }>("/api/admin/secrets/api-key", body, adminKey),
  exportApiKey: (adminKey?: string) =>
    getAdmin<{ api_key: string; source: string; masked: string; length: number }>(
      "/api/admin/secrets/api-key/export",
      adminKey,
    ),
};

// ---------------------------------------------- Presentation (Fase 2, 30-sep)

/** Porcentaje con n, k y Wilson 95%. p/lo/hi en 0-1. low_sample = n < 10. */
export type PresentationRateBlock = {
  n: number;
  k: number;
  p: number | null;
  lo: number | null;
  hi: number | null;
  low_sample: boolean;
};

/** Salud de la semana: cobertura, huecos, errores y comparabilidad. */
export type PresentationHealth = {
  week: string;
  run_id: string | null;
  status: string | null;
  coverage: number | null;
  huecos: number | null;
  error_events: number | null;
  prev_week: string | null;
  prev_status: string | null;
  prev_coverage: number | null;
  comparable_to_previous: boolean;
  deltas_hidden: boolean;
};

/** KPIs por motor: no-marca y marca SIEMPRE separados (decisión D4). */
export type PresentationEngineOverview = {
  engine: string;
  non_brand: PresentationRateBlock;
  brand: PresentationRateBlock;
  /** Delta de presencia no-marca en pp vs semana previa; null si no comparable. */
  delta_pp: number | null;
};

export type PresentationOverview = {
  week: string | null;
  cohort: string;
  prefix: string | null;
  health: PresentationHealth | null;
  engines: PresentationEngineOverview[];
  gap_vs_rival_pp?: number;
  gap_definition?: string;
  sample_n?: number;
};

export type RunEvent = {
  id: number;
  run_id: string;
  at: string;
  event: string;
  detail: Record<string, unknown>;
};

export type PresentationSeriesPoint = PresentationRateBlock & {
  week: string;
  /** Media móvil de 4 semanas (0-1); null hasta el 4º punto. */
  mma4: number | null;
};

export type PresentationSeries = {
  cohort: string;
  prefix: string | null;
  brand: boolean;
  engines: Array<{ engine: string; points: PresentationSeriesPoint[] }>;
};

export type PresentationDirectionRival = {
  domain: string;
  rival_citations_4w: number;
  own_citations_4w: number;
  rival_share_4w: number | null;
  own_share_4w: number | null;
  /** Citas propias − rival en la semana actual. */
  delta_citations_week: number;
};

export type PresentationDirectionEngine = {
  engine: string;
  presence: PresentationRateBlock;
  trend_4w_pp: number | null;
  rival: PresentationDirectionRival | null;
};

export type PresentationDirection = {
  week: string | null;
  cohort: string;
  health: PresentationHealth | null;
  engines: PresentationDirectionEngine[];
};

export type PresentationHeatmapCell = PresentationRateBlock & {
  /** Técnico: la UI lo muestra como "Especialidad". */
  cluster: string;
  engine: string;
};

export type PresentationGap = {
  opportunity_id: string;
  prompt_id: string;
  cluster: string;
  engine: string;
  rival_domain: string | null;
  cited_url: string | null;
  impact_score: number | null;
  status: string;
  candidate_own_url: string | null;
};

export type PresentationOperational = {
  week: string | null;
  cohort: string;
  prefix: string | null;
  health: PresentationHealth | null;
  heatmap: PresentationHeatmapCell[];
  gaps: PresentationGap[];
};

export const api = {
  health: () => get<{ status: string; last_run: unknown }>("/health"),
  presentationOverview: (
    params: { week?: string; period?: string; cohort?: string; prefix?: string } = {},
  ) => {
    const q = new URLSearchParams();
    if (params.week) q.set("week", params.week);
    if (params.period) q.set("period", params.period);
    if (params.cohort) q.set("cohort", params.cohort);
    if (params.prefix) q.set("prefix", params.prefix);
    return get<PresentationOverview>(`/api/presentation/overview?${q.toString()}`);
  },
  presentationSeries: (
    params: {
      engine?: string;
      cluster?: string;
      cohort?: string;
      prefix?: string;
      weeks?: number;
      brand?: boolean;
      through_week?: string;
    } = {},
  ) => {
    const q = new URLSearchParams();
    if (params.engine) q.set("engine", params.engine);
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.cohort) q.set("cohort", params.cohort);
    if (params.prefix) q.set("prefix", params.prefix);
    if (params.weeks) q.set("weeks", String(params.weeks));
    if (params.brand) q.set("brand", "true");
    if (params.through_week) q.set("through_week", params.through_week);
    return get<PresentationSeries>(`/api/presentation/series?${q.toString()}`);
  },
  presentationDirection: (params: { week?: string; cohort?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.week) q.set("week", params.week);
    if (params.cohort) q.set("cohort", params.cohort);
    return get<PresentationDirection>(`/api/presentation/direction?${q.toString()}`);
  },
  presentationOperational: (
    params: { week?: string; cohort?: string; prefix?: string; engine?: string; limit?: number } = {},
  ) => {
    const q = new URLSearchParams();
    if (params.week) q.set("week", params.week);
    if (params.cohort) q.set("cohort", params.cohort);
    if (params.prefix) q.set("prefix", params.prefix);
    if (params.engine) q.set("engine", params.engine);
    if (params.limit) q.set("limit", String(params.limit));
    return get<PresentationOperational>(`/api/presentation/operational?${q.toString()}`);
  },
  integrationCatalog: () => get<IntegrationCatalog>("/api/meta/integration"),
  clusters: () => get<ClusterSummary[]>("/api/clusters"),
  serpSov: (params: { cluster?: string; weeks?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.weeks) q.set("weeks", String(params.weeks));
    return get<SerpSovRow[]>(`/api/serp-sov?${q}`);
  },
  serpSovOverlap: (cluster?: string) => {
    const q = cluster ? `?cluster=${encodeURIComponent(cluster)}` : "";
    return get<AioOverlapRow[]>(`/api/serp-sov/overlap${q}`);
  },
  sov: (params: { cluster?: string; engine?: string; weeks?: number; week?: string }) => {
    const q = new URLSearchParams();
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.engine) q.set("engine", params.engine);
    if (params.weeks) q.set("weeks", String(params.weeks));
    if (params.week) q.set("week", params.week);
    return get<ClusterEngine[]>(`/api/sov?${q}`);
  },
  gaps: (
    threshold = 0.3,
    params: { week?: string; run_id?: string; latest_run?: boolean; allow_partial?: boolean } = {},
  ) => {
    const q = new URLSearchParams();
    q.set("threshold", String(threshold));
    if (params.week) q.set("week", params.week);
    if (params.run_id) q.set("run_id", params.run_id);
    if (params.latest_run) q.set("latest_run", "true");
    if (params.allow_partial) q.set("allow_partial", "true");
    return get<GapRow[]>(`/api/gaps?${q}`);
  },
  gapPrompts: (params: {
    cluster: string;
    engine: string;
    run_id?: string;
    week?: string;
    latest_run?: boolean;
    allow_partial?: boolean;
    limit?: number;
  }) => {
    const q = new URLSearchParams();
    q.set("cluster", params.cluster);
    q.set("engine", params.engine);
    if (params.run_id) q.set("run_id", params.run_id);
    if (params.week) q.set("week", params.week);
    if (params.latest_run !== undefined) q.set("latest_run", params.latest_run ? "true" : "false");
    if (params.allow_partial) q.set("allow_partial", "true");
    if (params.limit) q.set("limit", String(params.limit));
    return get<GapPrompts>(`/api/gaps/prompts?${q}`);
  },
  kpis: (
    params: { week?: string; run_id?: string; latest_run?: boolean; allow_partial?: boolean } = {},
  ) => {
    const q = new URLSearchParams();
    if (params.week) q.set("week", params.week);
    if (params.run_id) q.set("run_id", params.run_id);
    if (params.latest_run) q.set("latest_run", "true");
    if (params.allow_partial) q.set("allow_partial", "true");
    const qs = q.toString();
    return get<Kpis>(`/api/kpis${qs ? `?${qs}` : ""}`);
  },
  kpisCompare: (runA: string, runB: string) =>
    get<KpiCompare>(`/api/kpis/compare?run_a=${encodeURIComponent(runA)}&run_b=${encodeURIComponent(runB)}`),
  whatChanged: (allowPartial = false) => {
    const q = allowPartial ? "?allow_partial=true" : "";
    return get<WhatChanged>(`/api/kpis/what-changed${q}`);
  },
  promptMovers: (allowPartial = false, limit = 5) => {
    const q = new URLSearchParams();
    if (allowPartial) q.set("allow_partial", "true");
    q.set("limit", String(limit));
    return get<PromptMovers>(`/api/kpis/prompt-movers?${q}`);
  },
  runCoverage: (runId: string) => get<RunCoverage>(`/api/runs/${encodeURIComponent(runId)}/coverage`),
  runEvents: (runId: string) =>
    get<{ run_id: string; events: RunEvent[] }>(`/api/runs/${encodeURIComponent(runId)}/events`),
  retryMissing: (runId: string) =>
    post<{ status: string; run_id: string; source_run_id: string; missing_count: number }>(
      `/api/runs/${encodeURIComponent(runId)}/retry-missing`,
      {},
    ),
  abortRun: (runId: string) =>
    post<{ status: string; run_id: string; action: string; run?: RunRecord | null }>(
      `/api/runs/${encodeURIComponent(runId)}/abort`,
      {},
    ),
  restartRun: (runId: string) =>
    post<{ status: string; run_id: string; source_run_id: string; estimate?: RunEstimate }>(
      `/api/runs/${encodeURIComponent(runId)}/restart`,
      {},
    ),
  discoveredCompetitors: async (
    limit = 50,
    params: { page?: number; q?: string; cluster?: string } = {},
  ) => {
    const q = new URLSearchParams();
    q.set("limit", String(limit));
    q.set("page", String(params.page ?? 1));
    if (params.q) q.set("q", params.q);
    if (params.cluster) q.set("cluster", params.cluster);
    const raw = await get<unknown>(`/api/competitors/discovered?${q}`);
    const { page, malformed, shapeKeys } = normalizeCompetitorPage(raw, {
      limit,
      offset: ((params.page ?? 1) - 1) * limit,
    });
    if (malformed) warnMalformed("/api/competitors/discovered", shapeKeys);
    return page;
  },
  newCompetitors: async (
    limit = 50,
    params: { offset?: number; q?: string; cluster?: string } = {},
  ) => {
    const q = new URLSearchParams();
    q.set("limit", String(limit));
    if (params.offset) q.set("offset", String(params.offset));
    if (params.q) q.set("q", params.q);
    if (params.cluster) q.set("cluster", params.cluster);
    const raw = await get<unknown>(`/api/competitors/new?${q}`);
    const { page, malformed, shapeKeys } = normalizeCompetitorPage(raw, {
      limit,
      offset: params.offset ?? 0,
    });
    if (malformed) warnMalformed("/api/competitors/new", shapeKeys);
    return page;
  },
  competitors: async (status?: string, cluster?: string) => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    if (cluster) q.set("cluster", cluster);
    const qs = q.toString();
    const raw = await get<unknown>(`/api/competitors${qs ? `?${qs}` : ""}`);
    const items = asArray<Competitor>(raw);
    if (!Array.isArray(raw)) warnMalformed("/api/competitors", shapeKeysOfSafe(raw));
    return items;
  },
  competitorKpis: async () => {
    const raw = await get<CompetitorKpis & Record<string, unknown>>("/api/competitors/kpis");
    const leaderboard = asArray<CompetitorKpis["leaderboard"][number]>(raw?.leaderboard);
    return { ...raw, leaderboard };
  },
  competitorMultiSeries: (params: { weeks?: number; domains?: string[] } = {}) => {
    const q = new URLSearchParams();
    if (params.weeks) q.set("weeks", String(params.weeks));
    if (params.domains?.length) q.set("domains", params.domains.join(","));
    const qs = q.toString();
    return getRetry<CompetitorMultiSeries>(`/api/competitors/series${qs ? `?${qs}` : ""}`, {
      timeoutMs: 20_000,
      retries: 2,
      delayMs: 1500,
    });
  },
  competitorPlaybook: (params: { domain?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.domain) q.set("domain", params.domain);
    if (params.limit) q.set("limit", String(params.limit));
    const qs = q.toString();
    return getRetry<RivalPlaybook>(`/api/competitors/playbook${qs ? `?${qs}` : ""}`, {
      timeoutMs: 20_000,
    });
  },
  competitorsExportUrl: (status?: string) => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    const qs = q.toString();
    return `/api/competitors/export.csv${qs ? `?${qs}` : ""}`;
  },
  promptsExportUrl: (params: { cluster?: string; status?: string; type?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.status) q.set("status", params.status);
    if (params.type) q.set("type", params.type);
    const qs = q.toString();
    return `/api/prompts/export.csv${qs ? `?${qs}` : ""}`;
  },
  gapsExportUrl: (params: { threshold?: number; latest_run?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (params.threshold != null) q.set("threshold", String(params.threshold));
    if (params.latest_run) q.set("latest_run", "true");
    const qs = q.toString();
    return `/api/gaps/export.csv${qs ? `?${qs}` : ""}`;
  },
  promptDuplicates: (status = "active") =>
    get<{ groups: Array<Record<string, unknown>>; count: number }>(
      `/api/prompts/duplicates?status=${encodeURIComponent(status)}`,
    ),
  duplicatePrompt: (promptId: string) =>
    post<{ status: string; prompt_id: string; duplicated_from: string }>(
      `/api/prompts/${encodeURIComponent(promptId)}/duplicate`,
    ),
  executiveForecast: (params: { periods?: number; horizon?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.periods) q.set("periods", String(params.periods));
    if (params.horizon) q.set("horizon", String(params.horizon));
    const qs = q.toString();
    return get<NonNullable<ExecutiveReport["forecast"]>>(
      `/api/reports/forecast${qs ? `?${qs}` : ""}`,
    );
  },
  visibility: (
    params: {
      cluster?: string;
      engine?: string;
      week?: string;
      run_id?: string;
      latest_run?: boolean;
      allow_partial?: boolean;
    } = {},
  ) => {
    const q = new URLSearchParams();
    if (params.cluster === "__none__") q.set("cluster", "__none__");
    else if (params.cluster) q.set("cluster", params.cluster);
    if (params.engine) q.set("engine", params.engine);
    if (params.week) q.set("week", params.week);
    if (params.run_id) q.set("run_id", params.run_id);
    if (params.latest_run) q.set("latest_run", "true");
    if (params.allow_partial) q.set("allow_partial", "true");
    return get<PromptVisibility[]>(`/api/visibility?${q}`);
  },
  promptDetail: (id: string, params: { week?: string; run_id?: string; latest_run?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (params.week) q.set("week", params.week);
    if (params.run_id) q.set("run_id", params.run_id);
    if (params.latest_run) q.set("latest_run", "true");
    const qs = q.toString();
    return get<PromptDetail>(
      `/api/prompts/${encodeURIComponent(id)}/detail${qs ? `?${qs}` : ""}`,
    );
  },

  executePrompt: (id: string, confirmCost = false) =>
    post<{ status: string; run_id: string | null; estimate: RunEstimate }>(
      `/api/prompts/${encodeURIComponent(id)}/execute?confirm_cost=${confirmCost ? "true" : "false"}`,
    ),

  liveTestEstimate: (body: {
    prompt_id?: string;
    text?: string;
    type?: string;
    cluster?: string;
    mode?: string;
    save_as?: string;
  }) =>
    post<RunEstimate & { status: string; prompt_id: string; created: boolean; mode: string }>(
      "/api/live/test/estimate",
      body,
    ),

  liveTestStart: (body: {
    prompt_id?: string;
    text?: string;
    type?: string;
    cluster?: string;
    mode?: string;
    save_as?: string;
    force?: boolean;
  }) =>
    post<{
      status: string;
      run_id: string;
      prompt_id: string;
      created: boolean;
      mode: string;
      save_as: string;
      estimate: RunEstimate;
    }>("/api/live/test", body),

  liveTestPoll: (runId: string, promptId?: string) => {
    const q = promptId ? `?prompt_id=${encodeURIComponent(promptId)}` : "";
    return get<LiveTestPoll>(`/api/live/test/${encodeURIComponent(runId)}${q}`);
  },

  runs: (limitOrParams: number | { limit?: number; include_hidden?: boolean } = {}) => {
    const params = typeof limitOrParams === "number" ? { limit: limitOrParams } : limitOrParams;
    const q = new URLSearchParams();
    if (params.limit) q.set("limit", String(params.limit));
    if (params.include_hidden) q.set("include_hidden", "true");
    const qs = q.toString();
    return get<RunRecord[]>(`/api/runs${qs ? `?${qs}` : ""}`);
  },
  hideRun: (runId: string) => post<{ status: string; run_id: string }>(`/api/runs/${encodeURIComponent(runId)}/hide`),
  unhideRun: (runId: string) =>
    post<{ status: string; run_id: string }>(`/api/runs/${encodeURIComponent(runId)}/unhide`),
  competitorDetail: (domain: string, weeks = 8) =>
    get<CompetitorDetail>(
      `/api/competitors/${encodeURIComponent(domain)}?weeks=${weeks}`,
    ),
  updateCompetitor: (domain: string, body: { status: string; name?: string }) =>
    post<{ status: string; domain: string }>(
      `/api/competitors/${encodeURIComponent(domain)}`,
      body,
    ),
  bulkCompetitorStatus: (domains: string[], status: "tracked" | "ignored" | "discovered") =>
    post<{ status: string; updated: string[]; missing: string[] }>(
      "/api/competitors/bulk-status",
      { domains, status },
    ),
  today: () => get<Record<string, unknown>>("/api/today", 8000),
  annotations: () => get<{ items: { id: number; week?: string; note: string; kind: string; actor?: string; created_at: string }[] }>("/api/annotations"),
  addAnnotation: (body: { week?: string; note: string; kind?: string }) =>
    post<{ week?: string; note: string; kind: string }>("/api/annotations", body),
  sourceTypes: (grain?: string, period?: string) => {
    const q = new URLSearchParams();
    if (grain) q.set("grain", grain);
    if (period) q.set("period", period);
    const qs = q.toString();
    return get<{ items: { type: string; citations: number; share: number; period?: string }[] }>(
      `/api/citations/source-types${qs ? `?${qs}` : ""}`,
    );
  },
  topics: () =>
    get<{
      topics: { id: string; label: string; prompt_count?: number }[];
      period?: string | null;
      partial?: boolean;
    }>("/api/topics"),
  savedViews: (scope?: string) => {
    const q = scope ? `?scope=${encodeURIComponent(scope)}` : "";
    return get<{ items: SavedView[] }>(`/api/saved-views${q}`);
  },
  createSavedView: (body: { name: string; scope: string; filters: Record<string, unknown> }) =>
    post<SavedView>("/api/saved-views", body),
  deleteSavedView: (id: string) =>
    del<{ status: string; id: string }>(`/api/saved-views/${encodeURIComponent(id)}`),
  shareWeeklyReport: (body: { week?: string; cohort?: string; ttl_days?: number; market?: string } = {}) =>
    post<{ token: string; path: string; api_path: string; expires_at?: string }>(
      "/api/reports/weekly/share",
      body,
    ),
  resolveShare: (token: string) => get<Record<string, unknown>>(`/api/share/${encodeURIComponent(token)}`),
  citedSocial: (grain?: string, period?: string) => {
    const q = new URLSearchParams();
    if (grain) q.set("grain", grain);
    if (period) q.set("period", period);
    const qs = q.toString();
    return getRetry<{
      reddit: { url: string; brand_present?: boolean; engine?: string }[];
      youtube: { url: string; brand_present?: boolean; engine?: string }[];
    }>(`/api/citations/social${qs ? `?${qs}` : ""}`, { timeoutMs: 15_000 });
  },
  llmExpansionPreview: (target = 150) =>
    get<{
      target: number;
      eligible_now: number;
      to_add: number;
      eligible_after: number;
      monthly_cost_usd: number;
      monthly_budget_usd: number;
      within_budget: boolean;
      at_target: boolean;
    }>(`/api/admin/llm-expansion?target=${target}`),
  weeklyReport: (week?: string) => {
    const q = week ? `?week=${encodeURIComponent(week)}` : "";
    return get<Record<string, unknown>>(`/api/reports/weekly${q}`);
  },
  markets: () =>
    get<{
      items: {
        market_id: string;
        label: string;
        language_code?: string;
        language_name?: string;
        country_iso?: string;
        is_base?: number;
        status?: string;
      }[];
    }>("/api/markets"),
  createMarket: (body: {
    market_id: string;
    label: string;
    country_iso: string;
    language_code: string;
    language_name: string;
    location_name: string;
    location_code?: number;
    gsc_country?: string;
    onboarding: "translate" | "research" | "translate_and_research";
    seed_prompt_ids?: string[];
  }) => post<Record<string, unknown>>("/api/admin/markets", body),
  activateMarket: (marketId: string) =>
    post<Record<string, unknown>>(`/api/admin/markets/${encodeURIComponent(marketId)}/activate`),
  executiveReport: (params: {
    grain?: "week" | "month";
    period?: string;
    composition?: "lfl" | "full";
    market?: string;
  } = {}) => {
    const q = new URLSearchParams();
    if (params.grain) q.set("grain", params.grain);
    if (params.period) q.set("period", params.period);
    if (params.composition) q.set("composition", params.composition);
    if (params.market) q.set("market", params.market);
    const qs = q.toString();
    return get<ExecutiveReport>(`/api/reports/executive${qs ? `?${qs}` : ""}`);
  },
  ownedCitations: (params: { limit?: number; week?: string; month?: string } | number = 50) => {
    const opts =
      typeof params === "number" ? { limit: params } : params;
    const q = new URLSearchParams();
    q.set("limit", String(opts.limit ?? 50));
    if (opts.week) q.set("week", opts.week);
    if (opts.month) q.set("month", opts.month);
    return get<{
      items: {
        url?: string;
        domain?: string;
        engine?: string;
        prompt_id?: string;
        text?: string;
        ownership?: string;
      }[];
      total: number;
    }>(`/api/attribution/owned?${q.toString()}`);
  },
  sentiment: () =>
    get<{
      classified: number;
      status: string;
      by_engine: { engine?: string; sentiment?: string; n?: number }[];
      by_competitor: { domain?: string; sentiment?: string; n?: number }[];
      by_prompt?: { prompt_id?: string; sentiment?: string; n?: number }[];
    }>("/api/competitors/sentiment"),
  geoAuditEstimate: (limit = 200) =>
    get<{
      urls: number;
      batch_size: number;
      batches: number;
      unit_cost_usd: number;
      estimated_cost_usd: number;
      paid: boolean;
      cap: number;
      last_audit_urls?: number;
    }>(`/api/citations/geo-audit/estimate?limit=${limit}`),
  geoAudits: (params: { priority?: "high" | "medium" | "low"; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.priority) q.set("priority", params.priority);
    if (params.limit != null) q.set("limit", String(params.limit));
    const qs = q.toString();
    return get<{
      items: Record<string, unknown>[];
      count?: number;
      priority?: string | null;
      summary?: {
        urls: number;
        audited_at?: string | null;
        high: number;
        medium: number;
        low: number;
      };
    }>(`/api/citations/geo-audit${qs ? `?${qs}` : ""}`);
  },
  runGeoAudit: (limit = 200) =>
    post<{ items: Record<string, unknown>[]; count: number }>(
      `/api/citations/geo-audit?limit=${limit}`,
      {},
    ),
  citationsAggregate: (params: {
    group: "url" | "domain";
    grain?: "week" | "month";
    period?: string;
    engine?: string;
    cluster?: string;
    ownership?: "own" | "competitor" | "earned" | "all";
    q?: string;
    limit?: number;
    offset?: number;
  }) => {
    const q = new URLSearchParams();
    q.set("group", params.group);
    if (params.grain) q.set("grain", params.grain);
    if (params.period) q.set("period", params.period);
    if (params.engine) q.set("engine", params.engine);
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.ownership) q.set("ownership", params.ownership);
    if (params.q) q.set("q", params.q);
    if (params.limit != null) q.set("limit", String(params.limit));
    if (params.offset != null) q.set("offset", String(params.offset));
    return getRetry<{
      group: string;
      period?: string | null;
      items: Array<Record<string, unknown>>;
      total_groups: number;
      total?: number;
      total_citations: number;
      total_urls: number;
      limit: number;
      offset: number;
    }>(`/api/citations/aggregate?${q.toString()}`, { timeoutMs: 15_000 });
  },
  citations: (params: {
    grain?: "week" | "month";
    period?: string;
    engine?: string;
    cluster?: string;
    ownership?: "own" | "competitor" | "all";
    q?: string;
    domain?: string;
    limit?: number;
    offset?: number;
  } = {}) => {
    const q = new URLSearchParams();
    if (params.grain) q.set("grain", params.grain);
    if (params.period) q.set("period", params.period);
    if (params.engine) q.set("engine", params.engine);
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.ownership) q.set("ownership", params.ownership);
    if (params.q) q.set("q", params.q);
    if (params.domain) q.set("domain", params.domain);
    if (params.limit != null) q.set("limit", String(params.limit));
    if (params.offset != null) q.set("offset", String(params.offset));
    const qs = q.toString();
    return get<CitationsListResponse>(`/api/citations${qs ? `?${qs}` : ""}`);
  },
  brandCitationSummary: (week?: string) => {
    const q = new URLSearchParams();
    if (week) q.set("week", week);
    const qs = q.toString();
    return get<BrandCitationSummary>(`/api/brand-citations/summary${qs ? `?${qs}` : ""}`);
  },
  brandCitationDomains: (week?: string) => {
    const q = new URLSearchParams();
    if (week) q.set("week", week);
    const qs = q.toString();
    return get<{ week?: string | null; items: BrandCitationDomain[] }>(
      `/api/brand-citations/domains${qs ? `?${qs}` : ""}`,
    );
  },
  brandCitationPages: (domain: string, week?: string) => {
    const q = new URLSearchParams();
    if (week) q.set("week", week);
    const qs = q.toString();
    return get<{ week?: string | null; domain: string; items: BrandCitationPage[] }>(
      `/api/brand-citations/domains/${encodeURIComponent(domain)}${qs ? `?${qs}` : ""}`,
    );
  },
  brandCitationEvents: (url: string, week?: string) => {
    const q = new URLSearchParams();
    q.set("url", url);
    if (week) q.set("week", week);
    return get<{ week?: string | null; url: string; items: BrandCitationEvent[] }>(
      `/api/brand-citations/pages?${q.toString()}`,
    );
  },
  citationsSummary: (params: {
    grain?: "week" | "month";
    period?: string;
    engine?: string;
    cluster?: string;
    ownership?: "own" | "competitor" | "earned" | "all";
  } = {}) => {
    const q = new URLSearchParams();
    if (params.grain) q.set("grain", params.grain);
    if (params.period) q.set("period", params.period);
    if (params.engine) q.set("engine", params.engine);
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.ownership && params.ownership !== "all") q.set("ownership", params.ownership);
    const qs = q.toString();
    return getRetry<CitationsSummary>(`/api/citations/summary${qs ? `?${qs}` : ""}`, {
      timeoutMs: 15_000,
    });
  },
  citationsExportUrl: (params: {
    grain?: "week" | "month";
    period?: string;
    engine?: string;
    cluster?: string;
    ownership?: "own" | "competitor" | "all";
    q?: string;
    domain?: string;
    limit?: number;
  } = {}) => {
    const q = new URLSearchParams();
    if (params.grain) q.set("grain", params.grain);
    if (params.period) q.set("period", params.period);
    if (params.engine) q.set("engine", params.engine);
    if (params.cluster) q.set("cluster", params.cluster);
    if (params.ownership) q.set("ownership", params.ownership);
    if (params.q) q.set("q", params.q);
    if (params.domain) q.set("domain", params.domain);
    if (params.limit != null) q.set("limit", String(params.limit));
    const qs = q.toString();
    return `/api/citations/export.csv${qs ? `?${qs}` : ""}`;
  },
  opportunities: (params: {
    status?: string;
    type?: string;
    opportunity_type?: string;
    limit?: number;
    offset?: number;
    latest_run?: boolean;
    source_run_id?: string;
    owner?: string;
  } = {}) => {
    const q = new URLSearchParams();
    if (params.status) q.set("status", params.status);
    const oppType = params.opportunity_type || params.type;
    if (oppType) q.set("type", oppType);
    if (params.limit) q.set("limit", String(params.limit));
    if (params.offset) q.set("offset", String(params.offset));
    if (params.latest_run) q.set("latest_run", "true");
    if (params.source_run_id) q.set("source_run_id", params.source_run_id);
    if (params.owner != null) q.set("owner", params.owner);
    const qs = q.toString();
    return get<{
      items: Opportunity[];
      total: number;
      limit: number;
      offset: number;
      source_run_id?: string | null;
      latest_run?: boolean;
    }>(`/api/opportunities${qs ? `?${qs}` : ""}`);
  },
  opportunitySummary: (params: { latest_run?: boolean; source_run_id?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.latest_run) q.set("latest_run", "true");
    if (params.source_run_id) q.set("source_run_id", params.source_run_id);
    const qs = q.toString();
    return get<OpportunitySummary>(`/api/opportunities/summary${qs ? `?${qs}` : ""}`);
  },
  opportunityQuickWins: (params: { week?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.week) q.set("week", params.week);
    if (params.limit != null) q.set("limit", String(params.limit));
    const qs = q.toString();
    return get<{
      items: Opportunity[];
      total: number;
      limit: number;
      week?: string | null;
      source_run_id?: string | null;
      cadence?: string;
    }>(`/api/opportunities/quick-wins${qs ? `?${qs}` : ""}`);
  },
  createOpportunity: (body: Partial<Opportunity> & { prompt_id: string; engine: string }) =>
    post<{ status: string; opportunity: Opportunity }>("/api/opportunities", body),
  updateOpportunity: (opportunityId: string, body: Partial<Opportunity>) =>
    patch<{ status: string; opportunity: Opportunity }>(`/api/opportunities/${opportunityId}`, body),
  bulkOpportunityStatus: (opportunityIds: string[], status: OpportunityStatus | string) =>
    post<{ status: string; updated: string[]; missing: string[] }>("/api/opportunities/bulk-status", {
      opportunity_ids: opportunityIds,
      status,
    }),
  generateOpportunities: (body: { run_id?: string; limit?: number; enrich?: boolean } = {}) =>
    post<{
      status: string;
      created: number;
      skipped: number;
      candidates_considered?: number;
      items: Opportunity[];
      run_id?: string | null;
      llm_enrich?: {
        status?: string;
        provider?: string | null;
        attempts?: Array<{ provider?: string; model?: string; ok?: boolean; error?: string | null }>;
        applied?: number;
      };
    }>("/api/opportunities/generate", body),
  gapExcludedDomains: () =>
    get<{ domains: string[]; from_denylist: string[]; from_config: string[] }>(
      "/api/gaps/excluded-domains",
    ),
  setGapExcludedDomains: (domains: string[]) =>
    put<{ status: string; from_config: string[]; domains: string[] }>("/api/gaps/excluded-domains", {
      domains,
    }),
  addGapExcludedDomain: (domain: string) =>
    post<{ status: string; domain: string; from_config: string[]; domains: string[] }>(
      "/api/gaps/excluded-domains",
      { domain },
    ),
  removeGapExcludedDomain: (domain: string) =>
    del<{ status: string; domain: string; from_config: string[]; domains: string[] }>(
      `/api/gaps/excluded-domains/${encodeURIComponent(domain)}`,
    ),
  bulkPromptStatus: (promptIds: string[], status: "active" | "candidate" | "archived") =>
    post<{ status: string; updated: number; missing: string[] }>("/api/prompts/bulk-status", {
      prompt_ids: promptIds,
      status,
    }),
  createCompetitor: (body: {
    domain: string;
    name?: string;
    status?: string;
    cluster?: string;
  }) =>
    post<{ status: string; competitor: Competitor }>("/api/competitors", body),
  discoverCompetitorsEstimate: (body: {
    cluster?: string;
    seed_keyword?: string;
    include_external?: boolean;
    limit?: number;
  }) => post<DiscoverEstimate>("/api/competitors/discover/estimate", body),
  discoverCompetitors: (body: {
    cluster?: string;
    seed_keyword?: string;
    include_external?: boolean;
    limit?: number;
  }) => post<DiscoverResult>("/api/competitors/discover", body),
  confirmDiscoveredCompetitors: (body: {
    domains: string[];
    status?: "tracked" | "discovered";
    cluster?: string;
  }) =>
    post<{ status: string; saved: string[]; count: number }>(
      "/api/competitors/discover/confirm",
      body,
    ),

  promptClusters: () => get<ClusterCatalog[]>("/api/meta/clusters"),

  createCluster: (body: { id?: string; label: string; terms?: string[]; sort_order?: number }) =>
    post<{ status: string; id: string; label: string }>("/api/meta/clusters", body),

  updateCluster: (
    id: string,
    body: { label?: string; terms?: string[]; sort_order?: number },
  ) => put<{ status: string; id: string }>(`/api/meta/clusters/${encodeURIComponent(id)}`, body),

  deleteCluster: (id: string) =>
    del<{ status: string; id: string; prompts_unassigned: number; message: string }>(
      `/api/meta/clusters/${encodeURIComponent(id)}`,
    ),

  prompts: (params: { cluster?: string; status?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.cluster !== undefined) q.set("cluster", params.cluster);
    if (params.status) q.set("status", params.status);
    return get<Prompt[]>(`/api/prompts?${q}`);
  },
  promptsPage: (
    params: {
      cluster?: string;
      status?: string;
      type?: string;
      limit?: number;
      offset?: number;
    } = {},
  ) => {
    const q = new URLSearchParams();
    if (params.cluster !== undefined) q.set("cluster", params.cluster);
    if (params.status) q.set("status", params.status);
    if (params.type) q.set("type", params.type);
    q.set("limit", String(params.limit ?? 100));
    q.set("offset", String(params.offset ?? 0));
    return get<{
      items: Prompt[];
      total: number;
      limit: number;
      offset: number;
      by_type?: Record<string, number>;
      archived?: number;
    }>(`/api/prompts?${q}`);
  },
  candidates: () => get<CandidateInbox>("/api/prompts/candidates"),
  metricImpact: (promptIds: string[]) =>
    post<{ metric_impact: MetricImpact; missing: string[] }>("/api/prompts/metric-impact", {
      prompt_ids: promptIds,
    }),
  createPrompt: (body: {
    cluster?: string | null;
    text: string;
    type: string;
    status?: string;
  }) => post<{ status: string; prompt_id: string }>("/api/prompts", body),
  updatePrompt: (
    id: string,
    body: { text?: string; type?: string; cluster?: string | null },
  ) =>
    patch<{ status: string; prompt: Prompt }>(
      `/api/prompts/${encodeURIComponent(id)}`,
      body,
    ),
  bulkPromptType: (promptIds: string[], type: string) =>
    post<{
      status: string;
      type: string;
      updated: number;
      missing: string[];
      requested: number;
    }>("/api/prompts/bulk-type", { prompt_ids: promptIds, type }),
  generatePrompts: (cluster: string, top: number) =>
    post<{ status: string; cluster: string; count: number; candidates: Prompt[] }>(
      "/api/prompts/generate",
      { cluster, top },
    ),

  researchDiscover: (body: {
    seed: string;
    cluster: string;
    limit?: number;
    deep_serp?: boolean;
  }) =>
    post<ResearchJobStarted>("/api/research/discover", {
      strategy: "focused",
      limit: body.limit ?? 50,
      deep_serp: body.deep_serp ?? false,
      ...body,
    }),

  researchSession: (sessionId: string) =>
    get<ResearchDiscoverResult>(`/api/research/sessions/${encodeURIComponent(sessionId)}`),

  researchRaw: (sessionId: string) =>
    get<ResearchRaw>(`/api/research/sessions/${encodeURIComponent(sessionId)}/raw`),

  researchSessions: (cluster?: string) => {
    const q = cluster ? `?cluster=${encodeURIComponent(cluster)}` : "";
    return get<ResearchSessionSummary[]>(`/api/research/sessions${q}`);
  },

  researchActive: (cluster?: string) => {
    const q = cluster ? `?cluster=${encodeURIComponent(cluster)}` : "";
    return get<{ in_progress: boolean; sessions: ResearchSessionSummary[] }>(
      `/api/research/active${q}`,
    );
  },

  researchAbort: (sessionId: string) =>
    post<{ status: string; session_id: string; action: string; session?: ResearchDiscoverResult }>(
      `/api/research/sessions/${encodeURIComponent(sessionId)}/abort`,
    ),

  researchPatchPreview: (
    sessionId: string,
    body: {
      candidates?: ResearchCandidate[];
      prompt_suggestions?: ResearchPromptSuggestion[];
    },
  ) =>
    patch<{ status: string; session: ResearchDiscoverResult }>(
      `/api/research/sessions/${encodeURIComponent(sessionId)}`,
      body,
    ),

  researchGenerate: (body: {
    session_id: string;
    cluster: string;
    keywords?: string[];
    proposals?: ResearchPromptSuggestion[];
  }) =>
    post<ResearchJobStarted>("/api/research/generate", {
      keywords: body.keywords ?? [],
      proposals: body.proposals ?? [],
      session_id: body.session_id,
      cluster: body.cluster,
    }),

  researchCompetitorsConfirm: (body: {
    session_id: string;
    domains: string[];
    status?: "tracked" | "discovered";
  }) =>
    post<{ status: string; session_id: string; saved: string[]; count: number }>(
      "/api/research/competitors/confirm",
      { status: "discovered", ...body },
    ),

  runActive: () => get<{ in_progress: boolean; run: RunRecord | null }>("/api/runs/active"),
  runDetail: (runId: string) => get<RunRecord>(`/api/runs/${encodeURIComponent(runId)}`),
  runsEstimate: (body: {
    mode: string;
    scope: string;
    cluster?: string;
    prompt_ids?: string[];
    schedule?: string;
    target_period?: string;
  }) => post<{ status: string } & RunEstimate>("/api/runs/estimate", body),
  runsStart: (body: {
    mode: string;
    scope: string;
    cluster?: string;
    prompt_ids?: string[];
    force?: boolean;
    schedule?: string;
    target_period?: string;
    confirm_cost?: boolean;
  }) =>
    post<{ status: string; run_id: string; estimate: RunEstimate }>("/api/runs/start", {
      force: true,
      ...body,
    }),
  scheduleGaps: (params: { weeks?: number; months?: number; include_ok?: boolean } = {}) => {
    const q = new URLSearchParams();
    if (params.weeks) q.set("weeks", String(params.weeks));
    if (params.months) q.set("months", String(params.months));
    if (params.include_ok) q.set("include_ok", "true");
    const qs = q.toString();
    return get<ScheduleGapsResponse>(`/api/runs/schedule-gaps${qs ? `?${qs}` : ""}`);
  },

  promotePrompt: (id: string) =>
    post<{ status: string; prompt_id: string }>(`/api/prompts/${encodeURIComponent(id)}/promote`),
  archivePrompt: (id: string) =>
    post<{ status: string; prompt_id: string }>(`/api/prompts/${encodeURIComponent(id)}/archive`),
};
