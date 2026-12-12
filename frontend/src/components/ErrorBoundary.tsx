import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Alert, AlertTitle, Box, Button, Collapse, Link, Stack, Typography } from '@mui/material';

interface Props {
  children: ReactNode;
  /** 'page': inside the layout, the header and menu stay usable. 'app': last resort, the whole screen. */
  scope?: 'page' | 'app';
}
interface State { error: Error | null; details: boolean }

/**
 * Catches an error while drawing the screen, so the user sees a message and a way out instead of a blank page.
 * Give it a ``key`` that changes on navigation (e.g. the path) so moving to another page clears the error.
 */
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, details: false };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // kept in the browser console (F12) for support
    console.error('Screen failed to draw:', error, info.componentStack);
  }

  render() {
    const { error, details } = this.state;
    if (!error) return this.props.children;
    const app = this.props.scope === 'app';
    return (
      <Box sx={{ p: app ? 4 : 0, maxWidth: 760, mx: app ? 'auto' : 0 }}>
        <Alert severity="error" variant="outlined">
          <AlertTitle>{app ? 'The application hit a problem' : 'This page could not be shown'}</AlertTitle>
          <Typography variant="body2" sx={{ mb: 1.5 }}>
            Something in the data or the screen caused an error. Nothing was saved or changed.
            {app ? ' Reload to continue.' : ' Reload the page, or go back and continue elsewhere.'}
            {' '}If it happens again, send the details below to support.
          </Typography>
          <Stack direction="row" gap={1} flexWrap="wrap">
            <Button variant="contained" size="small" onClick={() => window.location.reload()}>Reload page</Button>
            {!app && <Button size="small" onClick={() => window.history.back()}>Go back</Button>}
            <Button size="small" href="/">Home</Button>
          </Stack>
          <Link component="button" variant="caption" sx={{ mt: 1.5, display: 'block' }}
            onClick={() => this.setState({ details: !details })}>
            {details ? 'Hide details' : 'Show details'}
          </Link>
          <Collapse in={details}>
            <Box component="pre" sx={{ mt: 1, p: 1, fontSize: 12, whiteSpace: 'pre-wrap', wordBreak: 'break-word',
              bgcolor: 'action.hover', borderRadius: 1, maxHeight: 240, overflow: 'auto' }}>
              {window.location.pathname}{'\n'}{error.name}: {error.message}
            </Box>
          </Collapse>
        </Alert>
      </Box>
    );
  }
}
