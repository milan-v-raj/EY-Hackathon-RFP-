import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import type { GoldenBenchmarkResponse, RejectedTenderItem } from '../../api/types'

export function VerificationBenchmarkPanel() {
  const [bench, setBench] = useState<GoldenBenchmarkResponse | null>(null)
  const [rejected, setRejected] = useState<RejectedTenderItem[]>([])
  const [running, setRunning] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const loadAll = async () => {
    try {
      const [bRes, rRes] = await Promise.all([api.getGoldenBenchmark(), api.getRejectedTenders(30)])
      setBench(bRes)
      setRejected(rRes.items)
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleRun = async () => {
    setRunning(true)
    setMsg('')
    setErr('')
    try {
      const res = await api.runGoldenBenchmark()
      setBench(res)
      setMsg(`Golden Benchmark completed in ${res.summary.duration_ms} ms (${res.summary.passed_cases}/${res.summary.total_cases} passed) and logged to Audit Trail.`)
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    } finally {
      setRunning(false)
    }
  }

  const handleReverifyTenders = async () => {
    setMsg('')
    setErr('')
    try {
      const res = await api.reverifyTenderLifecycles()
      setMsg(`Active-Lifecycle Check complete: ${res.active_count} active tender(s), ${res.archived_count} expired/archived (${res.newly_archived} newly archived).`)
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  const s = bench?.summary

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {msg && <div style={{ background: '#052e16', border: '1px solid #22c55e66', color: '#86efac', padding: '9px 12px', borderRadius: 6, fontSize: 12.5 }}>{msg}</div>}
      {err && <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '9px 12px', borderRadius: 6, fontSize: 12.5 }}>{err}</div>}

      {/* Golden Engineering & Completeness Benchmark */}
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
          <div>
            <h2 style={heading}>Golden Engineering, Semantic GTP & Completeness Benchmark (14 Cases)</h2>
            <p style={{ fontSize: 12, color: '#94a3b8', margin: '4px 0 0' }}>
              Continuously verifies Syntactic Top-1 SKU accuracy, 0.0% Unsafe Substitution Escape Rate, Hidden Semantic GTP Trap detection (`UNVERIFIED_IN_DATASHEET`), and BOQ Gap/Checksum/Grounding invariants.
            </p>
          </div>
          <button onClick={handleRun} disabled={running} style={primaryBtn}>
            {running ? 'Running 14-Case Suite...' : '▶ Run Golden Benchmark Suite'}
          </button>
        </div>

        {s && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(185px, 1fr))', gap: 10, marginBottom: 16 }}>
            <div style={kpiBox}>
              <div style={kpiLbl}>Unsafe Escape Rate (Target 0%)</div>
              <div style={{ ...kpiVal, color: s.unsafe_escape_rate_pct === 0 ? '#4ade80' : '#f87171' }}>
                {s.unsafe_escape_rate_pct}%
              </div>
            </div>
            <div style={kpiBox}>
              <div style={kpiLbl}>Syntactic Top-1 Precision</div>
              <div style={{ ...kpiVal, color: '#818cf8' }}>{s.syntactic_top1_accuracy_pct}%</div>
            </div>
            <div style={kpiBox}>
              <div style={kpiLbl}>Semantic GTP Trap Catch Rate</div>
              <div style={{ ...kpiVal, color: '#c084fc' }}>{s.semantic_trap_catch_rate_pct}%</div>
            </div>
            <div style={kpiBox}>
              <div style={kpiLbl}>BOQ & Lifecycle Catch Rate</div>
              <div style={{ ...kpiVal, color: '#38bdf8' }}>{s.completeness_catch_rate_pct}%</div>
            </div>
            <div style={kpiBox}>
              <div style={kpiLbl}>Overall Pass ({s.duration_ms} ms)</div>
              <div style={{ ...kpiVal, color: s.passed_cases === s.total_cases ? '#4ade80' : '#fbbf24' }}>
                {s.passed_cases}/{s.total_cases} ({s.overall_pass_rate_pct}%)
              </div>
            </div>
          </div>
        )}

        {bench && (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                  <th style={th}>ID</th>
                  <th style={th}>Verification Dimension</th>
                  <th style={th}>Test Scenario / Adversarial Trap</th>
                  <th style={th}>Expected Invariant</th>
                  <th style={th}>Observed Output</th>
                  <th style={th}>Verdict</th>
                </tr>
              </thead>
              <tbody>
                {bench.cases.map((c) => (
                  <tr key={c.case_id} style={{ borderBottom: '1px solid #0f172a' }}>
                    <td style={{ ...td, fontFamily: 'monospace', color: '#a5b4fc', fontWeight: 700 }}>{c.case_id}</td>
                    <td style={{ ...td, fontSize: 10.5, fontFamily: 'monospace', color: '#94a3b8' }}>{c.category}</td>
                    <td style={{ ...td, color: '#f1f5f9' }}>{c.description}</td>
                    <td style={{ ...td, color: '#94a3b8', fontSize: 11.5 }}>{c.expected}</td>
                    <td style={{ ...td, fontFamily: 'monospace', fontSize: 11.5 }}>{c.actual}</td>
                    <td style={td}>
                      <span style={{
                        background: c.passed ? '#052e16' : '#450a0a',
                        color: c.passed ? '#4ade80' : '#f87171',
                        padding: '2px 8px', borderRadius: 4, fontSize: 10.5, fontWeight: 700,
                      }}>
                        {c.passed ? 'PASS' : 'FAIL'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Active-Tender Exclusivity & Rejected Portal Listings Audit */}
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
          <div>
            <h2 style={heading}>Discovery Exclusivity & Excluded Portal Listings Audit ({rejected.length})</h2>
            <p style={{ fontSize: 12, color: '#94a3b8', margin: '4px 0 0' }}>
              Every portal listing excluded from the Active Inbox is logged below with its exclusion reason so coordinators can audit false negatives, alongside automatic past-deadline archival.
            </p>
          </div>
          <button onClick={handleReverifyTenders} style={secBtn}>
            ↻ Re-Verify Active Deadlines & Archive Expired Bids
          </button>
        </div>

        {rejected.length === 0 ? (
          <p style={{ fontSize: 12.5, color: '#64748b', margin: 0 }}>
            No non-cable portal listings recorded yet — run a live portal harvest cycle to populate excluded-listing audit entries.
          </p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                  <th style={th}>Portal</th>
                  <th style={th}>Excluded Listing Title</th>
                  <th style={th}>Exclusion Reason</th>
                  <th style={th}>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {rejected.map((r) => (
                  <tr key={r.reject_id} style={{ borderBottom: '1px solid #0f172a' }}>
                    <td style={{ ...td, fontWeight: 700, color: '#a5b4fc' }}>{r.portal.toUpperCase()}</td>
                    <td style={td}>{r.title}</td>
                    <td style={{ ...td, color: '#fbbf24' }}>{r.rejection_reason}</td>
                    <td style={{ ...td, fontFamily: 'monospace', fontSize: 11 }}>{r.rejected_at.slice(0, 19).replace('T', ' ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Production HITL Override Feedback Loop */}
      {bench && bench.production_feedback_cases.length > 0 && (
        <div style={card}>
          <h2 style={{ ...heading, marginBottom: 8 }}>
            Production HITL Override Feedback Loop ({bench.production_feedback_cases.length})
          </h2>
          <p style={{ fontSize: 12, color: '#94a3b8', margin: '0 0 10px' }}>
            Engineer SKU overrides captured from live bids for promotion into regression benchmark cases:
          </p>
          {bench.production_feedback_cases.map((fb, idx) => (
            <div key={idx} style={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 6, padding: '8px 12px', marginBottom: 6, fontSize: 12, fontFamily: 'monospace', color: '#cbd5e1' }}>
              {fb.timestamp.slice(0, 19)} • {fb.engineer} • Job {fb.job_id.slice(0, 8)} • Overrides: {JSON.stringify(fb.sku_overrides)}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

const card: React.CSSProperties = { background: '#1e293b', borderRadius: 12, padding: 22, border: '1px solid #334155' }
const heading: React.CSSProperties = { fontSize: 17, fontWeight: 700, color: '#f8fafc', margin: 0 }
const kpiBox: React.CSSProperties = { background: '#0f172a', border: '1px solid #334155', borderRadius: 8, padding: '10px 12px' }
const kpiLbl: React.CSSProperties = { fontSize: 11, color: '#94a3b8', marginBottom: 4 }
const kpiVal: React.CSSProperties = { fontSize: 18, fontWeight: 800 }
const primaryBtn: React.CSSProperties = {
  background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 6,
  padding: '8px 16px', fontSize: 13, fontWeight: 600, cursor: 'pointer',
}
const secBtn: React.CSSProperties = {
  background: '#0f172a', color: '#cbd5e1', border: '1px solid #475569', borderRadius: 6,
  padding: '7px 12px', fontSize: 12, cursor: 'pointer',
}
const th: React.CSSProperties = { padding: '7px 8px', fontWeight: 600 }
const td: React.CSSProperties = { padding: '8px 8px', color: '#cbd5e1', verticalAlign: 'top' }
