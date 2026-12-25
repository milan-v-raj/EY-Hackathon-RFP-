import { useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import { useJobStore } from '../../store/jobStore'
import type {
  AcquisitionMode,
  BoqVerification,
  ExcludedBoqRow,
  JobHistoryItem,
  TenderInboxItem,
} from '../../api/types'

const PORTALS = [
  { id: 'rites', label: 'RITES Limited' },
  { id: 'ireps', label: 'IREPS (Railways)' },
  { id: 'ntpc',  label: 'NTPC / Utilities' },
  { id: 'bhel',  label: 'BHEL eProcure' },
  { id: 'gem',   label: 'GeM Portal' },
  { id: 'cppp',  label: 'CPPP (NIC)' },
]

interface BoqPreviewItem {
  line_no?: string
  description: string
  quantity: number | null
  unit?: string
  citation?: string
  grounding_score?: number
  verbatim_verified?: boolean
  pass_agreement?: string
}

function RfpSummaryCard({
  rfpData,
  onBidCandidate,
}: {
  rfpData: Record<string, unknown>
  onBidCandidate: (tenderId?: string | null, url?: string) => void
}) {
  const candidates = useJobStore((s) => s.candidates)
  const [expandedIdx, setExpandedIdx] = useState<number | null>(null)
  const [showExcluded, setShowExcluded] = useState(false)
  const boqItems = (rfpData.boq_items as BoqPreviewItem[] | undefined) ?? []
  const boqVerification = (rfpData.boq_verification as BoqVerification | undefined) ?? null
  const excludedRows = (rfpData.excluded_rows as ExcludedBoqRow[] | undefined) ?? []
  const pqrSummary = (rfpData.pqr_summary as string | undefined) || ''
  const corrigendum = (rfpData.corrigendum_notes as string | undefined) || ''
  const ocrWarning = (rfpData.ocr_warning as string | undefined) || ''
  const llmWarning = (rfpData.llm_warning as string | undefined) || ''
  const rawText = (rfpData.raw_text as string | undefined) || ''

  return (
    <div style={{ background: '#0f172a', border: '1px solid #6366f155', borderRadius: 10, padding: 16, marginTop: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ color: '#818cf8', fontWeight: 700, fontSize: 14 }}>
            Extracted Tender Intelligence
          </span>
          {typeof rfpData.page_count === 'number' && (
            <span style={{ fontSize: 11, background: '#1e293b', color: '#94a3b8', padding: '2px 8px', borderRadius: 4 }}>
              {rfpData.page_count} page(s) scanned
            </span>
          )}
        </div>
        {typeof rfpData.tender_ref_no === 'string' && rfpData.tender_ref_no && (
          <span style={{ fontFamily: 'monospace', fontSize: 12, color: '#a5b4fc' }}>
            Ref: {rfpData.tender_ref_no}
          </span>
        )}
      </div>

      {corrigendum && (
        <div style={{ background: '#422006', border: '1px solid #f59e0b88', borderRadius: 6, padding: '8px 12px', marginBottom: 12, fontSize: 12, color: '#fde68a' }}>
          <strong>Corrigendum Override Applied:</strong> {corrigendum.slice(0, 260)}
        </div>
      )}

      {llmWarning && (
        <div style={{ background: '#450a0a', border: '1px solid #ef444488', borderRadius: 6, padding: '8px 12px', marginBottom: 12, fontSize: 12, color: '#fca5a5' }}>
          <strong>API Key Notice:</strong> {llmWarning}
        </div>
      )}

      {ocrWarning && (
        <div style={{ background: '#451a03', border: '1px solid #d9770688', borderRadius: 6, padding: '8px 12px', marginBottom: 12, fontSize: 12, color: '#fed7aa' }}>
          <strong>Scanned PDF Notice:</strong> {ocrWarning}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10, marginBottom: 12 }}>
        <InfoRow label="Tender Title" value={rfpData.title as string} />
        <InfoRow label="Issuing Authority" value={rfpData.authority as string} />
        <InfoRow label="Submission Deadline" value={rfpData.deadline as string} />
        <InfoRow label="Source Packet" value={rfpData.source_url as string} />
      </div>

      {pqrSummary && (
        <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 6, padding: '8px 12px', marginBottom: 12 }}>
          <span style={{ fontSize: 11, color: '#94a3b8', fontWeight: 600, display: 'block', marginBottom: 2 }}>
            Pre-Qualification / Eligibility (PQR):
          </span>
          <span style={{ fontSize: 12, color: '#e2e8f0' }}>{pqrSummary}</span>
        </div>
      )}

      {boqVerification && (
        <div style={{
          background: boqVerification.verdict === 'VERIFIED' ? '#052e16' : boqVerification.verdict === 'WARNINGS_DETECTED' ? '#422006' : '#450a0a',
          border: `1px solid ${boqVerification.verdict === 'VERIFIED' ? '#22c55e66' : boqVerification.verdict === 'WARNINGS_DETECTED' ? '#f59e0b66' : '#ef444466'}`,
          borderRadius: 8,
          padding: '10px 12px',
          marginBottom: 12,
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
            <span style={{
              fontSize: 12,
              fontWeight: 700,
              color: boqVerification.verdict === 'VERIFIED' ? '#4ade80' : boqVerification.verdict === 'WARNINGS_DETECTED' ? '#fde68a' : '#fca5a5',
            }}>
              BOQ Completeness & Grounding Certificate: {boqVerification.verdict}
            </span>
            <span style={{ fontSize: 11, fontFamily: 'monospace', color: '#cbd5e1' }}>
              Coverage: {boqVerification.pages_read}/{boqVerification.pages_total} pages • {boqVerification.tables_parsed} table(s)
            </span>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 11 }}>
            <span style={{ background: '#0f172a', border: '1px solid #334155', color: '#cbd5e1', borderRadius: 4, padding: '2px 7px' }}>
              Sequence: <strong>{boqVerification.sequence_status}</strong>
              {boqVerification.missing_line_numbers.length > 0 ? ` (missing ${boqVerification.missing_line_numbers.join(', ')})` : ''}
            </span>
            <span style={{ background: '#0f172a', border: '1px solid #334155', color: '#cbd5e1', borderRadius: 4, padding: '2px 7px' }}>
              Checksum: <strong>{boqVerification.checksum_status}</strong>
              {boqVerification.stated_total_m != null
                ? ` (${boqVerification.extracted_total_m.toLocaleString()} / ${boqVerification.stated_total_m.toLocaleString()} m)`
                : ` (${boqVerification.extracted_total_m.toLocaleString()} m extracted)`}
            </span>
            <span style={{ background: '#0f172a', border: '1px solid #334155', color: '#cbd5e1', borderRadius: 4, padding: '2px 7px' }}>
              Ungrounded Items: <strong>{boqVerification.ungrounded_items_count}</strong>
            </span>
            <span style={{ background: '#0f172a', border: '1px solid #334155', color: '#cbd5e1', borderRadius: 4, padding: '2px 7px' }}>
              Excluded Non-Cable Rows: <strong>{excludedRows.length || boqVerification.excluded_rows_count}</strong>
            </span>
          </div>
          {boqVerification.warnings.length > 0 && (
            <div style={{ marginTop: 6, fontSize: 11.5, color: '#fde68a' }}>
              {boqVerification.warnings.map((w, wi) => (
                <div key={wi}>• {w}</div>
              ))}
            </div>
          )}
        </div>
      )}

      {boqItems.length > 0 ? (
        <div style={{ marginBottom: 12 }}>
          <p style={{ fontSize: 12, color: '#94a3b8', fontWeight: 600, marginBottom: 6 }}>
            Structured BOQ Schedule ({boqItems.length} Cable Line Items):
          </p>
          <div style={{ overflowX: 'auto', background: '#1e293b', borderRadius: 6, border: '1px solid #334155' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                  <th style={{ padding: '6px 10px' }}>Line</th>
                  <th style={{ padding: '6px 10px' }}>Specification</th>
                  <th style={{ padding: '6px 10px', textAlign: 'right' }}>Quantity</th>
                  <th style={{ padding: '6px 10px' }}>Grounding Proof</th>
                  <th style={{ padding: '6px 10px' }}>Citation</th>
                </tr>
              </thead>
              <tbody>
                {boqItems.map((it, idx) => (
                  <tr key={idx} style={{ borderBottom: '1px solid #0f172a' }}>
                    <td style={{ padding: '6px 10px', color: '#a5b4fc', fontFamily: 'monospace' }}>
                      {it.line_no ?? idx + 1}
                    </td>
                    <td style={{ padding: '6px 10px', color: '#e2e8f0' }}>{it.description}</td>
                    <td style={{ padding: '6px 10px', color: '#cbd5e1', textAlign: 'right', whiteSpace: 'nowrap' }}>
                      {it.quantity != null ? `${it.quantity.toLocaleString()} ${it.unit ?? 'm'}` : 'Rate Contract'}
                    </td>
                    <td style={{ padding: '6px 10px', whiteSpace: 'nowrap' }}>
                      {typeof it.grounding_score === 'number' ? (
                        <span style={{
                          fontSize: 10.5,
                          fontFamily: 'monospace',
                          padding: '2px 6px',
                          borderRadius: 4,
                          background: it.verbatim_verified ? '#052e16' : '#450a0a',
                          color: it.verbatim_verified ? '#4ade80' : '#fca5a5',
                        }}>
                          {it.grounding_score}% {it.pass_agreement === 'DUAL_PASS_VERIFIED' ? '• DUAL' : '• VERBATIM'}
                        </span>
                      ) : (
                        <span style={{ fontSize: 11, color: '#64748b' }}>—</span>
                      )}
                    </td>
                    <td style={{ padding: '6px 10px', color: '#94a3b8', fontSize: 11, whiteSpace: 'nowrap' }}>
                      {it.citation ?? 'BOQ'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        rawText && (
          <div style={{ background: '#1e293b', borderRadius: 6, padding: '10px 12px', marginBottom: 12 }}>
            <p style={{ fontSize: 12, color: '#cbd5e1', margin: 0, whiteSpace: 'pre-wrap', lineHeight: 1.5 }}>
              {rawText.slice(0, 900)}
            </p>
          </div>
        )
      )}

      {excludedRows.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <button
            type="button"
            onClick={() => setShowExcluded((v) => !v)}
            style={{
              background: '#1e293b',
              border: '1px solid #334155',
              color: '#cbd5e1',
              borderRadius: 6,
              padding: '6px 12px',
              fontSize: 11.5,
              cursor: 'pointer',
              fontWeight: 600,
            }}
          >
            {showExcluded ? 'Hide ▲' : 'Inspect ▼'} Excluded Non-Cable Table Rows ({excludedRows.length})
          </button>
          {showExcluded && (
            <div style={{ marginTop: 8, overflowX: 'auto', background: '#1e293b', borderRadius: 6, border: '1px solid #334155', maxHeight: 220, overflowY: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                    <th style={{ padding: '5px 8px' }}>Row</th>
                    <th style={{ padding: '5px 8px' }}>Excluded Table Row Text</th>
                    <th style={{ padding: '5px 8px' }}>Exclusion Reason</th>
                    <th style={{ padding: '5px 8px' }}>Source</th>
                  </tr>
                </thead>
                <tbody>
                  {excludedRows.map((er, ei) => (
                    <tr key={ei} style={{ borderBottom: '1px solid #0f172a' }}>
                      <td style={{ padding: '5px 8px', fontFamily: 'monospace', color: '#94a3b8' }}>{er.line_no}</td>
                      <td style={{ padding: '5px 8px', color: '#cbd5e1' }}>{er.description}</td>
                      <td style={{ padding: '5px 8px', color: '#fbbf24' }}>{er.reason}</td>
                      <td style={{ padding: '5px 8px', color: '#64748b', whiteSpace: 'nowrap' }}>{er.citation}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {candidates.length > 0 && (
        <div>
          <p style={{ fontSize: 12, color: '#94a3b8', fontWeight: 600, marginBottom: 6 }}>
            Discovered Portal Candidates ({candidates.length}):
          </p>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {candidates.map((c, i) => (
              <div key={i} style={{ border: `1px solid ${c.is_best ? '#6366f188' : '#334155'}`, borderRadius: 6, overflow: 'hidden' }}>
                <div
                  onClick={() => setExpandedIdx(expandedIdx === i ? null : i)}
                  style={{
                    background: c.is_best ? '#1e3a5f' : '#1e293b',
                    padding: '8px 12px',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                  }}
                >
                  {c.is_best && (
                    <span style={{ fontSize: 10, background: '#6366f1', color: '#fff', borderRadius: 3, padding: '1px 6px' }}>
                      ACTIVE
                    </span>
                  )}
                  <span style={{ fontSize: 10, background: '#334155', color: '#cbd5e1', borderRadius: 3, padding: '1px 6px' }}>
                    {(c.portal || 'WEB').toUpperCase()}
                  </span>
                  <span style={{ fontSize: 13, color: '#f1f5f9', fontWeight: c.is_best ? 600 : 400, flex: 1 }}>
                    {c.title}
                  </span>
                  <span style={{ fontSize: 11, color: '#94a3b8' }}>Score {c.score}</span>
                </div>
                {expandedIdx === i && (
                  <div style={{ background: '#0f172a', padding: '10px 12px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <span style={{ fontSize: 12, color: '#94a3b8', flex: 1 }}>
                      {c.description || c.authority || c.url}
                    </span>
                    <div style={{ display: 'flex', gap: 8 }}>
                      {!c.url.startsWith('Local ') && (
                        <a
                          href={c.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{ fontSize: 12, color: '#818cf8', textDecoration: 'none', padding: '5px 10px', border: '1px solid #6366f155', borderRadius: 4 }}
                        >
                          Portal Link ↗
                        </a>
                      )}
                      <button
                        onClick={() => onBidCandidate(c.tender_id, c.url)}
                        style={{ ...btn, background: '#4f46e5', color: '#fff', padding: '5px 12px', fontSize: 12 }}
                      >
                        Run Bid on This Tender
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function InfoRow({ label, value }: { label: string; value?: string }) {
  if (!value) return null
  return (
    <div>
      <p style={{ fontSize: 11, color: '#64748b', margin: '0 0 2px' }}>{label}</p>
      <p style={{ fontSize: 13, color: '#e2e8f0', fontWeight: 500, margin: 0 }}>{value}</p>
    </div>
  )
}

export function DiscoveryPanel() {
  const [mode, setMode] = useState<AcquisitionMode>('inbox')
  const [url, setUrl] = useState('')
  const [portals, setPortals] = useState(['rites', 'ireps', 'ntpc', 'gem'])
  const [inboxItems, setInboxItems] = useState<TenderInboxItem[]>([])
  const [activeOnly, setActiveOnly] = useState(true)
  const [selectedTenderId, setSelectedTenderId] = useState<string>('')
  const [recentJobs, setRecentJobs] = useState<JobHistoryItem[]>([])
  const [loading, setLoading] = useState(false)
  const [refreshingInbox, setRefreshingInbox] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string>('')
  const fileRef = useRef<HTMLInputElement>(null)

  const { rfpData, setJobState, setJobId, reset } = useJobStore()

  useEffect(() => {
    api.getTenderInbox(undefined, activeOnly).then((res) => {
      setInboxItems(res.items)
      if (res.items.length > 0) {
        setSelectedTenderId((prev) => (res.items.some((x) => x.tender_id === prev) ? prev : res.items[0].tender_id))
      }
    }).catch(() => {})
  }, [activeOnly])

  useEffect(() => {
    api.listJobs().then((res) => setRecentJobs(res.items.slice(0, 5))).catch(() => {})
  }, [])

  const togglePortal = (id: string) =>
    setPortals((prev) => (prev.includes(id) ? prev.filter((p) => p !== id) : [...prev, id]))

  const handleRefreshInbox = async () => {
    setRefreshingInbox(true)
    setErrorMsg('')
    try {
      const res = await api.refreshTenderInbox(portals)
      setInboxItems(res.items)
      if (res.items.length > 0 && !selectedTenderId) {
        setSelectedTenderId(res.items[0].tender_id)
      }
    } catch (e) {
      setErrorMsg(String(e instanceof Error ? e.message : e))
    } finally {
      setRefreshingInbox(false)
    }
  }

  const handleLoadSavedJob = async (savedJobId: string) => {
    setErrorMsg('')
    try {
      const job = await api.getJob(savedJobId)
      setJobId(job.job_id)
      if (job.status === 'complete') {
        const res = await api.getResult(savedJobId)
        setJobState({
          status: 'complete',
          progressPct: 100,
          rfpData: res.rfp_data,
          pqrReport: res.pqr_report ?? null,
          selectedSku: res.selected_sku,
          finalQuote: res.final_quote,
          draftResponse: res.draft_response,
        })
      } else {
        const lowConf = (job.selected_sku ?? []).filter((s) => (s.confidence ?? 0) < 75)
        setJobState({
          status: job.status,
          progressPct: job.progress_pct,
          currentNode: job.current_node,
          selectedSku: job.selected_sku ?? [],
          finalQuote: job.final_quote,
          draftResponse: job.draft_response ?? '',
          lowConfidenceItems: lowConf,
          error: job.error,
        })
      }
    } catch (e) {
      setErrorMsg(String(e instanceof Error ? e.message : e))
    }
  }

  const launchDiscoveryAndJob = async (discoverBody: Parameters<typeof api.discover>[0]) => {
    setLoading(true)
    setErrorMsg('')
    reset()
    try {
      const { rfp_data, candidates: found, pqr_report, error: discoverError } = await api.discover(discoverBody)
      if (discoverError) throw new Error(discoverError)

      setJobState({ rfpData: rfp_data, pqrReport: pqr_report ?? null, candidates: found ?? [] })
      const job = await api.createJob({ rfp_data, mode: discoverBody.mode })
      setJobId(job.job_id)
      setJobState({ status: 'running', progressPct: 10 })
      api.listJobs().then((res) => setRecentJobs(res.items.slice(0, 5))).catch(() => {})
    } catch (e) {
      setErrorMsg(String(e instanceof Error ? e.message : e))
    } finally {
      setLoading(false)
    }
  }

  const handleStart = async () => {
    if (mode === 'pdf') {
      const file = fileRef.current?.files?.[0]
      if (!file) {
        setErrorMsg('Please select a PDF, Excel BOQ (.xlsx), Word (.docx), or Tender Bundle (.zip)')
        return
      }
      setLoading(true)
      setErrorMsg('')
      try {
        const { file_id } = await api.uploadRfp(file)
        await launchDiscoveryAndJob({ mode: 'pdf', file_id })
      } catch (e) {
        setErrorMsg(String(e instanceof Error ? e.message : e))
        setLoading(false)
      }
      return
    }

    if (mode === 'web_scrape') {
      if (!url.trim()) {
        setErrorMsg('Please enter a tender URL or direct NIT PDF link')
        return
      }
      await launchDiscoveryAndJob({ mode: 'web_scrape', url: url.trim() })
      return
    }

    if (mode === 'inbox') {
      if (!selectedTenderId) {
        setErrorMsg('Select a tender from the Live Tender Inbox first')
        return
      }
      await launchDiscoveryAndJob({ mode: 'inbox', tender_id: selectedTenderId })
      return
    }

    if (mode === 'autonomous') {
      await launchDiscoveryAndJob({ mode: 'autonomous', portals })
      return
    }

    await launchDiscoveryAndJob({ mode: 'simulation' })
  }

  return (
    <div style={card}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
        <h2 style={heading}>1. Tender Acquisition & Packet Ingestion</h2>
        {recentJobs.length > 0 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 11, color: '#64748b' }}>Recent Bids:</span>
            {recentJobs.slice(0, 3).map((j) => (
              <button
                key={j.job_id}
                onClick={() => handleLoadSavedJob(j.job_id)}
                title={`${j.title} (${j.status})`}
                style={{
                  border: '1px solid #334155', background: '#0f172a', color: '#cbd5e1',
                  borderRadius: 4, padding: '3px 8px', fontSize: 11, cursor: 'pointer',
                }}
              >
                {j.title.slice(0, 22)}… ({j.status})
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Mode tabs */}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 16 }}>
        {(
          [
            ['inbox', 'Live Tender Inbox'],
            ['pdf', 'Upload Packet (.PDF / .XLSX / .ZIP)'],
            ['autonomous', 'Scan Govt Portals'],
            ['web_scrape', 'Extract from URL'],
            ['simulation', 'Demo Fixture'],
          ] as [AcquisitionMode, string][]
        ).map(([m, labelText]) => (
          <button
            key={m}
            onClick={() => setMode(m)}
            style={{
              ...btn,
              background: mode === m ? '#4f46e5' : '#0f172a',
              color: mode === m ? '#fff' : '#94a3b8',
              border: `1px solid ${mode === m ? '#6366f1' : '#334155'}`,
            }}
          >
            {labelText}
          </button>
        ))}
      </div>

      {/* Live Tender Inbox */}
      {mode === 'inbox' && (
        <div style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <span style={{ fontSize: 12, color: '#94a3b8' }}>
                Pre-harvested & verified PSU / Utility cable tenders ({inboxItems.length} shown):
              </span>
              <label style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 11.5, color: '#cbd5e1', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={activeOnly}
                  onChange={(e) => setActiveOnly(e.target.checked)}
                />
                Active Tenders Only (hide expired)
              </label>
            </div>
            <button
              onClick={handleRefreshInbox}
              disabled={refreshingInbox}
              style={{ ...btn, background: '#0f172a', border: '1px solid #475569', color: '#cbd5e1', padding: '5px 12px', fontSize: 12 }}
            >
              {refreshingInbox ? 'Harvesting Portals...' : '↻ Harvest Live Portals Now'}
            </button>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 260, overflowY: 'auto' }}>
            {inboxItems.map((t) => {
              const active = selectedTenderId === t.tender_id
              return (
                <div
                  key={t.tender_id}
                  onClick={() => setSelectedTenderId(t.tender_id)}
                  style={{
                    background: active ? '#1e293b' : '#0f172a',
                    border: `1px solid ${active ? '#6366f1' : '#334155'}`,
                    borderRadius: 8,
                    padding: '10px 14px',
                    cursor: 'pointer',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                    <span style={{ fontSize: 10, fontWeight: 700, background: '#312e81', color: '#c7d2fe', padding: '2px 6px', borderRadius: 4 }}>
                      {(t.portal || 'PSU').toUpperCase()}
                    </span>
                    {t.local_file_path && (
                      <span style={{ fontSize: 10, background: '#064e3b', color: '#6ee7b7', padding: '2px 6px', borderRadius: 4 }}>
                        NIT PACKET READY
                      </span>
                    )}
                    {t.source_type === 'EMAIL_ALERT' && (
                      <span style={{ fontSize: 10, background: '#1e3a5f', color: '#93c5fd', padding: '2px 6px', borderRadius: 4 }}>
                        EMAIL ALERT
                      </span>
                    )}
                    {t.corrigendum_note && (
                      <span style={{ fontSize: 10, background: '#451a03', color: '#fbbf24', padding: '2px 6px', borderRadius: 4 }}>
                        CORRIGENDUM
                      </span>
                    )}
                    {t.lifecycle_status === 'EXPIRED_ARCHIVED' && (
                      <span style={{ fontSize: 10, background: '#450a0a', color: '#fca5a5', padding: '2px 6px', borderRadius: 4 }}>
                        EXPIRED ARCHIVED
                      </span>
                    )}
                    <span style={{ fontSize: 11, color: '#94a3b8', marginLeft: 'auto' }}>
                      Due: {t.deadline || 'Active'}
                    </span>
                  </div>
                  <p style={{ margin: 0, fontSize: 13, fontWeight: 600, color: '#f1f5f9' }}>{t.title}</p>
                  {(t.authority || t.pqr_summary) && (
                    <p style={{ margin: '4px 0 0', fontSize: 11, color: '#94a3b8' }}>
                      {t.authority} {t.pqr_summary ? `• PQR: ${t.pqr_summary}` : ''}
                    </p>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Autonomous Portal Scan */}
      {mode === 'autonomous' && (
        <div style={{ marginBottom: 14 }}>
          <p style={{ fontSize: 12, color: '#94a3b8', marginBottom: 8 }}>
            Select government & PSU procurement portals to harvest concurrently:
          </p>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {PORTALS.map((p) => (
              <label
                key={p.id}
                style={{
                  display: 'flex', alignItems: 'center', fontSize: 12, color: '#e2e8f0',
                  background: '#0f172a', border: `1px solid ${portals.includes(p.id) ? '#6366f1' : '#334155'}`,
                  borderRadius: 6, padding: '6px 10px', cursor: 'pointer',
                }}
              >
                <input
                  type="checkbox"
                  checked={portals.includes(p.id)}
                  onChange={() => togglePortal(p.id)}
                  style={{ marginRight: 6 }}
                />
                {p.label}
              </label>
            ))}
          </div>
        </div>
      )}

      {/* URL Scrape */}
      {mode === 'web_scrape' && (
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="Paste direct NIT PDF/ZIP URL or public tender listing page..."
          style={input}
        />
      )}

      {/* Multi-format Packet Upload */}
      {mode === 'pdf' && (
        <div style={{ marginBottom: 12 }}>
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.xlsx,.xlsm,.docx,.zip"
            style={{ ...input, padding: 10, marginBottom: 6 }}
          />
          <p style={{ fontSize: 11, color: '#64748b', margin: 0 }}>
            Supports NIT PDFs (table-grid preserving), GePNIC Excel BOQ sheets (.xlsx), Word specs (.docx), and multi-file Tender Bundles (.zip with Corrigendum auto-merge).
          </p>
        </div>
      )}

      {errorMsg.length > 0 && (
        <div style={{ background: '#450a0a', border: '1px solid #ef444488', color: '#fca5a5', padding: '8px 12px', borderRadius: 6, marginBottom: 10, fontSize: 12 }}>
          {errorMsg}
        </div>
      )}

      <button onClick={handleStart} disabled={loading} style={{ ...btn, ...primaryBtn }}>
        {loading ? 'Extracting Tables, BOQ & Specifications...' : 'Launch Autonomous Bid Pipeline →'}
      </button>

      {rfpData && typeof rfpData.title === 'string' && (
        <RfpSummaryCard
          rfpData={rfpData}
          onBidCandidate={(tid, candUrl) => {
            if (tid) {
              launchDiscoveryAndJob({ mode: 'inbox', tender_id: tid })
            } else if (candUrl) {
              launchDiscoveryAndJob({ mode: 'web_scrape', url: candUrl })
            }
          }}
        />
      )}
    </div>
  )
}

const card: React.CSSProperties = {
  background: '#1e293b', borderRadius: 12, padding: 24, marginBottom: 20, border: '1px solid #334155',
}
const heading: React.CSSProperties = {
  fontSize: 17, fontWeight: 700, color: '#f8fafc', margin: 0,
}
const btn: React.CSSProperties = {
  border: 'none', borderRadius: 6, padding: '8px 14px', cursor: 'pointer', fontSize: 13, fontWeight: 500,
}
const primaryBtn: React.CSSProperties = {
  background: '#4f46e5', color: '#fff', padding: '10px 22px', fontSize: 14, fontWeight: 600,
}
const input: React.CSSProperties = {
  width: '100%', background: '#0f172a', border: '1px solid #334155',
  borderRadius: 6, color: '#e2e8f0', padding: '9px 12px', fontSize: 13, marginBottom: 12, boxSizing: 'border-box',
}
