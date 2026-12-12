import { Alert } from '@mui/material';

export default function NotAuthorised() {
  return <Alert severity="warning">You do not have permission to view this page.</Alert>;
}
