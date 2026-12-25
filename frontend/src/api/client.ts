import { useAuthStore } from '../store/authStore'
import type {
  AuditLogEntry,
  AuthUser,
  CatalogSku,
  CertificateRecord,
  CommercialParams,
  CompanyProfile,
  CreateJobRequest,
  DiscoverRequest,
  DiscoverResponse,
  GoldenBenchmarkResponse,
  JobHistoryItem,
  JobStatusResponse,
  MtoEstimateResponse,
  PqrReport,
  PreBidQuery,
  Quote,
  RejectedTenderItem,
  ResumeRequest,
  ReverseAuctionResponse,
  SchedulerStatus,
  SkuMatch,
  SystemStatus,
  TenderInboxItem,
} from './types'

const RAW_ORIGIN = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim()
const BASE = RAW_ORIGIN ? `${RAW_ORIGIN.replace(/\/$/, '')}/api` : '/api'

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const token = useAuthStore.getState().token
  return token ? { ...extra, Authorization: `Bearer ${token}` } : extra
}

function tokenQuery(): string {
  const token = useAuthStore.getState().token
  return token ? `?token=${encodeURIComponent(token)}` : ''
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (res.status === 401) {
    useAuthStore.getState().logout()
  }
  if (!res.ok) {
    const errText = await res.text()
    try {
      const parsed = JSON.parse(errText)
      throw new Error(parsed.detail || `${res.status}: ${errText}`)
    } catch (e) {
      if (e instanceof Error && !e.message.startsWith('Unexpected')) throw e
      throw new Error(`${res.status}: ${errText}`)
    }
  }
  return res.json()
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  })
  return handleResponse<T>(res)
}

async function put<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'PUT',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(body),
  })
  return handleResponse<T>(res)
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { headers: authHeaders() })
  return handleResponse<T>(res)
}

async function del<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { method: 'DELETE', headers: authHeaders() })
  return handleResponse<T>(res)
}

export const api = {
  health: () => get<{ status: string; version: string; db_backend: string; event_bus: string }>('/health'),

  // Auth & RBAC
  login: (email: string, password: string) =>
    post<{ access_token: string; token_type: string; user: AuthUser }>('/auth/login', { email, password }),
  me: () => get<{ user: AuthUser }>('/auth/me'),
  getUsers: () => get<{ items: Array<{ user_id: string; email: string; full_name: string; role: string }>; current_role: string }>('/auth/users'),
  getAuditLogs: (limit = 60, action?: string) =>
    get<{ items: AuditLogEntry[] }>(action ? `/audit-logs?limit=${limit}&action=${encodeURIComponent(action)}` : `/audit-logs?limit=${limit}`),
  getSystemStatus: () => get<SystemStatus>('/system/status'),

  // Company Profile & Certificate Vault
  getCompanyProfile: () => get<{ profile: CompanyProfile }>('/company/profile'),
  updateCompanyProfile: (updates: Partial<CompanyProfile>) =>
    put<{ profile: CompanyProfile }>('/company/profile', updates),
  getCertificates: () => get<{ items: CertificateRecord[] }>('/company/certificates'),
  saveCertificate: (cert: Partial<CertificateRecord>) =>
    post<{ certificate: CertificateRecord }>('/company/certificates', cert),
  uploadCertificatePdf: async (certId: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch(`${BASE}/company/certificates/${certId}/upload`, {
      method: 'POST',
      headers: authHeaders(),
      body: fd,
    })
    return handleResponse<{ certificate: CertificateRecord }>(res)
  },
  deleteCertificate: (certId: string) => del<{ deleted: boolean }>(`/company/certificates/${certId}`),
  evaluatePqr: (rfp_data: Record<string, unknown>) =>
    post<{ pqr_report: PqrReport }>('/company/evaluate-pqr', { rfp_data }),

  // Scheduler & Vendor Email-Alert Ingestion
  getSchedulerStatus: () => get<SchedulerStatus>('/scheduler/status'),
  updateSchedulerConfig: (body: { enabled?: boolean; interval_minutes?: number; portals?: string[] }) =>
    post<SchedulerStatus>('/scheduler/config', body),
  triggerScheduler: (portals?: string[]) =>
    post<{ run_id: string; status: string; tenders_found: number; corrigenda_detected: number; items: TenderInboxItem[] }>(
      '/scheduler/trigger',
      { portals },
    ),
  ingestEmailAlert: (body: { subject: string; body: string; sender: string }) =>
    post<{ tender: TenderInboxItem & { corrigendum_detected?: boolean }; items: TenderInboxItem[] }>(
      '/tenders/email-ingest',
      body,
    ),
  pollImap: () =>
    post<{ status: string; ingested_count: number; corrigenda_detected: number; message?: string; items: TenderInboxItem[] }>(
      '/tenders/poll-imap',
      {},
    ),

  // Catalog, Inbox & Pipeline Jobs
  getCatalog: () => get<{ items: CatalogSku[] }>('/catalog'),
  getTenderInbox: (portal?: string, activeOnly = true) => {
    const qs = new URLSearchParams()
    if (portal) qs.set('portal', portal)
    qs.set('active_only', String(activeOnly))
    return get<{ items: TenderInboxItem[] }>(`/tenders?${qs.toString()}`)
  },

  // Verification & Golden Benchmark
  getGoldenBenchmark: () => get<GoldenBenchmarkResponse>('/verification/benchmark'),
  runGoldenBenchmark: () => post<GoldenBenchmarkResponse>('/verification/benchmark', {}),
  getRejectedTenders: (limit = 30) => get<{ items: RejectedTenderItem[] }>(`/verification/rejected-tenders?limit=${limit}`),
  reverifyTenderLifecycles: () =>
    post<{ newly_archived: number; active_count: number; archived_count: number; items: TenderInboxItem[] }>(
      '/verification/reverify-tenders',
      {},
    ),
  refreshTenderInbox: (portals?: string[]) =>
    post<{ harvested_count: number; corrigenda_detected: number; items: TenderInboxItem[] }>('/tenders/refresh', portals ?? null),
  listJobs: () => get<{ items: JobHistoryItem[] }>('/jobs'),

  discover: (body: DiscoverRequest) => post<DiscoverResponse>('/discover', body),

  uploadRfp: async (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch(`${BASE}/upload-rfp`, {
      method: 'POST',
      headers: authHeaders(),
      body: fd,
    })
    return handleResponse<{ file_id: string; filename: string }>(res)
  },

  createJob: (body: CreateJobRequest) => post<JobStatusResponse>('/jobs', body),
  getJob: (jobId: string) => get<JobStatusResponse>(`/jobs/${jobId}`),
  resumeJob: (jobId: string, body: ResumeRequest) => post<JobStatusResponse>(`/jobs/${jobId}/resume`, body),
  repriceJob: (jobId: string, body: Partial<CommercialParams>) =>
    post<{ final_quote: Quote; draft_response: string }>(`/jobs/${jobId}/reprice`, body),

  getResult: (jobId: string) =>
    get<{
      job_id: string
      draft_response: string
      final_quote: Quote
      selected_sku: SkuMatch[]
      pqr_report: PqrReport
      rfp_data: Record<string, unknown>
    }>(`/jobs/${jobId}/result`),

  cancelJob: (jobId: string) => del<{ cancelled: boolean }>(`/jobs/${jobId}`),

  streamUrl: (jobId: string) => `${BASE}/jobs/${jobId}/stream${tokenQuery()}`,
  exportXlsxUrl: (jobId: string) => `${BASE}/jobs/${jobId}/export/xlsx${tokenQuery()}`,
  exportDocxUrl: (jobId: string) => `${BASE}/jobs/${jobId}/export/docx${tokenQuery()}`,
  exportSubmissionZipUrl: (jobId: string) => `${BASE}/jobs/${jobId}/export/submission-zip${tokenQuery()}`,
  exportPreBidQueriesUrl: (jobId: string) => `${BASE}/jobs/${jobId}/export/prebid-queries${tokenQuery()}`,

  // Enterprise v3.5 Bid-Desk Tools (Pre-Bid Queries, MTO Coster, RA Floor, BOQ Template Filler)
  getPreBidQueries: (jobId: string) =>
    get<{ job_id: string; count: number; items: PreBidQuery[] }>(`/jobs/${jobId}/prebid-queries`),
  estimateMtoCable: (body: {
    description: string
    copper_inr_per_kg?: number
    aluminium_inr_per_kg?: number
    length_m?: number
    margin_pct?: number
  }) => post<MtoEstimateResponse>('/mto/estimate', body),
  simulateReverseAuction: (
    jobId: string,
    body: {
      min_margin_pct?: number
      competitor_l1_incl_gst?: number | null
      decrement_pct?: number
      rounds?: number
    },
  ) => post<ReverseAuctionResponse>(`/jobs/${jobId}/ra-simulate`, body),
  fillBoqTemplate: async (jobId: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch(`${BASE}/jobs/${jobId}/fill-boq-template`, {
      method: 'POST',
      headers: authHeaders(),
      body: fd,
    })
    if (res.status === 401) {
      useAuthStore.getState().logout()
    }
    if (!res.ok) {
      const txt = await res.text()
      throw new Error(txt || `HTTP ${res.status}`)
    }
    const blob = await res.blob()
    return {
      blob,
      filename: `Filled_${file.name}`,
      rowsFilled: Number(res.headers.get('X-BOQ-Rows-Filled') ?? 0),
      unmatchedRows: Number(res.headers.get('X-BOQ-Unmatched-Rows') ?? 0),
      formulasPreserved: Number(res.headers.get('X-BOQ-Formulas-Preserved') ?? 0),
    }
  },
}
