import { Component, type ReactNode } from 'react'

interface Props { children: ReactNode; label?: string }
interface State { hasError: boolean; error: string }

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, error: '' }

  static getDerivedStateFromError(err: Error): State {
    return { hasError: true, error: err.message }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          background: '#1e293b', borderRadius: 10, padding: 16, marginBottom: 16,
          border: '1px solid #ef444455',
        }}>
          <p style={{ color: '#f87171', fontSize: 13 }}>
            {this.props.label || 'Component'} error: {this.state.error}
          </p>
          <button
            onClick={() => this.setState({ hasError: false, error: '' })}
            style={{ marginTop: 8, padding: '4px 12px', background: '#334155', border: 'none', borderRadius: 4, color: '#e2e8f0', cursor: 'pointer', fontSize: 12 }}
          >
            Retry
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
