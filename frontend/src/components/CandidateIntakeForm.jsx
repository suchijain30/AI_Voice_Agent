import { useState } from 'react';
import {
  Box,
  Button,
  CircularProgress,
  Divider,
  Paper,
  Stack,
  TextField,
  Typography,
} from '@mui/material';
import { api } from '../api';

const EMPTY_FORM = {
  full_name: '',
  phone_number: '',
  email: '',
  job_title: '',
  job_description: '',
  years_of_experience: '',
  skills: '',
  location: '',
};

export default function CandidateIntakeForm({ onCreated, onNotify }) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(false);

  function updateField(event) {
    const { name, value } = event.target;
    setForm((current) => ({ ...current, [name]: value }));
    setErrors((current) => ({ ...current, [name]: '' }));
  }

  function validate() {
    const next = {};
    ['full_name', 'phone_number', 'job_title', 'job_description'].forEach((key) => {
      if (!form[key].trim()) next[key] = 'This field is required.';
    });
    if (form.phone_number.trim()) {
      const digits = form.phone_number.replace(/\D/g, '').length;
      if (!/^\+?[0-9][0-9 ().-]{5,24}$/.test(form.phone_number.trim()) || digits < 7 || digits > 15) {
        next.phone_number = 'Enter a valid phone number with 7 to 15 digits.';
      }
    }
    if (form.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) {
      next.email = 'Enter a valid email address.';
    }
    if (form.years_of_experience.trim()) {
      const years = Number(form.years_of_experience);
      if (!Number.isFinite(years) || years < 0 || years > 80 || !/^\d{1,2}(\.\d)?$/.test(form.years_of_experience)) {
        next.years_of_experience = 'Enter a number from 0 to 80, up to one decimal place.';
      }
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  }

  async function submit(event) {
    event.preventDefault();
    if (loading || !validate()) return;
    setLoading(true);
    const payload = {
      ...form,
      email: form.email.trim() || null,
      years_of_experience: form.years_of_experience === '' ? null : Number(form.years_of_experience),
      skills: form.skills.split(',').map((skill) => skill.trim()).filter(Boolean),
      location: form.location.trim() || null,
    };
    try {
      const created = await api.createCandidate(payload);
      setForm({ ...EMPTY_FORM });
      setErrors({});
      onNotify('success', 'Candidate saved successfully.');
      onCreated(created);
    } catch (error) {
      onNotify('error', error.message);
    } finally {
      setLoading(false);
    }
  }

  const field = (name, label, options = {}) => (
    <TextField
      fullWidth
      name={name}
      label={label}
      value={form[name]}
      onChange={updateField}
      error={Boolean(errors[name])}
      helperText={errors[name] || options.helperText || ' '}
      required={options.required || false}
      multiline={options.multiline || false}
      minRows={options.minRows || 1}
      type={options.type || 'text'}
      inputProps={options.inputProps}
      placeholder={options.placeholder}
      disabled={loading}
    />
  );

  return (
    <Paper
      component="form"
      onSubmit={submit}
      elevation={0}
      sx={{ p: { xs: 2.25, sm: 3.5 }, border: '1px solid #e7eaf0', boxShadow: '0 8px 28px rgba(16,24,40,0.04)' }}
    >
      <Stack spacing={2.5}>
        <Box>
          <Typography variant="h6">Candidate details</Typography>
          <Typography variant="body2" color="text.secondary">
            Add the candidate’s contact information and current experience.
          </Typography>
        </Box>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
          {field('full_name', 'Full name', { required: true, placeholder: 'e.g. Asha Rao' })}
          {field('phone_number', 'Phone number', {
            required: true,
            helperText: errors.phone_number || 'Indian numbers may omit +91; include +country code for other countries.',
          })}
          {field('email', 'Email address', { type: 'email', helperText: errors.email || 'Optional' })}
          {field('years_of_experience', 'Years of experience', {
            type: 'number',
            inputProps: { min: 0, max: 80, step: 0.1 },
            helperText: errors.years_of_experience || 'Candidate’s actual work experience, not the role requirement.',
          })}
          {field('skills', 'Skills', { helperText: 'Optional · Separate skills with commas' })}
          {field('location', 'Location', { helperText: 'Optional · Current or preferred location' })}
        </Box>

        <Divider />

        <Box>
          <Typography variant="h6">Role details</Typography>
          <Typography variant="body2" color="text.secondary">
            Describe the position this candidate is being considered for.
          </Typography>
        </Box>
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
          {field('job_title', 'Job title', { required: true, placeholder: 'e.g. Backend Engineer' })}
          <Box sx={{ display: { xs: 'none', sm: 'block' } }} />
          <Box sx={{ gridColumn: { xs: 'auto', sm: '1 / -1' } }}>
            {field('job_description', 'Job description', {
              required: true,
              multiline: true,
              minRows: 3,
              placeholder: 'Key responsibilities, experience, and role context…',
            })}
          </Box>
        </Box>

        <Stack
          direction={{ xs: 'column-reverse', sm: 'row' }}
          justifyContent="space-between"
          alignItems={{ xs: 'stretch', sm: 'center' }}
          spacing={2}
        >
          <Typography variant="caption" color="text.secondary">
            Fields marked with * are required.
          </Typography>
          <Stack direction="row" spacing={1.5} justifyContent="flex-end">
            <Button
              type="button"
              color="inherit"
              disabled={loading}
              onClick={() => {
                setForm({ ...EMPTY_FORM });
                setErrors({});
              }}
            >
              Clear form
            </Button>
            <Button
              type="submit"
              variant="contained"
              disabled={loading}
              startIcon={loading ? <CircularProgress size={16} color="inherit" /> : null}
              sx={{ px: 3, py: 1 }}
            >
              {loading ? 'Saving…' : 'Save candidate'}
            </Button>
          </Stack>
        </Stack>
      </Stack>
    </Paper>
  );
}
