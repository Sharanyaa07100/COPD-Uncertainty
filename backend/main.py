
"""
COPD screening estimate API (research prototype, not a diagnostic tool).

Run:  uvicorn main:app --reload --port 8000
Requires the artifacts written by train_final.py in this folder.
"""
import os
import json
import pickle
from typing import Literal, Optional

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_json(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


MODEL = pickle.load(open(os.path.join(HERE, "final_model.pkl"), "rb"))
INTERVAL = _load_json("interval_table.json")
PHENO = _load_json("phenotypes.json")
INFO = _load_json("model_info.json")
CONFORMAL = _load_json("conformal.json")
SCREENING = _load_json("screening.json")

QHAT = CONFORMAL["qhat"]
REFER_CUTOFF = SCREENING["refer_cutoff"]

# Must match the feature order used in train_final.py
FEATURES = [
    "RIDAGEYR",
    "SMQ020_ever",
    "MCQ010_asthma",
    "BMXBMI",
    "current_smoker",
]

FACTOR_NAMES = {
    "RIDAGEYR": "Age (years)",
    "SMQ020_ever": "Ever smoked 100+ cigarettes",
    "MCQ010_asthma": "Asthma",
    "BMXBMI": "BMI (kg/m²)",
    "current_smoker": "Currently smoking",
}

DISCLAIMER = (
    "Research prototype. Not a diagnostic tool. "
    "Spirometry is the diagnostic standard."
)

FIELDS = [
    {
        "key": "RIDAGEYR",
        "label": "Age (years)",
        "type": "number",
        "min": 20,
        "max": 120,
        "step": 1,
    },
    {
        "key": "SMQ020",
        "label": "Have you smoked at least 100 cigarettes in your life?",
        "type": "select",
        "options": [
            {"value": 1, "label": "Yes"},
            {"value": 2, "label": "No"},
        ],
    },
    {
        "key": "SMQ040",
        "label": "Do you now smoke cigarettes?",
        "type": "select",
        "required_if": {"key": "SMQ020", "value": 1},
        "options": [
            {"value": 1, "label": "Every day"},
            {"value": 2, "label": "Some days"},
            {"value": 3, "label": "Not at all"},
        ],
    },
    {
        "key": "MCQ010",
        "label": "Has a doctor ever told you that you have asthma?",
        "type": "select",
        "options": [
            {"value": 1, "label": "Yes"},
            {"value": 2, "label": "No"},
        ],
    },
    {
        "key": "BMXBMI",
        "label": "Body mass index (kg/m²)",
        "type": "number",
        "min": 15,
        "max": 70,
        "step": 0.1,
    },
]

app = FastAPI(title="COPD Screening Estimate API", version="7.0")

# Allowed frontend origins. Set ALLOWED_ORIGINS (comma-separated) before deployment.
_origins = os.environ.get(
    "ALLOWED_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in _origins if origin.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class PatientInput(BaseModel):
    RIDAGEYR: int = Field(..., ge=20, le=120)
    SMQ020: Literal[1, 2]
    SMQ040: Optional[Literal[1, 2, 3]] = None
    MCQ010: Literal[1, 2]
    BMXBMI: float = Field(..., ge=15, le=70)


def conformal_labels(prob: float) -> list:
    labels = []

    if 1 - prob <= QHAT:
        labels.append("COPD")

    if prob <= QHAT:
        labels.append("No COPD")

    return labels


def set_text(labels: list) -> str:
    if labels == ["No COPD"]:
        return (
            "Consistent with no COPD at 90% coverage. "
            "This estimate alone does not replace spirometry."
        )

    if labels == ["COPD"]:
        return "COPD is plausible at 90% coverage. Confirm with spirometry."

    return "Uncertain at 90% coverage. Spirometry is recommended."


def referral_text(refer: bool, uncertain: bool) -> str:
    if refer:
        return (
            "Refer for spirometry. "
            "The estimate is at or above the screening cutoff."
        )

    if uncertain:
        return (
            "The estimate is below the cutoff, but its 95% range includes "
            "the cutoff. The referral decision is uncertain. "
            "Consider referral based on clinical judgment."
        )

    npv = SCREENING["test_npv_percent"]

    return (
        "Below the screening cutoff. Not referred on this estimate alone. "
        f"Negative predictions at this cutoff were correct for {npv}% "
        "of test patients."
    )


def _cat(ever: int, current: int, asthma: int) -> int:
    return {
        (0, 0, 0): 0,
        (0, 0, 1): 1,
        (1, 0, 0): 2,
        (1, 0, 1): 3,
        (1, 1, 0): 4,
        (1, 1, 1): 5,
    }[(ever, current, asthma)]


def probability_interval(
    age: int,
    ever: int,
    current: int,
    asthma: int,
    bmi: float,
):
    """95% bootstrap interval from the precomputed grid."""

    ages = np.array(INTERVAL["age_grid"])
    bmis = np.array(INTERVAL["bmi_grid"])

    ai = int(
        np.clip(
            np.searchsorted(ages, age),
            0,
            len(ages) - 1,
        )
    )

    bi = int(
        np.clip(
            np.argmin(np.abs(bmis - bmi)),
            0,
            len(bmis) - 1,
        )
    )

    category = _cat(ever, current, asthma)

    return (
        float(INTERVAL["lo"][category][ai][bi]),
        float(INTERVAL["hi"][category][ai][bi]),
    )


def _phenotype_label(prof: dict) -> str:
    """Generate a readable label for a phenotype profile."""

    if prof["current_smoker_percent"] >= 50:
        return "Current smokers"

    if prof["asthma_percent"] >= 50:
        return "Asthma history, not currently smoking"

    if prof["ever_smoked_percent"] < 50:
        return "Mostly never-smokers, no asthma"

    return "Former smokers, no asthma"


def assign_phenotype(row: pd.DataFrame) -> dict:
    """
    Assign the nearest k-means centroid in standardized input space.
    Centroids were fitted on training data.
    """

    mean = np.array([
        PHENO["scaler_mean"][feature]
        for feature in FEATURES
    ])

    scale = np.array([
        PHENO["scaler_scale"][feature]
        for feature in FEATURES
    ])

    z = (
        row[FEATURES].values[0].astype(float) - mean
    ) / scale

    centroids = np.array(PHENO["centroids_z"])

    k = int(
        np.argmin(
            ((centroids - z) ** 2).sum(axis=1)
        )
    )

    prof = next(
        p for p in PHENO["phenotypes"]
        if p["id"] == k
    )

    name = _phenotype_label(prof)

    return {
        "id": k,
        "name": name,
        "copd_percent": prof["copd_percent"],
        "n_adults": prof["n"],
        "note": (
            "Phenotype describes a patient profile; COPD rate is "
            "the observed rate in that profile."
        ),
    }


@app.get("/")
async def root():
    return {
        "message": "COPD Screening Estimate API",
        "version": "7.0",
        "status": "online",
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "feature_count": len(FEATURES),
    }


@app.get("/features")
async def features():
    return {"features": FIELDS}


@app.get("/model-info")
async def model_info():
    info = dict(INFO)

    info["phenotypes"] = [
        dict(p, name=_phenotype_label(p))
        for p in INFO.get("phenotypes", [])
    ]

    return info


@app.get("/screening")
async def screening():
    return SCREENING


@app.get("/conformal")
async def conformal():
    return CONFORMAL


@app.post("/predict")
async def predict(p: PatientInput):

    if p.SMQ020 == 1 and p.SMQ040 is None:
        raise HTTPException(
            status_code=422,
            detail="SMQ040 is required when SMQ020 is Yes.",
        )

    current_smoker = int(
        p.SMQ020 == 1 and p.SMQ040 in (1, 2)
    )

    row = pd.DataFrame(
        [[
            p.RIDAGEYR,
            1 if p.SMQ020 == 1 else 0,
            1 if p.MCQ010 == 1 else 0,
            p.BMXBMI,
            current_smoker,
        ]],
        columns=FEATURES,
    )

    prob = float(MODEL.predict_proba(row)[0, 1])

    lo, hi = probability_interval(
        p.RIDAGEYR,
        1 if p.SMQ020 == 1 else 0,
        current_smoker,
        1 if p.MCQ010 == 1 else 0,
        p.BMXBMI,
    )

    referral_uncertain = bool(
        lo < REFER_CUTOFF <= hi
    )

    refer = bool(prob >= REFER_CUTOFF)

    # Factor directions come from the logistic regression member
    # of the ensemble.
    lr_member = MODEL.named_estimators_["lr"]

    scaler = lr_member.named_steps["standardscaler"]

    coefs = (
        lr_member.named_steps["logisticregression"]
        .coef_[0]
    )

    contributions = (
        coefs * scaler.transform(row)[0]
    )

    factors = [
        {
            "name": FACTOR_NAMES[feature],
            "effect": (
                "pushes estimate above the study average"
                if contribution > 0
                else "pushes estimate below the study average"
            ),
            "contribution": round(float(contribution), 3),
        }
        for feature, contribution in zip(
            FEATURES,
            contributions,
        )
    ]

    labels = conformal_labels(prob)

    return {
        "probability": round(prob, 4),
        "percent": round(prob * 100, 1),
        "population_percent": INFO["sample"]["copd_percent"],
        "probability_interval_percent": [
            round(lo * 100, 2),
            round(hi * 100, 2),
        ],
        "referral_cutoff_percent": round(
            REFER_CUTOFF * 100,
            1,
        ),
        "refer_to_spirometry": refer,
        "referral_uncertain": referral_uncertain,
        "referral_text": referral_text(
            refer,
            referral_uncertain,
        ),
        "prediction_set": labels,
        "prediction_set_text": set_text(labels),
        "coverage_target_percent": CONFORMAL[
            "target_coverage_percent"
        ],
        "factors": factors,
        "phenotype": assign_phenotype(row),
        "model": (
            "Ensemble of logistic regression, random forest "
            "and gradient boosting"
        ),
        "disclaimer": DISCLAIMER,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
    )
