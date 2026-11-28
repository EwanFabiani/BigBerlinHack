import { useEffect, useId, useState } from "react";
import {
  type ApproveRequest,
  type BrandUpdate,
  DIMENSION_LABELS,
} from "../types/brand";

interface DiffCardProps {
  update: BrandUpdate;
  currentVersion: number;
  liveDimensionValue?: string;
  busy: boolean;
  onApprove: (id: string, payload: ApproveRequest) => Promise<void>;
  onReject: (id: string, note: string) => Promise<void>;
}

export function DiffCard({
  update,
  currentVersion,
  liveDimensionValue,
  busy,
  onApprove,
  onReject,
}: DiffCardProps) {
  const [editing, setEditing] = useState(false);
  const [draftValue, setDraftValue] = useState(update.after_value);
  const [draftSummary, setDraftSummary] = useState(update.summary);
  const [note, setNote] = useState("");
  const [forceOverwrite, setForceOverwrite] = useState(
    update.conflict_detected,
  );
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (update.conflict_detected) {
      setForceOverwrite(true);
    }
  }, [update.conflict_detected]);

  const editAreaId = useId();
  const summaryInputId = useId();
  const noteInputId = useId();

  const isPending = update.status === "pending_review";
  const reliabilityPct = Math.round(update.reliability_score * 100);
  const dimensionLabel = DIMENSION_LABELS[update.dimension] ?? update.dimension;
  const hasEdits =
    editing &&
    (draftValue.trim() !== update.after_value.trim() ||
      draftSummary.trim() !== update.summary.trim());

  const handleToggleEdit = () => {
    if (!editing) {
      setDraftValue(update.after_value);
      setDraftSummary(update.summary);
    }
    setEditing((prev) => !prev);
  };

  const handleApproveClick = async () => {
    setLocalError(null);
    const payload: ApproveRequest = {};
    if (hasEdits) {
      payload.edited_after_value = draftValue;
      if (draftSummary.trim() !== update.summary.trim()) {
        payload.edited_summary = draftSummary;
      }
    }
    if (note.trim().length > 0) {
      payload.note = note.trim();
    }
    if (forceOverwrite) {
      payload.force_overwrite = true;
    }
    try {
      await onApprove(update.id, payload);
      setEditing(false);
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Failed to approve update.",
      );
    }
  };

  const handleRejectClick = async () => {
    setLocalError(null);
    try {
      await onReject(update.id, note.trim());
    } catch (err) {
      setLocalError(
        err instanceof Error ? err.message : "Failed to reject update.",
      );
    }
  };

  return (
    <article className="diff-card" data-status={update.status}>
      <div className="diff-card-header">
        <div className="diff-card-title-group">
          <div className="badge-row">
            <span className="eyebrow">{dimensionLabel}</span>
            <span className={`badge badge-risk-${update.risk_level}`}>
              Risk: {update.risk_level}
            </span>
            <span
              className={`badge ${
                update.is_trusted_source ? "badge-trusted" : "badge-untrusted"
              }`}
            >
              {update.is_trusted_source
                ? `Trusted${update.matched_trust_rule ? ` (${update.matched_trust_rule})` : ""}`
                : update.provenance_verified
                  ? "Review-Gated Channel"
                  : "Unverified Origin"}
            </span>
            <span className="badge badge-neutral mono">
              Reliability {reliabilityPct}%
            </span>
            <span className="badge badge-neutral mono">
              Base v{update.base_version} / Live v{currentVersion}
            </span>
            {!isPending && (
              <span className="badge badge-status">
                {update.status.replace(/_/g, " ")}
              </span>
            )}
          </div>

          <h3 className="diff-title">{update.title}</h3>
          <p className="diff-summary">{update.summary}</p>
        </div>
      </div>

      {update.conflict_detected && (
        <div className="conflict-banner" role="alert">
          <strong>Conflict detected:</strong> Live{" "}
          <span className="mono">{dimensionLabel}</span> changed since candidate
          base <span className="mono">v{update.base_version}</span>. Review live
          text before approving.
        </div>
      )}

      <div className="diff-panes">
        <div className="diff-pane diff-pane-before">
          <div className="diff-pane-label">
            <span>
              {update.conflict_detected
                ? "Current / Base Context"
                : "Current Brand Truth"}
            </span>
            <span className="mono">v{update.base_version}</span>
          </div>
          <p className="diff-text">{update.before_value || "—"}</p>
          {update.conflict_detected &&
            liveDimensionValue &&
            liveDimensionValue !== update.before_value && (
              <div className="live-override-note">
                <span className="eyebrow">Live v{currentVersion} Value</span>
                <p className="diff-text">{liveDimensionValue}</p>
              </div>
            )}
        </div>

        <div className="diff-pane diff-pane-after">
          <div className="diff-pane-label">
            <span>Proposed Update</span>
            <span className="mono">Draft</span>
          </div>
          {editing ? (
            <div className="edit-stack">
              <label htmlFor={editAreaId} className="field-label">
                Edited proposed value
              </label>
              <textarea
                id={editAreaId}
                className="editorial-textarea"
                rows={4}
                value={draftValue}
                onChange={(e) => setDraftValue(e.target.value)}
              />

              <label htmlFor={summaryInputId} className="field-label">
                Edited summary
              </label>
              <input
                id={summaryInputId}
                type="text"
                className="editorial-input"
                value={draftSummary}
                onChange={(e) => setDraftSummary(e.target.value)}
              />
            </div>
          ) : (
            <p className="diff-text">{update.after_value}</p>
          )}
        </div>
      </div>

      <dl className="rationale-grid">
        <div>
          <dt>Source & Author</dt>
          <dd>
            {update.source_label} · {update.author}{" "}
            <span className="mono muted">({update.channel_hint})</span>
            {update.source_url && (
              <>
                {" "}
                ·{" "}
                <a href={update.source_url} target="_blank" rel="noreferrer">
                  Source link
                </a>
              </>
            )}
          </dd>
        </div>
        <div>
          <dt>Rationale</dt>
          <dd>{update.rationale}</dd>
        </div>
        <div>
          <dt>Reliability & Risk Notes</dt>
          <dd>
            {update.reliability_reason} — {update.risk_reason}
          </dd>
        </div>
        {update.citations.length > 0 && (
          <div>
            <dt>Citations</dt>
            <dd className="citations-list">
              {update.citations.map((cite) => (
                <span key={cite} className="mono meta-chip">
                  {cite}
                </span>
              ))}
            </dd>
          </div>
        )}
      </dl>

      {localError && (
        <div className="inline-error" role="alert">
          {localError}
        </div>
      )}

      {isPending && (
        <footer className="diff-card-footer">
          <div className="footer-note-wrap">
            <label htmlFor={noteInputId} className="sr-only">
              Reviewer note
            </label>
            <input
              id={noteInputId}
              type="text"
              className="editorial-input"
              placeholder="Optional governance note…"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
            {update.conflict_detected && (
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={forceOverwrite}
                  onChange={(e) => setForceOverwrite(e.target.checked)}
                />
                Force overwrite live conflict
              </label>
            )}
          </div>

          <div className="footer-actions">
            <button
              type="button"
              className="btn-ghost"
              onClick={handleToggleEdit}
              disabled={busy}
            >
              {editing ? "Cancel Edit" : "Edit Draft"}
            </button>
            <button
              type="button"
              className="btn-danger-outline"
              onClick={handleRejectClick}
              disabled={busy}
            >
              Reject
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={handleApproveClick}
              disabled={busy}
            >
              Approve
            </button>
          </div>
        </footer>
      )}
    </article>
  );
}
