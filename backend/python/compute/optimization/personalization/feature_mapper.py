def map_clinical_features(patient):
  metrics = patient.clinical_metrics or {}
  return {
    "age": metrics.get("age"),
    "mutationBurden": metrics.get("tmb_score")
  }
