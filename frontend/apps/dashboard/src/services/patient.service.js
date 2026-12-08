/**
 * Patient Service
 * Active session state is held in memory only; durable persistence goes
 * strictly through the authenticated/encrypted backend `/api/v1/python/cases/*`
 * endpoints (never plaintext browser storage).
 */

const SYNTHETIC_MARKERS = ['patient-a', 'patient-b', 'patient-c', 'elena rostova', 'marcus vance', 'synthetic_demo'];
const sessionPatients = Object.create(null);

function isLegacySynthetic(record) {
  if (!record || typeof record !== 'object') return true;
  const raw = JSON.stringify(record).toLowerCase();
  return SYNTHETIC_MARKERS.some((m) => raw.includes(m));
}

function sanitizeForBackend(patient) {
  if (!patient || typeof patient !== 'object') return patient;
  const clean = { ...patient };
  if (clean.name && !clean.label) {
    clean.label = String(clean.name);
  }
  delete clean.name;
  delete clean.birthDate;
  delete clean.birthdate;
  delete clean.dob;
  delete clean.date_of_birth;
  delete clean.ssn;
  delete clean.email;
  delete clean.phone;
  if (typeof clean.age === 'number' && clean.age > 90) {
    clean.age = 90;
  }
  return clean;
}

async function syncSaveToEncryptedBackend(patient) {
  if (typeof fetch !== 'function' || typeof window === 'undefined') return null;
  const payload = sanitizeForBackend(patient);
  const res = await fetch('/api/v1/python/cases/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ patient: payload })
  });
  if (!res.ok) {
    let detail = '';
    try {
      const errBody = await res.json();
      detail = errBody?.error || '';
    } catch (_) {}
    throw new Error(detail || `Encrypted case save failed with HTTP ${res.status}`);
  }
  return res.json();
}

async function syncDeleteFromEncryptedBackend(id) {
  if (typeof fetch !== 'function' || typeof window === 'undefined' || !id) return null;
  const res = await fetch('/api/v1/python/cases/delete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id })
  });
  if (!res.ok) {
    let detail = '';
    try {
      const errBody = await res.json();
      detail = errBody?.error || '';
    } catch (_) {}
    throw new Error(detail || `Encrypted case delete failed with HTTP ${res.status}`);
  }
  return res.json();
}

export const PatientService = {
  getPatient(id) {
    return sessionPatients[id] || null;
  },

  getAllPatients() {
    return Object.values(sessionPatients);
  },

  getPatientIds() {
    return Object.keys(sessionPatients);
  },

  addPatient(patient) {
    if (isLegacySynthetic(patient)) {
      throw new Error('Synthetic or demo patient records are blocked by real-data provenance policy.');
    }
    sessionPatients[patient.id] = patient;
    syncSaveToEncryptedBackend(patient).catch((err) => {
      console.error('[PATIENT SERVICE] Backend encrypted persistence error:', err);
      if (typeof document !== 'undefined' && typeof CustomEvent === 'function') {
        document.dispatchEvent(new CustomEvent('persephone:persistence-error', { detail: { action: 'save', error: err.message } }));
      }
    });
    return patient;
  },

  removePatient(id) {
    delete sessionPatients[id];
    syncDeleteFromEncryptedBackend(id).catch((err) => {
      console.error('[PATIENT SERVICE] Backend delete error:', err);
      if (typeof document !== 'undefined' && typeof CustomEvent === 'function') {
        document.dispatchEvent(new CustomEvent('persephone:persistence-error', { detail: { action: 'delete', error: err.message } }));
      }
    });
  }
};
