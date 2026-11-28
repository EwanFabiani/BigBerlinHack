import { useState } from "react";
import { ApiError } from "../api/client";
import { type AuditEntry, DIMENSION_LABELS } from "../types/brand";

interface AuditTimelineProps {
  entries: AuditEntry[];
  onUndo: (updateId: string, force: boolean) => Promise<void>;
}

export function AuditTimeline({ entries, onUndo }: AuditTimelineProps) {
  const [busyUpdateId, setBusyUpdateId] = useState<string | null>(null);
  const [conflictUpdateId, setConflictUpdateId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleUndo = async (updateId: string, force = false) => {
    setBusyUpdateId(updateId);
    setErrorMsg(null);
    try {
      await onUndo(updateId, force);
      setConflictUpdateId(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && !force) {
        setConflictUpdateId(updateId);
        setErrorMsg(err.detail);
      } else {
        setErrorMsg(
          err instanceof Error ? err.message : "Failed to undo update.",
        );
      }
    } finally {
      setBusyUpdateId(null);
    }
  };

  return (
    <section>
      <div className="section-header">
        <div>
          <p className="eyebrow">Immutable Governance Ledger</p>
          <h2 className="section-title">Audit Timeline</h2>
        </div>
        <span className="mono muted">{entries.length} entries</span>
      </div>

      {errorMsg && (
        <div className="conflict-banner" role="alert">
          <span>{errorMsg}</span>
          {conflictUpdateId && (
            <button
              type="button"
              className="btn-danger-outline btn-sm"
              onClick={() => handleUndo(conflictUpdateId, true)}
              disabled={busyUpdateId === conflictUpdateId}
            >
              Force Undo Anyway
            </button>
          )}
        </div>
      )}

      {entries.length === 0 ? (
        <div className="empty-card">
          <p className="muted">No audit records yet.</p>
        </div>
      ) : (
        <>
          {/* biome-ignore lint/a11y/useSemanticElements: required region wrapper per responsive-table guide */}
          <div
            /* biome-ignore lint/a11y/noNoninteractiveTabindex: keyboard scrollability per responsive-table guide */
            tabIndex={0}
            role="region"
            aria-labelledby="audit-caption"
            className="table-wrapper"
          >
            <table className="audit-table">
              <caption id="audit-caption">
                Audit Timeline — Brand Update Decisions &amp; Rollbacks
              </caption>
              <thead>
                <tr>
                  <th scope="col">Update</th>
                  <th scope="col">Action</th>
                  <th scope="col">Dimension</th>
                  <th scope="col">Actor</th>
                  <th scope="col">Note</th>
                  <th scope="col">Timestamp</th>
                  <th scope="col">Rollback</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => {
                  const dimLabel =
                    DIMENSION_LABELS[entry.dimension] ?? entry.dimension;
                  const isBusy = busyUpdateId === entry.update_id;
                  return (
                    <tr key={entry.id}>
                      <th scope="row">{entry.update_title}</th>
                      <td>
                        <span className={`badge badge-audit-${entry.action}`}>
                          {entry.action.replace(/_/g, " ")}
                        </span>
                      </td>
                      <td>{dimLabel}</td>
                      <td className="mono">{entry.actor}</td>
                      <td>{entry.note || "—"}</td>
                      <td className="mono">
                        {new Date(entry.created_at).toLocaleString()}
                      </td>
                      <td>
                        {entry.can_undo ? (
                          <button
                            type="button"
                            className="btn-secondary btn-sm"
                            onClick={() => handleUndo(entry.update_id, false)}
                            disabled={isBusy}
                          >
                            {isBusy ? "Undoing…" : "Undo"}
                          </button>
                        ) : (
                          <span className="muted small-text">
                            {entry.update_status === "reverted"
                              ? "Reverted"
                              : "—"}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
