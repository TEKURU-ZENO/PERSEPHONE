/**
 * Patient Entry Component
 * The dashboard holds no patients of its own. Everything shown comes from what
 * is entered here; a field left blank stays blank and is reported as not assessed.
 */

import { escapeHtml } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';

// Same plausible ranges as backend/python/compute/clinical_evidence/lab_units.py. A value outside them is refused, not converted.
const LABS = [
  { key: 'eGFR', label: 'eGFR (mL/min/1.73m²)', low: 1, high: 200 },
  { key: 'AST_ALT_xULN', label: 'AST/ALT (× ULN)', low: 0.05, high: 100, aboveHint: 'This looks like U/L. Divide by the upper limit of normal.' },
  { key: 'bilirubin_xULN', label: 'Bilirubin (× ULN)', low: 0.05, high: 50, aboveHint: 'This looks like µmol/L. Divide by the upper limit of normal.' },
  { key: 'ANC', label: 'ANC (cells/µL)', low: 50, high: 100000, belowHint: 'This looks like ×10⁹/L. Multiply by 1000.' },
  { key: 'platelets', label: 'Platelets (/µL)', low: 2000, high: 2000000, belowHint: 'This looks like ×10⁹/L. Multiply by 1000.' },
  { key: 'QTc', label: 'QTc (ms)', low: 250, high: 700, belowHint: 'This looks like seconds. Multiply by 1000.' }
];

export function labProblems(fields) {
  const problems = [];
  LABS.forEach(({ key, low, high, belowHint, aboveHint }) => {
    if (fields[key] === undefined || String(fields[key]).trim() === '') return;
    const value = parseFloat(fields[key]);
    if (!Number.isFinite(value)) problems.push(`${key} must be a number.`);
    else if (value < low) problems.push(`${key} = ${value} is below the plausible range (${low} to ${high}). ${belowHint || ''}`.trim());
    else if (value > high) problems.push(`${key} = ${value} is above the plausible range (${low} to ${high}). ${aboveHint || ''}`.trim());
  });
  return problems;
}

const number = (value) => {
  const n = parseFloat(value);
  return Number.isFinite(n) ? n : null;
};

const initials = (name) => name.split(/\s+/).filter(Boolean).map(w => w[0]).slice(0, 2).join('').toUpperCase();

export function buildPatient(fields) {
  const variants = fields.variants.split('\n').map(v => v.trim()).filter(Boolean);
  const labs = {};
  LABS.forEach(({ key }) => {
    const value = number(fields[key]);
    if (value !== null) labs[key] = value;
  });
  const label = (fields.label || fields.name || '').trim() || fields.id.trim();
  const diagnosis = fields.diagnosis.trim();
  const rawAge = number(fields.age);
  const safeAge = rawAge !== null && rawAge > 90 ? 90 : rawAge;

  return {
    id: fields.id.trim(),
    label,
    age: safeAge,
    gender: fields.sex || null,
    sex: fields.sex || null,
    diagnosis,
    cancer_type: diagnosis,
    cancerType: diagnosis,
    tumorType: diagnosis,
    stage: fields.stage.trim(),
    avatar: initials(label),
    status: 'Entered',
    proposedDrug: fields.drug.trim() || null,
    recommendedTherapy: fields.drug.trim() || null,
    priorTherapies: [],
    clinicalSummary: fields.summary.trim(),
    modelParams: null,
    tumor_volume: number(fields.tumor_volume),
    hrd_score: number(fields.hrd_score),
    tmb: number(fields.tmb),
    variants,
    genomics: {
      variants: variants.map(v => {
        const [gene, ...rest] = v.split(/\s+/);
        return { gene, variant: rest.join(' ') };
      }),
      tumorMutationalBurden: number(fields.tmb),
      microsatelliteStatus: null,
      pathwayDisruption: {}
    },
    transcriptomics: { markers: [] },
    clinicalMetrics: { renal: '', hepatic: '', blood: '', toxicityGrade: {} },
    labs,
    timeline: fields.timeline,
    trials: [],
    citations: [],
    telemetry: null
  };
}

export function parseTimeline(text) {
  if (!text.trim()) return [];
  const parsed = JSON.parse(text);
  const events = Array.isArray(parsed) ? parsed : parsed.timeline;
  if (!Array.isArray(events)) throw new Error('Timeline must be a list of events.');
  return events;
}

export function openPatientEntry({ dismissable = true } = {}) {
  document.getElementById('patient-entry-overlay')?.remove();

  const input = (name, label, attrs = '') => `
    <label style="display:flex; flex-direction:column; gap:3px; font-size:0.72rem; color:var(--text-secondary);">
      ${escapeHtml(label)}
      <input name="${escapeHtml(name)}" ${/* html */ attrs} style="background:#0b1320; border:1px solid rgba(0,255,255,0.2); color:#fff; font-size:0.8rem; padding:6px 8px; border-radius:4px;">
    </label>`;
  const area = (name, label, rows, placeholder = '') => `
    <label style="display:flex; flex-direction:column; gap:3px; font-size:0.72rem; color:var(--text-secondary);">
      ${escapeHtml(label)}
      <textarea name="${escapeHtml(name)}" rows="${escapeHtml(rows)}" placeholder="${escapeHtml(placeholder)}" style="background:#0b1320; border:1px solid rgba(0,255,255,0.2); color:#fff; font-size:0.78rem; padding:6px 8px; border-radius:4px; font-family:inherit;"></textarea>
    </label>`;
  const heading = (text) => `<div style="font-size:0.75rem; font-weight:600; color:var(--cyan); margin-top:0.25rem;">${escapeHtml(text)}</div>`;
  const grid = (html) => `<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:0.6rem;">${/* html */ html}</div>`;

  const overlay = document.createElement('div');
  overlay.id = 'patient-entry-overlay';
  overlay.style.cssText = 'position:fixed; inset:0; z-index:1000; display:flex; align-items:flex-start; justify-content:center; overflow-y:auto; padding:2rem 1rem; background:rgba(3,7,18,0.92);';
  overlay.innerHTML = `
    <form id="patient-entry-form" role="dialog" aria-modal="true" aria-labelledby="patient-entry-title" class="panel-card" style="width:100%; max-width:720px; padding:1.25rem; display:flex; flex-direction:column; gap:0.75rem; background:#0a1220; border:1px solid rgba(0,255,255,0.2); border-radius:8px;">
      <div>
        <h2 id="patient-entry-title" style="margin:0; font-size:1.05rem;">Enter a patient</h2>
        <p class="text-muted" style="margin:0.3rem 0 0; font-size:0.75rem;">PERSEPHONE ships with no patients. Anything left blank is reported as not assessed, and a safety check that needs it will abstain. Cases are de-identified and encrypted on the backend rather than stored in browser localStorage. Research use only.</p>
      </div>
      ${heading('Identity')}
      ${grid(input('id', 'De-identified Patient ID (required)', 'required') + input('label', 'Study label (no PHI or names)') + input('age', 'Age (capped at 90 for Safe Harbor)', 'type="number" min="0" max="90"') + `
        <label style="display:flex; flex-direction:column; gap:3px; font-size:0.72rem; color:var(--text-secondary);">
          Sex
          <select name="sex" style="background:#0b1320; border:1px solid rgba(0,255,255,0.2); color:#fff; font-size:0.8rem; padding:6px 8px; border-radius:4px;">
            <option value="">Not recorded</option><option value="Female">Female</option><option value="Male">Male</option>
          </select>
        </label>`)}
      ${heading('Disease')}
      ${grid(input('diagnosis', 'Diagnosis') + input('stage', 'Stage') + input('drug', 'Proposed drug'))}
      ${area('variants', 'Variants, one per line (gene first)', 3, 'GENE p.Change')}
      <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap; font-size:0.72rem; color:var(--text-secondary);">
        <label for="patient-entry-vcf">Or load an annotated VCF (VEP or SnpEff):</label>
        <input type="file" id="patient-entry-vcf" accept=".vcf,.txt,text/plain" style="font-size:0.72rem;">
        <span id="patient-entry-vcf-status" role="status" aria-live="polite"></span>
      </div>
      ${grid(input('hrd_score', 'HRD score', 'type="number" step="any"') + input('tmb', 'TMB (mut/Mb)', 'type="number" step="any"') + input('tumor_volume', 'Tumor volume (cm³)', 'type="number" step="any"'))}
      ${heading('Labs')}
      ${grid(LABS.map(l => input(l.key, l.label, 'type="number" step="any"')).join(''))}
      ${heading('Record')}
      ${area('summary', 'Clinical summary', 2)}
      ${area('timeline', 'Timeline events as JSON (optional)', 3, '[{"day": 0, "category": "imaging", "title": "...", "metrics": {"tumorVolume": 0}}]')}
      <div id="patient-entry-error" role="alert" style="display:none; color:#f87171; font-size:0.75rem;"></div>
      <div style="display:flex; justify-content:flex-end; gap:0.5rem;">
        ${dismissable ? '<button type="button" id="patient-entry-cancel" class="btn-sm">Cancel</button>' : ''}
        <button type="submit" class="btn-sm">Save patient</button>
      </div>
    </form>
  `;
  document.body.appendChild(overlay);

  overlay.querySelector('#patient-entry-cancel')?.addEventListener('click', () => overlay.remove());
  // A dialog takes focus when it opens, and Escape closes it when it can be closed at all.
  const opener = document.activeElement;
  overlay.querySelector('input, textarea, select')?.focus();
  overlay.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && dismissable) {
      overlay.remove();
      if (opener && typeof opener.focus === 'function') opener.focus();
    }
  });

  // A VCF is read by the runtime, which uses only VEP or SnpEff annotations and reports every line it leaves out.
  overlay.querySelector('#patient-entry-vcf').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    const status = overlay.querySelector('#patient-entry-vcf-status');
    if (!file) return;
    status.textContent = 'Reading...';
    try {
      const res = await fetch('/api/v1/python/genomics/vcf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ vcf_text: await file.text() })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `The file could not be read (${res.status}).`);
      const box = overlay.querySelector('textarea[name="variants"]');
      const existing = box.value.split('\n').map(v => v.trim()).filter(Boolean);
      box.value = [...new Set([...existing, ...data.variants])].join('\n');
      status.textContent = `Added ${data.variants.length} variant(s); ${data.skipped.length} line(s) left out. ${data.notice}`;
      if (data.skipped.length) status.title = data.skipped.slice(0, 20).map(s => `Line ${s.line}: ${s.reason}`).join('\n');
    } catch (err) {
      status.textContent = err.message;
    }
  });

  overlay.querySelector('#patient-entry-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const fields = Object.fromEntries(new FormData(e.target).entries());
    const error = overlay.querySelector('#patient-entry-error');
    const problems = labProblems(fields);
    if (problems.length) {
      error.textContent = problems.join(' ');
      error.style.display = 'block';
      return;
    }
    try {
      fields.timeline = parseTimeline(fields.timeline);
    } catch (err) {
      error.textContent = `Timeline is not valid JSON: ${err.message}`;
      error.style.display = 'block';
      return;
    }
    overlay.remove();
    patientStore.addPatient(buildPatient(fields));
    // A new patient leads straight to the evidence pipeline, where the proposed drug can be checked.
    document.dispatchEvent(new CustomEvent('persephone:open-evidence'));
  });
}
