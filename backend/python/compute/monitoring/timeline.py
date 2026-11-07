"""
Patient Timeline module for PERSEPHONE Clinical Monitoring & Longitudinal Intelligence.
Maintains multi-stream chronological clinical events spanning diagnoses, treatments,
imaging measurements, laboratory values, genomics, and toxicities.
"""

class PatientTimeline:
    """
    Manages longitudinal patient clinical history and multi-stream timeline sequencing.
    """

    @classmethod
    def get_patient_timeline(cls, patient_id=None, events=None):
        """
        Returns the patient's recorded events in day order. No record means an empty timeline.
        """
        return sorted(events or [], key=lambda e: e.get("day", 0))

    @classmethod
    def get_events_by_category(cls, timeline, category):
        """Filters events by category (e.g., 'treatment', 'imaging', 'lab')."""
        return [e for e in timeline if e.get("category") == category]

    @classmethod
    def get_metrics_stream(cls, timeline, metric_key):
        """Extracts a continuous (day, value) metric stream."""
        stream = []
        for e in timeline:
            metrics = e.get("metrics", {})
            if metric_key in metrics:
                stream.append({"day": e["day"], "date": e.get("date"), "value": metrics[metric_key]})
        return stream
