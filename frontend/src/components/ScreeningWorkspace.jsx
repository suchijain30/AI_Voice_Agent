import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Collapse,
  Divider,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import { api } from '../api';

function statusColor(status) {
  switch (status) {
    case 'completed':
      return 'success';
    case 'in_progress':
    case 'finalizing':
    case 'ringing':
    case 'initiated':
    case 'queued':
      return 'info';
    case 'incomplete':
    case 'reconciliation_required':
      return 'warning';
    case 'failed':
    case 'declined':
    case 'disconnected':
    case 'no_answer':
    case 'busy':
    case 'canceled':
      return 'error';
    default:
      return 'default';
  }
}

function recommendationMeta(rec) {
  switch (rec) {
    case 'proceed_to_human_review':
      return { label: 'Proceed to Human Review (Advisory)', color: 'success' };
    case 'request_more_information':
      return { label: 'Request More Information (Advisory)', color: 'warning' };
    default:
      return { label: 'No Recommendation (Advisory)', color: 'default' };
  }
}

function ProvenanceChip({ source }) {
  if (!source) return null;
  const isExplicit = source === 'explicit';
  return (
    <Chip
      size="small"
      label={isExplicit ? 'Explicit' : 'Inferred'}
      color={isExplicit ? 'primary' : 'secondary'}
      variant="outlined"
      sx={{ height: 22, fontSize: '0.7rem' }}
    />
  );
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return mins > 0 ? `${mins}m ${secs}s (${seconds}s)` : `${secs}s`;
}

export default function ScreeningWorkspace({ candidate, onBack, onRequestDelete, onNotify }) {
  const [sessions, setSessions] = useState([]);
  const [selectedSessionId, setSelectedSessionId] = useState(null);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [sessionsError, setSessionsError] = useState('');

  const [callRecord, setCallRecord] = useState(null);
  const [callError, setCallError] = useState('');
  const [answers, setAnswers] = useState([]);
  const [evaluation, setEvaluation] = useState(null);
  const [detailsLoading, setDetailsLoading] = useState(false);

  const [actionLoading, setActionLoading] = useState('');
  const [actionError, setActionError] = useState('');
  const [showQuestions, setShowQuestions] = useState(false);
  const [showBrdJson, setShowBrdJson] = useState(false);
  const [bolnaStatus, setBolnaStatus] = useState(null);

  const selectedSession = useMemo(
    () => sessions.find((s) => s.id === selectedSessionId) || sessions[0] || null,
    [sessions, selectedSessionId],
  );

  const loadSessions = useCallback(async () => {
    setSessionsLoading(true);
    setSessionsError('');
    try {
      const list = await api.listCandidateSessions(candidate.id);
      setSessions(list);
      setSelectedSessionId((current) => {
        if (current && list.some((s) => s.id === current)) return current;
        return list[0]?.id || null;
      });
    } catch (error) {
      setSessionsError(error.message);
    } finally {
      setSessionsLoading(false);
    }
  }, [candidate.id]);

  const loadSessionDetails = useCallback(async (session) => {
    if (!session) {
      setCallRecord(null);
      setAnswers([]);
      setEvaluation(null);
      return;
    }
    setDetailsLoading(true);
    setCallError('');
    try {
      const [answersResult, evalResult, callResult] = await Promise.allSettled([
        api.listScreeningAnswers(session.id),
        api.getScreeningEvaluation(session.id),
        session.call_id ? api.getCall(session.call_id) : Promise.resolve(null),
      ]);
      setAnswers(answersResult.status === 'fulfilled' ? answersResult.value : []);
      setEvaluation(evalResult.status === 'fulfilled' ? evalResult.value : null);
      if (callResult.status === 'fulfilled') {
        setCallRecord(callResult.value);
      } else {
        setCallRecord(null);
        setCallError(callResult.reason?.message || 'Could not load call status.');
      }
    } finally {
      setDetailsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSessions();
    api.getBolnaAgentStatus().then(setBolnaStatus).catch(() => setBolnaStatus(null));
  }, [loadSessions]);

  useEffect(() => {
    loadSessionDetails(selectedSession);
  }, [selectedSession, loadSessionDetails]);

  async function handleCreateSession() {
    setActionLoading('create_session');
    setActionError('');
    try {
      const created = await api.createScreeningSession(candidate.id);
      setSessions((prev) => [created, ...prev]);
      setSelectedSessionId(created.id);
      onNotify('success', 'Screening session created.');
    } catch (error) {
      setActionError(error.message);
      onNotify('error', error.message);
    } finally {
      setActionLoading('');
    }
  }

  async function handleStartBolnaCall() {
    if (!selectedSession) return;
    setActionLoading('start_call');
    setActionError('');
    try {
      const call = await api.startBolnaCall(selectedSession.id);
      setCallRecord(call);
      onNotify('success', `Bolna call initiated (${call.status}).`);
      await loadSessions();
    } catch (error) {
      setActionError(error.message);
      onNotify('error', error.message);
    } finally {
      setActionLoading('');
    }
  }

  async function handleSyncCall() {
    if (!callRecord) return;
    setActionLoading('sync_call');
    setActionError('');
    try {
      const syncResult = await api.syncBolnaCall(callRecord.id);
      setCallRecord(syncResult.call);
      onNotify(
        syncResult.result_available ? 'success' : 'info',
        syncResult.result_available
          ? 'Call completed and screening results synced.'
          : `Call status synced: ${syncResult.call.status}.`,
      );
      await loadSessions();
    } catch (error) {
      setActionError(error.message);
      onNotify('error', error.message);
    } finally {
      setActionLoading('');
    }
  }

  async function handleProcessResults() {
    if (!selectedSession) return;
    setActionLoading('process_results');
    setActionError('');
    try {
      await api.processScreeningResults(selectedSession.id);
      onNotify('success', 'Stored provider results processed into answers and evaluation.');
      await loadSessions();
    } catch (error) {
      setActionError(error.message);
      onNotify('error', error.message);
    } finally {
      setActionLoading('');
    }
  }

  const answerMap = useMemo(() => {
    const map = {};
    for (const ans of answers) map[ans.question_key] = ans;
    return map;
  }, [answers]);

  const unansweredQuestions = useMemo(() => {
    if (!selectedSession) return [];
    return selectedSession.questions.filter((q) => {
      const ans = answerMap[q.question_key];
      return !ans || ans.is_missing;
    });
  }, [selectedSession, answerMap]);

  const canSyncBolna =
    callRecord &&
    callRecord.provider === 'bolna' &&
    Boolean(callRecord.provider_call_id);

  const hasProviderResults =
    selectedSession &&
    Boolean(
      selectedSession.provider_transcript ||
        selectedSession.provider_summary ||
        selectedSession.provider_extracted_data,
    );

  return (
    <Stack spacing={3}>
      <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1.5}>
        <Button variant="outlined" onClick={onBack}>
          ← Back to candidates
        </Button>
        <Stack direction="row" spacing={1}>
          <Button variant="outlined" onClick={loadSessions} disabled={sessionsLoading || Boolean(actionLoading)}>
            Refresh
          </Button>
          {onRequestDelete && (
            <Button
              variant="outlined"
              color="error"
              onClick={() => onRequestDelete(candidate)}
              disabled={Boolean(actionLoading)}
            >
              Delete Candidate
            </Button>
          )}
          <Button
            variant="contained"
            onClick={handleCreateSession}
            disabled={Boolean(actionLoading)}
            startIcon={actionLoading === 'create_session' ? <CircularProgress size={16} color="inherit" /> : null}
          >
            New Screening Session
          </Button>
        </Stack>
      </Stack>

      {/* Candidate Summary Header */}
      <Paper elevation={0} sx={{ p: 3, border: '1px solid #e7eaf0' }}>
        <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" gap={2}>
          <Box>
            <Typography variant="overline" color="primary.main" fontWeight={700}>
              CANDIDATE PROFILE
            </Typography>
            <Typography variant="h5" fontWeight={700}>
              {candidate.full_name}
            </Typography>
            <Typography variant="subtitle1" color="text.secondary" fontWeight={600}>
              {candidate.job_title}
            </Typography>
          </Box>
          <Stack spacing={0.5} alignItems={{ xs: 'flex-start', sm: 'flex-end' }}>
            <Typography variant="body2">
              <strong>Phone:</strong> {candidate.phone_number}
            </Typography>
            <Typography variant="body2">
              <strong>Email:</strong> {candidate.email || '—'}
            </Typography>
            <Typography variant="body2">
              <strong>Location:</strong> {candidate.location || '—'} ·{' '}
              <strong>Stated Exp:</strong>{' '}
              {candidate.years_of_experience !== null ? `${candidate.years_of_experience} yrs` : '—'}
            </Typography>
          </Stack>
        </Stack>
        {candidate.skills?.length > 0 && (
          <Stack direction="row" spacing={0.75} flexWrap="wrap" gap={0.75} sx={{ mt: 1.5 }}>
            {candidate.skills.map((skill) => (
              <Chip key={skill} label={skill} size="small" variant="outlined" />
            ))}
          </Stack>
        )}
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
          <strong>Job description:</strong> {candidate.job_description}
        </Typography>
      </Paper>

      {sessionsError && (
        <Alert severity="error" action={<Button size="small" onClick={loadSessions}>Retry</Button>}>
          {sessionsError}
        </Alert>
      )}
      {actionError && (
        <Alert severity="warning" onClose={() => setActionError('')}>
          {actionError}
        </Alert>
      )}

      {sessionsLoading ? (
        <Paper elevation={0} sx={{ p: 4, textAlign: 'center', border: '1px solid #e7eaf0' }}>
          <CircularProgress size={24} />
          <Typography color="text.secondary" sx={{ mt: 1 }}>
            Loading screening sessions…
          </Typography>
        </Paper>
      ) : sessions.length === 0 ? (
        <Paper elevation={0} sx={{ p: 4, textAlign: 'center', border: '1px solid #e7eaf0' }}>
          <Typography variant="h6" gutterBottom>
            No screening sessions yet
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Create a screening session to configure questions, initiate a call, and inspect results.
          </Typography>
          <Button variant="contained" onClick={handleCreateSession} disabled={Boolean(actionLoading)}>
            Create First Screening Session
          </Button>
        </Paper>
      ) : (
        <>
          {/* Session Selector & Call Workflow Controls */}
          <Paper elevation={0} sx={{ p: 3, border: '1px solid #e7eaf0' }}>
            <Stack spacing={2}>
              <Stack
                direction={{ xs: 'column', sm: 'row' }}
                justifyContent="space-between"
                alignItems={{ xs: 'flex-start', sm: 'center' }}
                gap={1.5}
              >
                <Box>
                  <Typography variant="h6">Screening Session & Call Workflow</Typography>
                  <Typography variant="caption" color="text.secondary">
                    Session ID: {selectedSession.id}
                  </Typography>
                </Box>
                <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                  <Chip
                    label={`Session: ${selectedSession.status}`}
                    color={statusColor(selectedSession.status)}
                    size="small"
                  />
                  {sessions.length > 1 &&
                    sessions.map((sess, idx) => (
                      <Button
                        key={sess.id}
                        size="small"
                        variant={sess.id === selectedSession.id ? 'contained' : 'outlined'}
                        onClick={() => setSelectedSessionId(sess.id)}
                      >
                        #{sessions.length - idx} ({sess.status})
                      </Button>
                    ))}
                </Stack>
              </Stack>

              <Divider />

              {bolnaStatus === null ? (
                <Alert severity="info">
                  Checking Bolna calling status… Outbound call initiation is disabled until verified.
                </Alert>
              ) : !bolnaStatus.calls_enabled ? (
                <Alert severity="info">
                  Outbound calling is disabled (<code>BOLNA_CALLS_ENABLED=false</code>). No real calls can be
                  initiated.
                </Alert>
              ) : !bolnaStatus.configured ? (
                <Alert severity="warning">
                  No active Bolna agent is configured. Configure or select an agent in the Bolna Voice Agent panel
                  before initiating calls.
                </Alert>
              ) : null}

              {/* Call Controls & Status */}
              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
                  gap: 2,
                  alignItems: 'center',
                }}
              >
                <Box>
                  {callError ? (
                    <Alert severity="error">{callError}</Alert>
                  ) : callRecord ? (
                    <Stack spacing={0.5}>
                      <Stack direction="row" spacing={1} alignItems="center">
                        <Typography variant="body2" fontWeight={600}>
                          Call Status:
                        </Typography>
                        <Chip
                          label={callRecord.status}
                          color={statusColor(callRecord.status)}
                          size="small"
                        />
                        <Chip label={`Provider: ${callRecord.provider}`} size="small" variant="outlined" />
                      </Stack>
                      <Typography variant="caption" color="text.secondary">
                        Call ID: {callRecord.id}
                        {callRecord.provider_call_id ? ` · Execution ID: ${callRecord.provider_call_id}` : ''}
                      </Typography>
                      <Typography variant="body2" color="text.secondary">
                        <strong>Duration:</strong> {formatDuration(selectedSession.provider_call_duration_seconds)}
                      </Typography>
                    </Stack>
                  ) : (
                    <Typography variant="body2" color="text.secondary">
                      No call initiated for this screening session yet.
                    </Typography>
                  )}
                </Box>

                <Stack direction="row" spacing={1.25} justifyContent={{ xs: 'flex-start', md: 'flex-end' }} flexWrap="wrap" gap={1}>
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={() => setShowQuestions((v) => !v)}
                  >
                    {showQuestions ? 'Hide Questions' : `View Questions (${selectedSession.questions.length})`}
                  </Button>
                  {!callRecord && (
                    <Button
                      variant="contained"
                      size="small"
                      onClick={handleStartBolnaCall}
                      disabled={
                        Boolean(actionLoading) ||
                        !bolnaStatus?.calls_enabled ||
                        !bolnaStatus?.configured
                      }
                      startIcon={actionLoading === 'start_call' ? <CircularProgress size={14} color="inherit" /> : null}
                    >
                      Initiate Bolna Call
                    </Button>
                  )}
                  {canSyncBolna && (
                    <Button
                      variant="contained"
                      color="secondary"
                      size="small"
                      onClick={handleSyncCall}
                      disabled={Boolean(actionLoading)}
                      startIcon={actionLoading === 'sync_call' ? <CircularProgress size={14} color="inherit" /> : null}
                    >
                      Sync Bolna Status & Results
                    </Button>
                  )}
                  {hasProviderResults && (
                    <Button
                      variant="outlined"
                      size="small"
                      onClick={handleProcessResults}
                      disabled={Boolean(actionLoading)}
                    >
                      Process Stored Results
                    </Button>
                  )}
                </Stack>
              </Box>

              {/* Collapsible Screening Questions Configuration */}
              <Collapse in={showQuestions}>
                <Divider sx={{ my: 1.5 }} />
                <Typography variant="subtitle2" gutterBottom>
                  Configured Screening Questions Snapshot
                </Typography>
                <TableContainer>
                  <Table size="small">
                    <TableHead>
                      <TableRow>
                        <TableCell>#</TableCell>
                        <TableCell>Topic / Key</TableCell>
                        <TableCell>Question</TableCell>
                        <TableCell>Requirement</TableCell>
                      </TableRow>
                    </TableHead>
                    <TableBody>
                      {selectedSession.questions.map((q) => (
                        <TableRow key={q.question_key}>
                          <TableCell>{q.order + 1}</TableCell>
                          <TableCell>
                            <Typography variant="body2" fontWeight={600}>
                              {q.category}
                            </Typography>
                            <Typography variant="caption" color="text.secondary">
                              {q.question_key}
                            </Typography>
                          </TableCell>
                          <TableCell>
                            <Typography variant="body2">{q.question_text}</Typography>
                            {q.follow_up_guidance && (
                              <Typography variant="caption" color="text.secondary">
                                Follow-up: {q.follow_up_guidance}
                              </Typography>
                            )}
                          </TableCell>
                          <TableCell>
                            <Chip
                              size="small"
                              label={q.required ? 'Required' : 'Optional'}
                              color={q.required ? 'primary' : 'default'}
                              variant="outlined"
                            />
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </TableContainer>
              </Collapse>
            </Stack>
          </Paper>

          {/* Advisory Notice */}
          <Alert severity="info">
            <strong>Advisory Notice:</strong> AI-generated summaries, extracted fields, and recommendations are
            advisory only and are not automated hiring decisions. Recruiters make all final decisions.
          </Alert>

          {detailsLoading ? (
            <Paper elevation={0} sx={{ p: 3, textAlign: 'center', border: '1px solid #e7eaf0' }}>
              <CircularProgress size={22} />
            </Paper>
          ) : (
            <>
              {/* Evaluation & Advisory Summary */}
              <Paper elevation={0} sx={{ p: 3, border: '1px solid #e7eaf0' }}>
                <Stack spacing={2}>
                  <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1}>
                    <Typography variant="h6">Screening Summary & Advisory Evaluation</Typography>
                    {evaluation && (
                      <Chip
                        label={recommendationMeta(evaluation.advisory_recommendation).label}
                        color={recommendationMeta(evaluation.advisory_recommendation).color}
                      />
                    )}
                  </Stack>

                  {!evaluation ? (
                    <Typography variant="body2" color="text.secondary">
                      Evaluation is pending. Sync a completed call or record screening answers to generate an
                      advisory evaluation.
                    </Typography>
                  ) : (
                    <Stack spacing={2}>
                      <Box>
                        <Typography variant="subtitle2" color="text.secondary">
                          Summary
                        </Typography>
                        <Typography variant="body2">{evaluation.screening_summary}</Typography>
                      </Box>
                      <Box
                        sx={{
                          display: 'grid',
                          gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
                          gap: 1.5,
                          bgcolor: '#f8fafc',
                          p: 2,
                          borderRadius: 1.5,
                        }}
                      >
                        <Typography variant="body2">
                          <strong>Total Experience:</strong>{' '}
                          {evaluation.total_experience_years !== null ? `${evaluation.total_experience_years} yrs` : '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.total_experience_years} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Relevant Experience:</strong>{' '}
                          {evaluation.relevant_experience_years !== null
                            ? `${evaluation.relevant_experience_years} yrs`
                            : '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.relevant_experience_years} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Expected Compensation:</strong> {evaluation.expected_compensation || '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.expected_compensation} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Current Compensation:</strong> {evaluation.current_compensation || '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.current_compensation} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Notice Period:</strong> {evaluation.notice_period || '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.notice_period} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Location:</strong> {evaluation.location || '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.location} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Work Arrangement:</strong> {evaluation.work_arrangement_preference || '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.work_arrangement_preference} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Interest Level:</strong> {evaluation.interest_level}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.interest_level} />
                        </Typography>
                        <Typography variant="body2">
                          <strong>Interview Availability:</strong> {evaluation.interview_availability || '—'}{' '}
                          <ProvenanceChip source={evaluation.field_sources?.interview_availability} />
                        </Typography>
                        <Box sx={{ gridColumn: { sm: '1 / -1' } }}>
                          <Typography variant="body2" component="span">
                            <strong>Skills:</strong>{' '}
                          </Typography>
                          {evaluation.skills?.length ? (
                            <Stack direction="row" spacing={0.5} flexWrap="wrap" gap={0.5} sx={{ mt: 0.5, display: 'inline-flex' }}>
                              {evaluation.skills.map((skill) => (
                                <Chip key={skill} label={skill} size="small" variant="outlined" />
                              ))}
                              <ProvenanceChip source={evaluation.field_sources?.skills} />
                            </Stack>
                          ) : (
                            <Typography variant="body2" component="span">—</Typography>
                          )}
                        </Box>
                      </Box>
                      <Box>
                        <Typography variant="body2">
                          <strong>Recommendation Reason:</strong> {evaluation.recommendation_reason}
                        </Typography>
                        <Typography variant="body2" sx={{ mt: 0.5 }}>
                          <strong>Suggested Next Action:</strong> {evaluation.suggested_next_action}
                        </Typography>
                      </Box>
                      {evaluation.brd_result && (
                        <Box>
                          <Button
                            size="small"
                            variant="text"
                            onClick={() => setShowBrdJson((prev) => !prev)}
                          >
                            {showBrdJson ? 'Hide BRD JSON Output' : 'View BRD JSON Output'}
                          </Button>
                          <Collapse in={showBrdJson}>
                            <Box
                              component="pre"
                              sx={{
                                mt: 1,
                                p: 1.5,
                                bgcolor: '#f8fafc',
                                border: '1px solid #e2e8f0',
                                borderRadius: 1,
                                fontSize: 12,
                                overflowX: 'auto',
                                m: 0,
                              }}
                            >
                              {JSON.stringify(evaluation.brd_result, null, 2)}
                            </Box>
                          </Collapse>
                        </Box>
                      )}
                    </Stack>
                  )}
                </Stack>
              </Paper>

              {/* Missing / Unanswered Questions */}
              <Paper elevation={0} sx={{ p: 3, border: '1px solid #e7eaf0' }}>
                <Typography variant="h6" gutterBottom>
                  Missing / Unanswered Questions (
                  {evaluation?.missing_information ? evaluation.missing_information.length : unansweredQuestions.length})
                </Typography>
                {evaluation?.missing_information ? (
                  evaluation.missing_information.length === 0 ? (
                    <Typography variant="body2" color="success.main">
                      All configured screening questions have recorded answers.
                    </Typography>
                  ) : (
                    <Stack direction="row" spacing={1} flexWrap="wrap" gap={1}>
                      {evaluation.missing_information.map((item) => (
                        <Chip
                          key={item}
                          label={item}
                          color={item.includes('required') ? 'warning' : 'default'}
                          variant="outlined"
                          size="small"
                        />
                      ))}
                    </Stack>
                  )
                ) : unansweredQuestions.length === 0 ? (
                  <Typography variant="body2" color="success.main">
                    All configured screening questions have recorded answers.
                  </Typography>
                ) : (
                  <Stack direction="row" spacing={1} flexWrap="wrap" gap={1}>
                    {unansweredQuestions.map((q) => (
                      <Chip
                        key={q.question_key}
                        label={`${q.question_key.replaceAll('_', ' ')}${q.required ? ' (required)' : ''}`}
                        color={q.required ? 'warning' : 'default'}
                        variant="outlined"
                        size="small"
                      />
                    ))}
                  </Stack>
                )}
              </Paper>

              {/* Extracted Screening Answers */}
              <Paper elevation={0} sx={{ p: 3, border: '1px solid #e7eaf0' }}>
                <Typography variant="h6" gutterBottom>
                  Extracted Screening Answers ({answers.length})
                </Typography>
                {answers.length === 0 ? (
                  <Typography variant="body2" color="text.secondary">
                    No screening answers recorded yet.
                  </Typography>
                ) : (
                  <TableContainer>
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell>Question</TableCell>
                          <TableCell>Response</TableCell>
                          <TableCell>Provenance</TableCell>
                          <TableCell>Status</TableCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {answers.map((ans) => (
                          <TableRow key={ans.id}>
                            <TableCell>
                              <Typography variant="body2" fontWeight={600}>
                                {ans.question_key.replaceAll('_', ' ')}
                              </Typography>
                            </TableCell>
                            <TableCell>
                              <Typography variant="body2">
                                {ans.is_missing ? '—' : ans.original_response}
                              </Typography>
                            </TableCell>
                            <TableCell>
                              <ProvenanceChip source={ans.information_source} />
                            </TableCell>
                            <TableCell>
                              <Chip
                                size="small"
                                label={ans.is_missing ? 'Missing' : 'Answered'}
                                color={ans.is_missing ? 'warning' : 'success'}
                                variant="outlined"
                              />
                            </TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </TableContainer>
                )}
              </Paper>

              {/* Transcript & Provider Summary */}
              <Paper elevation={0} sx={{ p: 3, border: '1px solid #e7eaf0' }}>
                <Typography variant="h6" gutterBottom>
                  Call Transcript & Provider Summary
                </Typography>
                {!selectedSession.provider_transcript && !selectedSession.provider_summary ? (
                  <Typography variant="body2" color="text.secondary">
                    Transcript and provider summary are not available yet. Complete and sync a call to view them
                    here.
                  </Typography>
                ) : (
                  <Stack spacing={2}>
                    {selectedSession.provider_summary && (
                      <Box>
                        <Typography variant="subtitle2" color="text.secondary">
                          Provider Summary
                        </Typography>
                        <Typography variant="body2">{selectedSession.provider_summary}</Typography>
                      </Box>
                    )}
                    {selectedSession.provider_transcript && (
                      <Box>
                        <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                          Transcript
                        </Typography>
                        <Box
                          sx={{
                            p: 2,
                            bgcolor: '#f8fafc',
                            border: '1px solid #e2e8f0',
                            borderRadius: 1.5,
                            maxHeight: 280,
                            overflowY: 'auto',
                            whiteSpace: 'pre-wrap',
                            fontFamily: 'monospace',
                            fontSize: '0.85rem',
                          }}
                        >
                          {selectedSession.provider_transcript}
                        </Box>
                      </Box>
                    )}
                  </Stack>
                )}
              </Paper>
            </>
          )}
        </>
      )}
    </Stack>
  );
}
