import type {
  ApproveRequest,
  BrandContextSnapshot,
  BrandUpdate,
  UpdateFilterStatus,
} from "../types/brand";
import { DiffCard } from "./DiffCard";

interface ReviewQueueProps {
  updates: BrandUpdate[];
  filter: UpdateFilterStatus;
  onFilterChange: (next: UpdateFilterStatus) => void;
  brandContext: BrandContextSnapshot | null;
  busyId: string | null;
  onApprove: (id: string, payload: ApproveRequest) => Promise<void>;
  onReject: (id: string, note: string) => Promise<void>;
}

const FILTER_OPTIONS: Array<{ value: UpdateFilterStatus; label: string }> = [
  { value: "pending_review", label: "Pending Review" },
  { value: "applied", label: "Applied" },
  { value: "filtered", label: "Blocked (Non-Official)" },
  { value: "all", label: "All Signals" },
];

export function ReviewQueue({
  updates,
  filter,
  onFilterChange,
  brandContext,
  busyId,
  onApprove,
  onReject,
}: ReviewQueueProps) {
  const currentVersion = brandContext?.version ?? 1;

  return (
    <section aria-labelledby="review-queue-heading">
      <div className="section-header">
        <div>
          <p className="eyebrow">Editorial Governance</p>
          <h2 id="review-queue-heading" className="section-title">
            Signal & Brand Update Queue
          </h2>
        </div>

        <fieldset className="filter-pills">
          <legend className="sr-only">Filter updates by status</legend>
          {FILTER_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              className={`filter-pill ${filter === option.value ? "is-active" : ""}`}
              aria-pressed={filter === option.value}
              onClick={() => onFilterChange(option.value)}
            >
              {option.label}
            </button>
          ))}
        </fieldset>
      </div>

      {updates.length === 0 ? (
        <div className="empty-card">
          <h3>Queue is clear</h3>
          <p className="muted">
            No brand updates match the selected filter. Run a cycle or open the
            Signal Simulator to inject a candidate signal.
          </p>
        </div>
      ) : (
        <div className="cards-stack">
          {updates.map((update) => (
            <DiffCard
              key={update.id}
              update={update}
              currentVersion={currentVersion}
              liveDimensionValue={brandContext?.dimensions[update.dimension]}
              busy={busyId === update.id}
              onApprove={onApprove}
              onReject={onReject}
            />
          ))}
        </div>
      )}
    </section>
  );
}
