// Typed client for the cn-job-agent API (src/cn_job_agent/api). Shapes mirror api/views.py.

export type Verdict = "direct" | "related" | "insufficient";
export type RunStatus = "running" | "interrupted" | "rejected" | "done" | "failed";
export type PostingStatus = "new" | "review" | "running" | "screened_out" | "matched" | "failed";
export type Severity = "hard" | "soft" | "info";

export interface Counts { direct: number; related: number; insufficient: number; error: number }

export interface RunBrief {
  id: string;
  status: RunStatus;
  decision: "pass" | "review" | "reject" | "error" | null;
  /** Why a paused or rejected run stopped (its most severe flag); empty otherwise. */
  note?: string;
  score: number | null;
  label: string | null;
  required_covered: number | null;
  required_total: number | null;
  counts: Counts | null;
  started_at: string | null;
  finished_at: string | null;
  posting_id?: number;
  posting_title?: string;
}

export interface PostingBrief {
  id: number;
  title: string;
  company: string;
  company_key: string | null;
  city: string;
  channel: string;
  source: string;
  url: string;
  status: PostingStatus;
  posted_at: string;
  created_at: string | null;
  latest_run: RunBrief | null;
}

export interface Flag { code: string; severity: Severity; message: string; quote: string }

export interface Evidence {
  candidate_id: string;
  quote: string;
  project: string;
  section: string;
  source: string;
  line_start: number;
  line_end: number;
}

export interface Match {
  requirement_id: string;
  text: string;
  category: string;
  importance: "required" | "preferred" | "unspecified";
  source_quote: string;
  verdict: Verdict | null;
  processing_status: string;
  reason: string;
  evidence: Evidence[];
  missing_aspects: string[];
  questions_for_user: string[];
  errors: string[];
}

export interface TraceStep { node: string; seconds?: number; requirement?: string }

export interface RunDetail extends RunBrief {
  posting_id: number;
  posting_title: string;
  screening: { decision?: string; flags?: Flag[] };
  summary: { score?: number | null; label?: string; formula?: string; requirements?: number;
             condition_insufficient_share?: number | null };
  trace: TraceStep[];
  versions: Record<string, unknown>;
  error: string;
  has_report: boolean;
  matches: Match[];
}

export interface Program {
  title: string;
  window_start: string | null;
  window_end: string | null;
  window_text: string;
  basis: string;
  status_text: string;
  deadline: string | null;
  deadline_text: string;
  roles: string[];
  cities: string[];
  requirements: string[];
  apply_limit: string;
  confidence: string;
  sources: { label: string; url: string }[];
  verdict: string | null;
  verdict_label: string | null;
  verdict_reason: string | null;
  city_match?: "city" | "province" | "nationwide" | null;
  matched_cities?: string[];
}

export interface PostingDetail extends PostingBrief {
  jd_text: string;
  company_detail: { key: string; name: string; portal: string; programs: Program[] } | null;
  runs: RunBrief[];
  latest: RunDetail | null;
}

export interface CompanyRow { key: string; name: string; sector: string; portal: string; note: string; programs: Program[] }

export interface CollectionBrief {
  id: string;
  mode: string;
  status: string;
  stats: { searches?: number; seen?: number; saved?: number; duplicates?: number; errors?: number };
  started_at: string | null;
  finished_at: string | null;
  error: string;
  /** The request of a campus-source discovery run ("食品科学校招"). */
  query?: string | null;
}

export interface FoundSource {
  key: string; platform: string; automatable: boolean; counts: Record<string, number>; site_title?: string;
}

export interface Discovery {
  query: string;
  field?: string;
  keywords?: string[];
  cities?: string[];
  probed?: { company: string; slugs: string[]; urls: string[]; found: FoundSource[] }[];
  registered?: { key: string; company: string; platform: string; automatable: boolean; counts: Record<string, number>;
                 url: string }[];
}

/** A job direction proposed from the experiences library. */
export interface Direction {
  label: string;
  fit: "strong" | "possible";
  why: string;
  keywords: string[];
  /** Keywords the profile does not search for yet. */
  new_keywords: string[];
  evidence: { id: string; project: string; section: string }[];
}

export interface Suggestion { directions: Direction[]; created_at: string; model: string; stale: boolean }
export type PickedDirection = Pick<Direction, "label" | "keywords" | "why">;

export interface SourceRow {
  key: string; platform: string; base_url: string; company_key: string; company_name: string; channels: string[];
  status: string; fields: string[]; counts: Record<string, number>; site_title: string; found_by: string;
  verified_at: string | null;
}

export interface CollectionDetail extends CollectionBrief {
  /** What the campus-source discovery skill probed and kept; null for an ordinary collection. */
  discovery?: Discovery | null;
  /** The directions of a run started from the experiences library; empty for other runs. */
  directions?: PickedDirection[];
  plan: { source: string; keyword: string; hits: number; in_target_city?: number; error?: string }[];
  trace: { type: string; tool?: string; args?: Record<string, unknown>; text?: string; keywords?: string[] }[];
  saved: { posting_id: number; id: string; title: string; reason: string; source: string }[];
  /** Collector key -> company or site name; absent in older demo snapshots. */
  source_names?: Record<string, string>;
}

export interface Overview {
  postings: Partial<Record<PostingStatus, number>>;
  runs: Partial<Record<RunStatus, number>>;
  companies: number;
  programs: number;
  profile: { roles: { key: string; label: string; keywords?: string[] }[]; cities: string[]; channels: string[] } | null;
  recent_runs: RunBrief[];
  recent_collections: CollectionBrief[];
}

/** The whole search profile as the setup page edits it (GET / PUT /api/profile). */
export interface ProfileForm {
  roles: { key?: string; label: string; keywords: string[] }[];
  cities: string[];
  channels: string[];
  testamur_month: string;
  cscse_cert_date: string;
  birth_date: string;
  experience_years: number;
  education: { degree: string; undergrad_tier: string; qs_rank: number | null };
  exclude_titles: { word: string; unless: string[] }[];
  materials_omit: { words: string[]; reason: string }[];
}

export interface ModelInfo {
  ok: boolean;
  provider: string;
  label?: string;
  model?: string;
  host?: string;
  cloud?: boolean;
  privacy?: string;
  error?: string;
}

export interface Insights {
  by_category: Record<string, Partial<Record<Verdict | "error", number>>>;
  top_gaps: { text: string; count: number }[];
}

export interface GraphShape {
  nodes: { id: string }[];
  edges: { source: string; target: string; conditional: boolean }[];
}

/** One Server-Sent Event from a run or a collection. */
export interface LiveEvent {
  node: string;
  at?: string;
  seconds?: number;
  decision?: string;
  requirements?: number;
  requirement_id?: string;
  verdict?: Verdict | null;
  text?: string;
  score?: number | null;
  label?: string;
  question?: string;
  approved?: boolean | null;
  source?: string;
  keyword?: string;
  hits?: number;
  title?: string;
  posting_id?: number;
  mode?: string;
  sources?: number | null;
  planned_searches?: number | null;
  company?: string;
  keys?: string[];
  key?: string;
  requirement?: string;
  done?: number;
  total?: number;
  tried?: number;
  fixed?: number;
  error?: string;
  run_id?: string;
  status?: string;
  counts?: Record<string, number>;
  stopped?: boolean;
}

export interface Batch { key: string; total: number; auto_approve: boolean; stopping?: boolean }
export interface BatchState { batch: Batch | null; pending: number }

export interface Cited { text: string; cites: string[] }

export interface MaterialsData {
  run_id: string;
  created_at: string;
  version: string;
  model: string;
  prompt_version: string;
  posting: { id: number; title: string; company: string; city: string };
  draft: {
    target_title: string;
    summary: Cited;
    projects: { project_id: string; title: string; role: string; period: string;
                bullets: { label: string; text: string; cites: string[] }[] }[];
    greeting: Cited;
  };
  skills: [string, string][];
  warnings: string[];
  gaps: string[];
  citations: Record<string, { project: string; section: string; source: string; line_start: number; line_end: number }>;
  files: string[];
}

export interface InterviewData {
  run_id: string;
  created_at: string;
  version: string;
  model: string;
  posting: { id: number; title: string; company: string };
  project_titles: Record<string, string>;
  draft: {
    self_intro: Cited;
    project_questions: { project_id: string; question: string; answer_points: Cited[] }[];
    technical_questions: { requirement_id: string; question: string; answer_outline: string; my_experience: Cited }[];
    gap_questions: { requirement_id: string; question: string; strategy: Cited }[];
    questions_to_ask: string[];
  };
  warnings: string[];
  citations: MaterialsData["citations"];
}

export interface SetupCheck { ok: boolean; title: string; detail: string; action: string | null }
export interface SetupStatus {
  ready: boolean;
  version: string;
  experiences_dir: string;
  checks: Record<"database" | "rag_core" | "embedder" | "experiences" | "model" | "seed" | "profile", SetupCheck>;
}
export interface LocalEndpoint { base_url: string; models: { id: string; loaded: boolean }[] }
export interface ModelOptions {
  current: ModelInfo;
  providers: { key: string; label: string; base_url: string; has_key: boolean }[];
  local: LocalEndpoint[];
  saved: { llm_provider?: string; llm_model?: string; llm_base_url?: string; local_base_url?: string; local_model?: string };
  env_locked: boolean;
}
export interface ModelTest { json: { ok: boolean | null; detail: string }; tools: { ok: boolean | null; detail: string } }

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  const text = await response.text();
  if (!response.ok) {
    let message = text;
    try {
      message = JSON.parse(text).detail ?? text;
    } catch {
      /* plain text error */
    }
    throw new ApiError(response.status, typeof message === "string" ? message : JSON.stringify(message));
  }
  const type = response.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? JSON.parse(text) : text) as T;
}

/** Read-only demo: built with VITE_STATIC_DEMO=1, the app reads a static snapshot of the
 *  API (demo/snapshot, published as demo-data/) instead of a running server. */
export const STATIC_DEMO = import.meta.env.VITE_STATIC_DEMO === "1";
const BASE = import.meta.env.BASE_URL;

function staticFile(path: string) {
  const url = new URL(path, "http://demo");
  let name = url.pathname.replace(/^\/api\//, "");
  if (name === "companies" && url.searchParams.get("all") === "true") name = "companies-all";
  if (name.endsWith("/report")) return `${name}.txt`;
  if (/\/materials\/[^/]+$/.test(name)) return name;
  return `${name}.json`;
}

async function staticRequest<T>(path: string, init?: RequestInit): Promise<T> {
  if (init?.method && init.method !== "GET") {
    throw new ApiError(403, "这是只读的公开演示版：数据由真实流水线预先生成，不能在这里运行 Agent。克隆仓库在本机运行即可使用全部功能。");
  }
  const response = await fetch(`${BASE}demo-data/${staticFile(path)}`);
  if (!response.ok) throw new ApiError(response.status === 404 ? 404 : response.status, "演示数据里没有这一项");
  const text = await response.text();
  return (path.endsWith("/report") ? text : JSON.parse(text)) as T;
}

const post = <T>(path: string, body: unknown) =>
  (STATIC_DEMO ? staticRequest<T> : request<T>)(path, { method: "POST", body: JSON.stringify(body) });
const get = <T>(path: string) => (STATIC_DEMO ? staticRequest<T>(path) : request<T>(path));
const put = <T>(path: string, body: unknown) =>
  (STATIC_DEMO ? staticRequest<T> : request<T>)(path, { method: "PUT", body: JSON.stringify(body) });

/** The demo snapshot has only the public part of the profile (overview): the rest stays empty there. */
function demoProfile(o: Overview): { profile: ProfileForm | null } {
  if (!o.profile) return { profile: null };
  return { profile: {
    roles: o.profile.roles.map((r) => ({ ...r, keywords: r.keywords ?? [] })), cities: o.profile.cities,
    channels: o.profile.channels, testamur_month: "", cscse_cert_date: "", birth_date: "", experience_years: 0,
    education: { degree: "master", undergrad_tier: "other", qs_rank: null }, exclude_titles: [], materials_omit: [],
  } };
}

export const api = {
  overview: () => get<Overview>("/api/overview"),
  model: () => get<ModelInfo>("/api/model"),
  modelOptions: () => get<ModelOptions>("/api/model/options"),
  setModel: (body: { provider: string; model: string; base_url?: string; api_key?: string }) =>
    put<ModelInfo>("/api/model", body),
  testModel: () => post<ModelTest>("/api/model/test", {}),
  setup: () => get<SetupStatus>("/api/setup"),
  setupStep: (step: string) => post<SetupStatus>(`/api/setup/${step}`, {}),
  setExperiences: (path: string, create: boolean) => put<SetupStatus>("/api/setup/experiences", { path, create }),
  profile: () => (STATIC_DEMO ? get<Overview>("/api/overview").then(demoProfile)
    : get<{ profile: ProfileForm | null }>("/api/profile")),
  saveProfile: (form: ProfileForm) => put<{ profile: ProfileForm }>("/api/profile", form),
  insights: () => get<Insights>("/api/insights"),
  graph: () => get<GraphShape>("/api/graph"),
  postings: (params: { status?: string; q?: string } = {}) => {
    const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
    if (STATIC_DEMO) {   // the snapshot holds every posting: filter here
      const q = (params.q ?? "").toLowerCase();
      return get<PostingBrief[]>("/api/postings").then((rows) => rows.filter((p) =>
        (!params.status || p.status === params.status) &&
        (!q || [p.title, p.company, p.city].some((v) => v?.toLowerCase().includes(q)))));
    }
    query.set("limit", "1000");
    return get<PostingBrief[]>(`/api/postings?${query}`);
  },
  posting: (id: number | string) => get<PostingDetail>(`/api/postings/${id}`),
  addPosting: (body: { text: string; title?: string; company?: string; city?: string; url?: string; channel?: string }) =>
    post<{ created: boolean; posting: PostingBrief }>("/api/postings", body),
  startRun: (postingId: number, options: { force?: boolean; auto_approve?: boolean } = {}) =>
    post<{ run_id: string }>(`/api/postings/${postingId}/runs`, options),
  runs: () => get<RunBrief[]>("/api/runs"),
  run: (id: string) => get<RunDetail>(`/api/runs/${id}`),
  resume: (id: string, approve: boolean | null) => post<{ run_id: string }>(`/api/runs/${id}/resume`, { approve }),
  report: (id: string) => get<string>(`/api/runs/${id}/report`),
  materials: (runId: string) => get<MaterialsData>(`/api/runs/${runId}/materials`),
  generateMaterials: (runId: string) => post<{ job: string }>(`/api/runs/${runId}/materials`, {}),
  interview: (runId: string) => get<InterviewData>(`/api/runs/${runId}/interview`),
  generateInterview: (runId: string) => post<{ job: string }>(`/api/runs/${runId}/interview`, {}),
  rejudge: (runId: string) => post<{ job: string }>(`/api/runs/${runId}/rejudge`, {}),
  batch: () => get<BatchState>("/api/batch"),
  startBatch: (limit: number | null) => post<Batch>("/api/batch", { limit }),
  stopBatch: () => post<{ stopping: boolean }>("/api/batch/stop", {}),
  interviewFile: (runId: string) =>
    STATIC_DEMO ? `${BASE}demo-data/runs/${runId}/interview.md` : `/api/runs/${runId}/interview/interview.md`,
  materialFile: (runId: string, name: string) =>
    STATIC_DEMO ? `${BASE}demo-data/runs/${runId}/materials/${name}` : `/api/runs/${runId}/materials/${name}`,
  collections: () => get<CollectionBrief[]>("/api/collections"),
  collection: (id: string) => get<CollectionDetail>(`/api/collections/${id}`),
  startCollection: (mode: string) => post<{ collection_id: string }>("/api/collections", { mode }),
  discover: (request: string, mode: string) => post<{ collection_id: string }>("/api/discover", { request, mode }),
  directions: () => (STATIC_DEMO ? Promise.resolve({ suggestion: null })
    : get<{ suggestion: Suggestion | null }>("/api/directions")),
  proposeDirections: () => post<{ job: string }>("/api/directions", {}),
  explore: (directions: PickedDirection[], addToProfile: boolean) =>
    post<{ collection_id: string }>("/api/explore", { directions, add_to_profile: addToProfile }),
  sources: () => get<SourceRow[]>("/api/sources"),
  companies: (cities: string[] = [], all = false) => {
    const query = new URLSearchParams();
    cities.forEach((c) => query.append("city", c));
    if (all) query.set("all", "true");
    if (STATIC_DEMO && !all) {   // keep programmes in the chosen cities (or nationwide ones)
      return get<CompanyRow[]>("/api/companies").then((rows) => rows
        .map((c) => ({ ...c, programs: c.programs.filter((p) => p.city_match === "nationwide" ||
          (p.matched_cities ?? []).some((city) => cities.length === 0 || cities.includes(city))) }))
        .filter((c) => c.programs.length));
    }
    return get<CompanyRow[]>(`/api/companies?${query}`);
  },
};
