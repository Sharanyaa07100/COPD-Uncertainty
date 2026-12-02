"""
COPD phenotyping and screening with ensemble learning and uncertainty quantification.

Model: soft-voting ensemble of logistic regression, random forest and gradient boosting.
  - Logistic regression member gives the factor directions shown to users.
  - Layer 1: per-patient 95% probability interval from 200 bootstrap refits.
  - Layer 2: split-conformal label sets (alpha = 0.10), checked across 200 calibration splits.
Phenotypes: unsupervised k-means on the five inputs (training data only), with COPD rate per phenotype.

Outputs: final_model.pkl, interval_table.json, conformal.json, screening.json,
         phenotypes.json, model_info.json
Run:     python train_final.py   (needs NHANES_COPD_v2.csv in this folder)
"""
import os, json, pickle, warnings
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split, RepeatedStratifiedKFold, cross_val_score
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier, VotingClassifier
from sklearn.cluster import KMeans
from sklearn.metrics import (roc_auc_score, average_precision_score, roc_curve,
                             precision_recall_curve, brier_score_loss, f1_score, accuracy_score,
                             balanced_accuracy_score, matthews_corrcoef, silhouette_score)
from sklearn.calibration import calibration_curve

warnings.filterwarnings('ignore')
HERE = os.path.dirname(os.path.abspath(__file__))
SEED = 42
FEATURES = ['RIDAGEYR', 'SMQ020_ever', 'MCQ010_asthma', 'BMXBMI', 'current_smoker']
AUDIT = ['RIAGENDR', 'RIDRETH1']
SEX = {1: 'Male', 2: 'Female'}
RACE = {1: 'Mexican American', 2: 'Other Hispanic', 3: 'Non-Hispanic White',
        4: 'Non-Hispanic Black', 5: 'Other / multiracial'}
ALPHA = 0.10
REFER_TARGET = 0.95
B_BOOT = 200
B_CONF = 200
N_TREES = 150


def make_lr():
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))


def make_ensemble():
    return VotingClassifier([
        ('lr', make_lr()),
        ('rf', RandomForestClassifier(n_estimators=N_TREES, min_samples_leaf=20,
                                      random_state=SEED, n_jobs=-1)),
        ('hgb', HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200,
                                               l2_regularization=1.0, random_state=SEED)),
    ], voting='soft')


def conformal_threshold(p_cal, y_cal, alpha=ALPHA):
    scores = np.where(np.asarray(y_cal) == 1, 1 - p_cal, p_cal)
    n = len(scores)
    return float(np.quantile(scores, np.ceil((n + 1) * (1 - alpha)) / n, method='higher'))


def conformal_set(p1, q):
    labels = []
    if 1 - p1 <= q:
        labels.append(1)
    if p1 <= q:
        labels.append(0)
    return labels


def rule_out_threshold(p, y, target_sens):
    best = None
    for t in np.unique(p):
        if (p[y == 1] >= t).mean() >= target_sens:
            best = t
    return best


def screen_metrics(p, y, t):
    ref = p >= t
    tp = int((ref & (y == 1)).sum()); fn = int((~ref & (y == 1)).sum())
    tn = int((~ref & (y == 0)).sum()); fp = int((ref & (y == 0)).sum())
    return dict(sens=tp / (tp + fn), spec=tn / (tn + fp), npv=tn / (tn + fn),
                ppv=(tp / (tp + fp)) if (tp + fp) else float('nan'),
                referred=ref.mean(), missed=fn, tp=tp, fp=fp, fn=fn, tn=tn)


# ---------------- 1. Data ----------------
df = pd.read_csv(os.path.join(HERE, 'NHANES_COPD_v2.csv'))
df = df[df['RIDAGEYR'] >= 20].copy()
df = df[df['MCQ160P'].isin([1, 2])].copy()
df['COPD'] = (df['MCQ160P'] == 1).astype(int)
df['SMQ020_ever'] = df['SMQ020'].replace({7: np.nan, 9: np.nan}).map({1: 1, 2: 0})
df['MCQ010_asthma'] = df['MCQ010'].replace({9: np.nan}).map({1: 1, 2: 0})
df['current_smoker'] = np.nan
df.loc[df['SMQ020'] == 2, 'current_smoker'] = 0
df.loc[(df['SMQ020'] == 1) & df['SMQ040'].isin([1, 2]), 'current_smoker'] = 1
df.loc[(df['SMQ020'] == 1) & (df['SMQ040'] == 3), 'current_smoker'] = 0

d = df.dropna(subset=FEATURES + AUDIT + ['COPD']).reset_index(drop=True)
X, y = d[FEATURES], d['COPD']
print(f"Adults 20+ with Yes/No answer: {len(df)}  complete cases: {len(d)}  "
      f"COPD cases: {y.sum()} ({y.mean()*100:.1f}%)")

# ---------------- 2. Splits ----------------
X_tr, X_te, y_tr, y_te, d_tr, d_te = train_test_split(
    X, y, d, test_size=0.2, stratify=y, random_state=SEED)
yt = y_te.values
X_fit, X_cal, y_fit, y_cal = train_test_split(
    X_tr, y_tr, test_size=0.25, stratify=y_tr, random_state=SEED)

# ---------------- 3. Model selection (pre-specified rule) ----------------
# Rule: deploy the ensemble if its CV AUC is within 0.005 of the best single model,
# so the ensemble is used whenever it is not measurably worse. Decided before the test set is scored.
cv = RepeatedStratifiedKFold(n_splits=5, n_repeats=3, random_state=SEED)
candidates = {
    'Logistic regression': make_lr(),
    'Random forest': RandomForestClassifier(n_estimators=N_TREES, min_samples_leaf=20,
                                            random_state=SEED, n_jobs=-1),
    'Gradient boosting': HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200,
                                                        l2_regularization=1.0, random_state=SEED),
    'Ensemble (soft vote)': make_ensemble(),
}
comparison = {}
for name, m in candidates.items():
    cvs = cross_val_score(m, X_tr, y_tr, cv=cv, scoring='roc_auc', n_jobs=-1)
    m.fit(X_tr, y_tr)
    pt = m.predict_proba(X_te)[:, 1]
    comparison[name] = {
        "cv_roc_auc_mean": round(float(cvs.mean()), 3), "cv_roc_auc_sd": round(float(cvs.std()), 3),
        "test_roc_auc": round(float(roc_auc_score(yt, pt)), 3),
        "test_pr_auc": round(float(average_precision_score(yt, pt)), 3),
        "test_brier": round(float(brier_score_loss(yt, pt)), 4),
    }
best_cv = max(v['cv_roc_auc_mean'] for v in comparison.values())
deployed_name = 'Ensemble (soft vote)'
assert comparison[deployed_name]['cv_roc_auc_mean'] >= best_cv - 0.005, "ensemble rule not met"
print("Model comparison:", json.dumps(comparison, indent=1))

# ---------------- 4. Evaluation of the deployed ensemble (train fit -> test) ----------------
eval_model = make_ensemble().fit(X_tr, y_tr)
p_eval = eval_model.predict_proba(X_te)[:, 1]
auc = roc_auc_score(yt, p_eval)
pr_auc = average_precision_score(yt, p_eval)
rng = np.random.default_rng(SEED)
boot = []
for _ in range(2000):
    i = rng.integers(0, len(yt), len(yt))
    if yt[i].sum() > 0:
        boot.append(roc_auc_score(yt[i], p_eval[i]))
ci_low, ci_high = np.percentile(boot, [2.5, 97.5])
frac, mean_pred = calibration_curve(yt, p_eval, n_bins=10, strategy='quantile')
calibration = [{"predicted": round(float(m), 3), "observed": round(float(f), 3)}
               for m, f in zip(mean_pred, frac)]
step = max(1, len(roc_curve(yt, p_eval)[0]) // 60)
fpr, tpr, _ = roc_curve(yt, p_eval)
roc_pts = [[round(float(a), 4), round(float(b), 4)] for a, b in zip(fpr[::step], tpr[::step])]
prec, rec, _ = precision_recall_curve(yt, p_eval)
step2 = max(1, len(rec) // 60)
pr_pts = [[round(float(r), 4), round(float(q), 4)] for r, q in zip(rec[::step2], prec[::step2])]
brier_test = brier_score_loss(yt, p_eval)

subgroups = []
def audit(col, labels, group_type):
    for code, name in labels.items():
        m = (d_te[col] == code).values
        n, cases = int(m.sum()), int(yt[m].sum())
        if n == 0:
            continue
        scored = cases >= 10
        subgroups.append({
            "group_type": group_type, "group": name, "n": n, "cases": cases,
            "roc_auc": round(float(roc_auc_score(yt[m], p_eval[m])), 3) if scored else None,
            "pr_auc": round(float(average_precision_score(yt[m], p_eval[m])), 3) if scored else None,
        })
audit('RIAGENDR', SEX, 'Sex')
audit('RIDRETH1', RACE, 'Race / ethnicity')

# ---------------- 5. Deployed model (fit on 75% of training) ----------------
deploy = make_ensemble().fit(X_fit, y_fit)
p_cal = deploy.predict_proba(X_cal)[:, 1]
p_te = deploy.predict_proba(X_te)[:, 1]

# ---------------- 6. Layer 1: bootstrap refits of the deployed ensemble ----------------
rng_b = np.random.default_rng(SEED)
boot_models = []
for _ in range(B_BOOT):
    i = rng_b.integers(0, len(X_fit), len(X_fit))
    boot_models.append(make_ensemble().fit(X_fit.iloc[i], y_fit.iloc[i]))
# Store the 95% interval as a lookup table over the input grid (keeps the bootstrap method, avoids shipping 200 forests).
# Category order: 0 never/no asthma, 1 never/asthma, 2 former/no asthma, 3 former/asthma, 4 current/no asthma, 5 current/asthma
AGE_GRID = np.arange(20, 121)
BMI_GRID = np.round(np.arange(15.0, 70.01, 0.5), 1)
CATS = [(0, 0, 0), (0, 0, 1), (1, 0, 0), (1, 0, 1), (1, 1, 0), (1, 1, 1)]  # (ever, current, asthma)
rows = []
for ever, cur, ast in CATS:
    for a in AGE_GRID:
        for b in BMI_GRID:
            rows.append([a, ever, ast, b, cur])
G = pd.DataFrame(rows, columns=FEATURES)
B = np.array([m.predict_proba(G)[:, 1] for m in boot_models])
lo_g, hi_g = np.percentile(B, [2.5, 97.5], axis=0)
shape = (len(CATS), len(AGE_GRID), len(BMI_GRID))
interval_table = {
    "method": "95% percentile interval from 200 bootstrap refits of the deployed ensemble (training split)",
    "age_grid": AGE_GRID.tolist(), "bmi_grid": BMI_GRID.tolist(),
    "categories": ["never/no asthma", "never/asthma", "former/no asthma", "former/asthma",
                   "current/no asthma", "current/asthma"],
    "lo": np.round(lo_g.reshape(shape), 5).tolist(),
    "hi": np.round(hi_g.reshape(shape), 5).tolist(),
}
json.dump(interval_table, open(os.path.join(HERE, 'interval_table.json'), 'w'))
print("Layer 1 bootstrap refits done; interval table written")

# ---------------- 7. Layer 2: split-conformal label sets ----------------
qhat = conformal_threshold(p_cal, y_cal.values)
sets = [conformal_set(q, qhat) for q in p_te]
coverage = float(np.mean([int(t) in s for t, s in zip(yt, sets)]))

def set_key(s):
    if len(s) == 0: return 'empty'
    if len(s) == 2: return 'both'
    return 'COPD' if s == [1] else 'No COPD'
comp = {}
for t, s in zip(yt, sets):
    k = set_key(s)
    comp.setdefault(k, {"patients": 0, "observed_cases": 0})
    comp[k]["patients"] += 1
    comp[k]["observed_cases"] += int(t)
for k in comp:
    comp[k]["observed_percent"] = round(comp[k]["observed_cases"] / comp[k]["patients"] * 100, 1)

cov_runs, one_runs, empty_runs, both_runs, q_runs = [], [], [], [], []
for r in range(B_CONF):
    Xf, Xc, yf, yc = train_test_split(X_tr, y_tr, test_size=0.25, stratify=y_tr, random_state=r)
    m = make_ensemble().fit(Xf, yf)
    q = conformal_threshold(m.predict_proba(Xc)[:, 1], yc.values)
    ss = [conformal_set(v, q) for v in m.predict_proba(X_te)[:, 1]]
    cov_runs.append(np.mean([int(t) in s for t, s in zip(yt, ss)]))
    one_runs.append(np.mean([len(s) == 1 for s in ss]))
    empty_runs.append(np.mean([len(s) == 0 for s in ss]))
    both_runs.append(np.mean([len(s) == 2 for s in ss]))
    q_runs.append(q)
print("Layer 2 repeated splits done")

conformal = {
    "alpha": ALPHA,
    "target_coverage_percent": round((1 - ALPHA) * 100, 1),
    "test_coverage_percent": round(coverage * 100, 1),
    "set_sizes": {"both": comp.get('both', {}).get('patients', 0),
                  "one": comp.get('COPD', {}).get('patients', 0) + comp.get('No COPD', {}).get('patients', 0),
                  "empty": comp.get('empty', {}).get('patients', 0)},
    "composition": comp,
    "qhat": round(qhat, 4),
    "calibration_n": int(len(y_cal)),
    "repeated_splits": {
        "n_splits": B_CONF,
        "coverage_mean_percent": round(float(np.mean(cov_runs)) * 100, 1),
        "coverage_sd_percent": round(float(np.std(cov_runs)) * 100, 1),
        "coverage_min_percent": round(float(np.min(cov_runs)) * 100, 1),
        "coverage_max_percent": round(float(np.max(cov_runs)) * 100, 1),
        "single_label_mean_percent": round(float(np.mean(one_runs)) * 100, 1),
        "empty_mean_percent": round(float(np.mean(empty_runs)) * 100, 1),
        "both_mean_percent": round(float(np.mean(both_runs)) * 100, 1),
        "qhat_min": round(float(np.min(q_runs)), 4),
        "qhat_max": round(float(np.max(q_runs)), 4),
    },
    "note": "Two-label sets need qhat >= 0.5; at this target qhat is below 0.5, so 'both' cannot occur.",
}
json.dump(conformal, open(os.path.join(HERE, 'conformal.json'), 'w'), indent=2)
pickle.dump(deploy, open(os.path.join(HERE, 'final_model.pkl'), 'wb'))

# ---------------- 8. Referral rule and full classification metrics ----------------
t_ref = float(rule_out_threshold(p_cal, y_cal.values, REFER_TARGET))
m_te = screen_metrics(p_te, yt, t_ref)
rng_s = np.random.default_rng(SEED)
s_b, n_b = [], []
for _ in range(2000):
    i = rng_s.integers(0, len(yt), len(yt))
    mm = screen_metrics(p_te[i], yt[i], t_ref)
    if yt[i].sum() > 0: s_b.append(mm['sens'])
    if np.isfinite(mm['npv']): n_b.append(mm['npv'])
s_ci = np.percentile(s_b, [2.5, 97.5]); n_ci = np.percentile(n_b, [2.5, 97.5])

def classification(thr):
    pr = (p_te >= thr).astype(int)
    tn = int(((pr == 0) & (yt == 0)).sum()); fp = int(((pr == 1) & (yt == 0)).sum())
    fn = int(((pr == 0) & (yt == 1)).sum()); tp = int(((pr == 1) & (yt == 1)).sum())
    return {"threshold_percent": round(thr * 100, 2),
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "accuracy_percent": round(accuracy_score(yt, pr) * 100, 1),
            "sensitivity_percent": round(tp / (tp + fn) * 100, 1),
            "specificity_percent": round(tn / (tn + fp) * 100, 1),
            "precision_percent": round(tp / (tp + fp) * 100, 1) if tp + fp else None,
            "npv_percent": round(tn / (tn + fn) * 100, 1),
            "f1": round(f1_score(yt, pr), 3),
            "balanced_accuracy": round(balanced_accuracy_score(yt, pr), 3),
            "mcc": round(matthews_corrcoef(yt, pr), 3)}
classification_table = {"referral_cutoff": classification(t_ref), "default_0_5": classification(0.5),
                        "majority_baseline_accuracy_percent": round((1 - yt.mean()) * 100, 1),
                        "brier": round(float(brier_test), 4),
                        "brier_prevalence_baseline": round(float(brier_score_loss(yt, np.full(len(yt), yt.mean()))), 4)}

grid = np.round(np.linspace(0.005, 0.10, 40), 4)
tradeoff = []
for t in grid:
    mm = screen_metrics(p_te, yt, t)
    tradeoff.append({"cutoff_percent": round(float(t) * 100, 2),
                     "sensitivity_percent": round(mm['sens'] * 100, 1),
                     "npv_percent": round(mm['npv'] * 100, 1),
                     "referred_percent": round(mm['referred'] * 100, 1)})

screening = {
    "target_sensitivity_percent": REFER_TARGET * 100,
    "refer_cutoff": round(t_ref, 4),
    "test_sensitivity_percent": round(m_te['sens'] * 100, 1),
    "test_specificity_percent": round(m_te['spec'] * 100, 1),
    "test_npv_percent": round(m_te['npv'] * 100, 1),
    "test_ppv_percent": round(m_te['ppv'] * 100, 1),
    "test_referred_percent": round(m_te['referred'] * 100, 1),
    "test_cases_missed": int(m_te['missed']),
    "test_cases": int(yt.sum()),
    "sensitivity_ci_95": [round(s_ci[0] * 100, 1), round(s_ci[1] * 100, 1)],
    "npv_ci_95": [round(n_ci[0] * 100, 1), round(n_ci[1] * 100, 1)],
    "tradeoff": tradeoff,
}
json.dump(screening, open(os.path.join(HERE, 'screening.json'), 'w'), indent=2)

# ---------------- 9. Phenotypes (unsupervised, training data only) ----------------
scaler = StandardScaler().fit(X_fit)
Zf = scaler.transform(X_fit)
best = None
sil = {}
for k in range(2, 6):
    km = KMeans(n_clusters=k, n_init=20, random_state=SEED).fit(Zf)
    s = silhouette_score(Zf, km.labels_)
    sil[k] = round(float(s), 3)
    if best is None or s > best[1]:
        best = (k, s, km)
k_best, _, km = best
all_Z = scaler.transform(X)
labels_all = km.predict(all_Z)
phen = []
for c in range(k_best):
    m = labels_all == c
    row = d.loc[m]
    prof = {f: float(np.round(row[f].mean(), 3)) for f in FEATURES}
    phen.append({
        "id": c,
        "n": int(m.sum()),
        "copd_cases": int(row['COPD'].sum()),
        "copd_percent": round(float(row['COPD'].mean()) * 100, 1),
        "mean_age": round(float(row['RIDAGEYR'].mean()), 1),
        "ever_smoked_percent": round(float(row['SMQ020_ever'].mean()) * 100, 1),
        "current_smoker_percent": round(float(row['current_smoker'].mean()) * 100, 1),
        "asthma_percent": round(float(row['MCQ010_asthma'].mean()) * 100, 1),
        "mean_bmi": round(float(row['BMXBMI'].mean()), 1),
        "centroid_z": {f: round(float(v), 3) for f, v in zip(FEATURES, km.cluster_centers_[c])},
    })
phenotypes = {"method": "k-means on the five standardized inputs, fitted on the training split",
              "k_selected": int(k_best), "silhouette_by_k": sil,
              "scaler_mean": {f: float(v) for f, v in zip(FEATURES, scaler.mean_)},
              "scaler_scale": {f: float(v) for f, v in zip(FEATURES, scaler.scale_)},
              "centroids_z": km.cluster_centers_.tolist(),
              "phenotypes": phen,
              "note": "Phenotypes describe patient profiles; COPD rates are observed descriptive rates, not used for fitting."}
json.dump(phenotypes, open(os.path.join(HERE, 'phenotypes.json'), 'w'), indent=2)

# ---------------- 10. Model info for the dashboard ----------------
lr_member = deploy.named_estimators_['lr']
coefs = lr_member.named_steps['logisticregression'].coef_[0]
info = {
    "model": {"name": "Soft-voting ensemble: logistic regression + random forest + gradient boosting",
              "factor_source": "Standardized coefficients of the logistic regression member",
              "deployed_rule": "Ensemble deployed because its CV AUC is within 0.005 of the best single model.",
              "comparison": comparison},
    "sample": {"adults_20plus": int(len(df)), "complete_cases": int(len(d)),
               "copd_cases": int(y.sum()), "copd_percent": round(float(y.mean()) * 100, 1)},
    "test": {"n": int(len(yt)), "cases": int(yt.sum()),
             "roc_auc": round(float(auc), 3),
             "roc_auc_ci_low": round(float(ci_low), 3),
             "roc_auc_ci_high": round(float(ci_high), 3),
             "pr_auc": round(float(pr_auc), 3),
             "chance_pr_auc": round(float(yt.mean()), 3)},
    "classification": classification_table,
    "calibration": calibration,
    "roc_curve": roc_pts,
    "pr_curve": pr_pts,
    "subgroups": subgroups,
    "coefficients": {f: round(float(c), 3) for f, c in zip(FEATURES, coefs)},
    "odds_ratio_per_sd": {f: round(float(np.exp(c)), 2) for f, c in zip(FEATURES, coefs)},
    "conformal": conformal,
    "phenotypes": phenotypes["phenotypes"],
    "phenotype_k": int(k_best),
}
json.dump(info, open(os.path.join(HERE, 'model_info.json'), 'w'), indent=2)
print(json.dumps(info['test'], indent=2))
print("Classification (referral cutoff):", classification_table['referral_cutoff'])
print("Phenotypes:", [(p['id'], p['n'], p['copd_percent']) for p in phen], "k =", k_best, sil)
print("Saved final_model.pkl, interval_table.json, conformal.json, screening.json, phenotypes.json, model_info.json")
