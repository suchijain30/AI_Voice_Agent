import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  AppBar,
  Box,
  Button,
  Chip,
  CircularProgress,
  Collapse,
  Container,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Paper,
  Snackbar,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Toolbar,
  Typography,
} from '@mui/material';
import { api } from './api';
import BolnaAgentPanel from './components/BolnaAgentPanel';
import CandidateIntakeForm from './components/CandidateIntakeForm';
import ScreeningWorkspace from './components/ScreeningWorkspace';

function App() {
  const [candidates, setCandidates] = useState([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [showIntakeForm, setShowIntakeForm] = useState(false);
  const [selectedCandidateId, setSelectedCandidateId] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState({ open: false, severity: 'success', message: '' });

  const notify = useCallback((severity, message) => {
    setNotice({ open: true, severity, message });
  }, []);

  const refreshCandidates = useCallback(async () => {
    setListLoading(true);
    setListError('');
    try {
      setCandidates(await api.listCandidates());
    } catch (error) {
      setListError(error.message);
    } finally {
      setListLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshCandidates();
  }, [refreshCandidates]);

  const filteredCandidates = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return candidates;
    return candidates.filter((c) => {
      const haystack = [c.full_name, c.job_title, c.phone_number, c.location || '', ...(c.skills || [])]
        .join(' ')
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [candidates, searchQuery]);

  const selectedCandidate = useMemo(
    () => candidates.find((c) => c.id === selectedCandidateId) || null,
    [candidates, selectedCandidateId],
  );

  async function handleConfirmDelete() {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    try {
      await api.deleteCandidate(deleteTarget.id);
      setCandidates((prev) => prev.filter((c) => c.id !== deleteTarget.id));
      if (selectedCandidateId === deleteTarget.id) {
        setSelectedCandidateId(null);
      }
      notify('success', `Deleted candidate ${deleteTarget.full_name}.`);
      setDeleteTarget(null);
      await refreshCandidates();
    } catch (error) {
      notify('error', error.message);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
      <AppBar position="static" elevation={0} color="inherit" sx={{ borderBottom: '1px solid #e8ebf1' }}>
        <Toolbar sx={{ maxWidth: 1160, width: '100%', mx: 'auto', px: { xs: 2, sm: 3 } }}>
          <Box
            sx={{
              width: 34,
              height: 34,
              borderRadius: 2,
              bgcolor: 'primary.main',
              color: 'white',
              display: 'grid',
              placeItems: 'center',
              fontWeight: 800,
              mr: 1.5,
            }}
          >
            H
          </Box>
          <Typography variant="subtitle1" fontWeight={700}>
            Talent Desk
          </Typography>
          <Chip
            label="Recruitment POC"
            size="small"
            sx={{ ml: 1.5, bgcolor: '#eef2ff', color: '#3157a4', fontWeight: 600 }}
          />
          <Box sx={{ flex: 1 }} />
          <Typography variant="body2" color="text.secondary" sx={{ display: { xs: 'none', sm: 'block' } }}>
            {selectedCandidate ? `Screening: ${selectedCandidate.full_name}` : 'Recruiter Workspace'}
          </Typography>
        </Toolbar>
      </AppBar>

      <Container maxWidth="lg" sx={{ py: { xs: 3, md: 5 } }}>
        {selectedCandidate ? (
          <ScreeningWorkspace
            candidate={selectedCandidate}
            onBack={() => setSelectedCandidateId(null)}
            onRequestDelete={(target) => setDeleteTarget(target)}
            onNotify={notify}
          />
        ) : (
          <Stack spacing={3}>
            <Stack
              direction={{ xs: 'column', sm: 'row' }}
              justifyContent="space-between"
              alignItems={{ xs: 'flex-start', sm: 'center' }}
              gap={2}
            >
              <Box>
                <Typography variant="overline" color="primary.main" fontWeight={700} letterSpacing="0.12em">
                  HIRING WORKSPACE
                </Typography>
                <Typography variant="h4">Candidates & Screening</Typography>
                <Typography color="text.secondary">
                  Select a candidate to manage screening sessions, initiate calls, and review results.
                </Typography>
              </Box>
              <Button
                variant={showIntakeForm ? 'outlined' : 'contained'}
                onClick={() => setShowIntakeForm((v) => !v)}
              >
                {showIntakeForm ? 'Hide Intake Form' : '+ Add Candidate'}
              </Button>
            </Stack>

            <BolnaAgentPanel onNotify={notify} />

            <Collapse in={showIntakeForm}>
              <CandidateIntakeForm
                onNotify={notify}
                onCreated={async (created) => {
                  await refreshCandidates();
                  setShowIntakeForm(false);
                  if (created?.id) setSelectedCandidateId(created.id);
                }}
              />
            </Collapse>

            <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems={{ xs: 'stretch', sm: 'center' }} gap={1.5}>
              <TextField
                size="small"
                placeholder="Search by name, role, phone, or skill…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                sx={{ minWidth: { sm: 340 } }}
              />
              <Stack direction="row" spacing={1} alignItems="center">
                <Chip
                  label={`${filteredCandidates.length} ${filteredCandidates.length === 1 ? 'candidate' : 'candidates'}`}
                  variant="outlined"
                />
                <Button size="small" onClick={refreshCandidates} disabled={listLoading}>
                  Refresh
                </Button>
              </Stack>
            </Stack>

            <TableContainer component={Paper} elevation={0} sx={{ border: '1px solid #e7eaf0' }}>
              <Table size="small" aria-label="Candidate list">
                <TableHead>
                  <TableRow>
                    <TableCell>Name</TableCell>
                    <TableCell>Role</TableCell>
                    <TableCell>Phone</TableCell>
                    <TableCell>Location</TableCell>
                    <TableCell align="right">Workflow</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {listLoading ? (
                    <TableRow>
                      <TableCell colSpan={5} align="center">
                        <Stack direction="row" spacing={1.25} justifyContent="center" alignItems="center" sx={{ py: 2 }}>
                          <CircularProgress size={22} />
                          <Typography color="text.secondary">Loading candidates…</Typography>
                        </Stack>
                      </TableCell>
                    </TableRow>
                  ) : listError ? (
                    <TableRow>
                      <TableCell colSpan={5}>
                        <Alert
                          severity="error"
                          action={
                            <Button color="inherit" size="small" onClick={refreshCandidates} disabled={listLoading}>
                              Retry
                            </Button>
                          }
                        >
                          {listError}
                        </Alert>
                      </TableCell>
                    </TableRow>
                  ) : filteredCandidates.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} align="center">
                        <Typography color="text.secondary" sx={{ py: 2.5 }}>
                          {candidates.length === 0
                            ? 'No candidates yet. Click "+ Add Candidate" above to add the first one.'
                            : 'No candidates match your search.'}
                        </Typography>
                      </TableCell>
                    </TableRow>
                  ) : (
                    filteredCandidates.map((candidate) => (
                      <TableRow key={candidate.id} hover>
                        <TableCell>
                          <Typography variant="body2" fontWeight={600}>
                            {candidate.full_name}
                          </Typography>
                        </TableCell>
                        <TableCell>{candidate.job_title}</TableCell>
                        <TableCell>{candidate.phone_number}</TableCell>
                        <TableCell>{candidate.location || '—'}</TableCell>
                        <TableCell align="right">
                          <Stack direction="row" spacing={1} justifyContent="flex-end">
                            <Button
                              size="small"
                              variant="outlined"
                              onClick={() => setSelectedCandidateId(candidate.id)}
                            >
                              Open Screening
                            </Button>
                            <Button
                              size="small"
                              variant="outlined"
                              color="error"
                              onClick={() => setDeleteTarget(candidate)}
                            >
                              Delete
                            </Button>
                          </Stack>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </TableContainer>
          </Stack>
        )}
      </Container>

      <Dialog
        open={Boolean(deleteTarget)}
        onClose={() => !deleting && setDeleteTarget(null)}
        aria-labelledby="delete-candidate-dialog-title"
      >
        <DialogTitle id="delete-candidate-dialog-title">
          Delete Candidate{deleteTarget ? `: ${deleteTarget.full_name}` : ''}
        </DialogTitle>
        <DialogContent>
          <DialogContentText>
            Are you sure you want to permanently delete this candidate and all associated screening data? This action
            cannot be undone.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeleteTarget(null)} disabled={deleting}>
            Cancel
          </Button>
          <Button
            color="error"
            variant="contained"
            onClick={handleConfirmDelete}
            disabled={deleting}
            startIcon={deleting ? <CircularProgress size={16} color="inherit" /> : null}
          >
            {deleting ? 'Deleting…' : 'Delete Permanently'}
          </Button>
        </DialogActions>
      </Dialog>

      <Snackbar
        open={notice.open}
        autoHideDuration={6000}
        onClose={() => setNotice((current) => ({ ...current, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert
          onClose={() => setNotice((current) => ({ ...current, open: false }))}
          severity={notice.severity}
          variant="filled"
          sx={{ width: '100%' }}
        >
          {notice.message}
        </Alert>
      </Snackbar>
    </Box>
  );
}

export default App;
