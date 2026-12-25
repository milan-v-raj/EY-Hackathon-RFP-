import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import type { AuditLogEntry } from '../../api/types'

export function AuditTrailPanel() {
  const [logs, setLogs] = useState<AuditLogEntry[]>([])
  const [filter, setFilter] = useState('')
  const [loading, setLoading] = useState(false)

  const loadLogs = async (actionFilter?: string) => {
    setLoading(true)
    try {
      const res = await api.getAuditLogs(80, actionFilter || undefined)
      setLogs(res.items)
    } catch { /* ignore */ } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadLogs(filter)
  }, [filter])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* RBAC Matrix */}
      <div style={card}>
        <h2 style={{ ...heading, marginBottom: 10 }}>Role-Based Access Control (RBAC) Governance Matrix</h2>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
              <th style={th}>Role</th>
              <th style={th}>Tender Inbox & Upload</th>
              <th style={th}>Technical HITL Sign-Off</th>
              <th style={th}>Commercial Margin / Reprice</th>
              <th style={th}>Certificate Vault Edit</th>
              <th style={th}>Scheduler Controls</th>
            </tr>
          </thead>
          <tbody>
            {[
              ['ADMIN',      '✅', '✅', '✅', '✅', '✅'],
              ['SALES',      '✅', '🚫 Blocked (403)', '🚫 Blocked (403)', '👁 Read-Only', '✅'],
              ['ENGINEER',   '✅', '✅', '🚫 Blocked (403)', '✅', '👁 Read-Only'],
              ['COMMERCIAL', '✅', '🚫 Blocked (403)', '✅', '👁 Read-Only', '👁 Read-Only'],
            ].map((row) => (
              <tr key={row[0]} style={{ borderBottom: '1px solid #0f172a' }}>
                <td style={{ ...td, fontWeight: 700, color: '#a5b4fc' }}>{row[0]}</td>
                {row.slice(1).map((cell, i) => (
                  <td key={i} style={td}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Immutable Audit Trail */}
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 14 }}>
          <div>
            <h2 style={heading}>Immutable Audit Trail ({logs.length} events)</h2>
            <p style={{ fontSize: 12, color: '#94a3b8', margin: '4px 0 0' }}>
              Every login, HITL SKU override, margin/LME commercial reprice, vault mutation, export, and RBAC denial is permanently logged.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <select
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              style={{ background: '#0f172a', color: '#e2e8f0', border: '1px solid #334155', borderRadius: 6, padding: '6px 10px', fontSize: 12 }}
            >
              <option value="">All Actions</option>
              <option value="LOGIN_SUCCESS">LOGIN_SUCCESS</option>
              <option value="JOB_CREATED">JOB_CREATED</option>
              <option value="HITL_APPROVED">HITL_APPROVED</option>
              <option value="COMMERCIAL_REPRICED">COMMERCIAL_REPRICED</option>
              <option value="BID_EXPORTED">BID_EXPORTED</option>
              <option value="EMAIL_ALERT_INGESTED">EMAIL_ALERT_INGESTED</option>
              <option value="RBAC_DENIED">RBAC_DENIED</option>
            </select>
            <button
              onClick={() => loadLogs(filter)}
              style={{ background: '#0f172a', color: '#cbd5e1', border: '1px solid #475569', borderRadius: 6, padding: '6px 12px', fontSize: 12, cursor: 'pointer' }}
            >
              {loading ? 'Refreshing...' : '↻ Refresh'}
            </button>
          </div>
        </div>

        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                <th style={th}>Timestamp (UTC)</th>
                <th style={th}>User & Role</th>
                <th style={th}>Action</th>
                <th style={th}>Resource</th>
                <th style={th}>Details</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.log_id} style={{ borderBottom: '1px solid #0f172a' }}>
                  <td style={{ ...td, fontFamily: 'monospace', whiteSpace: 'nowrap', fontSize: 11 }}>
                    {l.timestamp.slice(0, 19).replace('T', ' ')}
                  </td>
                  <td style={td}>
                    <div style={{ color: '#f1f5f9' }}>{l.user_email}</div>
                    <span style={{ fontSize: 10, color: '#818cf8', fontWeight: 700 }}>{l.user_role.toUpperCase()}</span>
                  </td>
                  <td style={td}>
                    <span style={{
                      fontSize: 10.5, fontWeight: 700, padding: '2px 7px', borderRadius: 4,
                      background: l.action === 'RBAC_DENIED' || l.action === 'LOGIN_FAILED' ? '#450a0a' : '#1e3a5f',
                      color: l.action === 'RBAC_DENIED' || l.action === 'LOGIN_FAILED' ? '#fca5a5' : '#93c5fd',
                    }}>
                      {l.action}
                    </span>
                  </td>
                  <td style={{ ...td, fontFamily: 'monospace', fontSize: 11 }}>
                    {l.resource_type}{l.resource_id ? `:${l.resource_id.slice(0, 10)}` : ''}
                  </td>
                  <td style={{ ...td, fontFamily: 'monospace', fontSize: 11, color: '#94a3b8' }}>
                    {JSON.stringify(l.details).slice(0, 140)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

const card: React.CSSProperties = { background: '#1e293b', borderRadius: 12, padding: 22, border: '1px solid #334155' }
const heading: React.CSSProperties = { fontSize: 17, fontWeight: 700, color: '#f8fafc', margin: 0 }
const th: React.CSSProperties = { padding: '7px 8px', fontWeight: 600 }
const td: React.CSSProperties = { padding: '8px 8px', color: '#cbd5e1', verticalAlign: 'top' }
