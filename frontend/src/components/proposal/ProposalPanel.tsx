import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuthStore } from '../../store/authStore'
import { useJobStore } from '../../store/jobStore'
import { BidDeskToolsSection } from './BidDeskToolsSection'

function fmt(n: number | null | undefined) {
  return (n ?? 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

interface LineEditState {
  margin_pct: number
  discount_pct: number
  quantity: number
}

export function ProposalPanel() {
  const { jobId, status, finalQuote, draftResponse, setJobState } = useJobStore()
  const { user } = useAuthStore()
  const canReprice = Boolean(user?.permissions?.can_reprice)

  const [copied, setCopied] = useState(false)
  const [repricing, setRepricing] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  // Commercial Workbench Controls (Option 6)
  const [cuRate, setCuRate] = useState(845)
  const [alRate, setAlRate] = useState(235)
  const [freightKm, setFreightKm] = useState(0)
  const [insurancePct, setInsurancePct] = useState(0.35)
  const [creditDays, setCreditDays] = useState(45)
  const [emdAmount, setEmdAmount] = useState(0)
  const [pbgPct, setPbgPct] = useState(3.0)
  const [lineEdits, setLineEdits] = useState<Record<string, LineEditState>>({})

  useEffect(() => {
    if (!finalQuote) return
    const cp = finalQuote.commercial_params
    if (cp) {
      setCuRate(cp.copper_inr_per_kg ?? 845)
      setAlRate(cp.aluminium_inr_per_kg ?? 235)
      setFreightKm(cp.freight_distance_km ?? 0)
      setInsurancePct(cp.transit_insurance_pct ?? 0)
      setCreditDays(cp.payment_credit_days ?? 0)
      setEmdAmount(cp.emd_amount_inr ?? 0)
      setPbgPct(cp.pbg_pct ?? 0)
    }
    const nextEdits: Record<string, LineEditState> = {}
    for (const [idx, item] of (finalQuote.line_items ?? []).entries()) {
      const key = item.line_no ?? String(idx + 1)
      nextEdits[key] = {
        margin_pct: item.margin_pct ?? finalQuote.margin_pct ?? 22,
        discount_pct: item.discount_pct ?? 0,
        quantity: item.quantity ?? 1,
      }
    }
    setLineEdits(nextEdits)
  }, [finalQuote])

  if (status !== 'complete' || !jobId) return null

  const handleCopy = () => {
    navigator.clipboard.writeText(draftResponse)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const updateLine = (key: string, field: keyof LineEditState, value: number) => {
    setLineEdits((prev) => ({
      ...prev,
      [key]: { ...(prev[key] ?? { margin_pct: 22, discount_pct: 0, quantity: 1 }), [field]: value },
    }))
  }

  const handleReprice = async () => {
    setRepricing(true)
    setMsg('')
    setErr('')
    try {
      const perLine: Record<string, { margin_pct?: number; discount_pct?: number; quantity?: number }> = {}
      for (const [k, v] of Object.entries(lineEdits)) {
        perLine[k] = { margin_pct: v.margin_pct, discount_pct: v.discount_pct, quantity: v.quantity }
      }
      const res = await api.repriceJob(jobId, {
        copper_inr_per_kg: cuRate,
        aluminium_inr_per_kg: alRate,
        freight_distance_km: freightKm,
        transit_insurance_pct: insurancePct,
        payment_credit_days: creditDays,
        emd_amount_inr: emdAmount,
        pbg_pct: pbgPct,
        per_line_overrides: perLine,
      })
      setJobState({ finalQuote: res.final_quote, draftResponse: res.draft_response })
      setMsg('Commercial quote recalculated, locked in DB, and logged to Audit Trail. Exports now reflect updated totals.')
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    } finally {
      setRepricing(false)
    }
  }

  const services = finalQuote?.matched_services ?? []
  const metal = finalQuote?.metal_index_basis

  return (
    <div style={card}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
        <div>
          <h2 style={heading}>3. Interactive Commercial Workbench & Submission Package</h2>
          {metal && (
            <p style={{ fontSize: 11.5, color: '#94a3b8', margin: '4px 0 0' }}>
              IEEMA / LME Basis: Copper ₹{fmt(metal.copper_inr_per_kg)}/kg • Aluminium ₹{fmt(metal.aluminium_inr_per_kg)}/kg
              {finalQuote?.total_drums ? ` • Packing: ${finalQuote.total_drums} Drums` : ''}
            </p>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <a href={api.exportSubmissionZipUrl(jobId)} download style={exportBtnZip}>
            📦 Complete Submission ZIP (BOQ + Proposal + PQR + Certs)
          </a>
          <a href={api.exportXlsxUrl(jobId)} download style={exportBtnPrimary}>
            ⬇ Excel BOQ & GTP (.xlsx)
          </a>
          <a href={api.exportDocxUrl(jobId)} download style={exportBtnSecondary}>
            ⬇ Word Proposal (.docx)
          </a>
          <button onClick={handleCopy} style={copyBtn}>
            {copied ? 'Copied!' : 'Copy Markdown'}
          </button>
        </div>
      </div>

      {msg && <div style={{ background: '#052e16', border: '1px solid #22c55e66', color: '#86efac', padding: '8px 12px', borderRadius: 6, fontSize: 12, marginBottom: 12 }}>{msg}</div>}
      {err && <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '8px 12px', borderRadius: 6, fontSize: 12, marginBottom: 12 }}>{err}</div>}

      {/* Interactive Commercial Costing Levers (Option 6) */}
      <div style={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 8, padding: 14, marginBottom: 14 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10, flexWrap: 'wrap', gap: 8 }}>
          <span style={{ fontSize: 12.5, fontWeight: 700, color: '#e2e8f0' }}>
            Commercial Costing Levers (Live LME Metal, FOR Freight, Credit Days & EMD/PBG Finance)
          </span>
          {!canReprice && (
            <span style={{ fontSize: 11, background: '#334155', color: '#cbd5e1', padding: '2px 8px', borderRadius: 4 }}>
              Read-Only (Requires Commercial or Admin role to reprice)
            </span>
          )}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))', gap: 10 }}>
          <div>
            <label style={cLbl}>LME Copper (₹/kg)</label>
            <input type="number" disabled={!canReprice} value={cuRate} onChange={(e) => setCuRate(Number(e.target.value))} style={cInp} />
          </div>
          <div>
            <label style={cLbl}>LME Alum. (₹/kg)</label>
            <input type="number" disabled={!canReprice} value={alRate} onChange={(e) => setAlRate(Number(e.target.value))} style={cInp} />
          </div>
          <div>
            <label style={cLbl}>FOR Freight (km)</label>
            <input type="number" disabled={!canReprice} value={freightKm} onChange={(e) => setFreightKm(Number(e.target.value))} style={cInp} />
          </div>
          <div>
            <label style={cLbl}>Insurance (%)</label>
            <input type="number" step="0.05" disabled={!canReprice} value={insurancePct} onChange={(e) => setInsurancePct(Number(e.target.value))} style={cInp} />
          </div>
          <div>
            <label style={cLbl}>Credit Days</label>
            <input type="number" disabled={!canReprice} value={creditDays} onChange={(e) => setCreditDays(Number(e.target.value))} style={cInp} />
          </div>
          <div>
            <label style={cLbl}>EMD Lockup (₹)</label>
            <input type="number" step="50000" disabled={!canReprice} value={emdAmount} onChange={(e) => setEmdAmount(Number(e.target.value))} style={cInp} />
          </div>
          <div>
            <label style={cLbl}>PBG (%)</label>
            <input type="number" step="0.5" disabled={!canReprice} value={pbgPct} onChange={(e) => setPbgPct(Number(e.target.value))} style={cInp} />
          </div>
        </div>
      </div>

      {/* Editable Commercial Price Table */}
      {finalQuote && (
        <div style={quoteBox}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <h3 style={{ fontSize: 13.5, color: '#cbd5e1', margin: 0 }}>
              Itemized Commercial Schedule (INR — HSN 8544)
            </h3>
            {canReprice && (
              <button onClick={handleReprice} disabled={repricing} style={repriceBtn}>
                {repricing ? 'Recalculating...' : '↻ Recalculate & Lock Commercial Quote'}
              </button>
            )}
          </div>

          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155' }}>
                  <th style={th}>Line</th>
                  <th style={th}>Offered Cable / Service</th>
                  <th style={th}>HSN</th>
                  <th style={{ ...th, textAlign: 'right' }}>Base Rate</th>
                  <th style={{ ...th, textAlign: 'right' }}>Qty (m)</th>
                  <th style={{ ...th, textAlign: 'right' }}>Margin %</th>
                  <th style={{ ...th, textAlign: 'right' }}>Disc %</th>
                  <th style={{ ...th, textAlign: 'right' }}>Quoted Rate</th>
                  <th style={{ ...th, textAlign: 'right' }}>Quoted Amount</th>
                </tr>
              </thead>
              <tbody>
                {(finalQuote.line_items ?? []).map((item, i) => {
                  const key = item.line_no ?? String(i + 1)
                  const ed = lineEdits[key] ?? { margin_pct: item.margin_pct ?? 22, discount_pct: item.discount_pct ?? 0, quantity: item.quantity }
                  return (
                    <tr key={i} style={{ borderBottom: '1px solid #1e293b' }}>
                      <td style={{ ...td, fontFamily: 'monospace', color: '#a5b4fc' }}>{key}</td>
                      <td style={td}>{item.description ?? ''}</td>
                      <td style={{ ...td, fontFamily: 'monospace', fontSize: 11 }}>{item.hsn_code ?? '8544'}</td>
                      <td style={{ ...td, textAlign: 'right' }}>₹{fmt(item.unit_price)}</td>
                      <td style={{ ...td, textAlign: 'right' }}>
                        {item.is_rate_contract ? (
                          'Rate'
                        ) : canReprice ? (
                          <input
                            type="number"
                            min={1}
                            value={ed.quantity}
                            onChange={(e) => updateLine(key, 'quantity', Number(e.target.value))}
                            style={{ ...cellInp, width: 78 }}
                          />
                        ) : (
                          item.quantity.toLocaleString()
                        )}
                      </td>
                      <td style={{ ...td, textAlign: 'right' }}>
                        {canReprice ? (
                          <input
                            type="number"
                            step="0.5"
                            value={ed.margin_pct}
                            onChange={(e) => updateLine(key, 'margin_pct', Number(e.target.value))}
                            style={{ ...cellInp, width: 58 }}
                          />
                        ) : (
                          `${ed.margin_pct}%`
                        )}
                      </td>
                      <td style={{ ...td, textAlign: 'right' }}>
                        {canReprice ? (
                          <input
                            type="number"
                            step="0.5"
                            min={0}
                            max={50}
                            value={ed.discount_pct}
                            onChange={(e) => updateLine(key, 'discount_pct', Number(e.target.value))}
                            style={{ ...cellInp, width: 52 }}
                          />
                        ) : (
                          `${ed.discount_pct}%`
                        )}
                      </td>
                      <td style={{ ...td, textAlign: 'right', color: '#93c5fd' }}>
                        ₹{fmt(item.quoted_unit_price ?? item.unit_price)}
                      </td>
                      <td style={{ ...td, textAlign: 'right', fontWeight: 600 }}>
                        ₹{fmt(item.quoted_subtotal ?? item.subtotal)}
                      </td>
                    </tr>
                  )
                })}
                {services.map((svc, si) => (
                  <tr key={`svc_${si}`} style={{ borderBottom: '1px solid #1e293b', background: '#0f172a88' }}>
                    <td style={{ ...td, fontFamily: 'monospace', color: '#64748b' }}>SVC</td>
                    <td style={{ ...td, color: '#94a3b8' }}>{svc.description}</td>
                    <td style={{ ...td, fontFamily: 'monospace', fontSize: 11, color: '#64748b' }}>9983</td>
                    <td style={{ ...td, textAlign: 'right', color: '#94a3b8' }}>₹{fmt(svc.unit_cost)}</td>
                    <td style={{ ...td, textAlign: 'right', color: '#94a3b8' }}>{svc.quantity}</td>
                    <td style={{ ...td, textAlign: 'right', color: '#64748b' }}>—</td>
                    <td style={{ ...td, textAlign: 'right', color: '#64748b' }}>—</td>
                    <td style={{ ...td, textAlign: 'right', color: '#94a3b8' }}>₹{fmt(svc.unit_cost)}</td>
                    <td style={{ ...td, textAlign: 'right', color: '#cbd5e1' }}>₹{fmt(svc.total_cost)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr style={{ borderTop: '1px solid #334155' }}>
                  <td colSpan={8} style={{ ...td, color: '#94a3b8' }}>Base Manufacturing & Testing Cost</td>
                  <td style={{ ...td, textAlign: 'right' }}>₹{fmt(finalQuote.base_total)}</td>
                </tr>
                <tr>
                  <td colSpan={8} style={{ ...td, color: '#94a3b8' }}>
                    Blended Commercial Margin ({finalQuote.margin_pct ?? 22}%)
                  </td>
                  <td style={{ ...td, textAlign: 'right' }}>₹{fmt(finalQuote.margin_amount)}</td>
                </tr>
                {(finalQuote.freight_cost ?? 0) > 0 && (
                  <tr>
                    <td colSpan={8} style={{ ...td, color: '#94a3b8' }}>FOR Freight & Transit Insurance</td>
                    <td style={{ ...td, textAlign: 'right' }}>₹{fmt(finalQuote.freight_cost)}</td>
                  </tr>
                )}
                {(finalQuote.finance_cost ?? 0) > 0 && (
                  <tr>
                    <td colSpan={8} style={{ ...td, color: '#94a3b8' }}>
                      Working Capital Credit, EMD & PBG Finance Cost
                    </td>
                    <td style={{ ...td, textAlign: 'right' }}>₹{fmt(finalQuote.finance_cost)}</td>
                  </tr>
                )}
                <tr style={{ borderTop: '1px solid #334155' }}>
                  <td colSpan={8} style={{ ...td, fontWeight: 600, color: '#f1f5f9' }}>Total Ex-GST Bid Value</td>
                  <td style={{ ...td, textAlign: 'right', fontWeight: 600, color: '#f1f5f9' }}>
                    ₹{fmt(finalQuote.final_total_price)}
                  </td>
                </tr>
                <tr>
                  <td colSpan={8} style={{ ...td, color: '#94a3b8' }}>
                    GST @ {finalQuote.gst_rate_pct ?? 18}% (HSN 8544)
                  </td>
                  <td style={{ ...td, textAlign: 'right', color: '#cbd5e1' }}>
                    ₹{fmt(finalQuote.gst_amount)}
                  </td>
                </tr>
                <tr style={{ borderTop: '1px solid #4f46e5' }}>
                  <td colSpan={8} style={{ ...td, fontWeight: 700, color: '#818cf8', fontSize: 14 }}>
                    GRAND TOTAL (Landed Incl. GST)
                  </td>
                  <td style={{ ...td, textAlign: 'right', fontWeight: 700, color: '#818cf8', fontSize: 16 }}>
                    ₹{fmt(finalQuote.grand_total_incl_gst ?? finalQuote.final_total_price)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>
      )}

      <BidDeskToolsSection jobId={jobId} copperRate={cuRate} aluminiumRate={alRate} />

      <textarea
        readOnly
        value={draftResponse}
        rows={16}
        style={{
          width: '100%', background: '#0f172a', border: '1px solid #334155',
          borderRadius: 6, color: '#cbd5e1', padding: '14px', fontSize: 12.5,
          fontFamily: 'monospace', resize: 'vertical', lineHeight: 1.6, boxSizing: 'border-box',
        }}
      />
    </div>
  )
}

const card: React.CSSProperties = { background: '#1e293b', borderRadius: 12, padding: 24, marginBottom: 20, border: '1px solid #334155' }
const heading: React.CSSProperties = { fontSize: 18, fontWeight: 700, color: '#f8fafc', margin: 0 }
const quoteBox: React.CSSProperties = {
  background: '#0f172a', borderRadius: 8, padding: 16, marginBottom: 16, border: '1px solid #334155',
}
const th: React.CSSProperties = { textAlign: 'left', padding: '7px 6px', color: '#64748b', fontWeight: 600 }
const td: React.CSSProperties = { padding: '8px 6px', color: '#cbd5e1' }
const cLbl: React.CSSProperties = { display: 'block', fontSize: 10.5, color: '#94a3b8', marginBottom: 3 }
const cInp: React.CSSProperties = {
  width: '100%', background: '#1e293b', border: '1px solid #334155', borderRadius: 5,
  color: '#f8fafc', padding: '6px 8px', fontSize: 12.5, boxSizing: 'border-box',
}
const cellInp: React.CSSProperties = {
  background: '#1e293b', border: '1px solid #475569', borderRadius: 4,
  color: '#f8fafc', padding: '3px 6px', fontSize: 12, textAlign: 'right',
}
const repriceBtn: React.CSSProperties = {
  background: '#f59e0b', color: '#0f172a', border: 'none', borderRadius: 6,
  padding: '7px 14px', fontSize: 12.5, fontWeight: 700, cursor: 'pointer',
}
const exportBtnZip: React.CSSProperties = {
  background: '#7c3aed', color: '#fff', borderRadius: 6, padding: '7px 13px',
  textDecoration: 'none', fontSize: 12, fontWeight: 700,
}
const exportBtnPrimary: React.CSSProperties = {
  background: '#059669', color: '#fff', borderRadius: 6, padding: '7px 12px',
  textDecoration: 'none', fontSize: 12, fontWeight: 600,
}
const exportBtnSecondary: React.CSSProperties = {
  background: '#4f46e5', color: '#fff', borderRadius: 6, padding: '7px 12px',
  textDecoration: 'none', fontSize: 12, fontWeight: 600,
}
const copyBtn: React.CSSProperties = {
  border: '1px solid #6366f1', borderRadius: 6, padding: '6px 11px',
  background: 'transparent', color: '#818cf8', cursor: 'pointer', fontSize: 12,
}
