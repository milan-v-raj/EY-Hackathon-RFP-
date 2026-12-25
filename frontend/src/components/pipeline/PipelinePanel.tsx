import { Fragment, useEffect, useState } from 'react'
import { useJobStore } from '../../store/jobStore'
import { useJobStream } from '../../hooks/useJobStream'
import { api } from '../../api/client'
import type { ComplianceRow } from '../../api/types'

const NODES = [
  { key: 'discovery',  label: 'Discovery',     desc: 'Portal / packet acquisition' },
  { key: 'extraction', label: 'Extraction',    desc: 'Layout & BOQ grid parsing' },
  { key: 'decompose',  label: 'Decomposition', desc: 'Material, testing & commercial streams' },
  { key: 'technical',  label: 'Parametric Engineering', desc: 'Hard-constraint & hybrid RAG SKU matching' },
  { key: 'pricing',    label: 'Commercial Costing',     desc: 'IEEMA metal index, drums, testing & GST' },
  { key: 'synthesis',  label: 'Bid Synthesis', desc: 'Techno-commercial offer & GTP deviations' },
]

const NODE_PCT: Record<string, number> = {
  discovery: 10, extraction: 25, decompose: 40,
  technical: 60, pricing: 80, synthesis: 100,
}

function ConfidenceBadge({ confidence }: { confidence: number | null }) {
  const val = confidence ?? 0
  const color = val >= 75 ? '#22c55e' : val >= 58 ? '#f59e0b' : '#ef4444'
  return (
    <span style={{
      background: color + '22', color, border: `1px solid ${color}55`,
      borderRadius: 4, padding: '2px 8px', fontSize: 12, fontWeight: 600,
    }}>
      {val}%
    </span>
  )
}

function StatusPill({ status }: { status: ComplianceRow['status'] }) {
  const palette: Record<string, { bg: string; fg: string }> = {
    COMPLIANT:               { bg: '#052e16', fg: '#4ade80' },
    SUPERIOR:                { bg: '#172554', fg: '#60a5fa' },
    MINOR_DEVIATION:         { bg: '#451a03', fg: '#fbbf24' },
    UNVERIFIED_IN_DATASHEET: { bg: '#3b0764', fg: '#d8b4fe' },
    HARD_DEVIATION:          { bg: '#450a0a', fg: '#f87171' },
  }
  const c = palette[status] ?? { bg: '#1e293b', fg: '#cbd5e1' }
  return (
    <span style={{ background: c.bg, color: c.fg, padding: '2px 7px', borderRadius: 4, fontSize: 10, fontWeight: 700 }}>
      {status}
    </span>
  )
}

export function PipelinePanel() {
  const { jobId, status, progressPct, currentNode, selectedSku, error, setJobState } = useJobStore()
  const [openRow, setOpenRow] = useState<number | null>(null)
  useJobStream()

  useEffect(() => {
    if (!jobId || status === 'complete' || status === 'interrupted' || status === 'idle') return
    const poll = setInterval(async () => {
      try {
        const job = await api.getJob(jobId)
        if (job.status === 'complete') {
          clearInterval(poll)
          const result = await api.getResult(jobId)
          setJobState({
            status: 'complete',
            selectedSku: result.selected_sku,
            pqrReport: result.pqr_report ?? null,
            draftResponse: result.draft_response,
            finalQuote: result.final_quote,
            progressPct: 100,
          })
        } else if (job.status === 'failed') {
          clearInterval(poll)
          setJobState({ status: 'failed', error: job.error ?? 'Pipeline failed' })
        } else if (job.status === 'interrupted') {
          clearInterval(poll)
          const skus = job.selected_sku ?? []
          const low = skus.filter((s) => (s.confidence ?? 0) < 75 && s.disposition !== 'NO_BID' && s.disposition !== 'ENGINEER_APPROVED')
          setJobState({
            status: 'interrupted',
            selectedSku: skus,
            lowConfidenceItems: low.length > 0 ? low : skus,
            progressPct: job.progress_pct || 60,
          })
        }
      } catch { /* ignore transient poll errors */ }
    }, 2000)
    return () => clearInterval(poll)
  }, [jobId, status, setJobState])

  if (!jobId || status === 'idle') return null

  return (
    <div style={card}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <h2 style={heading}>2. Multi-Agent Engineering Pipeline</h2>
        <span style={{ fontSize: 12, color: '#94a3b8' }}>
          Status: <strong style={{ color: '#e2e8f0', textTransform: 'uppercase' }}>{status}</strong> ({progressPct}%)
        </span>
      </div>

      <div style={{ background: '#0f172a', borderRadius: 6, height: 8, marginBottom: 18 }}>
        <div style={{
          height: 8, borderRadius: 6,
          background: status === 'failed' ? '#ef4444' : status === 'interrupted' ? '#f59e0b' : '#6366f1',
          width: `${progressPct}%`, transition: 'width 0.35s ease',
        }} />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 8, marginBottom: 20 }}>
        {NODES.map((node) => {
          const isDone = progressPct >= (NODE_PCT[node.key] ?? 0)
          const isRunning = currentNode === node.key && status === 'running'
          return (
            <div key={node.key} style={{
              ...stepCard,
              borderColor: isDone ? '#4f46e5' : isRunning ? '#f59e0b' : '#1e293b',
              opacity: isDone || isRunning ? 1 : 0.45,
            }}>
              <span style={{ fontSize: 16 }}>
                {isDone ? '✅' : isRunning ? '⚙️' : '⏳'}
              </span>
              <div>
                <p style={{ fontWeight: 600, color: '#f1f5f9', fontSize: 13, margin: 0 }}>{node.label}</p>
                <p style={{ fontSize: 11, color: '#94a3b8', margin: '2px 0 0' }}>{node.desc}</p>
              </div>
            </div>
          )
        })}
      </div>

      {selectedSku.length > 0 && (
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <h3 style={{ fontSize: 14, color: '#cbd5e1', margin: 0 }}>
              Parametric SKU Match & GTP Compliance Matrix (Click any row to inspect parameters)
            </h3>
          </div>
          <div style={{ overflowX: 'auto', background: '#0f172a', borderRadius: 8, border: '1px solid #334155' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8' }}>
                  <th style={th}>Line</th>
                  <th style={th}>Tender Specification</th>
                  <th style={th}>Matched SKU</th>
                  <th style={th}>Qty (m)</th>
                  <th style={th}>Confidence</th>
                  <th style={th}>GTP</th>
                </tr>
              </thead>
              <tbody>
                {selectedSku.map((sku, i) => {
                  const matrix = sku.compliance_matrix ?? []
                  const isOpen = openRow === i
                  return (
                    <Fragment key={i}>
                      <tr
                        onClick={() => setOpenRow(isOpen ? null : i)}
                        style={{ borderBottom: '1px solid #1e293b', cursor: 'pointer', background: isOpen ? '#1e293b88' : 'transparent' }}
                      >
                        <td style={{ ...td, fontFamily: 'monospace', color: '#a5b4fc' }}>
                          {sku.line_no ?? i + 1}
                        </td>
                        <td style={td}>
                          <div style={{ color: '#f1f5f9', fontWeight: 500 }}>{sku.rfp_item_name}</div>
                          <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>
                            {sku.citation ? `[${sku.citation}] ` : ''}{sku.reason}
                          </div>
                        </td>
                        <td style={{ ...td, fontFamily: 'monospace', color: '#c7d2fe' }}>{sku.selected_sku}</td>
                        <td style={td}>{sku.quantity != null && sku.quantity > 0 ? sku.quantity.toLocaleString() : 'Rate'}</td>
                        <td style={td}><ConfidenceBadge confidence={sku.confidence} /></td>
                        <td style={{ ...td, color: '#818cf8', fontSize: 11 }}>
                          {matrix.length > 0 ? (isOpen ? 'Hide ▲' : `Inspect (${matrix.length}) ▼`) : '—'}
                        </td>
                      </tr>
                      {isOpen && matrix.length > 0 && (
                        <tr>
                          <td colSpan={6} style={{ padding: '10px 16px', background: '#020617', borderBottom: '1px solid #334155' }}>
                            {(sku.critic_verdict || (sku.unverified_clauses && sku.unverified_clauses.length > 0)) && (
                              <div style={{
                                display: 'flex',
                                justifyContent: 'space-between',
                                alignItems: 'center',
                                flexWrap: 'wrap',
                                gap: 8,
                                marginBottom: 8,
                                padding: '6px 10px',
                                borderRadius: 6,
                                background: sku.critic_verdict === 'FLAGGED_RISK' || (sku.unverified_clauses?.length ?? 0) > 0 ? '#3b076466' : '#052e1666',
                                border: `1px solid ${sku.critic_verdict === 'FLAGGED_RISK' || (sku.unverified_clauses?.length ?? 0) > 0 ? '#a855f766' : '#22c55e55'}`,
                                fontSize: 11.5,
                              }}>
                                <span style={{ color: '#e9d5ff', fontWeight: 600 }}>
                                  Adversarial GTP Critic: <strong>{sku.critic_verdict ?? 'VERIFIED'}</strong>
                                  {sku.critic_finding ? ` — ${sku.critic_finding}` : ''}
                                </span>
                                {sku.unverified_clauses && sku.unverified_clauses.length > 0 && (
                                  <span style={{ color: '#d8b4fe', fontFamily: 'monospace', fontSize: 11 }}>
                                    Unverified in Datasheet: {sku.unverified_clauses.join(', ')}
                                  </span>
                                )}
                              </div>
                            )}
                            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
                              <thead>
                                <tr style={{ color: '#64748b', borderBottom: '1px solid #1e293b', textAlign: 'left' }}>
                                  <th style={{ padding: '4px 8px' }}>Parameter</th>
                                  <th style={{ padding: '4px 8px' }}>Tender GTP Requirement</th>
                                  <th style={{ padding: '4px 8px' }}>Offered Catalog Value</th>
                                  <th style={{ padding: '4px 8px' }}>Compliance</th>
                                  <th style={{ padding: '4px 8px' }}>Datasheet Proof / Evidence</th>
                                </tr>
                              </thead>
                              <tbody>
                                {matrix.map((m, mi) => (
                                  <tr key={mi} style={{ borderBottom: '1px solid #0f172a' }}>
                                    <td style={{ padding: '5px 8px', color: '#cbd5e1', fontWeight: 600 }}>{m.parameter}</td>
                                    <td style={{ padding: '5px 8px', color: '#94a3b8' }}>{m.required}</td>
                                    <td style={{ padding: '5px 8px', color: '#e2e8f0' }}>{m.offered}</td>
                                    <td style={{ padding: '5px 8px' }}><StatusPill status={m.status} /></td>
                                    <td style={{ padding: '5px 8px', color: '#94a3b8', fontSize: 11 }}>{m.evidence ?? 'Parametric SQL master'}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {status === 'failed' && (
        <div style={{ background: '#450a0a', border: '1px solid #ef444488', color: '#fca5a5', padding: '10px 12px', borderRadius: 6, marginTop: 14, fontSize: 12.5 }}>
          Pipeline halted: {error || 'Check backend server logs.'}
        </div>
      )}
    </div>
  )
}

const card: React.CSSProperties = { background: '#1e293b', borderRadius: 12, padding: 24, marginBottom: 20, border: '1px solid #334155' }
const heading: React.CSSProperties = { fontSize: 17, fontWeight: 700, color: '#f8fafc', margin: 0 }
const stepCard: React.CSSProperties = {
  display: 'flex', alignItems: 'center', gap: 10,
  padding: '10px 12px', borderRadius: 8, border: '1px solid',
  background: '#0f172a',
}
const th: React.CSSProperties = { textAlign: 'left', padding: '8px 10px', fontWeight: 600 }
const td: React.CSSProperties = { padding: '9px 10px', color: '#cbd5e1', verticalAlign: 'top' }
