import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Brand Updating Dashboard", () => {
  let brandVersion = 3;
  let positioningValue = "Precision audio tools for independent studios.";
  let pendingUpdates: Array<Record<string, unknown>> = [];
  let appliedUpdates: Array<Record<string, unknown>> = [];
  let filteredUpdates: Array<Record<string, unknown>> = [];
  let sources: Array<Record<string, unknown>> = [];
  let trustRules: Array<Record<string, unknown>> = [];
  let auditEntries: Array<Record<string, unknown>> = [];
  let lastApprovePayload: Record<string, unknown> | null = null;
  let lastUndoUrl = "";
  let lastSimulatorPayload: Record<string, unknown> | null = null;

  beforeEach(() => {
    brandVersion = 3;
    positioningValue = "Precision audio tools for independent studios.";
    lastApprovePayload = null;
    lastUndoUrl = "";
    lastSimulatorPayload = null;

    pendingUpdates = [
      {
        id: "upd-1",
        signal_id: "sig-1",
        source_id: "src-1",
        source_label: "Company All-Hands Mailer",
        channel_hint: "email",
        author: "Leadership",
        source_url: null,
        is_trusted_source: true,
        provenance_verified: true,
        matched_trust_rule: "Internal Domain",
        dimension: "positioning",
        title: "Shift positioning to AI-first audio studio platform",
        summary: "Refocus brand positioning on AI-first creative workflows.",
        before_value: "Precision audio tools for independent studios.",
        after_value: "AI-first audio studio platform for modern creators.",
        rationale:
          "Internal leadership announcement introduces strategic pivot.",
        citations: ["https://intranet.klangwerk.example/memo-42"],
        reliability_score: 0.94,
        reliability_reason:
          "Signed internal memo with concrete strategic directives.",
        risk_level: "high",
        risk_reason: "Core positioning pivot requires editorial review.",
        status: "pending_review",
        base_version: 2,
        conflict_detected: true,
        reviewed_by: null,
        created_at: "2026-11-28T10:15:00Z",
        applied_at: null,
        reverted_at: null,
        external_sync_ref: null,
      },
      {
        id: "upd-2",
        signal_id: "sig-2",
        source_id: "src-2",
        source_label: "Social Radar",
        channel_hint: "social",
        author: "@klangwerk_hq",
        source_url: "https://social.example/klangwerk/post-9",
        is_trusted_source: false,
        provenance_verified: false,
        matched_trust_rule: null,
        dimension: "tone_of_voice",
        title: "Warmer behind-the-scenes studio voice",
        summary: "Adopt conversational studio notes in social captions.",
        before_value: "Measured, technical, understated.",
        after_value:
          "Measured, technical, and warmly conversational in studio notes.",
        rationale: "Recent launch threads leaned conversational.",
        citations: ["https://social.example/klangwerk/post-9"],
        reliability_score: 0.78,
        reliability_reason: "Observed across multiple posts.",
        risk_level: "medium",
        risk_reason: "External social signal requires verification.",
        status: "pending_review",
        base_version: 3,
        conflict_detected: false,
        reviewed_by: null,
        created_at: "2026-11-28T11:00:00Z",
        applied_at: null,
        reverted_at: null,
        external_sync_ref: null,
      },
    ];

    appliedUpdates = [];
    filteredUpdates = [];

    sources = [
      {
        id: "src-1",
        name: "Internal Bot Inbox",
        kind: "email_inbox",
        config: { address: "bot@klangwerk.example" },
        enabled: true,
        default_trusted: true,
        created_at: "2026-11-28T08:00:00Z",
      },
    ];

    trustRules = [
      {
        id: "rule-1",
        name: "Internal Domain",
        kind: "email_domain",
        pattern: "klangwerk.example",
        enabled: true,
        created_at: "2026-11-28T08:00:00Z",
      },
    ];

    auditEntries = [
      {
        id: "aud-1",
        update_id: "upd-applied-0",
        action: "auto_applied",
        actor: "cycle-runner",
        note: "Low-risk changelog fact synced automatically.",
        dimension: "claims_and_facts",
        update_title: "Add Berlin acoustic lab opening year",
        update_status: "auto_applied",
        can_undo: true,
        before_snapshot: { claims_and_facts: "Founded in Berlin." },
        after_snapshot: {
          claims_and_facts: "Founded in Berlin; acoustic lab opened 2024.",
        },
        created_at: "2026-11-28T09:30:00Z",
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = (init?.method ?? "GET").toUpperCase();
        const body =
          typeof init?.body === "string"
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : null;

        if (url === "/api/brand-context" && method === "GET") {
          return jsonResponse({
            brand_id: "klangwerk",
            brand_name: "Klangwerk",
            canonical_domains: ["klangwerk.example", "docs.klangwerk.example"],
            social_handles: {
              instagram: "@klangwerk_hq",
              tiktok: "@klangwerk_studio",
            },
            version: brandVersion,
            dimensions: {
              positioning: positioningValue,
              tone_of_voice: "Measured, technical, understated.",
              messaging_pillars:
                "Analog warmth; deterministic digital precision.",
              visual_social_style:
                "Warm paper tones, crisp hairlines, monochrome studio stills.",
              claims_and_facts: "Founded in Berlin; acoustic lab opened 2024.",
              dos_and_donts:
                "Do cite lab measurements; never promise unverified latency.",
            },
            updated_at: "2026-11-28T11:00:00Z",
          });
        }

        if (url === "/api/cycle/status" && method === "GET") {
          return jsonResponse({
            running: false,
            interval_minutes: 15,
            scheduler_enabled: true,
            last_run: {
              id: "run-1",
              trigger: "manual",
              status: "completed",
              signals_fetched: 6,
              signals_new: 2,
              updates_created: 2,
              auto_applied_count: 0,
              pending_review_count: 2,
              filtered_count: 0,
              error_message: null,
              started_at: "2026-11-28T10:59:00Z",
              finished_at: "2026-11-28T10:59:04Z",
            },
            recent_runs: [],
          });
        }

        if (url.startsWith("/api/updates?status=") && method === "GET") {
          const status = new URL(url, "http://localhost").searchParams.get(
            "status",
          );
          if (status === "pending_review") return jsonResponse(pendingUpdates);
          if (status === "applied") return jsonResponse(appliedUpdates);
          if (status === "filtered") return jsonResponse(filteredUpdates);
          return jsonResponse([
            ...pendingUpdates,
            ...appliedUpdates,
            ...filteredUpdates,
          ]);
        }

        if (url === "/api/sources" && method === "GET") {
          return jsonResponse(sources);
        }

        if (url === "/api/sources" && method === "POST") {
          const created = {
            id: `src-${sources.length + 1}`,
            name: body?.name ?? "New Source",
            kind: body?.kind ?? "tavily_query",
            config: body?.config ?? {},
            enabled: body?.enabled ?? true,
            default_trusted: body?.default_trusted ?? false,
            created_at: "2026-11-28T11:30:00Z",
          };
          sources = [...sources, created];
          return jsonResponse(created, 201);
        }

        if (url === "/api/trust-rules" && method === "GET") {
          return jsonResponse(trustRules);
        }

        if (url === "/api/trust-rules" && method === "POST") {
          const created = {
            id: `rule-${trustRules.length + 1}`,
            name: body?.name ?? "New Rule",
            kind: body?.kind ?? "url_domain",
            pattern: body?.pattern ?? "",
            enabled: body?.enabled ?? true,
            created_at: "2026-11-28T11:31:00Z",
          };
          trustRules = [...trustRules, created];
          return jsonResponse(created, 201);
        }

        if (url === "/api/audit" && method === "GET") {
          return jsonResponse(auditEntries);
        }

        if (
          url.startsWith("/api/updates/") &&
          url.endsWith("/approve") &&
          method === "POST"
        ) {
          const id = url.split("/")[3];
          lastApprovePayload = body;
          const target = pendingUpdates.find((item) => item.id === id);
          if (target) {
            const nextValue =
              (body?.edited_after_value as string | undefined) ??
              (target.after_value as string);
            if (target.dimension === "positioning") {
              positioningValue = nextValue;
            }
            brandVersion += 1;
            pendingUpdates = pendingUpdates.filter((item) => item.id !== id);
            appliedUpdates = [
              { ...target, after_value: nextValue, status: "approved" },
              ...appliedUpdates,
            ];
          }
          return jsonResponse({ status: "approved" });
        }

        if (
          url.startsWith("/api/updates/") &&
          url.endsWith("/undo") &&
          method === "POST"
        ) {
          lastUndoUrl = url;
          brandVersion += 1;
          auditEntries = auditEntries.map((entry) =>
            entry.update_id === "upd-applied-0"
              ? {
                  ...entry,
                  can_undo: false,
                  update_status: "reverted",
                  action: "undone",
                }
              : entry,
          );
          return jsonResponse({ status: "reverted" });
        }

        if (url === "/api/simulator/inject" && method === "POST") {
          lastSimulatorPayload = body;
          return jsonResponse({
            signal_id: "sig-sim-1",
            deduplicated: false,
            updates: [],
          });
        }

        if (url === "/api/cycle/run" && method === "POST") {
          return jsonResponse({
            id: "run-2",
            trigger: "manual",
            status: "completed",
            signals_fetched: 3,
            signals_new: 0,
            updates_created: 0,
            auto_applied_count: 0,
            pending_review_count: pendingUpdates.length,
            filtered_count: 0,
            error_message: null,
            started_at: "2026-11-28T11:32:00Z",
            finished_at: "2026-11-28T11:32:02Z",
          });
        }

        return jsonResponse({ detail: `Unhandled ${method} ${url}` }, 404);
      }),
    );
  });

  it("renders central BrandContext metadata and version", async () => {
    render(<App />);

    expect(await screen.findByText("Klangwerk")).toBeInTheDocument();
    expect(screen.getByTitle("Central BrandContext version")).toHaveTextContent(
      "v3",
    );
    expect(
      screen.getAllByText("klangwerk.example").length,
    ).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText(/instagram:\s*@klangwerk_hq/i).length,
    ).toBeGreaterThanOrEqual(1);
  });

  it("displays conflict indicators and supports inline editing before approving", async () => {
    const user = userEvent.setup();
    render(<App />);

    expect(
      await screen.findByText(
        "Shift positioning to AI-first audio studio platform",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/conflict detected/i)).toBeInTheDocument();

    const editButtons = screen.getAllByRole("button", { name: /edit draft/i });
    await user.click(editButtons[1]);

    const editor = screen.getByLabelText(/edited proposed value/i);
    await user.clear(editor);
    await user.type(
      editor,
      "Measured, technical, and warmly inviting in studio notes.",
    );

    const card = editor.closest("article");
    expect(card).not.toBeNull();
    await user.click(
      within(card as HTMLElement).getByRole("button", { name: /^approve$/i }),
    );

    await waitFor(() => {
      expect(lastApprovePayload).toMatchObject({
        edited_after_value:
          "Measured, technical, and warmly inviting in studio notes.",
      });
    });
    await waitFor(() => {
      expect(
        screen.getByTitle("Central BrandContext version"),
      ).toHaveTextContent("v4");
    });
  });

  it("switches accessible tabs using aria-selected without aria-controls", async () => {
    const user = userEvent.setup();
    render(<App />);

    const tablist = await screen.findByRole("tablist", {
      name: /brand updating views/i,
    });
    const tabs = within(tablist).getAllByRole("tab");
    expect(tabs.length).toBeGreaterThanOrEqual(4);
    for (const tab of tabs) {
      expect(tab).not.toHaveAttribute("aria-controls");
    }

    const reviewTab = screen.getByRole("tab", { name: /review queue/i });
    const sourcesTab = screen.getByRole("tab", { name: /sources & trust/i });
    expect(reviewTab).toHaveAttribute("aria-selected", "true");
    expect(sourcesTab).toHaveAttribute("aria-selected", "false");

    await user.click(sourcesTab);
    expect(sourcesTab).toHaveAttribute("aria-selected", "true");
    expect(reviewTab).toHaveAttribute("aria-selected", "false");

    const sourcesPanel = screen.getByRole("tabpanel", {
      name: /sources & trust/i,
    });
    expect(sourcesPanel).not.toHaveAttribute("hidden");
  });

  it("supports dynamic 0..N source and trust rule creation", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(
      await screen.findByRole("tab", { name: /sources & trust/i }),
    );

    await user.type(
      screen.getByLabelText(/source name/i),
      "Instagram Brand Radar",
    );
    await user.selectOptions(
      screen.getByLabelText(/connector kind/i),
      "tavily_query",
    );
    await user.type(
      screen.getByLabelText(/query or endpoint/i),
      "site:instagram.com klangwerk",
    );
    await user.click(screen.getByRole("button", { name: /add source/i }));

    expect(
      await screen.findByText("Instagram Brand Radar"),
    ).toBeInTheDocument();

    await user.type(screen.getByLabelText(/rule name/i), "Docs Subdomain");
    await user.selectOptions(screen.getByLabelText(/rule kind/i), "url_domain");
    await user.type(
      screen.getByLabelText(/pattern/i),
      "docs.klangwerk.example",
    );
    await user.click(screen.getByRole("button", { name: /add trust rule/i }));

    expect(await screen.findByText("Docs Subdomain")).toBeInTheDocument();
  });

  it("renders accessible audit timeline region and executes 1-click undo updating brand state", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(
      await screen.findByRole("tab", { name: /audit timeline/i }),
    );

    const region = await screen.findByRole("region", {
      name: /audit timeline/i,
    });
    expect(within(region).getByRole("table")).toBeInTheDocument();
    expect(
      within(region).getByText("Add Berlin acoustic lab opening year"),
    ).toBeInTheDocument();

    await user.click(within(region).getByRole("button", { name: /^undo$/i }));

    await waitFor(() => {
      expect(lastUndoUrl).toBe("/api/updates/upd-applied-0/undo");
    });
    await waitFor(() => {
      expect(
        screen.getByTitle("Central BrandContext version"),
      ).toHaveTextContent("v4");
    });
  });

  it("opens the signal simulator as a native modal dialog via showModal()", async () => {
    const user = userEvent.setup();
    const showModalSpy = vi.spyOn(HTMLDialogElement.prototype, "showModal");

    render(<App />);

    const openBtn = await screen.findByRole("button", {
      name: /signal simulator/i,
    });
    await user.click(openBtn);

    expect(showModalSpy).toHaveBeenCalledTimes(1);
    const dialog = document.querySelector("dialog");
    expect(dialog).not.toBeNull();
    expect(dialog).toHaveAttribute("open");
    expect(dialog).toHaveAttribute("closedby", "any");
    expect(dialog).not.toHaveAttribute("role");
    expect(dialog).not.toHaveAttribute("aria-modal");

    await user.click(
      screen.getByRole("button", {
        name: /internal bot@\.\.\. strategy mail/i,
      }),
    );
    await waitFor(() => {
      expect(lastSimulatorPayload).toEqual({ preset: "ai_first_email" });
    });

    await user.click(screen.getByRole("button", { name: /close simulator/i }));
    expect(dialog).not.toHaveAttribute("open");
  });

  it("refreshes conflict_detected state and reveals Force overwrite checkbox when approve returns 409", async () => {
    const user = userEvent.setup();
    let approveAttempt = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url === "/api/brand-context") {
          return new Response(
            JSON.stringify({
              brand_id: "brand-klangwerk",
              brand_name: "Klangwerk",
              canonical_domains: ["klangwerk.example"],
              social_handles: { instagram: "@klangwerk_hq" },
              version: 4,
              dimensions: { positioning: "Live v4 positioning" },
              updated_at: "2026-11-28T11:30:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url === "/api/cycle/status") {
          return new Response(
            JSON.stringify({
              running: false,
              interval_minutes: 15,
              scheduler_enabled: true,
              last_run: null,
              recent_runs: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.startsWith("/api/updates?")) {
          const isConflict = approveAttempt > 0;
          return new Response(
            JSON.stringify([
              {
                id: "upd-race-1",
                signal_id: "sig-race-1",
                source_id: null,
                source_label: "Intranet",
                channel_hint: "web",
                author: "Ops",
                source_url: null,
                is_trusted_source: true,
                provenance_verified: true,
                matched_trust_rule: "url_prefix",
                dimension: "positioning",
                title: "Race Test Card",
                summary: "Summary",
                before_value: "Stale v1",
                after_value: "Proposed v2",
                rationale: "R",
                citations: [],
                reliability_score: 0.9,
                reliability_reason: "OK",
                risk_level: "medium",
                risk_reason: "M",
                status: "pending_review",
                base_version: 1,
                conflict_detected: isConflict,
                reviewed_by: null,
                created_at: "2026-11-28T11:30:00Z",
                applied_at: null,
                reverted_at: null,
                external_sync_ref: null,
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (
          url === "/api/sources" ||
          url === "/api/trust-rules" ||
          url === "/api/audit"
        ) {
          return new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url === "/api/updates/upd-race-1/approve" && method === "POST") {
          approveAttempt += 1;
          return new Response(
            JSON.stringify({ detail: "OCC conflict detected on positioning" }),
            { status: 409, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(JSON.stringify({ detail: "Not found" }), {
          status: 404,
        });
      }),
    );

    render(<App />);
    expect(await screen.findByText("Race Test Card")).toBeInTheDocument();
    expect(
      screen.queryByLabelText(/force overwrite live conflict/i),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^approve$/i }));

    expect(
      await screen.findByLabelText(/force overwrite live conflict/i),
    ).toBeInTheDocument();
  });
});
