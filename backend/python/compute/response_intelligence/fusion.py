"""
Multimodal fusion for the response module.

Collects what the record provides across imaging, genomics, pharmacology, trials and monitoring into one typed
vector. A value the record does not provide stays None and is marked missing: nothing is imputed, and no
confidence is attached, because none has been measured.
"""
import time

from backend.python.compute.response_intelligence.availability import number


class MultimodalFeature:
    """One input, with where it came from and whether the record provided it."""

    def __init__(self, name, value, source, confidence=None, missingness=None, provenance=None, timestamp=None):
        self.name = name
        self.value = value
        self.source = source
        # A confidence is kept only if a caller supplies a measured one; fusion never invents one.
        self.confidence = None if confidence is None else float(confidence)
        self.missingness = (value is None) if missingness is None else bool(missingness)
        self.provenance = provenance or ("Not recorded" if self.missingness else "Provided in the record")
        self.timestamp = timestamp or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def to_dict(self):
        return {
            "name": self.name,
            "value": self.value,
            "source": self.source,
            "confidence": None if self.confidence is None else round(self.confidence, 3),
            "missingness": self.missingness,
            "provenance": self.provenance,
            "timestamp": self.timestamp,
        }


class MultimodalResponseVector:
    """Typed inputs by stream: imaging, genomic, pharmacologic, trial and longitudinal."""

    def __init__(self, imaging=None, genomic=None, pharmacologic=None, trial=None, longitudinal=None, provenance=None):
        self.imaging = imaging or {}
        self.genomic = genomic or {}
        self.pharmacologic = pharmacologic or {}
        self.trial = trial or {}
        self.longitudinal = longitudinal or {}
        self.provenance = provenance or {}

    @property
    def features(self):
        res = {}
        for stream in (self.imaging, self.genomic, self.pharmacologic, self.trial, self.longitudinal):
            res.update(stream)
        return res

    def get_feature(self, category, name, default=None):
        """The provided value, or default (None unless a caller asks otherwise) when the record lacks it."""
        feat = getattr(self, category, {}).get(name)
        return feat.value if feat is not None and feat.value is not None else default

    def to_dict(self):
        return {
            "imaging": {k: v.to_dict() for k, v in self.imaging.items()},
            "genomic": {k: v.to_dict() for k, v in self.genomic.items()},
            "pharmacologic": {k: v.to_dict() for k, v in self.pharmacologic.items()},
            "trial": {k: v.to_dict() for k, v in self.trial.items()},
            "longitudinal": {k: v.to_dict() for k, v in self.longitudinal.items()},
            "provenance": self.provenance,
        }


def _first(raw, *keys):
    """The first of these keys that holds a value."""
    for key in keys:
        value = raw.get(key)
        if value is not None and not (isinstance(value, str) and not value.strip()):
            return value
    return None


def _text(value):
    return None if value is None else str(value).strip() or None


class MultimodalResponseFusion:
    """Builds a MultimodalResponseVector from the record, without filling anything in."""

    @classmethod
    def fuse(cls, patient_data=None):
        data = patient_data or {}
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        def feature(name, value, source):
            return MultimodalFeature(name=name, value=value, source=source, timestamp=timestamp)

        img = data.get("imaging") or data.get("image") or {}
        imaging_feats = {
            "tumor_purity": feature("tumor_purity", number(_first(img, "tumor_purity")), "pathology"),
            "necrosis_ratio": feature("necrosis_ratio", number(_first(img, "necrosis_ratio", "necrosis")), "pathology"),
            "til_density": feature("til_density", number(_first(img, "til_density")), "pathology"),
            "heterogeneity_index": feature("heterogeneity_index", number(_first(img, "heterogeneity_index", "heterogeneity")), "radiology"),
        }

        gen = data.get("genomics") or data.get("genomic") or {}
        variants = [str(v) for v in (gen.get("variants") or data.get("variants") or []) if v not in (None, "")]
        primary = _text(_first(gen, "primary_variant")) or (variants[0] if variants else None)
        if primary and primary not in variants:
            variants = [primary, *variants]
        genomic_feats = {
            "variants": feature("variants", variants or None, "genomics"),
            "primary_variant": feature("primary_variant", primary, "genomics"),
            "hrd_score": feature("hrd_score", number(_first(gen, "hrd_score")), "genomics"),
            "tmb_mut_per_mb": feature("tmb_mut_per_mb", number(_first(gen, "tmb", "tmb_mut_per_mb")), "genomics"),
            "msi_status": feature("msi_status", _text(_first(gen, "msi_status", "msi")), "genomics"),
        }

        pharma = data.get("pharmacogenomics") or data.get("pharmacologic") or data.get("pharma") or {}
        drug = _text(_first(pharma, "candidate_drug", "top_candidate")) or _text(data.get("proposed_drug"))
        pharma_feats = {
            "candidate_drug": feature("candidate_drug", drug, "record"),
            "predicted_ic50_um": feature("predicted_ic50_um", number(_first(pharma, "predicted_ic50_um", "ic50")), "pharmacogenomics"),
            "synergy_score": feature("synergy_score", number(_first(pharma, "synergy_score")), "pharmacogenomics"),
        }

        trial = data.get("trials") or data.get("trial") or {}
        trial_id = _text(trial.get("top_trial_id")) if isinstance(trial, dict) else None
        trial_feats = {
            "top_trial_id": feature("top_trial_id", trial_id, "trials.trial_matcher"),
            "match_score": feature("match_score", number(trial.get("match_score")) if isinstance(trial, dict) else None, "trials.trial_ranker"),
        }

        mon = data.get("monitoring") or data.get("longitudinal") or {}
        grade = number(_first(mon, "max_grade", "current_ctcae_grade"))
        long_feats = {
            "current_volume_cm3": feature("current_volume_cm3", number(_first(mon, "current_volume_cm3", "current_volume")), "monitoring"),
            "volume_velocity": feature("volume_velocity", number(_first(mon, "volume_velocity", "velocity")), "monitoring"),
            "ctdna_vaf_pct": feature("ctdna_vaf_pct", number(_first(mon, "ctdna_vaf_pct", "vaf")), "monitoring"),
            "current_ctcae_grade": feature("current_ctcae_grade", None if grade is None else int(grade), "monitoring"),
        }

        all_features = [*imaging_feats.values(), *genomic_feats.values(), *pharma_feats.values(), *trial_feats.values(), *long_feats.values()]
        missing = [f.name for f in all_features if f.missingness]
        provenance = {
            "extraction_timestamp": timestamp,
            "total_features": len(all_features),
            "observed_features": len(all_features) - len(missing),
            "missing_features": missing,
            "imputed_features": 0,
            "missingness_ratio": round(len(missing) / len(all_features), 3),
            "fusion_mode": "provided values only; nothing imputed",
        }
        return MultimodalResponseVector(imaging_feats, genomic_feats, pharma_feats, trial_feats, long_feats, provenance)
