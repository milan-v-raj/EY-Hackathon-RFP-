import type { PqrReport } from '../../api/types'

export function PqrScorecard({ report }: { report: PqrReport | null }) {
  if (!report) return null

  const palette =
    report.decision === 'GO'
      ? { bg: '#052e16', border: '#22c55e88', fg: '#4ade80', label: 'GO — QUALIFIED TO BID' }
      : report.decision === 'CONDITIONAL_GO'
        ? { bg: '#451a03', border: '#f59e0b88', fg: '#fbbf24', label: 'CONDITIONAL GO — REVIEW WARNINGS' }
        : { bg: '#450a0a', border: '#ef444488', fg: '#f87171', label: 'NO-GO — ELIGIBILITY DISQUALIFIER' }

  return (
    <div style={{ background: '#0f172a', border: `1px solid ${palette.border}`, borderRadius: 10, padding: 16, marginBottom: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10, marginBottom: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span style={{ background: palette.bg, color: palette.fg, border: `1px solid ${palette.border}`, borderRadius: 6, padding: '4px 10px', fontSize: 12, fontWeight: 700 }}>
            {palette.label}
          </span>
          <span style={{ fontSize: 14, fontWeight: 700, color: '#f8fafc' }}>
            PQR Eligibility Score: {report.score}/100
          </span>
        </div>
        <span style={{ fontSize: 11.5, color: '#94a3b8' }}>
          Evaluated for <strong>{report.company_name}</strong> (Max Tender Voltage: {report.max_voltage_required_kv} kV)
        </span>
      </div>

      <p style={{ fontSize: 12.5, color: '#cbd5e1', margin: '0 0 12px' }}>{report.recommendation}</p>

      <div style={{ overflowX: 'auto', marginBottom: 10 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid #334155', color: '#64748b', textAlign: 'left' }}>
              <th style={{ padding: '5px 8px' }}>PQR Criterion</th>
              <th style={{ padding: '5px 8px' }}>Tender Requirement</th>
              <th style={{ padding: '5px 8px' }}>Factory / Vault Status</th>
              <th style={{ padding: '5px 8px' }}>Result</th>
            </tr>
          </thead>
          <tbody>
            {report.checks.map((ch, idx) => {
              const stColor = ch.status === 'PASS' ? '#4ade80' : ch.status === 'WARN' ? '#fbbf24' : '#f87171'
              return (
                <tr key={idx} style={{ borderBottom: '1px solid #1e293b' }}>
                  <td style={{ padding: '6px 8px', color: '#f1f5f9', fontWeight: 500 }}>{ch.criterion}</td>
                  <td style={{ padding: '6px 8px', color: '#94a3b8' }}>{ch.required}</td>
                  <td style={{ padding: '6px 8px', color: '#cbd5e1' }}>
                    {ch.company_status}
                    <div style={{ fontSize: 11, color: '#64748b' }}>{ch.detail}</div>
                  </td>
                  <td style={{ padding: '6px 8px', fontWeight: 700, color: stColor }}>{ch.status}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {report.matched_certificates && report.matched_certificates.length > 0 && (
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 11, color: '#94a3b8', fontWeight: 600 }}>Auto-Bundled Vault Certificates ({report.matched_certificates.length}):</span>
          {report.matched_certificates.map((c) => (
            <span
              key={c.cert_id}
              style={{ fontSize: 11, background: '#1e293b', border: '1px solid #334155', color: '#a5b4fc', padding: '2px 8px', borderRadius: 4 }}
            >
              {c.standard_code} ({c.certificate_no})
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
