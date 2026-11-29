import { type FormEvent, useId, useState } from "react";
import {
  CONNECTOR_KIND_LABELS,
  type ConnectorKind,
  type InformationSource,
  type InformationSourceCreate,
  type InformationSourcePatch,
  TRUST_RULE_KIND_LABELS,
  type TrustRule,
  type TrustRuleCreate,
  type TrustRuleKind,
} from "../types/brand";

interface SourcesAndTrustPanelProps {
  sources: InformationSource[];
  trustRules: TrustRule[];
  onCreateSource: (payload: InformationSourceCreate) => Promise<void>;
  onPatchSource: (id: string, payload: InformationSourcePatch) => Promise<void>;
  onDeleteSource: (id: string) => Promise<void>;
  onCreateTrustRule: (payload: TrustRuleCreate) => Promise<void>;
  onDeleteTrustRule: (id: string) => Promise<void>;
}

function buildConfigForKind(
  kind: ConnectorKind,
  endpointValue: string,
): Record<string, unknown> {
  const trimmed = endpointValue.trim();
  if (!trimmed) return {};
  switch (kind) {
    case "tavily_query":
      return { query_template: trimmed };
    case "url_feed":
      return { url: trimmed };
    case "brand_crawler":
      return { url: trimmed };
    case "email_inbox":
      return { address: trimmed };
    case "inbound_webhook":
      return { endpoint_key: trimmed };
  }
}

function summarizeSourceConfig(config: Record<string, unknown>): string {
  const entries = Object.entries(config);
  if (entries.length === 0) return "Default configuration";
  return entries.map(([k, v]) => `${k}: ${String(v)}`).join(" · ");
}

export function SourcesAndTrustPanel({
  sources,
  trustRules,
  onCreateSource,
  onPatchSource,
  onDeleteSource,
  onCreateTrustRule,
  onDeleteTrustRule,
}: SourcesAndTrustPanelProps) {
  const [sourceName, setSourceName] = useState("");
  const [sourceKind, setSourceKind] = useState<ConnectorKind>("tavily_query");
  const [sourceEndpoint, setSourceEndpoint] = useState("");
  const [defaultTrusted, setDefaultTrusted] = useState(false);
  const [sourceBusy, setSourceBusy] = useState(false);
  const [sourceError, setSourceError] = useState<string | null>(null);

  const [ruleName, setRuleName] = useState("");
  const [ruleKind, setRuleKind] = useState<TrustRuleKind>("url_domain");
  const [rulePattern, setRulePattern] = useState("");
  const [ruleBusy, setRuleBusy] = useState(false);
  const [ruleError, setRuleError] = useState<string | null>(null);

  const sourceNameId = useId();
  const sourceKindId = useId();
  const sourceEndpointId = useId();
  const ruleNameId = useId();
  const ruleKindId = useId();
  const rulePatternId = useId();

  const handleSourceSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!sourceName.trim()) return;
    setSourceBusy(true);
    setSourceError(null);
    try {
      await onCreateSource({
        name: sourceName.trim(),
        kind: sourceKind,
        config: buildConfigForKind(sourceKind, sourceEndpoint),
        enabled: true,
        default_trusted: defaultTrusted,
      });
      setSourceName("");
      setSourceEndpoint("");
      setDefaultTrusted(false);
    } catch (err) {
      setSourceError(
        err instanceof Error ? err.message : "Failed to create source.",
      );
    } finally {
      setSourceBusy(false);
    }
  };

  const handleRuleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ruleName.trim() || !rulePattern.trim()) return;
    setRuleBusy(true);
    setRuleError(null);
    try {
      await onCreateTrustRule({
        name: ruleName.trim(),
        kind: ruleKind,
        pattern: rulePattern.trim(),
        enabled: true,
      });
      setRuleName("");
      setRulePattern("");
    } catch (err) {
      setRuleError(
        err instanceof Error ? err.message : "Failed to create trust rule.",
      );
    } finally {
      setRuleBusy(false);
    }
  };

  return (
    <section
      className="two-col-grid"
      aria-label="Dynamic sources and trust rules"
    >
      <div className="registry-column">
        <div className="section-header">
          <div>
            <p className="eyebrow">0..N Connectors</p>
            <h2 className="section-title">Information Sources</h2>
          </div>
          <span className="mono muted">{sources.length} configured</span>
        </div>

        <form className="editorial-form" onSubmit={handleSourceSubmit}>
          <div className="form-grid">
            <div className="field-group">
              <label htmlFor={sourceNameId} className="field-label">
                Source Name
              </label>
              <input
                id={sourceNameId}
                type="text"
                required
                className="editorial-input"
                placeholder="e.g. Company Changelog RSS"
                value={sourceName}
                onChange={(e) => setSourceName(e.target.value)}
              />
            </div>

            <div className="field-group">
              <label htmlFor={sourceKindId} className="field-label">
                Connector Kind
              </label>
              <select
                id={sourceKindId}
                className="editorial-select"
                value={sourceKind}
                onChange={(e) => setSourceKind(e.target.value as ConnectorKind)}
              >
                {(Object.keys(CONNECTOR_KIND_LABELS) as ConnectorKind[]).map(
                  (kind) => (
                    <option key={kind} value={kind}>
                      {CONNECTOR_KIND_LABELS[kind]}
                    </option>
                  ),
                )}
              </select>
            </div>
          </div>

          <div className="field-group">
            <label htmlFor={sourceEndpointId} className="field-label">
              Query or Endpoint
            </label>
            <input
              id={sourceEndpointId}
              type="text"
              className="editorial-input mono"
              placeholder="Query string, feed URL, mailbox address, or webhook key"
              value={sourceEndpoint}
              onChange={(e) => setSourceEndpoint(e.target.value)}
            />
          </div>

          <div className="form-footer">
            <label className="checkbox-inline">
              <input
                type="checkbox"
                checked={defaultTrusted}
                onChange={(e) => setDefaultTrusted(e.target.checked)}
              />
              Default trusted source
            </label>
            <button type="submit" className="btn-primary" disabled={sourceBusy}>
              {sourceBusy ? "Adding…" : "Add Source"}
            </button>
          </div>
          {sourceError && (
            <p className="inline-error" role="alert">
              {sourceError}
            </p>
          )}
        </form>

        <ul className="registry-list">
          {sources.length === 0 ? (
            <li className="empty-card">
              No information sources configured yet.
            </li>
          ) : (
            sources.map((src) => (
              <li key={src.id} className="registry-item">
                <div className="registry-item-main">
                  <div className="badge-row">
                    <span className="badge badge-neutral">
                      {CONNECTOR_KIND_LABELS[src.kind] ?? src.kind}
                    </span>
                    {src.default_trusted && (
                      <span className="badge badge-trusted">
                        Default Trusted
                      </span>
                    )}
                    {!src.enabled && (
                      <span className="badge badge-untrusted">Paused</span>
                    )}
                  </div>
                  <h3 className="registry-title">{src.name}</h3>
                  <p className="mono muted small-text">
                    {summarizeSourceConfig(src.config)}
                  </p>
                </div>

                <div className="registry-actions">
                  <button
                    type="button"
                    className="btn-ghost btn-sm"
                    onClick={() =>
                      onPatchSource(src.id, { enabled: !src.enabled })
                    }
                  >
                    {src.enabled ? "Pause" : "Enable"}
                  </button>
                  <button
                    type="button"
                    className="btn-danger-outline btn-sm"
                    onClick={() => onDeleteSource(src.id)}
                  >
                    Remove
                  </button>
                </div>
              </li>
            ))
          )}
        </ul>
      </div>

      <div className="registry-column">
        <div className="section-header">
          <div>
            <p className="eyebrow">Provenance Verification</p>
            <h2 className="section-title">Trust Rules</h2>
          </div>
          <span className="mono muted">{trustRules.length} rules</span>
        </div>

        <form className="editorial-form" onSubmit={handleRuleSubmit}>
          <div className="form-grid">
            <div className="field-group">
              <label htmlFor={ruleNameId} className="field-label">
                Rule Name
              </label>
              <input
                id={ruleNameId}
                type="text"
                required
                className="editorial-input"
                placeholder="e.g. Official Intranet Domain"
                value={ruleName}
                onChange={(e) => setRuleName(e.target.value)}
              />
            </div>

            <div className="field-group">
              <label htmlFor={ruleKindId} className="field-label">
                Rule Kind
              </label>
              <select
                id={ruleKindId}
                className="editorial-select"
                value={ruleKind}
                onChange={(e) => setRuleKind(e.target.value as TrustRuleKind)}
              >
                {(Object.keys(TRUST_RULE_KIND_LABELS) as TrustRuleKind[]).map(
                  (kind) => (
                    <option key={kind} value={kind}>
                      {TRUST_RULE_KIND_LABELS[kind]}
                    </option>
                  ),
                )}
              </select>
            </div>
          </div>

          <div className="field-group">
            <label htmlFor={rulePatternId} className="field-label">
              Pattern
            </label>
            <input
              id={rulePatternId}
              type="text"
              required
              className="editorial-input mono"
              placeholder="klangwerk.example or https://intranet.klangwerk.example/"
              value={rulePattern}
              onChange={(e) => setRulePattern(e.target.value)}
            />
          </div>

          <div className="form-footer">
            <span className="muted small-text">
              Matched only when provenance is verified.
            </span>
            <button type="submit" className="btn-primary" disabled={ruleBusy}>
              {ruleBusy ? "Adding…" : "Add Trust Rule"}
            </button>
          </div>
          {ruleError && (
            <p className="inline-error" role="alert">
              {ruleError}
            </p>
          )}
        </form>

        <ul className="registry-list">
          {trustRules.length === 0 ? (
            <li className="empty-card">No trust rules configured yet.</li>
          ) : (
            trustRules.map((rule) => (
              <li key={rule.id} className="registry-item">
                <div className="registry-item-main">
                  <div className="badge-row">
                    <span className="badge badge-neutral">
                      {TRUST_RULE_KIND_LABELS[rule.kind] ?? rule.kind}
                    </span>
                  </div>
                  <h3 className="registry-title">{rule.name}</h3>
                  <p className="mono muted small-text">{rule.pattern}</p>
                </div>

                <div className="registry-actions">
                  <button
                    type="button"
                    className="btn-danger-outline btn-sm"
                    onClick={() => onDeleteTrustRule(rule.id)}
                  >
                    Remove
                  </button>
                </div>
              </li>
            ))
          )}
        </ul>
      </div>
    </section>
  );
}
