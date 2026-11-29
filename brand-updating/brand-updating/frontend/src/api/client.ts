import type {
  ApproveRequest,
  AuditEntry,
  BrandContextSnapshot,
  BrandUpdate,
  CycleRun,
  CycleStatus,
  InformationSource,
  InformationSourceCreate,
  InformationSourcePatch,
  IngestResponse,
  RejectRequest,
  SimulatorInjectRequest,
  TrustRule,
  TrustRuleCreate,
  UndoRequest,
  UpdateFilterStatus,
} from "../types/brand";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const data = (await response.json()) as { detail?: unknown };
      if (typeof data.detail === "string" && data.detail.trim().length > 0) {
        detail = data.detail;
      }
    } catch {
      // Non-JSON error body; keep status-based message.
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function fetchBrandContext(): Promise<BrandContextSnapshot> {
  return requestJson<BrandContextSnapshot>("/api/brand-context");
}

export function fetchSources(): Promise<InformationSource[]> {
  return requestJson<InformationSource[]>("/api/sources");
}

export function createSource(
  payload: InformationSourceCreate,
): Promise<InformationSource> {
  return requestJson<InformationSource>("/api/sources", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function patchSource(
  id: string,
  payload: InformationSourcePatch,
): Promise<InformationSource> {
  return requestJson<InformationSource>(
    `/api/sources/${encodeURIComponent(id)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export function deleteSource(id: string): Promise<void> {
  return requestJson<void>(`/api/sources/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function fetchTrustRules(): Promise<TrustRule[]> {
  return requestJson<TrustRule[]>("/api/trust-rules");
}

export function createTrustRule(payload: TrustRuleCreate): Promise<TrustRule> {
  return requestJson<TrustRule>("/api/trust-rules", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteTrustRule(id: string): Promise<void> {
  return requestJson<void>(`/api/trust-rules/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function fetchCycleStatus(): Promise<CycleStatus> {
  return requestJson<CycleStatus>("/api/cycle/status");
}

export function runCycle(sourceIds?: string[]): Promise<CycleRun> {
  return requestJson<CycleRun>("/api/cycle/run", {
    method: "POST",
    body: JSON.stringify(sourceIds ? { source_ids: sourceIds } : {}),
  });
}

export function injectSimulatorSignal(
  payload: SimulatorInjectRequest,
): Promise<IngestResponse> {
  return requestJson<IngestResponse>("/api/simulator/inject", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchUpdates(
  status: UpdateFilterStatus = "pending_review",
): Promise<BrandUpdate[]> {
  return requestJson<BrandUpdate[]>(
    `/api/updates?status=${encodeURIComponent(status)}`,
  );
}

export function approveUpdate(
  id: string,
  payload: ApproveRequest = {},
): Promise<unknown> {
  return requestJson<unknown>(
    `/api/updates/${encodeURIComponent(id)}/approve`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function rejectUpdate(
  id: string,
  payload: RejectRequest = {},
): Promise<unknown> {
  return requestJson<unknown>(`/api/updates/${encodeURIComponent(id)}/reject`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function undoUpdate(
  id: string,
  payload: UndoRequest = {},
): Promise<unknown> {
  return requestJson<unknown>(`/api/updates/${encodeURIComponent(id)}/undo`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchAudit(): Promise<AuditEntry[]> {
  return requestJson<AuditEntry[]>("/api/audit");
}
