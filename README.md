# COPD Phenotyping – Reliable classification with interpretable clinical insights

A research prototype (AeroLens) that estimates COPD probability for adults aged 20 and over from five
routinely collected inputs, places each patient in a risk phenotype, shows how precise the estimate is,
and gives a referral recommendation for spirometry. **It is not a diagnostic tool.**

Data: NHANES August 2021–2023 (CDC/NCHS). Outcome: self-reported COPD, emphysema or chronic bronchitis (MCQ160P).

## Method

1. **Cohort:** adults 20+ with a Yes/No COPD answer → 7,793; complete cases → 5,946 (435 COPD, 7.3%).
2. **Inputs:** age, ever smoked 100+ cigarettes, current smoking, asthma, BMI.
3. **Ensemble learning:** soft-voting ensemble of logistic regression, random forest and gradient boosting.
   Model choice followed a rule stated before scoring the test set (deploy the ensemble if its cross-validated
   AUC is within 0.005 of the best single model). The ensemble matched logistic regression; it did not improve it.
4. **Layer 1 – probability interval:** 95% range from 200 bootstrap refits of the deployed ensemble,
   stored as a lookup table. A referral is flagged uncertain when the range spans the cutoff.
5. **Layer 2 – conformal label sets:** split-conformal sets at a 90% target, checked across 200 calibration splits.
6. **Referral rule:** cutoff chosen on the calibration split for 95% sensitivity.
7. **Phenotypes:** k-means on the five inputs (training data only), with observed COPD rate per phenotype.
8. **Subgroups:** reported with case counts; not scored below 10 cases; no fairness claim.

## Key results (held-out test set: n = 1,190, 87 COPD cases)

| Output | Value |
|---|---|
| ROC-AUC | 0.794 (95% CI 0.747–0.834) |
| PR-AUC | 0.249 (chance 0.073) |
| Brier score | 0.061 (prevalence baseline 0.068) |
| Referral cutoff | 2.2% (calibration split, 95% target) |
| Sensitivity at cutoff | 93.1% (CI 87.1–97.8%; 6 of 87 missed) |
| NPV at cutoff | 98.7% (CI 97.6–99.6%) |
| Label coverage (Layer 2) | 90.4% test; 90.5 ± 0.5% across 200 splits |
| Phenotypes (k = 3) | Current smokers 17.6% COPD; asthma history 13.3%; mostly never-smokers, no asthma 3.8% |

The 95% sensitivity target was not met exactly on the test set (93.1%). Report this openly.

## Project layout

```
backend/
  train_final.py        training, model comparison, Layer 1 and Layer 2, referral rule, phenotypes
  main.py               FastAPI service (/predict, /model-info, /screening, /conformal, /features, /health)
  test_api.py           API tests (pytest)
  final_model.pkl       deployed ensemble
  interval_table.json   Layer 1 lookup table (bootstrap percentiles over the input grid)
  conformal.json        Layer 2 threshold, composition, repeated-split evaluation
  screening.json        referral cutoff, metrics, trade-off curve
  phenotypes.json       phenotype profiles and centroids
  model_info.json       sample, metrics, classification table, model comparison, chart data, subgroups
  NHANES_COPD_v2.csv    analysis dataset built from the NHANES files
  *.xpt                 raw NHANES files
  requirements.txt      runtime packages
  requirements-dev.txt  test packages
frontend/
  src/pages/Predict.jsx        patient form, recommendation, interval scale, phenotype, factor chart
  src/pages/Dashboard.jsx      ROC, PR, calibration, referral trade-off, classification table,
                               model comparison, phenotypes, label sets, subgroups
  src/pages/BreatheBetter.jsx  separate page (kept as delivered)
  src/config/features.js       form fields (must match the backend)
  src/config/api.js            backend URL (VITE_API_URL)
  dist/                        production build
```

## Run the backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

## Run the frontend

```bash
cd frontend
npm install
npm run dev                       # http://localhost:5173
```

Set `VITE_API_URL` in `frontend/.env` to point at another backend.

## Regenerate the model and artifacts

```bash
cd backend
python train_final.py             # several minutes: 200 bootstrap refits and 200 calibration splits
pytest -q test_api.py
```

## Before deployment

- Set `ALLOWED_ORIGINS` to the frontend URL (comma-separated). Default allows localhost only.
- Set `VITE_API_URL` to the deployed backend URL before building the frontend.
- Keep the disclaimer on every result (already in the API and UI).

## Limitations

- Outcome is self-reported and not confirmed by spirometry.
- Cross-sectional design; the model estimates current status, not future onset.
- 87 test cases: intervals are wide. Sensitivity at the cutoff is 93.1%, not the 95% target.
- Ensemble did not improve on logistic regression. Phenotypes overlap, so they are descriptive.
- 1,847 adults with missing BMI or smoking data are excluded.
- Probability intervals reflect sampling variability, not error on new populations.
- Not externally validated. Subgroup results are descriptive only.
