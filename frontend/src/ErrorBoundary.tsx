import { Component, type ReactNode } from 'react'

type State = { error: Error | null }

// Shows a loud red panel instead of a blank page when rendering crashes,
// so a contract mismatch is impossible to miss during the demo.
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="crash" role="alert" data-testid="crash">
        <h2>The app broke</h2>
        <p>The frontend no longer matches what the backend sends.</p>
        <pre>{this.state.error.message}</pre>
        <button onClick={() => location.reload()}>Reload</button>
      </div>
    )
  }
}
