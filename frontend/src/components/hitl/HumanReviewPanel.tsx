import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuthStore } from '../../store/authStore'
import { useJobStore } from '../../store/jobStore'
import type { CatalogSku } from '../../api/types'

export function HumanReviewPanel() {
  const { jobId, status, lowConfidenceItems, selectedSku, setJobState, triggerReconnect } = useJobStore()
  const { user } = useAuthStore()
  const canApprove = Boolean(user?.permissions?.can_approve_hitl)
  const [feedback, setFeedback] = useState('')
  const [overrides, setOverrides] = useState<Record<string, string>>({})
  const [catalog, setCatalog] = useState<CatalogSku[]>([])
  const [loading, setLoading] = useState(false)
  const [errMsg, setErrMsg] = useState('')

  useEffect(() => {
    if (status === 'interrupted') {
      api.getCatalog().then((res) => setCatalog(res.items)).catch(() => {})
    }
  }, [status])

  if (status !== 'interrupted' || !jobId) return null

  const itemsToReview = lowConfidenceItems.length > 0
    ? lowConfidenceItems
    : selectedSku.filter((s) => (s.confidence ?? 0) < 75)

  const handleOverrideChange = (lineKey: string, skuId: string) => {
    setOverrides((prev) => ({ ...prev, [lineKey]: skuId }))
  }

  const handleResume = async () => {
    setLoading(true)
    setErrMsg('')
    try {
      await api.resumeJob(jobId, {
        technical_feedback: feedback,
        sku_overrides: overrides,
        force_approve: true,
      })
      setJobState({ status: 'running', lowConfidenceItems: [], progressPct: 65 })
      await new Promise((r) => setTimeout(r, 300))
      triggerReconnect()

      const poll = setInterval(async () => {
        try {
          const job = await api.getJob(jobId)
          if (job.status === 'complete') {
            clearInterval(poll)
            const result = await api.getResult(jobId)
            setJobState({
              status: 'complete',
              selectedSku: result.selected_sku,
              draftResponse: result.draft_response,
              finalQuote: result.final_quote,
              progressPct: 100,
            })
          } else if (job.status === 'failed') {
            clearInterval(poll)
            setJobState({ status: 'failed', error: job.error ?? 'Pipeline failed' })
          }
        } catch {
          clearInterval(poll)
        }
      }, 2000)
      setTimeout(() => clearInterval(poll), 120000)
    } catch (e) {
      setErrMsg(String(e instanceof Error ? e.message : e))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={card}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 }}>
        <span style={{ fontSize: 20 }}>⚠️</span>
        <h2 style={heading}>Engineering Review & Deviation Sign-Off Required</h2>
      </div>
      <p style={{ fontSize: 13, color: '#cbd5e1', marginBottom: 16 }}>
        One or more BOQ items triggered electrical hard-constraint guardrails or specification deviations (&lt; 75% confidence).
        Select an approved SKU override, accept with formal GTP deviation, or mark as No-Bid below:
      </p>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 16 }}>
        {itemsToReview.map((item, i) => {
          const lineKey = item.line_no ?? String(i + 1)
          const currentChoice = overrides[lineKey] ?? item.selected_sku
          const deviations = (item.compliance_matrix ?? []).filter(
            (m) =>
              m.status === 'HARD_DEVIATION' ||
              m.status === 'MINOR_DEVIATION' ||
              m.status === 'UNVERIFIED_IN_DATASHEET'
          )
          const alts = item.alternatives ?? []

          return (
            <div key={lineKey} style={itemCard}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 8 }}>
                <div>
                  <span style={{ fontSize: 11, fontFamily: 'monospace', color: '#fbbf24', fontWeight: 700 }}>
                    BOQ LINE {lineKey} {item.citation ? `• ${item.citation}` : ''}
                  </span>
                  <p style={{ fontWeight: 600, color: '#f8fafc', fontSize: 14, margin: '2px 0 4px' }}>
                    {item.rfp_item_name}
                  </p>
                  <p style={{ fontSize: 12, color: '#94a3b8', margin: 0 }}>{item.reason}</p>
                </div>
                <span style={{
                  background: '#ef444422', color: '#f87171', border: '1px solid #ef444455',
                  borderRadius: 4, padding: '3px 8px', fontSize: 12, fontWeight: 700, flexShrink: 0,
                }}>
                  {item.confidence}%
                </span>
              </div>

              {item.critic_verdict === 'FLAGGED_RISK' && item.critic_finding && (
                <div style={{
                  background: '#3b076488',
                  border: '1px solid #a855f766',
                  color: '#e9d5ff',
                  borderRadius: 6,
                  padding: '6px 10px',
                  fontSize: 11.5,
                  marginBottom: 8,
                }}>
                  <strong>Adversarial GTP Critic Flag:</strong> {item.critic_finding}
                </div>
              )}

              {deviations.length > 0 && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
                  {deviations.map((d, di) => (
                    <span
                      key={di}
                      style={{
                        fontSize: 11,
                        background:
                          d.status === 'HARD_DEVIATION'
                            ? '#450a0a'
                            : d.status === 'UNVERIFIED_IN_DATASHEET'
                              ? '#3b0764'
                              : '#451a03',
                        color:
                          d.status === 'HARD_DEVIATION'
                            ? '#fca5a5'
                            : d.status === 'UNVERIFIED_IN_DATASHEET'
                              ? '#d8b4fe'
                              : '#fde68a',
                        border: `1px solid ${
                          d.status === 'HARD_DEVIATION'
                            ? '#ef444466'
                            : d.status === 'UNVERIFIED_IN_DATASHEET'
                              ? '#a855f766'
                              : '#f59e0b66'
                        }`,
                        padding: '3px 8px',
                        borderRadius: 4,
                      }}
                    >
                      <strong>{d.parameter}:</strong> Req {d.required} → SKU {d.offered}
                    </span>
                  ))}
                </div>
              )}

              <div>
                <label style={{ fontSize: 11, color: '#94a3b8', display: 'block', marginBottom: 4 }}>
                  Engineering Disposition / SKU Selection for Line {lineKey}:
                </label>
                <select
                  value={currentChoice}
                  onChange={(e) => handleOverrideChange(lineKey, e.target.value)}
                  style={selectStyle}
                >
                  <optgroup label="Top Ranked Parametric Candidates">
                    {alts.length > 0 ? (
                      alts.map((alt) => (
                        <option key={alt.sku_id} value={alt.sku_id}>
                          [{alt.sku_id}] {alt.description} — ₹{alt.unit_price}/m ({alt.confidence}% match)
                        </option>
                      ))
                    ) : (
                      <option value={item.selected_sku}>
                        [{item.selected_sku}] Accept with Formal Deviation
                      </option>
                    )}
                  </optgroup>
                  <optgroup label="Disposition Controls">
                    <option value="NO_BID">🚫 Regret / No-Bid This Line Item (Exclude from Quote)</option>
                  </optgroup>
                  {catalog.length > 0 && (
                    <optgroup label="Full Parametric SKU Master (88 SKUs)">
                      {catalog.map((c) => (
                        <option key={`cat_${c.sku_id}`} value={c.sku_id}>
                          [{c.sku_id}] {c.description} — ₹{c.unit_price}/m
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
              </div>
            </div>
          )
        })}
      </div>

      <label style={{ fontSize: 12, color: '#94a3b8', display: 'block', marginBottom: 6 }}>
        Additional Design Engineering Notes (optional):
      </label>
      <textarea
        value={feedback}
        onChange={(e) => setFeedback(e.target.value)}
        placeholder="e.g. Offer XLPE HDPE-sheathed control cable variant and declare insulation upgrade in GTP deviation schedule..."
        rows={3}
        style={{
          width: '100%', background: '#0f172a', border: '1px solid #334155',
          borderRadius: 6, color: '#e2e8f0', padding: '10px 12px',
          fontSize: 13, resize: 'vertical', marginBottom: 14, boxSizing: 'border-box',
        }}
      />

      {!canApprove && (
        <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '8px 12px', borderRadius: 6, fontSize: 12, marginBottom: 12 }}>
          RBAC Restriction: Signed in as <strong>{user?.role?.toUpperCase()}</strong>. Technical Deviation Sign-Off requires <strong>ENGINEER</strong> or <strong>ADMIN</strong> role.
        </div>
      )}

      {errMsg && (
        <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '8px 12px', borderRadius: 6, fontSize: 12, marginBottom: 12 }}>
          {errMsg}
        </div>
      )}

      <button onClick={handleResume} disabled={loading || !canApprove} style={{ ...resumeBtn, opacity: canApprove ? 1 : 0.45 }}>
        {loading ? 'Applying Engineering Sign-Off & Pricing...' : 'Approve Engineering Decisions & Generate Commercial Bid →'}
      </button>
    </div>
  )
}

const card: React.CSSProperties = {
  background: '#1e293b', borderRadius: 12, padding: 24,
  border: '1px solid #f59e0b66', marginBottom: 20,
}
const heading: React.CSSProperties = { fontSize: 18, fontWeight: 700, color: '#fbbf24', margin: 0 }
const itemCard: React.CSSProperties = {
  padding: '14px', borderRadius: 8, background: '#0f172a', border: '1px solid #334155',
}
const selectStyle: React.CSSProperties = {
  width: '100%', background: '#1e293b', color: '#f8fafc', border: '1px solid #475569',
  borderRadius: 6, padding: '8px 10px', fontSize: 12.5,
}
const resumeBtn: React.CSSProperties = {
  border: 'none', borderRadius: 6, padding: '11px 24px', cursor: 'pointer',
  fontSize: 14, fontWeight: 700, background: '#f59e0b', color: '#0f172a',
}
