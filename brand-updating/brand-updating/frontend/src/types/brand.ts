export type BrandDimension =
  | "positioning"
  | "tone_of_voice"
  | "messaging_pillars"
  | "visual_social_style"
  | "claims_and_facts"
  | "dos_and_donts";

export type ConnectorKind =
  | "tavily_query"
  | "url_feed"
  | "brand_crawler"
  | "email_inbox"
  | "inbound_webhook";

export type TrustRuleKind =
  | "url_prefix"
  | "url_domain"
  | "email_domain"
  | "source_id";

export type RiskLevel = "low" | "medium" | "high";

export type UpdateStatus =
  | "pending_review"
  | "auto_applied"
  | "approved"
  | "rejected"
  | "reverted"
  | "filtered_unreliable";

export type CycleTrigger = "scheduled" | "manual" | "webhook";

export type AuditAction =
  | "filtered"
  | "queued"
  | "conflict_queued"
  | "auto_applied"
  | "approved"
  | "edited_and_approved"
  | "rejected"
  | "undone";

export type SimulatorPreset =
  | "ai_first_email"
  | "trusted_intranet_fact"
  | "social_visual_catch"
  | "third_party_noise"
  | "unreliable_rumor";

export interface BrandContextSnapshot {
  brand_id: string;
  brand_name: string;
  canonical_domains: string[];
  social_handles: Record<string, string>;
  version: number;
  dimensions: Record<string, string>;
  updated_at: string;
}

export interface InformationSource {
  id: string;
  name: string;
  kind: ConnectorKind;
  config: Record<string, unknown>;
  enabled: boolean;
  default_trusted: boolean;
  created_at: string;
}

export interface InformationSourceCreate {
  name: string;
  kind: ConnectorKind;
  config: Record<string, unknown>;
  enabled?: boolean;
  default_trusted?: boolean;
}

export interface InformationSourcePatch {
  name?: string;
  config?: Record<string, unknown>;
  enabled?: boolean;
  default_trusted?: boolean;
}

export interface TrustRule {
  id: string;
  name: string;
  kind: TrustRuleKind;
  pattern: string;
  enabled: boolean;
  created_at: string;
}

export interface TrustRuleCreate {
  name: string;
  kind: TrustRuleKind;
  pattern: string;
  enabled?: boolean;
}

export interface BrandUpdate {
  id: string;
  signal_id: string;
  source_id: string | null;
  source_label: string;
  channel_hint: string;
  author: string;
  source_url: string | null;
  is_trusted_source: boolean;
  provenance_verified: boolean;
  matched_trust_rule: string | null;
  dimension: BrandDimension;
  title: string;
  summary: string;
  before_value: string;
  after_value: string;
  rationale: string;
  citations: string[];
  reliability_score: number;
  reliability_reason: string;
  risk_level: RiskLevel;
  risk_reason: string;
  status: UpdateStatus;
  base_version: number;
  conflict_detected: boolean;
  reviewed_by: string | null;
  created_at: string;
  applied_at: string | null;
  reverted_at: string | null;
  external_sync_ref: string | null;
}

export interface AuditEntry {
  id: string;
  update_id: string;
  action: AuditAction;
  actor: string;
  note: string;
  dimension: BrandDimension;
  update_title: string;
  update_status: UpdateStatus;
  can_undo: boolean;
  before_snapshot: Record<string, unknown> | null;
  after_snapshot: Record<string, unknown> | null;
  created_at: string;
}

export interface CycleRun {
  id: string;
  trigger: CycleTrigger;
  status: "running" | "completed" | "failed";
  signals_fetched: number;
  signals_new: number;
  updates_created: number;
  auto_applied_count: number;
  pending_review_count: number;
  filtered_count: number;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface CycleStatus {
  running: boolean;
  interval_minutes: number;
  scheduler_enabled: boolean;
  last_run: CycleRun | null;
  recent_runs: CycleRun[];
}

export interface SimulatorCustomSignal {
  source_label: string;
  channel_hint: string;
  author: string;
  sender_email?: string | null;
  url?: string | null;
  title: string;
  content: string;
  simulate_verified_provenance: boolean;
}

export interface SimulatorInjectRequest {
  preset?: SimulatorPreset;
  custom_signal?: SimulatorCustomSignal;
}

export interface IngestResponse {
  signal_id: string | null;
  deduplicated: boolean;
  updates: BrandUpdate[];
}

export interface ApproveRequest {
  edited_after_value?: string;
  edited_summary?: string;
  note?: string;
  force_overwrite?: boolean;
}

export interface RejectRequest {
  note?: string;
}

export interface UndoRequest {
  note?: string;
  force?: boolean;
}

export type UpdateFilterStatus =
  | "pending_review"
  | "applied"
  | "all"
  | "filtered";

export const DIMENSION_LABELS: Record<BrandDimension, string> = {
  positioning: "Positioning",
  tone_of_voice: "Tone of Voice",
  messaging_pillars: "Messaging Pillars",
  visual_social_style: "Visual & Social Style",
  claims_and_facts: "Claims & Facts",
  dos_and_donts: "Dos & Don'ts",
};

export const CONNECTOR_KIND_LABELS: Record<ConnectorKind, string> = {
  tavily_query: "Tavily Search Query",
  url_feed: "URL / RSS / Changelog Feed",
  brand_crawler: "First-Party Site & Changelog Crawler",
  email_inbox: "Inbound Email Mailbox",
  inbound_webhook: "Inbound Webhook",
};

export const TRUST_RULE_KIND_LABELS: Record<TrustRuleKind, string> = {
  url_prefix: "URL Prefix",
  url_domain: "URL Domain",
  email_domain: "Email Domain",
  source_id: "Source ID",
};
