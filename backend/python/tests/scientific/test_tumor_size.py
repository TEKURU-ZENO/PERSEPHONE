"""
The tumour-size test's machinery, on synthetic data (no patient data): the spreadsheet reader drops and counts what
it cannot use, splits are fixed by patient key, the regression-and-growth fit recovers known rates, the grid
reproduces the base curve with the correction off, and the correction is bounded and trainable.
"""
import zipfile

import numpy as np
import pytest
import torch

from backend.python.compute.clinical_validation.calibration import tumor_size as T
from backend.python.compute.clinical_validation.calibration import tumor_size_loader as L

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def _xlsx(path, rows):
    cells = []
    for r, row in enumerate([list(L.COLUMNS)] + rows, start=1):
        cs = "".join(f'<c r="{col}{r}" t="inlineStr"><is><t>{v}</t></is></c>' for col, v in zip("ABCD", row))
        cells.append(f'<row r="{r}">{cs}</row>')
    sheet = f'<worksheet {NS}><sheetData>{"".join(cells)}</sheetData></worksheet>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


def _series(diameters, days=None, arm="Study_4_Arm_1", pid="p"):
    days = days or [-5.0 + 42.0 * i for i in range(len(diameters))]
    return L.TumorSeries(patient_id=pid, study="_".join(arm.split("_")[:2]), arm=arm, days=list(days), diameters_mm=list(diameters))


def _rg_case(d0=40.0, k=0.01, g=0.002, n=8, pid="p", arm="Study_4_Arm_1"):
    days = [42.0 * i for i in range(n)]
    return T.build_case(_series(T.rg_diameter(days, d0, k, g), days, arm=arm, pid=pid))


def test_reader_drops_and_counts_what_it_cannot_use(tmp_path):
    rows = [["1E+18", "-3", "40", "Study_1_Arm_1"], ["1E+18", "40", "NOT EVALUABLE", "Study_1_Arm_1"],
            ["1E+18", "80", "30", "Study_1_Arm_1"], ["1E+18", "80", "34", "Study_1_Arm_1"], ["2E+18", "0", "12", "Study_2_Arm_2"]]
    series, report = L.load_tumor_series(_xlsx(tmp_path / "t.xlsx", rows), verify_hash=False)
    assert report["not_evaluable_rows"] == 1 and report["same_day_duplicates"] == 1 and report["patients"] == 2
    first = next(s for s in series if s.study == "Study_1")
    assert first.days == [-3.0, 80.0] and first.diameters_mm == [40.0, 32.0] and first.not_evaluable == 1


def test_reader_refuses_a_file_that_is_not_the_recorded_one(tmp_path):
    with pytest.raises(ValueError):
        L.load_tumor_series(_xlsx(tmp_path / "t.xlsx", [["1", "0", "10", "Study_1_Arm_1"]]))


def test_splits_are_fixed_by_patient_key():
    keys = [f"Study_4:{i}" for i in range(500)]
    assert [T.split_of(k) for k in keys] == [T.split_of(k) for k in keys]
    assert 0.3 < np.mean([T.split_of(k) == "test" for k in keys]) < 0.5
    assert {T.fold_of(k) for k in keys} == set(range(T.FOLDS))
    assert 0.1 < np.mean([T.early_stopping_patient(k) for k in keys]) < 0.3


def test_case_uses_three_points_as_history_and_keeps_zero_diameters():
    case = T.build_case(_series([20.0, 10.0, 4.0, 0.0, 0.0]))
    assert len(case.t_hist) == 3 and len(case.t_fore) == 2 and case.t_hist[0] == 0.0
    assert np.allclose(case.y_fore, 0.0) and case.first_day == -5.0
    assert not T.eligible(_series([20.0, 10.0, 4.0, 0.0])) and T.eligible(_series([20.0, 10.0, 4.0, 0.0, 0.0]))


def test_baselines():
    case = T.build_case(_series([np.e ** 3 - 1, np.e ** 2 - 1, np.e - 1, 1.0, 1.0], days=[0, 10, 20, 30, 50]))
    assert np.allclose(T.last_value_forecast(case), 1.0)
    assert np.allclose(T.single_exponential_forecast(case), [0.0, 0.0])      # the line reaches 0 at day 30 and is floored


def test_regression_and_growth_fit_recovers_the_curve():
    case = _rg_case()
    fit = T.fit_rg(case)
    assert np.allclose(T.rg_y(case.t_hist, fit), case.y_hist, atol=1e-3)


def test_a_tight_prior_pulls_the_rates_to_the_population():
    case = _rg_case(k=0.02, g=0.0005)
    prior = {"k": (float(np.log(0.003)), 1e-3), "g": (float(np.log(0.003)), 1e-3)}
    fit = T.fit_rg(case, prior)
    assert abs(np.log(fit["k"]) - np.log(0.003)) < 0.05 and abs(np.log(fit["g"]) - np.log(0.003)) < 0.05
    assert T.population_prior([{"k": 0.01, "g": 0.01}] * 3)["k"][1] == 1e-3


def test_grid_reproduces_the_anchored_base_curve_with_the_correction_off():
    cases = [_rg_case(pid="a"), _rg_case(d0=15.0, k=0.03, g=0.004, n=6, pid="b", arm="Study_5_Arm_1")]
    fits = [{"d0": 40.0, "k": 0.008, "g": 0.003}, {"d0": 15.0, "k": 0.02, "g": 0.006}]
    batch = T.Batch(cases, fits)
    on_grid = batch.unpack(batch.forecasts(None))
    direct = T.anchored_base_forecasts(cases, fits)
    for a, b in zip(on_grid, direct):
        assert np.allclose(a, b, atol=0.02)


def test_correction_is_bounded_and_training_lowers_the_loss():
    assert float(T.Correction()(torch.randn(50, T.BASE_FEATURES + len(T.ARMS)) * 10).abs().max()) <= 1.0
    truth = [_rg_case(d0=30.0 + i, k=0.004, g=0.006, pid=str(i)) for i in range(12)]
    wrong = [{"d0": 30.0 + i, "k": 0.004, "g": 0.001} for i in range(12)]     # the base curve grows too slowly
    batch = T.Batch(truth, wrong)
    before = batch.mean_rmse(None)
    model, history = T.train_correction(batch, batch, seed=1, max_epochs=60)
    assert batch.mean_rmse(model) < before and len(history) <= 60
    assert len(T.ensemble_forecasts([model, model], batch)[0]) == len(truth[0].t_fore)


def test_scoring_and_stack():
    case = T.build_case(_series([10.0, 10.0, 10.0, 10.0, 10.0]))
    assert T.rmse(case, case.y_fore) == 0.0 and T.mae_mm(case, case.y_fore) < 1e-9
    assert np.isclose(T.mae_mm(case, T.to_y([12.0, 8.0])), 2.0)
    right, wrong = [case.y_fore], [case.y_fore + 1.0]
    assert T.best_stack_weight([case], right, wrong)[0] == 1.0
    assert T.best_stack_weight([case], wrong, right)[0] == 0.0
    assert T.best_stack_weight([case], [case.y_fore + 1.0], [case.y_fore - 1.0])[0] == 0.5


def test_weights_make_each_group_count_equally():
    a, b = _rg_case(pid="a"), _rg_case(pid="b")
    fits = [{"d0": 40.0, "k": 0.01, "g": 0.002}] * 2
    plain = T.Batch([a, b], fits)
    weighted = T.Batch([a, b], fits, weights=[1.0, 3.0])
    assert torch.allclose(plain.weights, torch.tensor([0.5, 0.5]))
    assert torch.allclose(weighted.weights, torch.tensor([0.25, 0.75]))


def test_multi_label_categories_and_custom_grid():
    case = _rg_case(pid="a")
    case.arm = "BRCA|drugA|drugB"
    vocabulary = ["BRCA", "drugA", "drugB", "drugC"]
    batch = T.Batch([case], [{"d0": 40.0, "k": 0.01, "g": 0.002}], vocabulary=vocabulary, grid=np.arange(0.0, 400.0, 1.0), bound=0.05)
    assert batch.static[0, -4:].tolist() == [1.0, 1.0, 1.0, 0.0]
    model = T.Correction(n_categories=len(vocabulary))
    assert batch.forecasts(model).shape == (1, len(case.t_fore))
