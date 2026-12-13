import { Component, type ReactNode } from 'react'

type State = { error: Error | null }

// Shows a loud red panel instead of a blank page when rendering crashes,
// so a contract mismatch is impossible to miss during the demo. When the
// code is fixed (a hot update arrives) it tries again on its own.
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidMount() {
    import.meta.hot?.on('vite:afterUpdate', this.retry)
  }

  componentWillUnmount() {
    import.meta.hot?.off('vite:afterUpdate', this.retry)
  }

  retry = () => this.setState({ error: null })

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
