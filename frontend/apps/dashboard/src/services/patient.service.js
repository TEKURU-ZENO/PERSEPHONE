/**
 * Patient Service
 * Patients entered in the dashboard. Saved only in this browser.
 */

const STORAGE_KEY = 'persephone.patients';

function load() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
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
    patients[patient.id] = patient;
    save(patients);
    return patient;
  },

  removePatient(id) {
    delete patients[id];
    save(patients);
  }
};
