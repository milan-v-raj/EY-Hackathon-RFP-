import { useState } from 'react'
import { api } from '../../api/client'
import { useAuthStore } from '../../store/authStore'

const DEMO_ACCOUNTS = [
  { email: 'admin@bidops.local',      pass: 'admin123', role: 'ADMIN',      desc: 'Full platform, HITL, Pricing, Vault & Audit' },
  { email: 'sales@bidops.local',      pass: 'sales123', role: 'SALES',      desc: 'Tender Inbox, Email Alerts, Upload & Launch Bids' },
  { email: 'engineer@bidops.local',   pass: 'eng123',   role: 'ENGINEER',   desc: 'Technical HITL SKU Sign-Off & Certificate Vault' },
  { email: 'commercial@bidops.local', pass: 'comm123',  role: 'COMMERCIAL', desc: 'Margin, LME Metal, Freight, Finance Repricing & Export' },
]

export function LoginPanel() {
  const { setSession } = useAuthStore()
  const [email, setEmail] = useState('admin@bidops.local')
  const [password, setPassword] = useState('admin123')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const doLogin = async (uEmail: string, uPass: string) => {
    setLoading(true)
    setError('')
    try {
      const res = await api.login(uEmail, uPass)
      setSession(res.access_token, res.user)
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={{ maxWidth: 520, margin: '64px auto', padding: '0 16px' }}>
      <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 14, padding: 28 }}>
        <div style={{ marginBottom: 20 }}>
          <span style={{ fontSize: 11, fontWeight: 700, background: '#312e81', color: '#c7d2fe', padding: '3px 10px', borderRadius: 999 }}>
            ENTERPRISE BID DESK v3.0
          </span>
          <h1 style={{ fontSize: 22, fontWeight: 700, color: '#f8fafc', margin: '10px 0 4px' }}>
            Sign In to RFP Bid Engineering Platform
          </h1>
          <p style={{ fontSize: 12.5, color: '#94a3b8', margin: 0 }}>
            Role-Based Access Control (RBAC) enforces separated Technical Engineering Sign-Off, Commercial Pricing Approval, and Immutable Audit Logging.
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            doLogin(email, password)
          }}
        >
          <label style={lbl}>Work Email</label>
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            style={inp}
            required
          />

          <label style={lbl}>Password</label>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            style={inp}
            required
          />

          {error && (
            <div style={{ background: '#450a0a', border: '1px solid #ef444466', color: '#fca5a5', padding: '8px 10px', borderRadius: 6, fontSize: 12, marginBottom: 12 }}>
              {error}
            </div>
          )}

          <button type="submit" disabled={loading} style={primaryBtn}>
            {loading ? 'Authenticating...' : 'Sign In with JWT Session →'}
          </button>
        </form>

        <div style={{ marginTop: 22, paddingTop: 18, borderTop: '1px solid #334155' }}>
          <p style={{ fontSize: 11.5, color: '#94a3b8', fontWeight: 600, marginBottom: 10 }}>
            Quick 1-Click Role Sign-In (Test RBAC Separation):
          </p>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            {DEMO_ACCOUNTS.map((acc) => (
              <button
                key={acc.email}
                type="button"
                disabled={loading}
                onClick={() => doLogin(acc.email, acc.pass)}
                style={{
                  textAlign: 'left', background: '#0f172a', border: '1px solid #334155',
                  borderRadius: 8, padding: '9px 10px', cursor: 'pointer', color: '#e2e8f0',
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 700, color: '#818cf8' }}>{acc.role}</div>
                <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>{acc.desc}</div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

const lbl: React.CSSProperties = { display: 'block', fontSize: 12, color: '#94a3b8', marginBottom: 4 }
const inp: React.CSSProperties = {
  width: '100%', background: '#0f172a', border: '1px solid #334155', borderRadius: 6,
  color: '#f8fafc', padding: '9px 12px', fontSize: 13, marginBottom: 12, boxSizing: 'border-box',
}
const primaryBtn: React.CSSProperties = {
  width: '100%', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 6,
  padding: '10px 16px', fontSize: 14, fontWeight: 600, cursor: 'pointer',
}
