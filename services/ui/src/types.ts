// Mirrors the JSON schemas in schemas/ and the gateway responses.

export type Goal = "startup" | "portfolio" | "course_project";
export type Compute = "laptop" | "free_gpu" | "paid";

export interface ProfileFields {
  skills: string[];
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: Compute;
  goal: Goal;
  interests: string[];
}

export interface ProfileOut {
  profile: ProfileFields & { user_id: string };
  version: number;
  updated_at: string;
}

export interface Idea {
  id: string;
  title: string;
  source: string;
  latest_version: number;
  created_at: string;
}

/** U5: a question asked only because its answer changes a computed score feature. */
export interface ClarifyQuestion {
  id: "stack" | "data" | "own_model";
  question: string;
  why: string;
  changes: Dimension[];
  prefix: string;
  choices: { label: string; adds: string }[];
}

export interface IdeaVersion {
  idea_id: string;
  version: number;
  text: string;
  created_at: string;
  verdict: VerdictLabel | null;
  score: number | null;
}

export interface TokenOut {
  access_token: string;
  user_id: string;
}

// ------------------------------------------------------------------ verdicts

export const DIMENSIONS = [
  "demand_pain",
  "competition",
  "differentiation",
  "feasibility",
  "risk",
  "learning",
] as const;
export type Dimension = (typeof DIMENSIONS)[number];

export const DIMENSION_NAMES: Record<Dimension, string> = {
  demand_pain: "Demand & pain",
  competition: "Competition",
  differentiation: "Differentiation",
  feasibility: "Feasibility",
  risk: "Risk",
  learning: "Learning",
};

export type VerdictLabel = "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";

export interface DimensionScore {
  dimension: Dimension;
  score: number;
  confidence: number;
  evidence_ids: string[];
  features: Record<string, number>;
  reason: string;
  rubric_version: string;
  model: string;
  abstained: boolean;
}

export interface EvidenceItem {
  evidence_id: string;
  card_id: string;
  quote: string;
  source: string;
  url: string;
  retrieved_at: string;
}

export type GateStatus = "pass" | "fail";

export interface Verdict {
  idea_id: string;
  version: number;
  run_id: string;
  verdict: VerdictLabel;
  stability: "STABLE" | "BORDERLINE";
  score: number;
  confidence: number;
  gates: Record<"evidence" | "feasibility" | "risk" | "duplicate", GateStatus>;
  gate_reasons: string[];
  weights: Record<Dimension, number>;
  thresholds: { T_go: number; T_no: number; floor: number };
  scores: DimensionScore[];
  weakest_dimension: Dimension | null;
  what_would_make_go: { change: string; new_score: number; new_verdict: VerdictLabel }[];
  sensitivity: { runs: number; flipped: number; flips: string[] };
  versions: { engine: string; rubrics: string; profile_weights: string };
}

// ------------------------------------------------------------------ runs

export type RunState =
  | "created"
  | "checking_cache"
  | "retrieving"
  | "scoring"
  | "critiquing"
  | "deciding"
  | "scouting"
  | "analysing"
  | "generating"
  | "validating"
  | "needs_approval"
  | "done"
  | "failed"
  | "cancelled";

export const TERMINAL: RunState[] = ["done", "failed", "cancelled"];

export interface Usage {
  steps: number;
  tokens: number;
  cost_usd: number;
  pages: number;
}

export interface DiscoveredIdea {
  idea_id: string;
  title: string;
  niche?: string;
  evidence_ids?: string[];
  validate_run_id?: string;
  state?: RunState;
  verdict?: VerdictLabel | null;
  score?: number | null;
}

export interface RunResult {
  verdict?: Verdict;
  cached?: boolean;
  evidence?: EvidenceItem[];
  base_run_id?: string;
  challenge_accepted?: boolean;
  ideas?: DiscoveredIdea[];
}

export interface RunSnapshot {
  run_id: string;
  workflow: "validate" | "discover" | "whatif" | "challenge";
  state: RunState;
  paused_step: RunState | null;
  pause_reason: string | null;
  error: string | null;
  result: RunResult | null;
  budget: { used: Usage; limits: Usage };
}

export interface TraceStep {
  step_id: number;
  agent: string;
  kind: "tool_call" | "llm_call" | "decision";
  tool: string | null;
  input?: string;
  output: string;
  tokens_in?: number;
  tokens_out?: number;
  tokens?: number;
  cost_usd: number;
  latency_ms: number;
  retries: number;
  model?: string | null;
  error: string | null;
}

export interface Trace {
  run: { run_id: string; status: string } & Record<string, unknown>;
  steps: TraceStep[];
}
