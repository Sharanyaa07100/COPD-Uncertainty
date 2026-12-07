
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "online"


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert response.json()["feature_count"] == 5


def test_features_endpoint():
    response = client.get("/features")
    assert response.status_code == 200

    features = response.json()["features"]
    feature_keys = [field["key"] for field in features]

    assert "SMQ040" in feature_keys
    assert len(features) == 5


def test_model_info_endpoint():
    response = client.get("/model-info")
    assert response.status_code == 200
    assert isinstance(response.json(), dict)


def test_valid_prediction_current_smoker():
    response = client.post(
        "/predict",
        json={
            "RIDAGEYR": 55,
            "SMQ020": 1,
            "SMQ040": 1,
            "MCQ010": 2,
            "BMXBMI": 27.5,
        },
    )

    assert response.status_code == 200
    result = response.json()

    assert 0 <= result["probability"] <= 1
    assert 0 <= result["percent"] <= 100
    assert isinstance(result["prediction_set"], list)
    assert isinstance(result["factors"], list)
    assert len(result["factors"]) == 5
    assert isinstance(result["disclaimer"], str)


def test_valid_prediction_never_smoked():
    response = client.post(
        "/predict",
        json={
            "RIDAGEYR": 45,
            "SMQ020": 2,
            "SMQ040": None,
            "MCQ010": 2,
            "BMXBMI": 24.0,
        },
    )

    assert response.status_code == 200
    result = response.json()

    assert "probability" in result
    assert len(result["factors"]) == 5


def test_current_smoking_answer_required_for_ever_smokers():
    response = client.post(
        "/predict",
        json={
            "RIDAGEYR": 55,
            "SMQ020": 1,
            "MCQ010": 2,
            "BMXBMI": 27.5,
        },
    )

    assert response.status_code == 422
    assert "SMQ040 is required" in response.json()["detail"]
    assert "probability" not in response.json()


def test_invalid_age_is_rejected():
    response = client.post(
        "/predict",
        json={
            "RIDAGEYR": 19,
            "SMQ020": 1,
            "SMQ040": 1,
            "MCQ010": 2,
            "BMXBMI": 27.5,
        },
    )

    assert response.status_code == 422


def test_layer1_interval_brackets_estimate():
    body = {"RIDAGEYR": 70, "SMQ020": 2, "SMQ040": None, "MCQ010": 2, "BMXBMI": 26}
    result = client.post("/predict", json=body).json()
    lo, hi = result["probability_interval_percent"]
    assert lo <= result["percent"] <= hi
    # below the cutoff, but the 95% range crosses it -> flagged uncertain
    assert result["refer_to_spirometry"] is False
    assert result["referral_uncertain"] is True


def test_model_info_contains_chart_data():
    info = client.get("/model-info").json()
    assert len(info["roc_curve"]) > 5
    assert len(info["pr_curve"]) > 5
    assert len(info["calibration"]) == 10
    assert info["conformal"]["repeated_splits"]["n_splits"] == 200
    screening = client.get("/screening").json()
    assert len(screening["tradeoff"]) > 10
    assert 0.0 < screening["refer_cutoff"] < 0.05
    assert "classification" in info and "phenotypes" in info and info["phenotype_k"] >= 2
    assert info["model"]["comparison"]["Ensemble (soft vote)"]["cv_roc_auc_mean"] >= \
        max(v["cv_roc_auc_mean"] for v in info["model"]["comparison"].values()) - 0.005


def test_predict_returns_phenotype():
    body = {"RIDAGEYR": 55, "SMQ020": 1, "SMQ040": 1, "MCQ010": 1, "BMXBMI": 27.5}
    result = client.post("/predict", json=body).json()
    assert result["phenotype"]["name"]
    assert 0 <= result["phenotype"]["copd_percent"] <= 100
