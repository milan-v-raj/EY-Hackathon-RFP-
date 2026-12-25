import { useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { MtoEstimateResponse, PreBidQuery, ReverseAuctionResponse } from '../../api/types'
import { useAuthStore } from '../../store/authStore'
import { useJobStore } from '../../store/jobStore'

function fmt(n: number | null | undefined) {
  return (n ?? 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

type ToolTab = 'prebid' | 'ra' | 'mto' | 'template'

export function BidDeskToolsSection({
  jobId,
  copperRate,
  aluminiumRate,
}: {
  jobId: string
  copperRate: number
  aluminiumRate: number
}) {
  const { selectedSku, finalQuote } = useJobStore()
  const { user } = useAuthStore()
  const canFillTemplate = user?.role === 'admin' || user?.role === 'commercial' || user?.role === 'engineer'

  const [tab, setTab] = useState<ToolTab>('prebid')

  // 1. Pre-Bid Queries
  const [queries, setQueries] = useState<PreBidQuery[]>([])

  // 2. Reverse Auction (RA) Simulator
  const [minMargin, setMinMargin] = useState(4.0)
  const [competitorL1, setCompetitorL1] = useState<string>('')
  const [decrementPct, setDecrementPct] = useState(0.5)
  const [raData, setRaData] = useState<ReverseAuctionResponse | null>(null)
  const [raLoading, setRaLoading] = useState(false)

  // 3. Make-to-Order (MTO) Parametric Cable BOM Estimator
  const [mtoSpec, setMtoSpec] = useState(
    '33kV 3C x 240 sq.mm Aluminium TR-XLPE Cable with Longitudinal Water-Blocking Tape and Anti-Termite Sheath',
  )
  const [mtoLength, setMtoLength] = useState(3000)
  const [mtoMargin, setMtoMargin] = useState(18.0)
  const [mtoRes, setMtoRes] = useState<MtoEstimateResponse | null>(null)
  const [mtoLoading, setMtoLoading] = useState(false)

  // 4. GePNIC / PSU BOQ Template Filler
  const tplRef = useRef<HTMLInputElement>(null)
  const [tplLoading, setTplLoading] = useState(false)
  const [tplMsg, setTplMsg] = useState('')
  const [tplErr, setTplErr] = useState('')

  useEffect(() => {
    api.getPreBidQueries(jobId).then((r) => setQueries(r.items)).catch(() => {})
    api.simulateReverseAuction(jobId, { min_margin_pct: 4.0, decrement_pct: 0.5 }).then(setRaData).catch(() => {})
  }, [jobId, finalQuote])

  const runRaSim = async () => {
    setRaLoading(true)
    try {
      const l1Num = competitorL1.trim() ? Number(competitorL1) : null
      const res = await api.simulateReverseAuction(jobId, {
        min_margin_pct: minMargin,
        competitor_l1_incl_gst: l1Num && l1Num > 0 ? l1Num : null,
        decrement_pct: decrementPct,
      })
      setRaData(res)
    } finally {
      setRaLoading(false)
    }
  }

  const runMto = async () => {
    if (!mtoSpec.trim()) return
    setMtoLoading(true)
    try {
      const res = await api.estimateMtoCable({
        description: mtoSpec,
        copper_inr_per_kg: copperRate,
        aluminium_inr_per_kg: aluminiumRate,
        length_m: mtoLength,
        margin_pct: mtoMargin,
      })
      setMtoRes(res)
    } finally {
      setMtoLoading(false)
    }
  }

  const handleFillTemplate = async () => {
    const file = tplRef.current?.files?.[0]
    if (!file) {
      setTplErr('Please choose an official .xlsx / .xlsm BOQ template first.')
      return
    }
    setTplLoading(true)
    setTplMsg('')
    setTplErr('')
    try {
      const res = await api.fillBoqTemplate(jobId, file)
      const url = URL.createObjectURL(res.blob)
      const a = document.createElement('a')
      a.href = url
      a.download = res.filename
      a.click()
      URL.revokeObjectURL(url)
      setTplMsg(
        `Downloaded ${res.filename} — Auto-filled ${res.rowsFilled} rate cell(s), skipped ${res.unmatchedRows} non-matching row(s), and preserved ${res.formulasPreserved} formula cell(s).`,
      )
    } catch (e) {
      setTplErr(String(e instanceof Error ? e.message : e))
    } finally {
      setTplLoading(false)
    }
  }

  return (
    <div style={{ background: '#0f172a', border: '1px solid #4f46e566', borderRadius: 10, padding: 16, marginBottom: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
        <span style={{ fontSize: 13.5, fontWeight: 700, color: '#c7d2fe' }}>
          Bid-Desk Engineering & Auction Suite (v3.5)
        </span>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {(
            [
              ['prebid', `Pre-Bid Queries (${queries.length})`],
              ['ra', 'Reverse Auction (RA) Floor'],
              ['mto', 'Make-to-Order (MTO) BOM Coster'],
              ['template', 'Fill Govt Excel BOQ Template'],
            ] as [ToolTab, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              style={{
                border: `1px solid ${tab === id ? '#6366f1' : '#334155'}`,
                background: tab === id ? '#4f46e5' : '#1e293b',
                color: tab === id ? '#fff' : '#cbd5e1',
                borderRadius: 6,
                padding: '5px 11px',
                fontSize: 11.5,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* 1. Pre-Bid Query Generator */}
      {tab === 'prebid' && (
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
            <span style={{ fontSize: 12, color: '#94a3b8' }}>
              Auto-drafted utility clarifications from unverified GTP clauses, technical deviations, BOQ gaps, and PQR checks (also bundled in Submission ZIP):
            </span>
            <a href={api.exportPreBidQueriesUrl(jobId)} download style={dlBtn}>
              ⬇ Download Utility Pre-Bid Queries (.xlsx)
            </a>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                  <th style={th}>#</th>
                  <th style={th}>Priority</th>
                  <th style={th}>Clause / Ref</th>
                  <th style={th}>Identified Issue</th>
                  <th style={th}>Formal Pre-Bid Query</th>
                </tr>
              </thead>
              <tbody>
                {queries.map((q) => (
                  <tr key={q.query_no} style={{ borderBottom: '1px solid #1e293b' }}>
                    <td style={{ ...td, fontFamily: 'monospace' }}>{q.query_no}</td>
                    <td style={td}>
                      <span style={{
                        fontSize: 10,
                        fontWeight: 700,
                        padding: '2px 6px',
                        borderRadius: 4,
                        background: q.priority === 'CRITICAL' ? '#450a0a' : q.priority === 'HIGH' ? '#451a03' : '#1e3a5f',
                        color: q.priority === 'CRITICAL' ? '#fca5a5' : q.priority === 'HIGH' ? '#fbbf24' : '#93c5fd',
                      }}>
                        {q.priority}
                      </span>
                    </td>
                    <td style={{ ...td, color: '#a5b4fc', whiteSpace: 'nowrap' }}>{q.clause_ref}</td>
                    <td style={{ ...td, color: '#e2e8f0' }}>{q.tender_issue}</td>
                    <td style={{ ...td, color: '#cbd5e1' }}>{q.bidder_query}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 2. Reverse Auction (RA) Floor-Price & Live L1 Simulator */}
      {tab === 'ra' && (
        <div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 10, marginBottom: 12 }}>
            <div>
              <label style={lbl}>Board Floor Margin (%)</label>
              <input type="number" step="0.5" value={minMargin} onChange={(e) => setMinMargin(Number(e.target.value))} style={inp} />
            </div>
            <div>
              <label style={lbl}>Live Competitor L1 Bid (₹ Incl. GST)</label>
              <input
                type="number"
                placeholder="e.g. enter L1 price to test"
                value={competitorL1}
                onChange={(e) => setCompetitorL1(e.target.value)}
                style={inp}
              />
            </div>
            <div>
              <label style={lbl}>RA Decrement Step (%)</label>
              <input type="number" step="0.1" value={decrementPct} onChange={(e) => setDecrementPct(Number(e.target.value))} style={inp} />
            </div>
            <div style={{ display: 'flex', alignItems: 'flex-end' }}>
              <button onClick={runRaSim} disabled={raLoading} style={actBtn}>
                {raLoading ? 'Simulating...' : 'Simulate RA Floor / L1'}
              </button>
            </div>
          </div>

          {raData && (
            <>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(175px, 1fr))', gap: 8, marginBottom: 12 }}>
                <div style={kpi}>
                  <div style={kpiLbl}>Hard Cost Break-Even (Incl. GST)</div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: '#cbd5e1' }}>₹{fmt(raData.hard_cost_incl_gst)}</div>
                </div>
                <div style={kpi}>
                  <div style={kpiLbl}>Walk-Away Floor ({raData.min_margin_pct}% Margin)</div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: '#f87171' }}>₹{fmt(raData.walk_away_floor_incl_gst)}</div>
                </div>
                <div style={kpi}>
                  <div style={kpiLbl}>RA Discount Headroom</div>
                  <div style={{ fontSize: 14, fontWeight: 700, color: '#4ade80' }}>
                    ₹{fmt(raData.ra_headroom_incl_gst)} ({raData.ra_headroom_pct}%)
                  </div>
                </div>
              </div>

              {raData.l1_analysis && (
                <div style={{
                  padding: '9px 12px',
                  borderRadius: 6,
                  marginBottom: 12,
                  fontSize: 12,
                  background: raData.l1_analysis.verdict === 'SAFE_TO_BID' ? '#052e16' : raData.l1_analysis.verdict === 'THIN_MARGIN_WARN' ? '#451a03' : '#450a0a',
                  border: `1px solid ${raData.l1_analysis.verdict === 'SAFE_TO_BID' ? '#22c55e66' : raData.l1_analysis.verdict === 'THIN_MARGIN_WARN' ? '#f59e0b66' : '#ef444466'}`,
                  color: raData.l1_analysis.verdict === 'SAFE_TO_BID' ? '#86efac' : raData.l1_analysis.verdict === 'THIN_MARGIN_WARN' ? '#fde68a' : '#fca5a5',
                }}>
                  <strong>[{raData.l1_analysis.verdict}]</strong> {raData.l1_analysis.recommendation}
                </div>
              )}

              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11.5 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                      <th style={th}>RA Round</th>
                      <th style={{ ...th, textAlign: 'right' }}>Counter-Bid (Incl. GST)</th>
                      <th style={{ ...th, textAlign: 'right' }}>Ex-GST Bid</th>
                      <th style={{ ...th, textAlign: 'right' }}>Net Margin %</th>
                      <th style={{ ...th, textAlign: 'right' }}>Net Profit (INR)</th>
                      <th style={th}>Guardrail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {raData.decrement_ladder.map((r) => (
                      <tr key={r.round} style={{ borderBottom: '1px solid #1e293b' }}>
                        <td style={{ ...td, fontFamily: 'monospace' }}>Round {r.round}</td>
                        <td style={{ ...td, textAlign: 'right', fontWeight: 600 }}>₹{fmt(r.bid_incl_gst)}</td>
                        <td style={{ ...td, textAlign: 'right' }}>₹{fmt(r.bid_ex_gst)}</td>
                        <td style={{ ...td, textAlign: 'right', color: r.status === 'FLOOR_REACHED' ? '#f87171' : '#4ade80' }}>{r.net_margin_pct}%</td>
                        <td style={{ ...td, textAlign: 'right' }}>₹{fmt(r.net_profit_inr)}</td>
                        <td style={td}>{r.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* 3. Make-to-Order (MTO) Parametric Cable BOM & Cost Estimator */}
      {tab === 'mto' && (
        <div>
          <p style={{ fontSize: 12, color: '#94a3b8', margin: '0 0 8px' }}>
            When no standard catalog SKU fits a custom utility GTP, estimate exact IS 8130 / IS 7098 raw-material BOM weights & Ex-Works cost from live LME Copper (₹{copperRate}/kg) & Aluminium (₹{aluminiumRate}/kg):
          </p>
          {selectedSku.length > 0 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
              <span style={{ fontSize: 11, color: '#64748b' }}>Load BOQ Item:</span>
              {selectedSku.slice(0, 4).map((s, idx) => (
                <button
                  key={idx}
                  onClick={() => {
                    setMtoSpec(s.rfp_item_name)
                    if (s.quantity && s.quantity > 0) setMtoLength(s.quantity)
                  }}
                  style={{ background: '#1e293b', border: '1px solid #334155', color: '#cbd5e1', borderRadius: 4, padding: '2px 8px', fontSize: 11, cursor: 'pointer' }}
                >
                  Line {s.line_no ?? idx + 1}: {s.rfp_item_name.slice(0, 34)}…
                </button>
              ))}
            </div>
          )}
          <div style={{ display: 'grid', gridTemplateColumns: '2fr 100px 100px auto', gap: 8, marginBottom: 12 }}>
            <input value={mtoSpec} onChange={(e) => setMtoSpec(e.target.value)} style={inp} placeholder="Enter custom cable specification..." />
            <input type="number" value={mtoLength} onChange={(e) => setMtoLength(Number(e.target.value))} style={inp} title="Length (m)" />
            <input type="number" value={mtoMargin} onChange={(e) => setMtoMargin(Number(e.target.value))} style={inp} title="Margin (%)" />
            <button onClick={runMto} disabled={mtoLoading} style={actBtn}>
              {mtoLoading ? 'Computing...' : 'Compute MTO BOM'}
            </button>
          </div>

          {mtoRes && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 10 }}>
              <div style={kpi}>
                <div style={kpiLbl}>Parsed Cable Design (OD ~{mtoRes.parsed_design.approx_overall_diameter_mm} mm)</div>
                <div style={{ fontSize: 12, color: '#e2e8f0', lineHeight: 1.6 }}>
                  {mtoRes.parsed_design.voltage_kv} kV • {mtoRes.parsed_design.cores}C × {mtoRes.parsed_design.cross_section_sqmm} sq.mm {mtoRes.parsed_design.conductor_material}<br />
                  Insulation: {mtoRes.parsed_design.insulation} ({mtoRes.parsed_design.insulation_thickness_mm} mm) • Armour: {mtoRes.parsed_design.armour_type}<br />
                  {mtoRes.parsed_design.special_features.length > 0 && (
                    <span style={{ color: '#c084fc' }}>Specials: {mtoRes.parsed_design.special_features.join(', ')}</span>
                  )}
                </div>
              </div>
              <div style={kpi}>
                <div style={kpiLbl}>IS 8130 / IS 7098 BOM Weights (kg/km)</div>
                <div style={{ fontSize: 11.5, color: '#cbd5e1', fontFamily: 'monospace', lineHeight: 1.6 }}>
                  Conductor Metal: {mtoRes.bom_weights_kg_per_km.conductor_metal} kg/km<br />
                  Insulation: {mtoRes.bom_weights_kg_per_km.insulation_compound} kg/km | Screen: {mtoRes.bom_weights_kg_per_km.metallic_screen}<br />
                  Armour: {mtoRes.bom_weights_kg_per_km.armour} | Sheath: {mtoRes.bom_weights_kg_per_km.inner_and_outer_sheath}<br />
                  <strong>Total Weight: {mtoRes.bom_weights_kg_per_km.total_cable_weight_kg_km} kg/km ({mtoRes.order_summary.total_weight_mt} MT)</strong>
                </div>
              </div>
              <div style={kpi}>
                <div style={kpiLbl}>MTO Unit & Order Valuation (INR)</div>
                <div style={{ fontSize: 12, color: '#cbd5e1', lineHeight: 1.6 }}>
                  Ex-Works Cost: <strong>₹{fmt(mtoRes.cost_breakdown_inr_per_m.ex_works_unit_cost)}/m</strong><br />
                  Quoted Rate ({mtoRes.order_summary.margin_pct}%): <strong style={{ color: '#4ade80' }}>₹{fmt(mtoRes.cost_breakdown_inr_per_m.quoted_unit_price)}/m</strong><br />
                  Packing: {mtoRes.order_summary.estimated_drums} drums @ {mtoRes.order_summary.drum_length_m} m<br />
                  Landed Incl. GST: <strong style={{ color: '#818cf8' }}>₹{fmt(mtoRes.order_summary.total_quoted_incl_gst_inr)}</strong>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* 4. Official GePNIC / Utility Excel BOQ Template Filler */}
      {tab === 'template' && (
        <div>
          <p style={{ fontSize: 12, color: '#94a3b8', margin: '0 0 10px' }}>
            Upload an official GePNIC / PSU <code>.xlsx</code> or <code>.xlsm</code> BOQ template. The platform auto-matches cable rows and fills ONLY Basic Unit Rate (and GST %) cells without touching existing formulas, merged headers, or totals:
          </p>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <input ref={tplRef} type="file" accept=".xlsx,.xlsm" style={{ ...inp, width: 'auto', flex: 1 }} />
            <button onClick={handleFillTemplate} disabled={tplLoading || !canFillTemplate} style={{ ...actBtn, opacity: canFillTemplate ? 1 : 0.45 }}>
              {tplLoading ? 'Filling BOQ Rates...' : '⬆ Auto-Fill & Download Official BOQ (.xlsx)'}
            </button>
          </div>
          {tplMsg && <div style={{ marginTop: 8, background: '#052e16', border: '1px solid #22c55e66', color: '#86efac', padding: '7px 10px', borderRadius: 6, fontSize: 12 }}>{tplMsg}</div>}
          {tplErr && <div style={{ marginTop: 8, background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '7px 10px', borderRadius: 6, fontSize: 12 }}>{tplErr}</div>}
        </div>
      )}
    </div>
  )
}

const th: React.CSSProperties = { padding: '6px 8px', fontWeight: 600 }
const td: React.CSSProperties = { padding: '7px 8px', color: '#cbd5e1', verticalAlign: 'top' }
const lbl: React.CSSProperties = { display: 'block', fontSize: 10.5, color: '#94a3b8', marginBottom: 3 }
const inp: React.CSSProperties = {
  width: '100%', background: '#1e293b', border: '1px solid #334155', borderRadius: 5,
  color: '#f8fafc', padding: '6px 8px', fontSize: 12, boxSizing: 'border-box',
}
const actBtn: React.CSSProperties = {
  background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 6,
  padding: '7px 14px', fontSize: 12, fontWeight: 600, cursor: 'pointer', whiteSpace: 'nowrap',
}
const dlBtn: React.CSSProperties = {
  background: '#059669', color: '#fff', borderRadius: 6, padding: '6px 12px',
  textDecoration: 'none', fontSize: 11.5, fontWeight: 600,
}
const kpi: React.CSSProperties = {
  background: '#1e293b', border: '1px solid #334155', borderRadius: 7, padding: '9px 11px',
}
const kpiLbl: React.CSSProperties = { fontSize: 10.5, color: '#94a3b8', marginBottom: 4, fontWeight: 600 }
