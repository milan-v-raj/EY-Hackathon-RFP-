import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuthStore } from '../../store/authStore'
import type { SchedulerStatus } from '../../api/types'

const SAMPLE_GEM_EMAIL = {
  sender: 'noreply-bids@gem.gov.in',
  subject: '[GeM Bid Alert] GEM/2026/B/6842109 — Supply of 11kV 3C x 300 sq.mm XLPE Armoured Power Cable',
  body: `Dear Registered OEM Vendor,

A new tender matching your HSN 8544 Cable category has been published on Government e-Marketplace (GeM):
Bid No: GEM/2026/B/6842109
Organisation Chain: Ministry of Power / NTPC Renewable Energy Limited
Item Category: 11kV (E), 3 Core, 300 sq.mm Aluminium XLPE Armoured Power Cable (A2XFY, IS 7098 Part-2) — Qty: 12,000 meters
Estimated Value: Rs. 8.40 Crore
EMD Amount: Rs. 15,00,000
Bid End Date: 2027-01-18
Portal Link: https://bidplus.gem.gov.in/showbiddetail?bid_no=GEM/2026/B/6842109`,
}

const SAMPLE_CORRIGENDUM_EMAIL = {
  sender: 'eproc-alerts@nic.in',
  subject: 'CORRIGENDUM-1: Date Extended — CPPP Tender ID 2026_PGCIL_891204_1 (33kV XLPE Cable)',
  body: `Notice of Corrigendum / Extension of Due Date:
Tender ID: 2026_PGCIL_891204_1
Organisation Chain: Power Grid Corporation of India Limited (PGCIL)
Work Description: Supply of 33kV 3C x 240 sq.mm XLPE Armoured Cable (A2XWY) with CPRI Type Test
Revised Due Date: 2027-01-25
EMD: Rs. 22,50,000
Portal Link: https://eprocure.gov.in/eprocure/app`,
}

export function SchedulerEmailPanel() {
  const { user } = useAuthStore()
  const canControl = Boolean(user?.permissions?.can_trigger_scheduler)
  const [status, setStatus] = useState<SchedulerStatus | null>(null)
  const [intervalMin, setIntervalMin] = useState(240)
  const [triggering, setTriggering] = useState(false)
  const [sender, setSender] = useState(SAMPLE_GEM_EMAIL.sender)
  const [subject, setSubject] = useState(SAMPLE_GEM_EMAIL.subject)
  const [body, setBody] = useState(SAMPLE_GEM_EMAIL.body)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const loadStatus = async () => {
    try {
      const res = await api.getSchedulerStatus()
      setStatus(res)
      setIntervalMin(res.interval_minutes)
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  useEffect(() => {
    loadStatus()
  }, [])

  const handleToggle = async () => {
    if (!status) return
    setErr('')
    try {
      const updated = await api.updateSchedulerConfig({ enabled: !status.enabled, interval_minutes: intervalMin })
      setStatus(updated)
      setMsg(`Standing portal scheduler ${updated.enabled ? 'ENABLED' : 'PAUSED'}.`)
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  const handleTrigger = async () => {
    setTriggering(true)
    setErr('')
    setMsg('')
    try {
      const res = await api.triggerScheduler()
      setMsg(`Harvest complete (${res.run_id}): ${res.tenders_found} tender(s) synced, ${res.corrigenda_detected} corrigendum alert(s).`)
      await loadStatus()
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    } finally {
      setTriggering(false)
    }
  }

  const handleIngestEmail = async () => {
    setErr('')
    setMsg('')
    try {
      const res = await api.ingestEmailAlert({ sender, subject, body })
      setMsg(
        `Ingested '${res.tender.title}' into Live Tender Inbox (Portal: ${res.tender.portal.toUpperCase()}${res.tender.corrigendum_detected ? ' • CORRIGENDUM FLAGGED' : ''}). Switch to Bid Workbench → Live Tender Inbox to bid on it!`,
      )
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {msg && <div style={{ background: '#052e16', border: '1px solid #22c55e66', color: '#86efac', padding: '9px 12px', borderRadius: 6, fontSize: 12.5 }}>{msg}</div>}
      {err && <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '9px 12px', borderRadius: 6, fontSize: 12.5 }}>{err}</div>}

      {/* Standing Portal Scheduler Card */}
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
          <div>
            <h2 style={heading}>Standing Background Portal Harvester & Corrigendum Watcher</h2>
            <p style={{ fontSize: 12, color: '#94a3b8', margin: '4px 0 0' }}>
              Autonomously polls public PSU portals + configured vendor IMAP mailbox in the background and tracks deadline/corrigendum changes.
            </p>
          </div>
          {status && (
            <span style={{
              background: status.enabled ? '#052e16' : '#334155',
              color: status.enabled ? '#4ade80' : '#cbd5e1',
              padding: '4px 12px', borderRadius: 999, fontSize: 11.5, fontWeight: 700,
            }}>
              {status.enabled ? '● SCHEDULER ACTIVE' : '○ PAUSED'}
            </span>
          )}
        </div>

        {status && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 10, marginBottom: 14 }}>
            <div style={statBox}>
              <div style={statLbl}>Polling Interval</div>
              <div style={statVal}>{status.interval_minutes} min</div>
            </div>
            <div style={statBox}>
              <div style={statLbl}>Last Run (UTC)</div>
              <div style={statVal}>{status.last_run_at ? status.last_run_at.slice(0, 19).replace('T', ' ') : 'Pending first cycle'}</div>
            </div>
            <div style={statBox}>
              <div style={statLbl}>Next Scheduled Run</div>
              <div style={statVal}>{status.next_run_at ? status.next_run_at.slice(0, 19).replace('T', ' ') : 'Paused'}</div>
            </div>
            <div style={statBox}>
              <div style={statLbl}>Vendor IMAP Mailbox</div>
              <div style={statVal}>{status.imap_configured ? 'Connected (IMAP4_SSL)' : 'Webhook / Paste Mode'}</div>
            </div>
          </div>
        )}

        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 16 }}>
          <label style={{ fontSize: 12, color: '#94a3b8' }}>Interval (min):</label>
          <input
            type="number"
            min={5}
            max={1440}
            value={intervalMin}
            onChange={(e) => setIntervalMin(Number(e.target.value))}
            disabled={!canControl}
            style={{ ...inp, width: 90, marginBottom: 0 }}
          />
          <button onClick={handleToggle} disabled={!canControl} style={secBtn}>
            {status?.enabled ? 'Pause Scheduler' : 'Enable Scheduler'}
          </button>
          <button onClick={handleTrigger} disabled={!canControl || triggering} style={primaryBtn}>
            {triggering ? 'Running Portal Harvest...' : '▶ Run Harvest Cycle Now'}
          </button>
        </div>

        {status && status.recent_runs.length > 0 && (
          <div>
            <p style={{ fontSize: 12, color: '#94a3b8', fontWeight: 600, marginBottom: 6 }}>Recent Harvest Telemetry:</p>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid #334155', color: '#64748b', textAlign: 'left' }}>
                  <th style={th}>Run ID</th>
                  <th style={th}>Trigger</th>
                  <th style={th}>Portals</th>
                  <th style={th}>Tenders</th>
                  <th style={th}>Corrigenda</th>
                  <th style={th}>Status</th>
                  <th style={th}>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {status.recent_runs.map((r) => (
                  <tr key={r.run_id} style={{ borderBottom: '1px solid #0f172a' }}>
                    <td style={{ ...td, fontFamily: 'monospace' }}>{r.run_id}</td>
                    <td style={td}>{r.trigger_type}</td>
                    <td style={td}>{r.portals.join(', ')}</td>
                    <td style={td}>{r.tenders_found}</td>
                    <td style={td}>{r.corrigenda_detected}</td>
                    <td style={{ ...td, color: r.status === 'SUCCESS' ? '#4ade80' : '#f87171', fontWeight: 600 }}>{r.status}</td>
                    <td style={td}>{r.started_at.slice(0, 19).replace('T', ' ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Vendor Email-Alert Ingestion Card */}
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 12 }}>
          <div>
            <h2 style={heading}>Official Vendor Email-Alert Ingestion (GeM / CPPP / NIC / IREPS)</h2>
            <p style={{ fontSize: 12, color: '#94a3b8', margin: '4px 0 0' }}>
              100% CAPTCHA-free compliant ingestion: forward official portal alert emails via IMAP or webhook (`POST /api/tenders/email-ingest`), or test below.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              onClick={() => {
                setSender(SAMPLE_GEM_EMAIL.sender)
                setSubject(SAMPLE_GEM_EMAIL.subject)
                setBody(SAMPLE_GEM_EMAIL.body)
              }}
              style={secBtn}
            >
              Load Sample GeM Alert
            </button>
            <button
              onClick={() => {
                setSender(SAMPLE_CORRIGENDUM_EMAIL.sender)
                setSubject(SAMPLE_CORRIGENDUM_EMAIL.subject)
                setBody(SAMPLE_CORRIGENDUM_EMAIL.body)
              }}
              style={secBtn}
            >
              Load Corrigendum Alert
            </button>
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 2fr', gap: 10, marginBottom: 10 }}>
          <div>
            <label style={lbl}>From (Sender)</label>
            <input value={sender} onChange={(e) => setSender(e.target.value)} style={inp} />
          </div>
          <div>
            <label style={lbl}>Email Subject</label>
            <input value={subject} onChange={(e) => setSubject(e.target.value)} style={inp} />
          </div>
        </div>
        <label style={lbl}>Alert Email Body</label>
        <textarea
          rows={7}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          style={{ ...inp, fontFamily: 'monospace', resize: 'vertical' }}
        />
        <button onClick={handleIngestEmail} style={primaryBtn}>
          Parse & Ingest Alert into Live Tender Inbox →
        </button>
      </div>
    </div>
  )
}

const card: React.CSSProperties = { background: '#1e293b', borderRadius: 12, padding: 22, border: '1px solid #334155' }
const heading: React.CSSProperties = { fontSize: 17, fontWeight: 700, color: '#f8fafc', margin: 0 }
const statBox: React.CSSProperties = { background: '#0f172a', border: '1px solid #334155', borderRadius: 8, padding: '10px 12px' }
const statLbl: React.CSSProperties = { fontSize: 11, color: '#64748b', marginBottom: 3 }
const statVal: React.CSSProperties = { fontSize: 13, fontWeight: 600, color: '#e2e8f0' }
const lbl: React.CSSProperties = { display: 'block', fontSize: 11.5, color: '#94a3b8', marginBottom: 4 }
const inp: React.CSSProperties = {
  width: '100%', background: '#0f172a', border: '1px solid #334155', borderRadius: 6,
  color: '#f8fafc', padding: '8px 10px', fontSize: 12.5, marginBottom: 10, boxSizing: 'border-box',
}
const primaryBtn: React.CSSProperties = {
  background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 6,
  padding: '8px 16px', fontSize: 13, fontWeight: 600, cursor: 'pointer',
}
const secBtn: React.CSSProperties = {
  background: '#0f172a', color: '#cbd5e1', border: '1px solid #475569', borderRadius: 6,
  padding: '7px 12px', fontSize: 12, cursor: 'pointer',
}
const th: React.CSSProperties = { padding: '6px 8px', fontWeight: 600 }
const td: React.CSSProperties = { padding: '7px 8px', color: '#cbd5e1' }
