import { useEffect, useState } from 'react'
import { api } from './api/client'
import type { SystemStatus } from './api/types'
import { useAuthStore } from './store/authStore'
import { useJobStore } from './store/jobStore'
import { LoginPanel } from './components/auth/LoginPanel'
import { DiscoveryPanel } from './components/discovery/DiscoveryPanel'
import { PqrScorecard } from './components/company/PqrScorecard'
import { PipelinePanel } from './components/pipeline/PipelinePanel'
import { HumanReviewPanel } from './components/hitl/HumanReviewPanel'
import { ProposalPanel } from './components/proposal/ProposalPanel'
import { CompanyVaultPanel } from './components/company/CompanyVaultPanel'
import { SchedulerEmailPanel } from './components/scheduler/SchedulerEmailPanel'
import { AuditTrailPanel } from './components/audit/AuditTrailPanel'
import { VerificationBenchmarkPanel } from './components/verification/VerificationBenchmarkPanel'
import { ErrorBoundary } from './components/ErrorBoundary'

type ActiveTab = 'workbench' | 'scheduler' | 'vault' | 'audit' | 'verification'

export default function App() {
  const { token, user, logout } = useAuthStore()
  const pqrReport = useJobStore((s) => s.pqrReport)
  const [tab, setTab] = useState<ActiveTab>('workbench')
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null)

  useEffect(() => {
    if (!token) return
    api.getSystemStatus().then(setSysStatus).catch(() => {})
  }, [token, tab])

  if (!token || !user) {
    return <LoginPanel />
  }

  return (
    <div style={{ maxWidth: 1180, margin: '0 auto', padding: '18px 18px 52px' }}>
      {/* Top Enterprise Command Header */}
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        flexWrap: 'wrap', gap: 12, marginBottom: 16,
        borderBottom: '1px solid #1e293b', paddingBottom: 14,
      }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <h1 style={{ fontSize: 22, fontWeight: 700, color: '#f8fafc', margin: 0 }}>
              Autonomous Cable Tender & Bid Engineering Platform
            </h1>
            <span style={{
              fontSize: 10.5, fontWeight: 700, background: '#312e81', color: '#c7d2fe',
              border: '1px solid #4f46e5', borderRadius: 999, padding: '2px 9px',
            }}>
              Enterprise v3.5
            </span>
          </div>

          {sysStatus && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 6 }}>
              <span style={infraPill}>DB: {sysStatus.db_backend}</span>
              <span style={infraPill}>Bus: {sysStatus.event_bus}</span>
              <span style={{
                ...infraPill,
                color: sysStatus.scheduler.enabled ? '#4ade80' : '#94a3b8',
              }}>
                Scheduler: {sysStatus.scheduler.enabled ? `Every ${sysStatus.scheduler.interval_minutes}m` : 'Paused'}
              </span>
              {sysStatus.counts.expiring_certificates > 0 && (
                <span
                  onClick={() => setTab('vault')}
                  style={{ ...infraPill, background: '#451a03', borderColor: '#f59e0b66', color: '#fde68a', cursor: 'pointer' }}
                >
                  ⚠ {sysStatus.counts.expiring_certificates} Cert Expiring Soon
                </span>
              )}
            </div>
          )}
        </div>

        {/* User RBAC Badge & Switch Role */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, background: '#1e293b', border: '1px solid #334155', borderRadius: 8, padding: '7px 12px' }}>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontSize: 12.5, fontWeight: 600, color: '#f1f5f9' }}>{user.full_name}</div>
            <div style={{ fontSize: 10.5, color: '#818cf8', fontWeight: 700 }}>
              ROLE: {user.role.toUpperCase()}
            </div>
          </div>
          <button
            onClick={logout}
            style={{
              background: '#0f172a', color: '#cbd5e1', border: '1px solid #475569',
              borderRadius: 6, padding: '5px 10px', fontSize: 11.5, cursor: 'pointer',
            }}
          >
            Switch Role / Sign Out
          </button>
        </div>
      </div>

      {/* Main Workspace Tabs */}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 20 }}>
        {(
          [
            ['workbench',    '1. Bid Engineering Workbench'],
            ['scheduler',    '2. Portal Scheduler & Email Alerts'],
            ['vault',        '3. PQR Profile & Certificate Vault'],
            ['audit',        '4. RBAC & Immutable Audit Trail'],
            ['verification', '5. Verification & Golden Benchmark'],
          ] as [ActiveTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            style={{
              border: `1px solid ${tab === id ? '#6366f1' : '#334155'}`,
              background: tab === id ? '#4f46e5' : '#1e293b',
              color: tab === id ? '#fff' : '#cbd5e1',
              borderRadius: 8,
              padding: '8px 16px',
              fontSize: 13,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'workbench' && (
        <>
          <ErrorBoundary label="Discovery">
            <DiscoveryPanel />
          </ErrorBoundary>
          {pqrReport && (
            <ErrorBoundary label="PQR Scorecard">
              <PqrScorecard report={pqrReport} />
            </ErrorBoundary>
          )}
          <ErrorBoundary label="Pipeline">
            <PipelinePanel />
          </ErrorBoundary>
          <ErrorBoundary label="Human Review">
            <HumanReviewPanel />
          </ErrorBoundary>
          <ErrorBoundary label="Proposal">
            <ProposalPanel />
          </ErrorBoundary>
        </>
      )}

      {tab === 'scheduler' && (
        <ErrorBoundary label="Scheduler & Email Alerts">
          <SchedulerEmailPanel />
        </ErrorBoundary>
      )}

      {tab === 'vault' && (
        <ErrorBoundary label="Company & Certificate Vault">
          <CompanyVaultPanel />
        </ErrorBoundary>
      )}

      {tab === 'audit' && (
        <ErrorBoundary label="RBAC & Audit Trail">
          <AuditTrailPanel />
        </ErrorBoundary>
      )}

      {tab === 'verification' && (
        <ErrorBoundary label="Verification & Benchmark">
          <VerificationBenchmarkPanel />
        </ErrorBoundary>
      )}
    </div>
  )
}

const infraPill: React.CSSProperties = {
  fontSize: 11, background: '#0f172a', border: '1px solid #334155',
  color: '#94a3b8', borderRadius: 4, padding: '2px 8px', fontFamily: 'monospace',
}
