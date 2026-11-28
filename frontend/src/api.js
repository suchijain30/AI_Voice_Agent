const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

function errorMessage(error) {
  if (!error || typeof error !== 'object') return 'Something went wrong. Please try again.';
  if (Array.isArray(error.detail)) {
    return error.detail.map((item) => `${item.loc?.at(-1) || 'Field'}: ${item.msg}`).join(' ');
  }
  return error.detail || error.message || 'Something went wrong. Please try again.';
}

export async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...options.headers },
    });
  } catch {
    throw new Error(`Cannot reach the API at ${API_BASE_URL}. Check that the backend is running.`);
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const err = new Error(errorMessage(body));
    err.status = response.status;
    throw err;
  }
  return body;
}

export const api = {
  listCandidates: () => request('/api/candidates?limit=100&offset=0'),
  createCandidate: (payload) => request('/api/candidates', { method: 'POST', body: JSON.stringify(payload) }),
  deleteCandidate: (candidateId) => request(`/api/candidates/${candidateId}`, { method: 'DELETE' }),
  listCandidateSessions: (candidateId) => request(`/api/candidates/${candidateId}/screening-sessions`),
  createScreeningSession: (candidateId) =>
    request('/api/screening-sessions', { method: 'POST', body: JSON.stringify({ candidate_id: candidateId }) }),
  getScreeningSession: (sessionId) => request(`/api/screening-sessions/${sessionId}`),
  listScreeningAnswers: (sessionId) => request(`/api/screening-sessions/${sessionId}/answers`),
  getScreeningEvaluation: (sessionId) => request(`/api/screening-sessions/${sessionId}/evaluation`),
  processScreeningResults: (sessionId) =>
    request(`/api/screening-sessions/${sessionId}/process-results`, { method: 'POST' }),
  startBolnaCall: (sessionId) =>
    request(`/api/screening-sessions/${sessionId}/bolna-call`, { method: 'POST' }),
  getCall: (callId) => request(`/api/calls/${callId}`),
  syncBolnaCall: (callId) => request(`/api/calls/${callId}/bolna-sync`, { method: 'POST' }),
  listStaleBolnaCalls: () => request('/api/calls/bolna-finalizing/stale?limit=50'),
  getBolnaAgentStatus: () => request('/api/bolna/agent'),
  selectBolnaAgent: (agentId) =>
    request('/api/bolna/agent/select', {
      method: 'POST',
      body: JSON.stringify({ agent_id: agentId }),
    }),
  getBolnaCatalogue: () => request('/api/bolna/catalogue'),
  listBolnaVoices: () => request('/api/bolna/voices'),
  discoverBolnaOptions: () => request('/api/bolna/discovery'),
  getBolnaReadiness: () => request('/api/bolna/readiness'),
  selectBolnaPhoneNumber: (phoneNumber) =>
    request('/api/bolna/telephony/select-number', {
      method: 'POST',
      body: JSON.stringify({ phone_number: phoneNumber }),
    }),
  createBolnaAgent: (payload) =>
    request('/api/bolna/agent', { method: 'POST', body: JSON.stringify(payload) }),
};
