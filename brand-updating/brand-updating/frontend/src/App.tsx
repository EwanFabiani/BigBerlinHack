import {
  type KeyboardEvent,
  useCallback,
  useEffect,
  useId,
  useState,
} from "react";
import {
  ApiError,
  approveUpdate,
  createSource,
  createTrustRule,
  deleteSource,
  deleteTrustRule,
  fetchAudit,
  fetchBrandContext,
  fetchCycleStatus,
  fetchSources,
  fetchTrustRules,
  fetchUpdates,
  injectSimulatorSignal,
  patchSource,
  rejectUpdate,
  runCycle,
  undoUpdate,
} from "./api/client";
import { AuditTimeline } from "./components/AuditTimeline";
import { BrandStatePreview } from "./components/BrandStatePreview";
import { CycleBar } from "./components/CycleBar";
import { ReviewQueue } from "./components/ReviewQueue";
import { SignalSimulatorDialog } from "./components/SignalSimulatorDialog";
import { SourcesAndTrustPanel } from "./components/SourcesAndTrustPanel";
import type {
  ApproveRequest,
  AuditEntry,
  BrandContextSnapshot,
  BrandUpdate,
  CycleStatus,
  InformationSource,
  InformationSourceCreate,
  InformationSourcePatch,
  IngestResponse,
  SimulatorInjectRequest,
  TrustRule,
  TrustRuleCreate,
  UpdateFilterStatus,
} from "./types/brand";

type DashboardTab = "review" | "sources" | "context" | "audit";

const TABS: Array<{ id: DashboardTab; label: string }> = [
  { id: "review", label: "Review Queue" },
  { id: "sources", label: "Sources & Trust" },
  { id: "context", label: "Brand Context" },
  { id: "audit", label: "Audit Timeline" },
];

export default function App() {
  const tabBaseId = useId();

  const [activeTab, setActiveTab] = useState<DashboardTab>("review");
  const [updateFilter, setUpdateFilter] =
    useState<UpdateFilterStatus>("pending_review");

  const [brandContext, setBrandContext] = useState<BrandContextSnapshot | null>(
    null,
  );
  const [cycleStatus, setCycleStatus] = useState<CycleStatus | null>(null);
  const [updates, setUpdates] = useState<BrandUpdate[]>([]);
  const [pendingCount, setPendingCount] = useState(0);
  const [sources, setSources] = useState<InformationSource[]>([]);
  const [trustRules, setTrustRules] = useState<TrustRule[]>([]);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>([]);

  const [loading, setLoading] = useState(true);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [runningCycle, setRunningCycle] = useState(false);
  const [busyUpdateId, setBusyUpdateId] = useState<string | null>(null);
  const [simulatorOpen, setSimulatorOpen] = useState(false);

  const loadDashboard = useCallback(async (filter: UpdateFilterStatus) => {
    try {
      const [ctx, cycle, filteredUpdates, pendingList, srcs, rules, audit] =
        await Promise.all([
          fetchBrandContext(),
          fetchCycleStatus(),
          fetchUpdates(filter),
          filter === "pending_review"
            ? Promise.resolve(null)
            : fetchUpdates("pending_review"),
          fetchSources(),
          fetchTrustRules(),
          fetchAudit(),
        ]);

      setBrandContext(ctx);
      setCycleStatus(cycle);
      setUpdates(filteredUpdates);
      setPendingCount(
        filter === "pending_review"
          ? filteredUpdates.length
          : (pendingList?.length ?? 0),
      );
      setSources(srcs);
      setTrustRules(rules);
      setAuditEntries(audit);
      setBannerError(null);
    } catch (err) {
      setBannerError(
        err instanceof Error
          ? err.message
          : "Unable to load brand updating dashboard.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDashboard(updateFilter);
  }, [loadDashboard, updateFilter]);

  const handleRunCycle = async () => {
    setRunningCycle(true);
    setBannerError(null);
    try {
      await runCycle();
      await loadDashboard(updateFilter);
    } catch (err) {
      setBannerError(
        err instanceof Error ? err.message : "Failed to run cycle.",
      );
    } finally {
      setRunningCycle(false);
    }
  };

  const handleApprove = async (id: string, payload: ApproveRequest) => {
    setBusyUpdateId(id);
    try {
      await approveUpdate(id, payload);
      await loadDashboard(updateFilter);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        await loadDashboard(updateFilter);
      }
      throw err;
    } finally {
      setBusyUpdateId(null);
    }
  };

  const handleReject = async (id: string, note: string) => {
    setBusyUpdateId(id);
    try {
      await rejectUpdate(id, note ? { note } : {});
      await loadDashboard(updateFilter);
    } finally {
      setBusyUpdateId(null);
    }
  };

  const handleCreateSource = async (payload: InformationSourceCreate) => {
    await createSource(payload);
    await loadDashboard(updateFilter);
  };

  const handlePatchSource = async (
    id: string,
    payload: InformationSourcePatch,
  ) => {
    await patchSource(id, payload);
    await loadDashboard(updateFilter);
  };

  const handleDeleteSource = async (id: string) => {
    await deleteSource(id);
    await loadDashboard(updateFilter);
  };

  const handleCreateTrustRule = async (payload: TrustRuleCreate) => {
    await createTrustRule(payload);
    await loadDashboard(updateFilter);
  };

  const handleDeleteTrustRule = async (id: string) => {
    await deleteTrustRule(id);
    await loadDashboard(updateFilter);
  };

  const handleUndo = async (updateId: string, force: boolean) => {
    await undoUpdate(updateId, { force });
    await loadDashboard(updateFilter);
  };

  const handleInjectSignal = async (
    payload: SimulatorInjectRequest,
  ): Promise<IngestResponse> => {
    const res = await injectSimulatorSignal(payload);
    await loadDashboard(updateFilter);
    return res;
  };

  const handleTabKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const currentIndex = TABS.findIndex((t) => t.id === activeTab);
    if (currentIndex === -1) return;

    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") {
      nextIndex = (currentIndex + 1) % TABS.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (currentIndex - 1 + TABS.length) % TABS.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = TABS.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      const nextTab = TABS[nextIndex];
      setActiveTab(nextTab.id);
      document.getElementById(`${tabBaseId}-${nextTab.id}`)?.focus();
    }
  };

  return (
    <div className="studio-shell">
      <CycleBar
        brandContext={brandContext}
        cycleStatus={cycleStatus}
        pendingCount={pendingCount}
        runningCycle={runningCycle}
        onRunCycle={handleRunCycle}
        onOpenSimulator={() => setSimulatorOpen(true)}
      />

      {bannerError && (
        <div className="global-alert" role="alert">
          <span>{bannerError}</span>
          <button
            type="button"
            className="btn-ghost btn-sm"
            onClick={() => void loadDashboard(updateFilter)}
          >
            Retry
          </button>
        </div>
      )}

      <main className="studio-main">
        <div
          role="tablist"
          aria-label="Brand updating views"
          className="studio-tablist"
          onKeyDown={handleTabKeyDown}
        >
          {TABS.map((tab) => {
            const tabId = `${tabBaseId}-${tab.id}`;
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={tabId}
                aria-selected={selected}
                tabIndex={selected ? 0 : -1}
                className="studio-tab"
                onClick={() => setActiveTab(tab.id)}
              >
                <span>{tab.label}</span>
                {tab.id === "review" && pendingCount > 0 && (
                  <span className="tab-count mono">{pendingCount}</span>
                )}
              </button>
            );
          })}
        </div>

        <div
          role="tabpanel"
          aria-labelledby={`${tabBaseId}-review`}
          hidden={activeTab !== "review"}
          className="studio-tabpanel"
        >
          <div className="panel-inner">
            {loading ? (
              <div className="empty-card">Loading review queue…</div>
            ) : (
              <ReviewQueue
                updates={updates}
                filter={updateFilter}
                onFilterChange={setUpdateFilter}
                brandContext={brandContext}
                busyId={busyUpdateId}
                onApprove={handleApprove}
                onReject={handleReject}
              />
            )}
          </div>
        </div>

        <div
          role="tabpanel"
          aria-labelledby={`${tabBaseId}-sources`}
          hidden={activeTab !== "sources"}
          className="studio-tabpanel"
        >
          <div className="panel-inner">
            <SourcesAndTrustPanel
              sources={sources}
              trustRules={trustRules}
              onCreateSource={handleCreateSource}
              onPatchSource={handlePatchSource}
              onDeleteSource={handleDeleteSource}
              onCreateTrustRule={handleCreateTrustRule}
              onDeleteTrustRule={handleDeleteTrustRule}
            />
          </div>
        </div>

        <div
          role="tabpanel"
          aria-labelledby={`${tabBaseId}-context`}
          hidden={activeTab !== "context"}
          tabIndex={activeTab === "context" ? 0 : undefined}
          className="studio-tabpanel"
        >
          <div className="panel-inner">
            <BrandStatePreview brandContext={brandContext} />
          </div>
        </div>

        <div
          role="tabpanel"
          aria-labelledby={`${tabBaseId}-audit`}
          hidden={activeTab !== "audit"}
          className="studio-tabpanel"
        >
          <div className="panel-inner">
            <AuditTimeline entries={auditEntries} onUndo={handleUndo} />
          </div>
        </div>
      </main>

      <SignalSimulatorDialog
        open={simulatorOpen}
        onClose={() => setSimulatorOpen(false)}
        onInject={handleInjectSignal}
      />
    </div>
  );
}
