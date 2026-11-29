import type { BrandContextSnapshot, CycleStatus } from "../types/brand";

interface CycleBarProps {
  brandContext: BrandContextSnapshot | null;
  cycleStatus: CycleStatus | null;
  pendingCount: number;
  runningCycle: boolean;
  onRunCycle: () => void;
  onOpenSimulator: () => void;
}

function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function CycleBar({
  brandContext,
  cycleStatus,
  pendingCount,
  runningCycle,
  onRunCycle,
  onOpenSimulator,
}: CycleBarProps) {
  const lastRun = cycleStatus?.last_run ?? null;
  const isBusy = runningCycle || Boolean(cycleStatus?.running);
  const socialEntries = brandContext
    ? Object.entries(brandContext.social_handles)
    : [];

  return (
    <header className="masthead">
      <div className="masthead-top">
        <div className="masthead-identity">
          <div className="eyebrow-row">
            <span className="eyebrow">Living Brand Governance</span>
            {brandContext && (
              <span
                className="version-pill"
                title="Central BrandContext version"
              >
                v{brandContext.version}
              </span>
            )}
            <span className="queue-pill" data-has-pending={pendingCount > 0}>
              {pendingCount} pending review
            </span>
          </div>

          <div className="brand-title-row">
            <h1 className="brand-title">
              {brandContext
                ? brandContext.brand_name
                : "Loading Brand Context…"}
            </h1>
            {brandContext && (
              <div className="identity-meta">
                {brandContext.canonical_domains.map((domain) => (
                  <span key={domain} className="meta-chip">
                    {domain}
                  </span>
                ))}
                {socialEntries.map(([platform, handle]) => (
                  <span key={platform} className="meta-chip meta-chip-muted">
                    {platform}: {handle}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="masthead-actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={onOpenSimulator}
          >
            <svg
              aria-hidden="true"
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <path d="M2.5 4.5h11v7h-11z" />
              <path d="M2.5 5l5.5 4 5.5-4" />
            </svg>
            Signal Simulator
          </button>

          <button
            type="button"
            className="btn-primary"
            onClick={onRunCycle}
            disabled={isBusy}
          >
            <svg
              aria-hidden="true"
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <path d="M13 8a5 5 0 1 1-1.4-3.5" />
              <path d="M13 2.5v2.8h-2.8" />
            </svg>
            {isBusy ? "Running Cycle…" : "Run Cycle Now"}
          </button>
        </div>
      </div>

      <div className="cycle-strip">
        <div className="cycle-stat">
          <span className="stat-label">Cadence</span>
          <span className="stat-value">
            {cycleStatus
              ? cycleStatus.scheduler_enabled
                ? `Every ${cycleStatus.interval_minutes}m`
                : "Manual only"
              : "—"}
          </span>
        </div>

        <div className="cycle-stat">
          <span className="stat-label">Last Cycle</span>
          <span className="stat-value">
            {lastRun
              ? formatTimestamp(lastRun.finished_at ?? lastRun.started_at)
              : "No runs yet"}
          </span>
        </div>

        <div className="cycle-stat">
          <span className="stat-label">Fetched / New</span>
          <span className="stat-value mono">
            {lastRun
              ? `${lastRun.signals_fetched} / ${lastRun.signals_new}`
              : "0 / 0"}
          </span>
        </div>

        <div className="cycle-stat">
          <span className="stat-label">Auto-Applied</span>
          <span className="stat-value mono">
            {lastRun ? lastRun.auto_applied_count : 0}
          </span>
        </div>

        <div className="cycle-stat">
          <span className="stat-label">Filtered</span>
          <span className="stat-value mono">
            {lastRun ? lastRun.filtered_count : 0}
          </span>
        </div>

        {lastRun?.error_message && (
          <div className="cycle-error" role="status">
            {lastRun.error_message}
          </div>
        )}
      </div>
    </header>
  );
}
