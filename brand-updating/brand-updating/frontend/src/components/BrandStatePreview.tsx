import {
  type BrandContextSnapshot,
  type BrandDimension,
  DIMENSION_LABELS,
} from "../types/brand";

interface BrandStatePreviewProps {
  brandContext: BrandContextSnapshot | null;
}

const ORDERED_DIMENSIONS: BrandDimension[] = [
  "positioning",
  "tone_of_voice",
  "messaging_pillars",
  "visual_social_style",
  "claims_and_facts",
  "dos_and_donts",
];

export function BrandStatePreview({ brandContext }: BrandStatePreviewProps) {
  if (!brandContext) {
    return (
      <section className="empty-card">
        <p>Fetching central brand context from BrandSyncAdapter…</p>
      </section>
    );
  }

  const remainingKeys = Object.keys(brandContext.dimensions).filter(
    (key) => !ORDERED_DIMENSIONS.includes(key as BrandDimension),
  );
  const allKeys = [...ORDERED_DIMENSIONS, ...remainingKeys];

  return (
    <section className="brand-sheet" aria-labelledby="brand-sheet-heading">
      <div className="section-header">
        <div>
          <p className="eyebrow">
            Central Source of Truth (via BrandSyncAdapter)
          </p>
          <h2 id="brand-sheet-heading" className="section-title">
            {brandContext.brand_name} — Canonical Snapshot v
            {brandContext.version}
          </h2>
        </div>
        <div className="snapshot-meta">
          <span className="mono muted">ID: {brandContext.brand_id}</span>
          <span className="muted">
            Updated {new Date(brandContext.updated_at).toLocaleString()}
          </span>
        </div>
      </div>

      <div className="identity-strip">
        <div className="identity-block">
          <h3 className="field-label">Canonical Domains</h3>
          <div className="chip-group">
            {brandContext.canonical_domains.length === 0 ? (
              <span className="muted">None registered</span>
            ) : (
              brandContext.canonical_domains.map((domain) => (
                <span key={domain} className="meta-chip mono">
                  {domain}
                </span>
              ))
            )}
          </div>
        </div>

        <div className="identity-block">
          <h3 className="field-label">Social Handles</h3>
          <div className="chip-group">
            {Object.keys(brandContext.social_handles).length === 0 ? (
              <span className="muted">None registered</span>
            ) : (
              Object.entries(brandContext.social_handles).map(
                ([channel, handle]) => (
                  <span key={channel} className="meta-chip mono">
                    {channel}: {handle}
                  </span>
                ),
              )
            )}
          </div>
        </div>
      </div>

      <div className="dimensions-grid">
        {allKeys.map((key) => {
          const label = DIMENSION_LABELS[key as BrandDimension] ?? key;
          const value = brandContext.dimensions[key];
          return (
            <article key={key} className="dimension-card">
              <div className="dimension-card-head">
                <span className="eyebrow">{label}</span>
                <span className="mono muted">{key}</span>
              </div>
              <p className="dimension-value">
                {value && value.trim().length > 0 ? value : "Not yet defined."}
              </p>
            </article>
          );
        })}
      </div>
    </section>
  );
}
