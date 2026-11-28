import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Collapse,
  FormControlLabel,
  MenuItem,
  Paper,
  Stack,
  Switch,
  TextField,
  Typography,
} from '@mui/material';
import { api } from '../api';

export default function BolnaAgentPanel({ onNotify }) {
  const [status, setStatus] = useState(null);
  const [catalogue, setCatalogue] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(false);

  const [discovery, setDiscovery] = useState({
    voices: [],
    account_providers: [],
    phone_numbers: [],
    telephony_providers: [],
    errors: {},
  });
  const [discoveryLoading, setDiscoveryLoading] = useState(false);
  const [discoveryError, setDiscoveryError] = useState('');
  const [selectedVoiceId, setSelectedVoiceId] = useState('');

  const [readiness, setReadiness] = useState(null);
  const [readinessLoading, setReadinessLoading] = useState(false);
  const [readinessError, setReadinessError] = useState('');
  const [selectingNumber, setSelectingNumber] = useState(false);
  const [selectingAgent, setSelectingAgent] = useState(false);

  const [agentName, setAgentName] = useState('AI HR Recruitment Screening Assistant');
  const [companyName, setCompanyName] = useState('');
  const [llmProvider, setLlmProvider] = useState('');
  const [llmModel, setLlmModel] = useState('');
  const [transcriberProvider, setTranscriberProvider] = useState('');
  const [transcriberModel, setTranscriberModel] = useState('');
  const [synthesizerProvider, setSynthesizerProvider] = useState('');
  const [synthesizerModel, setSynthesizerModel] = useState('');
  const [voiceName, setVoiceName] = useState('');
  const [voiceId, setVoiceId] = useState('');
  const [telephonyProvider, setTelephonyProvider] = useState('');

  const [languageMode, setLanguageMode] = useState('multilingual');
  const [defaultLanguage, setDefaultLanguage] = useState('en');
  const [selectedLanguages, setSelectedLanguages] = useState(['en', 'hi']);
  const [advancedMode, setAdvancedMode] = useState(false);
  const [allowDuplicate, setAllowDuplicate] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const hydratedAgentKeyRef = useRef('');
  const catalogueRef = useRef(null);
  const didInitialLoadRef = useRef(false);

  const supportedLanguages = useMemo(
    () => status?.supported_languages || {},
    [status],
  );

  const accountInferredProviders = useMemo(() => {
    const set = new Set();
    for (const item of discovery.account_providers || []) {
      if (item.inferred_provider) set.add(item.inferred_provider.toLowerCase());
    }
    return set;
  }, [discovery.account_providers]);

  const accountTelephonySet = useMemo(
    () => new Set((discovery.telephony_providers || []).map((t) => t.toLowerCase())),
    [discovery.telephony_providers],
  );

  const selectedLlmProviderObj = useMemo(
    () => (catalogue?.llm_providers || []).find((p) => p.api_value === llmProvider) || null,
    [catalogue, llmProvider],
  );

  const selectedLlmModelObj = useMemo(
    () => (selectedLlmProviderObj?.models || []).find((m) => m.api_value === llmModel) || null,
    [selectedLlmProviderObj, llmModel],
  );

  const selectedTranscriberProviderObj = useMemo(
    () => (catalogue?.transcriber_providers || []).find((p) => p.api_value === transcriberProvider) || null,
    [catalogue, transcriberProvider],
  );

  const selectedTranscriberModelObj = useMemo(
    () => (selectedTranscriberProviderObj?.models || []).find((m) => m.api_value === transcriberModel) || null,
    [selectedTranscriberProviderObj, transcriberModel],
  );

  const selectedTelephonyObj = useMemo(
    () => (catalogue?.telephony_providers || []).find((p) => p.api_value === telephonyProvider) || null,
    [catalogue, telephonyProvider],
  );

  const hydrateFormFromStatus = useCallback((statusData, catalogueData, force = false) => {
    if (!statusData) return;
    const key = `${statusData.agent_id || 'none'}:${statusData.telephony_provider || ''}:${statusData.transcriber_provider || ''}:${statusData.llm_provider || ''}`;
    if (!force && hydratedAgentKeyRef.current === key) return;
    hydratedAgentKeyRef.current = key;

    if (statusData.configured) {
      if (statusData.agent_name) setAgentName(statusData.agent_name);
      if (statusData.company_name) setCompanyName(statusData.company_name);
      if (statusData.llm_provider) setLlmProvider(statusData.llm_provider);
      if (statusData.llm_model) setLlmModel(statusData.llm_model);
      if (statusData.transcriber_provider) {
        setTranscriberProvider(statusData.transcriber_provider);
        const sttProv = (catalogueData?.transcriber_providers || []).find(
          (p) => p.api_value === statusData.transcriber_provider,
        );
        if (sttProv?.models?.length) {
          const balanced = sttProv.models.find((m) => m.cost_tier === 'balanced') || sttProv.models[0];
          setTranscriberModel(balanced.api_value);
        }
      }
      if (statusData.transcriber_language) setDefaultLanguage(statusData.transcriber_language);
      if (statusData.language_mode) setLanguageMode(statusData.language_mode);
      if (statusData.languages?.length) setSelectedLanguages(statusData.languages);
      if (statusData.telephony_provider) setTelephonyProvider(statusData.telephony_provider);
      return;
    }

    if (catalogueData?.llm_providers?.length > 0) {
      const firstLlm = catalogueData.llm_providers[0];
      const balanced = firstLlm.models.find((m) => m.cost_tier === 'balanced') || firstLlm.models[0];
      setLlmProvider((prev) => prev || firstLlm.api_value);
      if (balanced) setLlmModel((prev) => prev || balanced.api_value);
    }
    if (catalogueData?.transcriber_providers?.length > 0) {
      const firstStt = catalogueData.transcriber_providers[0];
      const balanced = firstStt.models.find((m) => m.cost_tier === 'balanced') || firstStt.models[0];
      setTranscriberProvider((prev) => prev || firstStt.api_value);
      if (balanced) setTranscriberModel((prev) => prev || balanced.api_value);
    }
    if (catalogueData?.telephony_providers?.length > 0) {
      setTelephonyProvider((prev) => prev || catalogueData.telephony_providers[0].api_value);
    }
  }, []);

  const loadInitial = useCallback(async (forceHydrate = false) => {
    setLoading(true);
    setError('');
    try {
      const [statusData, catalogueData] = await Promise.all([
        api.getBolnaAgentStatus(),
        api.getBolnaCatalogue(),
      ]);
      catalogueRef.current = catalogueData;
      setStatus(statusData);
      setCatalogue(catalogueData);
      hydrateFormFromStatus(statusData, catalogueData, forceHydrate);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [hydrateFormFromStatus]);

  const loadDiscovery = useCallback(async () => {
    setDiscoveryLoading(true);
    setDiscoveryError('');
    try {
      const data = await api.discoverBolnaOptions();
      setDiscovery(data);
    } catch (err) {
      setDiscovery({
        voices: [],
        account_providers: [],
        phone_numbers: [],
        telephony_providers: [],
        errors: {},
      });
      setDiscoveryError(err.message);
    } finally {
      setDiscoveryLoading(false);
    }
  }, []);

  const loadReadiness = useCallback(async () => {
    setReadinessLoading(true);
    setReadinessError('');
    try {
      const readinessData = await api.getBolnaReadiness();
      setReadiness(readinessData);
      // Sync local status panel after readiness syncs remote Bolna config
      const updatedStatus = await api.getBolnaAgentStatus();
      setStatus(updatedStatus);
      hydrateFormFromStatus(updatedStatus, catalogueRef.current, false);
    } catch (err) {
      setReadinessError(err.message);
    } finally {
      setReadinessLoading(false);
    }
  }, [hydrateFormFromStatus]);

  useEffect(() => {
    if (didInitialLoadRef.current) return;
    didInitialLoadRef.current = true;
    loadInitial();
    loadReadiness();
  }, [loadInitial, loadReadiness]);

  async function handleSelectPhoneNumber(phoneNumber) {
    if (!phoneNumber || selectingNumber) return;
    setSelectingNumber(true);
    try {
      const updated = await api.selectBolnaPhoneNumber(phoneNumber);
      setReadiness(updated);
      onNotify('success', `Selected outbound number ${phoneNumber}.`);
    } catch (err) {
      onNotify('error', err.message);
    } finally {
      setSelectingNumber(false);
    }
  }

  async function handleSelectAgent(agentId) {
    if (!agentId || selectingAgent) return;
    setSelectingAgent(true);
    try {
      const updated = await api.selectBolnaAgent(agentId);
      setStatus(updated);
      hydrateFormFromStatus(updated, catalogue, true);
      onNotify('success', `Active Bolna agent switched to ${agentId}.`);
      await loadReadiness();
    } catch (err) {
      onNotify('error', err.message);
    } finally {
      setSelectingAgent(false);
    }
  }

  const apiKeyConfigured = Boolean(status?.api_key_configured);
  useEffect(() => {
    if (expanded && apiKeyConfigured) {
      loadDiscovery();
    }
  }, [expanded, apiKeyConfigured, loadDiscovery]);

  function handleLlmProviderChange(nextProvider) {
    setLlmProvider(nextProvider);
    const prov = (catalogue?.llm_providers || []).find((p) => p.api_value === nextProvider);
    if (prov?.models?.length) {
      const balanced = prov.models.find((m) => m.cost_tier === 'balanced') || prov.models[0];
      setLlmModel(balanced.api_value);
    } else {
      setLlmModel('');
    }
  }

  function handleTranscriberProviderChange(nextProvider) {
    setTranscriberProvider(nextProvider);
    const prov = (catalogue?.transcriber_providers || []).find((p) => p.api_value === nextProvider);
    if (prov?.models?.length) {
      const balanced = prov.models.find((m) => m.cost_tier === 'balanced') || prov.models[0];
      setTranscriberModel(balanced.api_value);
    } else {
      setTranscriberModel('');
    }
  }

  function handleSelectDiscoveredVoice(nextId) {
    setSelectedVoiceId(nextId);
    const match = discovery.voices.find((v) => v.voice_id === nextId);
    if (!match) return;
    setVoiceId(match.voice_id);
    setVoiceName(match.name);
    if (match.provider) setSynthesizerProvider(match.provider);
    if (match.model) setSynthesizerModel(match.model);
  }

  function toggleSupportedLanguage(code) {
    setSelectedLanguages((prev) => {
      if (prev.includes(code)) {
        if (prev.length === 1) return prev;
        const next = prev.filter((item) => item !== code);
        if (!next.includes(defaultLanguage)) {
          setDefaultLanguage(next[0]);
        }
        return next;
      }
      return [...prev, code];
    });
  }

  function handleDefaultLanguageChange(code) {
    setDefaultLanguage(code);
    setSelectedLanguages((prev) => (prev.includes(code) ? prev : [code, ...prev]));
  }

  const languageCompatibilityWarning = useMemo(() => {
    if (!selectedTranscriberModelObj) return '';
    const supported = selectedTranscriberModelObj.supported_languages || [];
    if (!supported.includes(defaultLanguage)) {
      return `Selected transcriber (${transcriberProvider}/${transcriberModel}) does not list '${defaultLanguage}' as verified.`;
    }
    if (
      languageMode !== 'single' &&
      selectedLanguages.includes('hi') &&
      selectedLanguages.some((c) => c === 'en' || c === 'en-IN') &&
      !selectedTranscriberModelObj.supports_code_switching
    ) {
      return `${selectedTranscriberModelObj.display_name} does not natively support mid-sentence Hindi-English code-switching (Hinglish). Consider Sarvam, Soniox, or Gemini Transcribe for Hinglish.`;
    }
    return '';
  }, [selectedTranscriberModelObj, transcriberProvider, transcriberModel, defaultLanguage, languageMode, selectedLanguages]);

  async function handleCreate(event) {
    event.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setSubmitError('');
    try {
      const effectiveLanguages =
        languageMode === 'single'
          ? [defaultLanguage]
          : selectedLanguages.includes(defaultLanguage)
            ? selectedLanguages
            : [defaultLanguage, ...selectedLanguages];

      const created = await api.createBolnaAgent({
        agent_name: agentName.trim(),
        company_name: companyName.trim(),
        language_mode: languageMode,
        languages: effectiveLanguages,
        llm: { provider: llmProvider.trim(), model: llmModel.trim() },
        transcriber: {
          provider: transcriberProvider.trim(),
          model: transcriberModel.trim(),
          language: defaultLanguage,
        },
        synthesizer: {
          provider: synthesizerProvider.trim(),
          model: synthesizerModel.trim(),
          voice: voiceName.trim(),
          voice_id: voiceId.trim() || null,
        },
        telephony: { provider: telephonyProvider.trim() },
        advanced_override: advancedMode,
        allow_duplicate: allowDuplicate,
      });
      setAllowDuplicate(false);
      onNotify('success', `Bolna agent created (${created.agent_id}).`);
      await loadInitial();
    } catch (err) {
      // Preserve all entered configuration values when Bolna or validation rejects the request
      setSubmitError(err.message);
      onNotify('error', err.message);
    } finally {
      setSubmitting(false);
    }
  }

  const discoveryErrors = Object.entries(discovery.errors || {});

  return (
    <Paper elevation={0} sx={{ p: 2.5, border: '1px solid #e7eaf0' }}>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        justifyContent="space-between"
        alignItems={{ xs: 'flex-start', sm: 'center' }}
        gap={1.5}
      >
        <Box>
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" gap={0.75}>
            <Typography variant="subtitle1" fontWeight={700}>
              Bolna Voice Agent
            </Typography>
            {!status && loading ? (
              <CircularProgress size={16} />
            ) : status?.configured ? (
              <Chip label="Configured" color="success" size="small" />
            ) : (
              <Chip label="Not Configured" color="warning" size="small" variant="outlined" />
            )}
            {status && loading && <CircularProgress size={14} />}
            {status && (
              <Chip
                label={status.calls_enabled ? 'Live Calls Enabled' : 'Calls Disabled (Safe)'}
                color={status.calls_enabled ? 'warning' : 'default'}
                size="small"
                variant="outlined"
              />
            )}
          </Stack>
          {status?.configured ? (
            <Typography variant="caption" color="text.secondary">
              Agent ID: <strong>{status.agent_id}</strong> ({status.source})
              {status.agent_name ? ` · ${status.agent_name}` : ''}
              {status.languages?.length > 0 ? ` · Languages: ${status.languages.join(', ')}` : ''}
            </Typography>
          ) : (
            <Typography variant="caption" color="text.secondary">
              Select verified Bolna-supported options and account-discovered voices to configure your agent.
            </Typography>
          )}
        </Box>

        <Stack direction="row" spacing={1}>
          <Button
            size="small"
            variant="outlined"
            onClick={() => {
              loadInitial();
              loadReadiness();
            }}
            disabled={loading || readinessLoading || submitting}
          >
            Refresh
          </Button>
          <Button size="small" variant="contained" onClick={() => setExpanded((v) => !v)}>
            {expanded ? 'Hide Setup' : status?.configured ? 'Agent Settings' : 'Configure Bolna Agent'}
          </Button>
        </Stack>
      </Stack>

      {/* Telephony & Outbound Call Readiness Summary */}
      {readiness && (
        <Paper variant="outlined" sx={{ mt: 2, p: 2, bgcolor: '#fafbfd' }}>
          <Stack spacing={1.25}>
            <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1}>
              <Typography variant="subtitle2" fontWeight={700}>
                Telephony &amp; Outbound Call Readiness
              </Typography>
              <Button
                size="small"
                variant="text"
                onClick={loadReadiness}
                disabled={readinessLoading || selectingNumber}
                startIcon={readinessLoading ? <CircularProgress size={14} /> : null}
              >
                {readinessLoading ? 'Checking…' : 'Refresh Numbers & Readiness'}
              </Button>
            </Stack>

            {readinessError && <Alert severity="error">{readinessError}</Alert>}

            {status?.agents?.length > 0 && (
              <TextField
                size="small"
                select
                label="Active Bolna Agent"
                value={status.agent_id || ''}
                onChange={(e) => handleSelectAgent(e.target.value)}
                disabled={selectingAgent || readinessLoading}
                helperText="Select which configured Bolna agent is active for call initiation."
              >
                {status.agents.map((ag) => (
                  <MenuItem key={ag.agent_id} value={ag.agent_id}>
                    {ag.agent_name || ag.agent_id} ({ag.agent_id.slice(0, 8)}…) — {ag.source}
                  </MenuItem>
                ))}
              </TextField>
            )}

            <Stack direction="row" spacing={1} flexWrap="wrap" gap={0.75}>
              <Chip
                size="small"
                label={
                  readiness.remote_agent_found === true
                    ? `Agent: Verified (${readiness.agent_status || 'created'})`
                    : readiness.agent_configured
                      ? 'Agent: Configured (Unverified)'
                      : 'Agent: Not Found'
                }
                color={readiness.remote_agent_found === true ? 'success' : readiness.agent_configured ? 'warning' : 'default'}
                variant="outlined"
              />
              <Chip
                size="small"
                label={readiness.phone_number_configured ? 'Phone Number: Configured' : 'Phone Number: Missing'}
                color={readiness.phone_number_configured ? 'success' : 'warning'}
                variant="outlined"
              />
              <Chip
                size="small"
                label={`Selected Number: ${readiness.selected_phone_number || 'None'}`}
                variant="outlined"
              />
              <Chip
                size="small"
                label={`Telephony: ${readiness.selected_phone_telephony_provider || readiness.agent_telephony_provider || 'Not Set'}`}
                variant="outlined"
              />
              {readiness.exotel_connected !== null && (
                <Chip
                  size="small"
                  label={readiness.exotel_connected ? 'Exotel: Connected' : 'Exotel: Not Connected'}
                  color={readiness.exotel_connected ? 'success' : 'warning'}
                  variant="outlined"
                />
              )}
              <Chip
                size="small"
                label={readiness.calls_enabled ? 'Outbound Calling: Enabled' : 'Outbound Calling: Disabled'}
                color={readiness.calls_enabled ? 'warning' : 'default'}
                variant="outlined"
              />
            </Stack>

            {readiness.phone_numbers?.length > 0 ? (
              <TextField
                size="small"
                select
                label="Bolna Account Phone Number"
                value={readiness.selected_phone_number || ''}
                onChange={(e) => handleSelectPhoneNumber(e.target.value)}
                disabled={selectingNumber || readinessLoading}
                helperText="Discovered from GET /phone-numbers/all. Selecting validates provider compatibility."
              >
                {readiness.phone_numbers.map((num) => (
                  <MenuItem key={num.phone_number} value={num.phone_number}>
                    {num.phone_number} — {num.telephony_provider}
                    {num.rented === false ? ' (Inactive)' : ' (Active)'}
                    {num.agent_id ? ` · Linked to ${num.agent_id.slice(0, 8)}…` : ''}
                  </MenuItem>
                ))}
              </TextField>
            ) : (
              <Alert severity="info">
                No outbound phone number is configured in your Bolna account. Configure or purchase a supported
                number in Bolna before initiating calls.
              </Alert>
            )}

            {readiness.blockers?.length > 0 && (
              <Alert severity={readiness.ready_for_test_call ? 'success' : 'warning'}>
                <Typography variant="caption" fontWeight={700} display="block">
                  Configuration Blockers:
                </Typography>
                {readiness.blockers.map((b) => (
                  <Typography key={b} variant="caption" display="block">
                    • {b}
                  </Typography>
                ))}
              </Alert>
            )}
          </Stack>
        </Paper>
      )}

      {error && (
        <Alert severity="error" sx={{ mt: 2 }}>
          {error}
        </Alert>
      )}

      <Collapse in={expanded}>
        <Box component="form" onSubmit={handleCreate} sx={{ mt: 2.5, pt: 2, borderTop: '1px solid #edf0f5' }}>
          <Stack spacing={2}>
            {status && !status.api_key_configured && (
              <Alert severity="warning">
                <code>BOLNA_API_KEY</code> is not set in the backend environment. Set it in root <code>.env</code> and
                restart the backend to discover account voices and create an agent.
              </Alert>
            )}
            {submitError && (
              <Alert severity="error" onClose={() => setSubmitError('')}>
                {submitError}
              </Alert>
            )}

            {/* Live Account Discovery */}
            <Paper variant="outlined" sx={{ p: 2, bgcolor: '#fafbfd' }}>
              <Stack spacing={1.5}>
                <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1}>
                  <Typography variant="subtitle2" fontWeight={700}>
                    Account Discovery (Live from Bolna API)
                  </Typography>
                  <Button
                    size="small"
                    variant="outlined"
                    onClick={loadDiscovery}
                    disabled={discoveryLoading || submitting || !status?.api_key_configured}
                    startIcon={discoveryLoading ? <CircularProgress size={14} /> : null}
                  >
                    {discoveryLoading ? 'Discovering…' : 'Refresh Discovery'}
                  </Button>
                </Stack>

                {discoveryError && <Alert severity="error">{discoveryError}</Alert>}
                {discoveryErrors.map(([key, msg]) => (
                  <Alert key={key} severity="warning">
                    <strong>{key}:</strong> {msg}
                  </Alert>
                ))}

                {discovery.account_providers?.length > 0 && (
                  <Box>
                    <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 0.5 }}>
                      Configured on your Bolna account (<code>GET /providers</code>):
                    </Typography>
                    <Stack direction="row" spacing={0.75} flexWrap="wrap" gap={0.75}>
                      {discovery.account_providers.map((p) => (
                        <Chip key={p.provider_name} size="small" color="success" variant="outlined" label={p.provider_name} />
                      ))}
                    </Stack>
                  </Box>
                )}

                {!discoveryLoading && !discoveryError && status?.api_key_configured && discovery.voices.length === 0 && (
                  <Alert severity="info">
                    No voice profiles were returned by Bolna for this account. Enable Advanced Configuration below to
                    enter custom TTS details if needed.
                  </Alert>
                )}

                {discovery.voices.length > 0 && (
                  <TextField
                    size="small"
                    select
                    label="Discovered Voice Profile"
                    value={selectedVoiceId}
                    onChange={(e) => handleSelectDiscoveredVoice(e.target.value)}
                    required={!advancedMode}
                    disabled={submitting}
                    helperText="Populates Synthesizer Provider, Model, Voice Name, and Voice ID from your Bolna account."
                  >
                    {discovery.voices.map((v) => (
                      <MenuItem key={v.voice_id} value={v.voice_id}>
                        {v.name} — {v.provider}
                        {v.model ? ` · ${v.model}` : ''}
                        {v.language ? ` · ${v.language}` : ''}
                        {v.accent ? ` (${v.accent})` : ''}
                      </MenuItem>
                    ))}
                  </TextField>
                )}
              </Stack>
            </Paper>

            {/* Agent Identity */}
            <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
              <TextField
                size="small"
                label="Agent Name"
                value={agentName}
                onChange={(e) => setAgentName(e.target.value)}
                required
                disabled={submitting}
              />
              <TextField
                size="small"
                label="Company Name"
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                placeholder="e.g. Acme Technologies"
                required
                disabled={submitting}
              />

              {/* Guided LLM Selection */}
              {!advancedMode ? (
                <>
                  <TextField
                    size="small"
                    select
                    label="LLM Provider"
                    value={llmProvider}
                    onChange={(e) => handleLlmProviderChange(e.target.value)}
                    required
                    disabled={submitting || !catalogue}
                    helperText={
                      accountInferredProviders.has(llmProvider)
                        ? 'Configured on your Bolna account.'
                        : selectedLlmProviderObj?.compatibility_note || 'Supported by Bolna (may require account credits/key).'
                    }
                  >
                    {(catalogue?.llm_providers || []).map((p) => (
                      <MenuItem key={p.api_value} value={p.api_value}>
                        {p.display_name} ({p.api_value})
                        {accountInferredProviders.has(p.api_value) ? ' — Configured on Account' : ''}
                      </MenuItem>
                    ))}
                  </TextField>
                  <TextField
                    size="small"
                    select
                    label="LLM Model"
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.target.value)}
                    required
                    disabled={submitting || !selectedLlmProviderObj}
                    helperText={
                      selectedLlmModelObj
                        ? `${selectedLlmModelObj.tier_description} · ${selectedLlmModelObj.pricing_note}`
                        : 'Select an LLM model'
                    }
                  >
                    {(selectedLlmProviderObj?.models || []).map((m) => (
                      <MenuItem key={m.api_value} value={m.api_value}>
                        {m.tier_label}: {m.display_name} ({m.api_value})
                      </MenuItem>
                    ))}
                  </TextField>
                </>
              ) : (
                <>
                  <TextField
                    size="small"
                    label="LLM Provider (Advanced)"
                    value={llmProvider}
                    onChange={(e) => setLlmProvider(e.target.value)}
                    required
                    disabled={submitting}
                  />
                  <TextField
                    size="small"
                    label="LLM Model (Advanced)"
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.target.value)}
                    required
                    disabled={submitting}
                  />
                </>
              )}

              {/* Guided Transcriber Selection */}
              {!advancedMode ? (
                <>
                  <TextField
                    size="small"
                    select
                    label="Transcriber (Speech-to-Text) Provider"
                    value={transcriberProvider}
                    onChange={(e) => handleTranscriberProviderChange(e.target.value)}
                    required
                    disabled={submitting || !catalogue}
                    helperText={selectedTranscriberProviderObj?.compatibility_note || ''}
                  >
                    {(catalogue?.transcriber_providers || []).map((p) => (
                      <MenuItem key={p.api_value} value={p.api_value}>
                        {p.display_name} ({p.api_value})
                        {accountInferredProviders.has(p.api_value) ? ' — Configured on Account' : ''}
                      </MenuItem>
                    ))}
                  </TextField>
                  <TextField
                    size="small"
                    select
                    label="Transcriber Model"
                    value={transcriberModel}
                    onChange={(e) => setTranscriberModel(e.target.value)}
                    required
                    disabled={submitting || !selectedTranscriberProviderObj}
                    helperText={
                      selectedTranscriberModelObj
                        ? `${selectedTranscriberModelObj.capability_note} · ${selectedTranscriberModelObj.pricing_note}`
                        : 'Select a transcriber model'
                    }
                  >
                    {(selectedTranscriberProviderObj?.models || []).map((m) => (
                      <MenuItem key={m.api_value} value={m.api_value}>
                        {m.tier_label}: {m.display_name} ({m.api_value})
                        {m.supports_code_switching ? ' · Hinglish/Code-Switching' : ''}
                      </MenuItem>
                    ))}
                  </TextField>
                </>
              ) : (
                <>
                  <TextField
                    size="small"
                    label="Transcriber Provider (Advanced)"
                    value={transcriberProvider}
                    onChange={(e) => setTranscriberProvider(e.target.value)}
                    required
                    disabled={submitting}
                  />
                  <TextField
                    size="small"
                    label="Transcriber Model (Advanced)"
                    value={transcriberModel}
                    onChange={(e) => setTranscriberModel(e.target.value)}
                    required
                    disabled={submitting}
                  />
                </>
              )}

              {/* Telephony Selection */}
              {!advancedMode ? (
                <TextField
                  size="small"
                  select
                  label="Telephony Provider"
                  value={telephonyProvider}
                  onChange={(e) => setTelephonyProvider(e.target.value)}
                  required
                  disabled={submitting || !catalogue}
                  helperText={
                    accountTelephonySet.has(telephonyProvider)
                      ? `Configured on your Bolna account (${discovery.phone_numbers.length} phone number(s) found).`
                      : discovery.telephony_providers.length === 0
                        ? 'No configured telephony phone numbers detected; this provider may require configuration in Bolna before calls can be placed.'
                        : selectedTelephonyObj?.compatibility_note || ''
                  }
                >
                  {(catalogue?.telephony_providers || []).map((p) => (
                    <MenuItem key={p.api_value} value={p.api_value}>
                      {p.display_name} ({p.api_value})
                      {accountTelephonySet.has(p.api_value) ? ' — Configured on Account' : ''}
                    </MenuItem>
                  ))}
                </TextField>
              ) : (
                <TextField
                  size="small"
                  label="Telephony Provider (Advanced)"
                  value={telephonyProvider}
                  onChange={(e) => setTelephonyProvider(e.target.value)}
                  required
                  disabled={submitting}
                />
              )}

              <TextField
                size="small"
                select
                label="Language Mode"
                value={languageMode}
                onChange={(e) => setLanguageMode(e.target.value)}
                disabled={submitting}
              >
                <MenuItem value="multilingual">Multilingual (Conversational Switching)</MenuItem>
                <MenuItem value="auto_detect">Auto-Detect Candidate Language</MenuItem>
                <MenuItem value="single">Single Language Only</MenuItem>
              </TextField>
              <TextField
                size="small"
                select
                label="Default / Starting Language"
                value={defaultLanguage}
                onChange={(e) => handleDefaultLanguageChange(e.target.value)}
                disabled={submitting || Object.keys(supportedLanguages).length === 0}
              >
                {Object.entries(supportedLanguages).map(([code, label]) => (
                  <MenuItem key={code} value={code}>
                    {label} ({code})
                  </MenuItem>
                ))}
              </TextField>
            </Box>

            {languageCompatibilityWarning && (
              <Alert severity="warning">{languageCompatibilityWarning}</Alert>
            )}

            {languageMode !== 'single' && Object.keys(supportedLanguages).length > 0 && (
              <Box>
                <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 0.75 }}>
                  Supported Conversation Languages (click to toggle):
                </Typography>
                <Stack direction="row" spacing={0.75} flexWrap="wrap" gap={0.75}>
                  {Object.entries(supportedLanguages).map(([code, label]) => {
                    const active = selectedLanguages.includes(code);
                    return (
                      <Chip
                        key={code}
                        size="small"
                        label={`${label} (${code})`}
                        color={active ? 'primary' : 'default'}
                        variant={active ? 'filled' : 'outlined'}
                        onClick={() => !submitting && toggleSupportedLanguage(code)}
                      />
                    );
                  })}
                </Stack>
              </Box>
            )}

            {/* Advanced Configuration Toggle */}
            <Box>
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    checked={advancedMode}
                    onChange={(e) => setAdvancedMode(e.target.checked)}
                    disabled={submitting}
                  />
                }
                label="Advanced Configuration (manual provider/model/voice overrides)"
              />
              <Collapse in={advancedMode}>
                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2, mt: 1 }}>
                  <TextField
                    size="small"
                    label="Synthesizer Provider"
                    value={synthesizerProvider}
                    onChange={(e) => setSynthesizerProvider(e.target.value)}
                    required={advancedMode}
                    disabled={submitting}
                  />
                  <TextField
                    size="small"
                    label="Synthesizer Model"
                    value={synthesizerModel}
                    onChange={(e) => setSynthesizerModel(e.target.value)}
                    required={advancedMode}
                    disabled={submitting}
                  />
                  <TextField
                    size="small"
                    label="Voice Name"
                    value={voiceName}
                    onChange={(e) => setVoiceName(e.target.value)}
                    required={advancedMode}
                    disabled={submitting}
                  />
                  <TextField
                    size="small"
                    label="Voice ID"
                    value={voiceId}
                    onChange={(e) => setVoiceId(e.target.value)}
                    disabled={submitting}
                  />
                </Box>
              </Collapse>
            </Box>

            {status?.configured && (
              <FormControlLabel
                control={
                  <Checkbox
                    checked={allowDuplicate}
                    onChange={(e) => setAllowDuplicate(e.target.checked)}
                    disabled={submitting}
                  />
                }
                label="Replace existing configured agent and create a new Bolna agent"
              />
            )}

            <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1}>
              <Typography variant="caption" color="text.secondary">
                API key remains server-side in backend <code>.env</code>. Outbound calls remain disabled.
              </Typography>
              <Button
                type="submit"
                variant="contained"
                disabled={submitting || (status?.configured && !allowDuplicate)}
                startIcon={submitting ? <CircularProgress size={16} color="inherit" /> : null}
              >
                {submitting ? 'Creating Agent…' : 'Create Bolna Agent'}
              </Button>
            </Stack>
          </Stack>
        </Box>
      </Collapse>
    </Paper>
  );
}
