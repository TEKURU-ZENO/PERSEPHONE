"""
Response kinetics: clearance rate, time to nadir and a projected volume curve.

Not projected. The earlier clearance rate was an invented function of IC50 and TIL density, and its curve assumed
regrowth at 0.4% a day after nadir. The current volume and its rate of change are reported when the record has them.
"""
from backend.python.compute.response_intelligence.availability import not_available


class ResponseKineticsModeler:
    @classmethod
    def model_kinetics(cls, vector, initial_volume=None):
        volume = initial_volume if initial_volume is not None else vector.get_feature("longitudinal", "current_volume_cm3")
        return not_available(
            "Response kinetics",
            initial_volume_cm3=volume,
            observed_volume_velocity=vector.get_feature("longitudinal", "volume_velocity"),
            clearance_rate_constant=None,
            projected_time_to_nadir_days=None,
            projected_nadir_volume_cm3=None,
            projected_trajectory=[],
            model_version="kinetics-v2",
        )
