import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import type {
  IngestResponse,
  SimulatorInjectRequest,
  SimulatorPreset,
} from "../types/brand";

interface SignalSimulatorDialogProps {
  open: boolean;
  onClose: () => void;
  onInject: (payload: SimulatorInjectRequest) => Promise<IngestResponse>;
}

const PRESETS: Array<{
  id: SimulatorPreset;
  label: string;
  description: string;
  badge: string;
}> = [
  {
    id: "ai_first_email",
    label: "Internal bot@... Strategy Mail",
    description:
      "Simulates an internal bot@... announcement pivoting positioning to AI-first (High risk -> Review Queue).",
    badge: "Trusted / High Risk",
  },
  {
    id: "trusted_intranet_fact",
    label: "Internal Intranet / Changelog Fact",
    description:
      "Simulates a verified low-risk factual update from an internal intranet changelog (Auto-Applies immediately).",
    badge: "Trusted / Low Risk",
  },
  {
    id: "social_visual_catch",
    label: "Own Official Social Channel Post",
    description:
      "Simulates a new visual/motion direction published by our own @klangwerk_hq team (Review-gated).",
    badge: "Own Channel / Medium Risk",
  },
  {
    id: "third_party_noise",
    label: "Non-Official Search Hit (Auto-Blocked)",
    description:
      "Simulates a third-party external mention caught by search — automatically blocked so external impressions never affect brand truth.",
    badge: "Blocked (<0.50)",
  },
];

export function SignalSimulatorDialog({
  open,
  onClose,
  onInject,
}: SignalSimulatorDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const headingId = useId();
  const labelId = useId();
  const authorId = useId();
  const emailId = useId();
  const urlId = useId();
  const titleId = useId();
  const contentId = useId();

  const [busy, setBusy] = useState(false);
  const [resultMsg, setResultMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [sourceLabel, setSourceLabel] = useState("bot@klangwerk.example");
  const [channelHint, setChannelHint] = useState("email");
  const [author, setAuthor] = useState("Head of Brand");
  const [senderEmail, setSenderEmail] = useState("comms@klangwerk.example");
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [verifiedProvenance, setVerifiedProvenance] = useState(true);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      setResultMsg(null);
      setErrorMsg(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const handleNativeClose = () => {
      dialog.returnValue = "";
      onClose();
    };
    dialog.addEventListener("close", handleNativeClose);

    // Fallback light-dismiss when closedBy is not natively supported.
    let cleanupFallback: (() => void) | undefined;
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const outside = (e: PointerEvent) => {
        const r = dialog.getBoundingClientRect();
        return (
          e.clientX < r.left ||
          e.clientX > r.right ||
          e.clientY < r.top ||
          e.clientY > r.bottom
        );
      };
      let pressedOutside = false;
      const onPointerDown = (e: PointerEvent) => {
        pressedOutside = outside(e);
      };
      const onPointerUp = (e: PointerEvent) => {
        if (pressedOutside && outside(e) && dialog.open) {
          dialog.close();
        }
      };
      dialog.addEventListener("pointerdown", onPointerDown);
      dialog.addEventListener("pointerup", onPointerUp);
      cleanupFallback = () => {
        dialog.removeEventListener("pointerdown", onPointerDown);
        dialog.removeEventListener("pointerup", onPointerUp);
      };
    }

    return () => {
      dialog.removeEventListener("close", handleNativeClose);
      cleanupFallback?.();
    };
  }, [onClose]);

  const runInjection = async (payload: SimulatorInjectRequest) => {
    setBusy(true);
    setErrorMsg(null);
    setResultMsg(null);
    try {
      const res = await onInject(payload);
      if (res.deduplicated) {
        setResultMsg("Signal already ingested (deduplicated by content hash).");
      } else {
        setResultMsg(
          `Signal processed (${res.updates.length} brand update${res.updates.length === 1 ? "" : "s"} created).`,
        );
      }
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to inject signal.",
      );
    } finally {
      setBusy(false);
    }
  };

  const handleCustomSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !content.trim()) return;
    await runInjection({
      custom_signal: {
        source_label: sourceLabel.trim() || "Custom Signal",
        channel_hint: channelHint.trim() || "custom",
        author: author.trim() || "Demo Author",
        sender_email: senderEmail.trim() || null,
        url: url.trim() || null,
        title: title.trim(),
        content: content.trim(),
        simulate_verified_provenance: verifiedProvenance,
      },
    });
  };

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: "any" } as Record<string, string>)}
      aria-labelledby={headingId}
      className="simulator-dialog"
    >
      <div className="dialog-header">
        <div>
          <p className="eyebrow">Live Pipeline Simulator</p>
          <h1 id={headingId} className="dialog-title">
            Signal &amp; Mailer Simulator
          </h1>
        </div>
        <button
          type="button"
          className="btn-ghost"
          onClick={() => dialogRef.current?.close()}
        >
          Close simulator
        </button>
      </div>

      <div className="dialog-body">
        <section aria-label="One-click signal presets">
          <h2 className="field-label">Scenario Presets</h2>
          <div className="preset-grid">
            {PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="preset-card"
                disabled={busy}
                onClick={() => runInjection({ preset: preset.id })}
              >
                <span className="badge badge-neutral">{preset.badge}</span>
                <strong>{preset.label}</strong>
                <span className="muted small-text">{preset.description}</span>
              </button>
            ))}
          </div>
        </section>

        <form className="editorial-form" onSubmit={handleCustomSubmit}>
          <h2 className="field-label">Custom Signal / Inbound Email</h2>

          <div className="form-grid">
            <div className="field-group">
              <label htmlFor={labelId} className="field-label">
                Source Label
              </label>
              <input
                id={labelId}
                type="text"
                className="editorial-input"
                value={sourceLabel}
                onChange={(e) => setSourceLabel(e.target.value)}
              />
            </div>

            <div className="field-group">
              <label htmlFor={authorId} className="field-label">
                Author
              </label>
              <input
                id={authorId}
                type="text"
                className="editorial-input"
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
              />
            </div>
          </div>

          <div className="form-grid">
            <div className="field-group">
              <label htmlFor={emailId} className="field-label">
                Sender Email (optional)
              </label>
              <input
                id={emailId}
                type="email"
                className="editorial-input mono"
                value={senderEmail}
                onChange={(e) => setSenderEmail(e.target.value)}
              />
            </div>

            <div className="field-group">
              <label htmlFor={urlId} className="field-label">
                Reference URL (optional)
              </label>
              <input
                id={urlId}
                type="url"
                className="editorial-input mono"
                placeholder="https://klangwerk.example/news"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
              />
            </div>
          </div>

          <div className="form-grid">
            <div className="field-group">
              <label htmlFor={titleId} className="field-label">
                Signal Title
              </label>
              <input
                id={titleId}
                type="text"
                required
                className="editorial-input"
                placeholder="Q4 strategic positioning shift"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>

            <div className="field-group">
              <label htmlFor="sim-channel" className="field-label">
                Channel Hint
              </label>
              <select
                id="sim-channel"
                className="editorial-select"
                value={channelHint}
                onChange={(e) => setChannelHint(e.target.value)}
              >
                <option value="email">email</option>
                <option value="web">web</option>
                <option value="social">social</option>
                <option value="webhook">webhook</option>
              </select>
            </div>
          </div>

          <div className="field-group">
            <label htmlFor={contentId} className="field-label">
              Signal Content
            </label>
            <textarea
              id={contentId}
              rows={3}
              required
              className="editorial-textarea"
              placeholder="Paste announcement body, intranet update, or social copy…"
              value={content}
              onChange={(e) => setContent(e.target.value)}
            />
          </div>

          <div className="form-footer">
            <label className="checkbox-inline">
              <input
                type="checkbox"
                checked={verifiedProvenance}
                onChange={(e) => setVerifiedProvenance(e.target.checked)}
              />
              Simulate verified provenance (DKIM / signed webhook)
            </label>

            <button type="submit" className="btn-primary" disabled={busy}>
              {busy ? "Injecting…" : "Inject Custom Signal"}
            </button>
          </div>
        </form>

        {resultMsg && (
          <div className="status-banner" role="status">
            {resultMsg}
          </div>
        )}
        {errorMsg && (
          <div className="inline-error" role="alert">
            {errorMsg}
          </div>
        )}
      </div>
    </dialog>
  );
}
