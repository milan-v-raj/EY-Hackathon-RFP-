import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useAuthStore } from '../../store/authStore'
import type { CertificateRecord, CompanyProfile } from '../../api/types'

export function CompanyVaultPanel() {
  const { user } = useAuthStore()
  const canEdit = Boolean(user?.permissions?.can_manage_vault)
  const [profile, setProfile] = useState<CompanyProfile | null>(null)
  const [certs, setCerts] = useState<CertificateRecord[]>([])
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  // New certificate form state
  const [newType, setNewType] = useState('BIS_LICENSE')
  const [newStd, setNewStd] = useState('IS 7098-2')
  const [newTitle, setNewTitle] = useState('')
  const [newIssuer, setNewIssuer] = useState('Bureau of Indian Standards (BIS)')
  const [newNo, setNewNo] = useState('')
  const [newValidUntil, setNewValidUntil] = useState('2029-12-31')
  const [newMaxKv, setNewMaxKv] = useState(33)

  const loadAll = async () => {
    try {
      const [pRes, cRes] = await Promise.all([api.getCompanyProfile(), api.getCertificates()])
      setProfile(pRes.profile)
      setCerts(cRes.items)
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleSaveProfile = async () => {
    if (!profile) return
    setSaving(true)
    setMsg('')
    setErr('')
    try {
      const res = await api.updateCompanyProfile(profile)
      setProfile(res.profile)
      setMsg('Factory capability profile updated and logged in audit trail.')
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    } finally {
      setSaving(false)
    }
  }

  const handleAddCert = async () => {
    if (!newTitle.trim() || !newNo.trim()) {
      setErr('Certificate Title and License/Report Number are required')
      return
    }
    setErr('')
    setMsg('')
    try {
      await api.saveCertificate({
        cert_type: newType,
        standard_code: newStd,
        title: newTitle.trim(),
        issuing_body: newIssuer.trim(),
        certificate_no: newNo.trim(),
        valid_until: newValidUntil,
        max_voltage_kv: newMaxKv,
      })
      setNewTitle('')
      setNewNo('')
      setMsg('Certificate added to Compliance Vault.')
      await loadAll()
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  const handleUploadPdf = async (certId: string, file: File | undefined) => {
    if (!file) return
    setErr('')
    try {
      await api.uploadCertificatePdf(certId, file)
      setMsg(`Attached PDF file to ${certId}. It will auto-bundle into Submission ZIP exports.`)
      await loadAll()
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  const handleDeleteCert = async (certId: string) => {
    try {
      await api.deleteCertificate(certId)
      await loadAll()
    } catch (e) {
      setErr(String(e instanceof Error ? e.message : e))
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {msg && <div style={{ background: '#052e16', border: '1px solid #22c55e66', color: '#86efac', padding: '9px 12px', borderRadius: 6, fontSize: 12.5 }}>{msg}</div>}
      {err && <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '9px 12px', borderRadius: 6, fontSize: 12.5 }}>{err}</div>}

      {/* Company Profile */}
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <div>
            <h2 style={heading}>OEM Manufacturing Capability Profile (PQR Baseline)</h2>
            <p style={{ fontSize: 12, color: '#94a3b8', margin: '4px 0 0' }}>
              Used by the automated PQR Go / No-Go engine to evaluate eligibility before bidding.
            </p>
          </div>
          {!canEdit && (
            <span style={{ fontSize: 11, background: '#334155', color: '#cbd5e1', padding: '4px 10px', borderRadius: 6 }}>
              Read-Only (Requires Engineer / Admin role)
            </span>
          )}
        </div>

        {profile && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 12 }}>
            <div>
              <label style={lbl}>Company Name</label>
              <input
                disabled={!canEdit}
                value={profile.company_name}
                onChange={(e) => setProfile({ ...profile, company_name: e.target.value })}
                style={inp}
              />
            </div>
            <div>
              <label style={lbl}>Max Voltage Ceiling (kV)</label>
              <input
                type="number"
                disabled={!canEdit}
                value={profile.max_voltage_kv}
                onChange={(e) => setProfile({ ...profile, max_voltage_kv: Number(e.target.value) })}
                style={inp}
              />
            </div>
            <div>
              <label style={lbl}>Annual Turnover (₹ Crore)</label>
              <input
                type="number"
                disabled={!canEdit}
                value={profile.annual_turnover_cr}
                onChange={(e) => setProfile({ ...profile, annual_turnover_cr: Number(e.target.value) })}
                style={inp}
              />
            </div>
            <div>
              <label style={lbl}>Past Supply Track Record (km)</label>
              <input
                type="number"
                disabled={!canEdit}
                value={profile.past_supply_km}
                onChange={(e) => setProfile({ ...profile, past_supply_km: Number(e.target.value) })}
                style={inp}
              />
            </div>
            <div>
              <label style={lbl}>Default Gross Margin (%)</label>
              <input
                type="number"
                step="0.5"
                disabled={!canEdit}
                value={profile.default_margin_pct}
                onChange={(e) => setProfile({ ...profile, default_margin_pct: Number(e.target.value) })}
                style={inp}
              />
            </div>
            <div>
              <label style={lbl}>Plant Locations</label>
              <input
                disabled={!canEdit}
                value={profile.plant_location}
                onChange={(e) => setProfile({ ...profile, plant_location: e.target.value })}
                style={inp}
              />
            </div>
          </div>
        )}

        {canEdit && (
          <button onClick={handleSaveProfile} disabled={saving} style={primaryBtn}>
            {saving ? 'Saving...' : 'Save Factory Profile'}
          </button>
        )}
      </div>

      {/* Certificate Vault */}
      <div style={card}>
        <h2 style={{ ...heading, marginBottom: 12 }}>Statutory Compliance & Type-Test Certificate Vault ({certs.length})</h2>
        <div style={{ overflowX: 'auto', marginBottom: 16 }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid #334155', color: '#94a3b8', textAlign: 'left' }}>
                <th style={th}>Standard</th>
                <th style={th}>Certificate Title & Issuing Body</th>
                <th style={th}>License / Report No.</th>
                <th style={th}>Max kV</th>
                <th style={th}>Valid Until</th>
                <th style={th}>Status</th>
                <th style={th}>PDF Attachment</th>
              </tr>
            </thead>
            <tbody>
              {certs.map((c) => {
                const st = c.computed_status || 'ACTIVE'
                const badgeBg = st === 'ACTIVE' ? '#052e16' : st === 'EXPIRING_SOON' ? '#451a03' : '#450a0a'
                const badgeFg = st === 'ACTIVE' ? '#4ade80' : st === 'EXPIRING_SOON' ? '#fbbf24' : '#f87171'
                return (
                  <tr key={c.cert_id} style={{ borderBottom: '1px solid #0f172a' }}>
                    <td style={{ ...td, fontFamily: 'monospace', color: '#a5b4fc', fontWeight: 700 }}>{c.standard_code}</td>
                    <td style={td}>
                      <div style={{ color: '#f1f5f9', fontWeight: 500 }}>{c.title}</div>
                      <div style={{ fontSize: 11, color: '#64748b' }}>{c.cert_type} • {c.issuing_body}</div>
                    </td>
                    <td style={{ ...td, fontFamily: 'monospace' }}>{c.certificate_no}</td>
                    <td style={td}>{c.max_voltage_kv} kV</td>
                    <td style={td}>{c.valid_until}</td>
                    <td style={td}>
                      <span style={{ background: badgeBg, color: badgeFg, padding: '2px 7px', borderRadius: 4, fontSize: 10.5, fontWeight: 700 }}>
                        {st}
                      </span>
                    </td>
                    <td style={td}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <span style={{ fontSize: 11, color: c.file_path ? '#4ade80' : '#94a3b8' }}>
                          {c.file_path ? 'PDF Attached' : 'Auto-Dossier'}
                        </span>
                        {canEdit && (
                          <>
                            <label style={{ fontSize: 11, color: '#818cf8', cursor: 'pointer', textDecoration: 'underline' }}>
                              Upload
                              <input
                                type="file"
                                accept=".pdf"
                                style={{ display: 'none' }}
                                onChange={(e) => handleUploadPdf(c.cert_id, e.target.files?.[0])}
                              />
                            </label>
                            <button
                              onClick={() => handleDeleteCert(c.cert_id)}
                              style={{ background: 'transparent', border: 'none', color: '#f87171', cursor: 'pointer', fontSize: 11 }}
                            >
                              ✕
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>

        {canEdit && (
          <div style={{ background: '#0f172a', border: '1px solid #334155', borderRadius: 8, padding: 14 }}>
            <p style={{ fontSize: 12.5, fontWeight: 600, color: '#e2e8f0', margin: '0 0 10px' }}>
              + Add BIS License / CPRI Type Test / ISO Certificate
            </p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 8 }}>
              <select value={newType} onChange={(e) => setNewType(e.target.value)} style={inp}>
                <option value="BIS_LICENSE">BIS License</option>
                <option value="CPRI_TYPE_TEST">CPRI Type Test</option>
                <option value="ERDA_TYPE_TEST">ERDA Type Test</option>
                <option value="ISO_QUALITY">ISO Quality Cert</option>
                <option value="RDSO_APPROVAL">RDSO Approval</option>
              </select>
              <input placeholder="Standard (e.g. IS 7098-2)" value={newStd} onChange={(e) => setNewStd(e.target.value)} style={inp} />
              <input placeholder="Certificate / Report No." value={newNo} onChange={(e) => setNewNo(e.target.value)} style={inp} />
              <input placeholder="Max Voltage (kV)" type="number" value={newMaxKv} onChange={(e) => setNewMaxKv(Number(e.target.value))} style={inp} />
              <input placeholder="Valid Until (YYYY-MM-DD)" value={newValidUntil} onChange={(e) => setNewValidUntil(e.target.value)} style={inp} />
              <input placeholder="Issuing Body" value={newIssuer} onChange={(e) => setNewIssuer(e.target.value)} style={inp} />
            </div>
            <input
              placeholder="Certificate Title (e.g. CPRI Short-Circuit & Impulse Type Test Report — 33kV XLPE)"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              style={{ ...inp, marginTop: 8 }}
            />
            <button onClick={handleAddCert} style={primaryBtn}>Add to Compliance Vault</button>
          </div>
        )}
      </div>
    </div>
  )
}

const card: React.CSSProperties = { background: '#1e293b', borderRadius: 12, padding: 22, border: '1px solid #334155' }
const heading: React.CSSProperties = { fontSize: 17, fontWeight: 700, color: '#f8fafc', margin: 0 }
const lbl: React.CSSProperties = { display: 'block', fontSize: 11.5, color: '#94a3b8', marginBottom: 4 }
const inp: React.CSSProperties = {
  width: '100%', background: '#0f172a', border: '1px solid #334155', borderRadius: 6,
  color: '#f8fafc', padding: '8px 10px', fontSize: 12.5, boxSizing: 'border-box',
}
const primaryBtn: React.CSSProperties = {
  background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 6,
  padding: '8px 16px', fontSize: 13, fontWeight: 600, cursor: 'pointer', marginTop: 10,
}
const th: React.CSSProperties = { padding: '7px 8px', fontWeight: 600 }
const td: React.CSSProperties = { padding: '8px 8px', color: '#cbd5e1', verticalAlign: 'top' }
