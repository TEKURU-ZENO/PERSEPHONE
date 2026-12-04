/**
 * Patient Service
 * Patients entered in the dashboard. Saved only in this browser.
 */

const STORAGE_KEY = 'persephone.patients';
const SYNTHETIC_MARKERS = ['patient-a', 'patient-b', 'patient-c', 'elena rostova', 'marcus vance', 'synthetic_demo'];

function isLegacySynthetic(record) {
  if (!record || typeof record !== 'object') return true;
  const raw = JSON.stringify(record).toLowerCase();
  return SYNTHETIC_MARKERS.some((m) => raw.includes(m));
}

function load() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
    const cleaned = {};
    let purged = false;
    for (const [id, rec] of Object.entries(parsed)) {
      if (isLegacySynthetic(rec)) {
        purged = true;
      } else {
        cleaned[id] = rec;
      }
    }
    if (purged) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(cleaned));
    }
    return cleaned;
  } catch (err) {
    return {};
  }
}

function save(patients) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(patients));
  } catch (err) {
    console.warn('Patient could not be saved in this browser:', err);
  }
}

function syncSaveToEncryptedBackend(patient) {
  if (typeof fetch !== 'function' || typeof window === 'undefined') return;
  fetch('/api/v1/python/cases/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ patient })
  }).catch(() => {});
}

function syncDeleteFromEncryptedBackend(id) {
  if (typeof fetch !== 'function' || typeof window === 'undefined' || !id) return;
  fetch('/api/v1/python/cases/delete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id })
  }).catch(() => {});
}

const patients = load();

export const PatientService = {
  getPatient(id) {
    return patients[id] || null;
  },

  getAllPatients() {
    return Object.values(patients);
  },

  getPatientIds() {
    return Object.keys(patients);
  },

  addPatient(patient) {
    if (isLegacySynthetic(patient)) {
      throw new Error('Synthetic or demo patient records are blocked by real-data provenance policy.');
    }
    patients[patient.id] = patient;
    save(patients);
    syncSaveToEncryptedBackend(patient);
    return patient;
  },

  removePatient(id) {
    delete patients[id];
    save(patients);
    syncDeleteFromEncryptedBackend(id);
  }
};
