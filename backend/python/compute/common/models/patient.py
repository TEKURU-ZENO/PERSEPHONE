from backend.python.compute.simulation.params import get_default_model_params

class PatientTwin:
  def __init__(self, patient_id, name, stage, diagnosis, variants=None, clinical_metrics=None, model_params=None):
    self.patient_id = patient_id
    self.name = name
    self.stage = stage
    self.diagnosis = diagnosis
    self.variants = variants or []
    self.clinical_metrics = clinical_metrics or {}
    self.model_params = model_params if model_params is not None else {}

  @classmethod
  def from_json(cls, data):
    pid = data.get('id', '')
    p_params = data.get('modelParams') or data.get('model_params')

    return cls(
      patient_id=pid,
      name=data.get('name', ''),
      stage=data.get('stage', ''),
      diagnosis=data.get('diagnosis', ''),
      variants=data.get('genomics', {}).get('variants', []),
      clinical_metrics=data.get('clinicalMetrics', {}),
      model_params=p_params or {}
    )

  def to_json(self):
    return {
      "id": self.patient_id,
      "name": self.name,
      "stage": self.stage,
      "diagnosis": self.diagnosis,
      "genomics": { "variants": self.variants },
      "clinicalMetrics": self.clinical_metrics,
      "modelParams": self.model_params
    }
