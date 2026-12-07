
import { useEffect, useState } from 'react';
import axios from 'axios';
import {
  ResponsiveContainer, LineChart, Line, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid,
  Legend, ReferenceLine, Cell,
} from 'recharts';
import { API_URL } from '../config/api';
import '../styles/Dashboard.css';

const f2 = (v, d = 3) => (v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toFixed(d));
const n0 = (v) => (v == null ? '—' : Number(v).toLocaleString());
const ci = (a, b, d = 3) => `95% CI ${f2(a, d)}–${f2(b, d)}`;

export default function Dashboard() {
  const [info, setInfo] = useState(null);
  const [screen, setScreen] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;

    Promise.all([
      axios.get(`${API_URL}/model-info`),
      axios.get(`${API_URL}/screening`),
    ])
      .then(([a, b]) => {
        if (live) {
          setInfo(a.data);
          setScreen(b.data);
        }
      })
      .catch(() => {
        if (live) {
          setError(`Cannot reach the research API at ${API_URL}. Is the backend running?`);
        }
      });

    return () => {
      live = false;
    };
  }, []);

  if (error) {
    return <div className="message error-message" role="alert">{error}</div>;
  }

  if (!info || !screen) {
    return <p className="loading-state">Loading model performance…</p>;
  }

  const {
    sample,
    test,
    calibration,
    roc_curve,
    pr_curve,
    subgroups,
    odds_ratio_per_sd,
    conformal,
  } = info;

  const rocData = roc_curve.map(([x, y]) => ({
    fpr: x,
    tpr: y,
    chance: x,
  }));

  const prData = [...pr_curve]
    .sort((a, b) => a[0] - b[0])
    .map(([r, p]) => ({
      recall: r,
      precision: p,
      baseline: test.chance_pr_auc,
    }));

  const calData = calibration.map((r) => ({
    predicted: r.predicted * 100,
    observed: r.observed * 100,
    ideal: r.predicted * 100,
  }));

  const tradeData = screen.tradeoff;

  const orData = Object.entries(odds_ratio_per_sd)
    .map(([k, v]) => ({
      name: LABEL[k] || k,
      value: v,
    }))
    .sort((a, b) => b.value - a.value);

  const comp = conformal.composition || {};

  const compData = [
    {
      set: 'Empty set',
      rate: comp.empty?.observed_percent ?? 0,
      n: comp.empty?.patients ?? 0,
    },
    {
      set: '{No COPD} only',
      rate: comp['No COPD']?.observed_percent ?? 0,
      n: comp['No COPD']?.patients ?? 0,
    },
  ];

  const rs = conformal.repeated_splits;
  const cut = (screen.refer_cutoff * 100).toFixed(1);
  const cls = info.classification;
  const cmp = info.model?.comparison || {};
  const phen = info.phenotypes || [];

  const phenData = phen.map((p) => ({
    name: p.name,
    copd: p.copd_percent,
    n: p.n,
  }));

  return (
    <div className="dash">
      <section className="hero">
        <div className="eyebrow">
          <span className="eyebrow-dot" /> MODEL DASHBOARD
        </div>

        <h1>How well does the ensemble screening estimate perform?</h1>

        <p>
          All values come from the research API and the saved held-out test set
          ({n0(test.n)} adults, {test.cases} with COPD). They describe the study sample,
          not performance on new patients.
        </p>
      </section>

      <section className="kpis">
        <Kpi
          label="ROC-AUC"
          value={f2(test.roc_auc)}
          sub={ci(test.roc_auc_ci_low, test.roc_auc_ci_high)}
          tone="teal"
        />

        <Kpi
          label="PR-AUC"
          value={f2(test.pr_auc)}
          sub={`chance level ${f2(test.chance_pr_auc)}`}
          tone="blue"
        />

        <Kpi
          label="Negative predictive value"
          value={`${screen.test_npv_percent}%`}
          sub={`CI ${screen.npv_ci_95[0]}–${screen.npv_ci_95[1]}%`}
          tone="green"
        />

        <Kpi
          label="Sensitivity at cutoff"
          value={`${screen.test_sensitivity_percent}%`}
          sub={`${screen.test_cases_missed} of ${screen.test_cases} cases below cutoff`}
          tone="amber"
        />

        <Kpi
          label="Label coverage"
          value={`${conformal.test_coverage_percent}%`}
          sub={`target ${conformal.target_coverage_percent}%`}
          tone="violet"
        />

        <Kpi
          label="Study sample"
          value={n0(sample.complete_cases)}
          sub={`${sample.copd_cases} COPD cases (${sample.copd_percent}%)`}
          tone="slate"
        />
      </section>

      <div className="grid-2">
        <ChartCard
          title="ROC curve"
          note={`Test ROC-AUC ${f2(test.roc_auc)}. Dashed line is chance.`}
        >
          <ResponsiveContainer width="100%" height={260}>
            <LineChart
              data={rocData}
              margin={{ top: 8, right: 16, left: 0, bottom: 8 }}
            >
              <CartesianGrid stroke="#e7eee9" />

              <XAxis
                dataKey="fpr"
                type="number"
                domain={[0, 1]}
                tickFormatter={(v) => v.toFixed(1)}
                label={{
                  value: 'False positive rate',
                  position: 'insideBottom',
                  offset: -2,
                  fontSize: 11,
                }}
              />

              <YAxis
                domain={[0, 1]}
                tickFormatter={(v) => v.toFixed(1)}
                label={{
                  value: 'True positive rate',
                  angle: -90,
                  position: 'insideLeft',
                  fontSize: 11,
                }}
              />

              <Tooltip formatter={(v) => Number(v).toFixed(3)} />

              <Line
                type="monotone"
                dataKey="tpr"
                name="Model"
                stroke="#17664f"
                strokeWidth={2.5}
                dot={false}
              />

              <Line
                type="linear"
                dataKey="chance"
                name="Chance"
                stroke="#9aa8a2"
                strokeDasharray="5 5"
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Precision–recall curve"
          note={`Chance level is the test prevalence (${f2(test.chance_pr_auc)}).`}
        >
          <ResponsiveContainer width="100%" height={260}>
            <LineChart
              data={prData}
              margin={{ top: 8, right: 16, left: 0, bottom: 8 }}
            >
              <CartesianGrid stroke="#e7eee9" />

              <XAxis
                dataKey="recall"
                type="number"
                domain={[0, 1]}
                tickFormatter={(v) => v.toFixed(1)}
                label={{
                  value: 'Recall',
                  position: 'insideBottom',
                  offset: -2,
                  fontSize: 11,
                }}
              />

              <YAxis
                domain={[0, 1]}
                tickFormatter={(v) => v.toFixed(1)}
                label={{
                  value: 'Precision',
                  angle: -90,
                  position: 'insideLeft',
                  fontSize: 11,
                }}
              />

              <Tooltip formatter={(v) => Number(v).toFixed(3)} />

              <Line
                type="monotone"
                dataKey="precision"
                name="Model"
                stroke="#2f6fa8"
                strokeWidth={2.5}
                dot={false}
              />

              <Line
                type="linear"
                dataKey="baseline"
                name="Chance"
                stroke="#9aa8a2"
                strokeDasharray="5 5"
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>

      <ChartCard
        title="Calibration"
        note="Predicted versus observed COPD rate by risk group. Points on the dashed line are perfectly calibrated. Small test set: read as approximate."
      >
        <ResponsiveContainer width="100%" height={300}>
          <LineChart
            data={calData}
            margin={{ top: 8, right: 24, left: 0, bottom: 14 }}
          >
            <CartesianGrid stroke="#e7eee9" />

            <XAxis
              dataKey="predicted"
              type="number"
              tickFormatter={(v) => `${v.toFixed(0)}%`}
              label={{
                value: 'Predicted probability',
                position: 'insideBottom',
                offset: -6,
                fontSize: 11,
              }}
            />

            <YAxis
              tickFormatter={(v) => `${v.toFixed(0)}%`}
              label={{
                value: 'Observed COPD rate',
                angle: -90,
                position: 'insideLeft',
                fontSize: 11,
              }}
            />

            <Tooltip formatter={(v) => `${Number(v).toFixed(1)}%`} />
            <Legend verticalAlign="top" height={28} />

            <Line
              type="linear"
              dataKey="ideal"
              name="Perfect calibration"
              stroke="#9aa8a2"
              strokeDasharray="5 5"
              dot={false}
            />

            <Line
              type="monotone"
              dataKey="observed"
              name="Observed"
              stroke="#d1785a"
              strokeWidth={2.5}
              dot={{ r: 5, fill: '#d1785a' }}
            />
          </LineChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard
        title="Referral cutoff trade-off"
        note={`Each cutoff trades sensitivity against referrals. The chosen cutoff is ${cut}% (dashed line).`}
      >
        <ResponsiveContainer width="100%" height={300}>
          <LineChart
            data={tradeData}
            margin={{ top: 8, right: 24, left: 0, bottom: 14 }}
          >
            <CartesianGrid stroke="#e7eee9" />

            <XAxis
              dataKey="cutoff_percent"
              type="number"
              tickFormatter={(v) => `${v}%`}
              label={{
                value: 'Referral cutoff (predicted probability)',
                position: 'insideBottom',
                offset: -6,
                fontSize: 11,
              }}
            />

            <YAxis
              domain={[0, 100]}
              tickFormatter={(v) => `${v}%`}
            />

            <Tooltip formatter={(v) => `${Number(v).toFixed(1)}%`} />
            <Legend verticalAlign="top" height={28} />

            <ReferenceLine
              x={screen.refer_cutoff * 100}
              stroke="#8f302c"
              strokeDasharray="4 4"
            />

            <Line
              type="monotone"
              dataKey="sensitivity_percent"
              name="Sensitivity"
              stroke="#17664f"
              strokeWidth={2.5}
              dot={false}
            />

            <Line
              type="monotone"
              dataKey="npv_percent"
              name="Negative predictive value"
              stroke="#2f6fa8"
              strokeWidth={2.5}
              dot={false}
            />

            <Line
              type="monotone"
              dataKey="referred_percent"
              name="Referred"
              stroke="#d1785a"
              strokeWidth={2.5}
              dot={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </ChartCard>

      <div className="grid-2">
        <ChartCard
          title="Association with COPD (odds ratio per SD)"
          note="Odds ratio per standard deviation of each input. Values above 1 raise the odds. Associational, not causal."
        >
          <ResponsiveContainer width="100%" height={260}>
            <BarChart
              data={orData}
              layout="vertical"
              margin={{ top: 4, right: 24, left: 8, bottom: 4 }}
            >
              <CartesianGrid horizontal={false} stroke="#e7eee9" />

              <XAxis
                type="number"
                domain={[0, 'dataMax + 0.3']}
                tickFormatter={(v) => Number(v).toFixed(1)}
              />

              <YAxis
                type="category"
                dataKey="name"
                width={170}
                tick={{ fontSize: 12 }}
              />

              <Tooltip formatter={(v) => Number(v).toFixed(2)} />
              <ReferenceLine x={1} stroke="#91a19a" />

              <Bar dataKey="value" radius={4}>
                {orData.map((d) => (
                  <Cell key={d.name} fill="#17664f" />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Label sets: observed COPD rate"
          note={`Empty sets (uncertain) carry far more COPD than the {No COPD} set. ${comp.empty?.patients ?? 0} and ${comp['No COPD']?.patients ?? 0} test patients.`}
        >
          <ResponsiveContainer width="100%" height={260}>
            <BarChart
              data={compData}
              margin={{ top: 8, right: 16, left: 0, bottom: 8 }}
            >
              <CartesianGrid vertical={false} stroke="#e7eee9" />

              <XAxis
                dataKey="set"
                tick={{ fontSize: 12 }}
              />

              <YAxis tickFormatter={(v) => `${v}%`} />

              <Tooltip formatter={(v) => `${Number(v).toFixed(1)}%`} />

              <ReferenceLine
                y={sample.copd_percent}
                stroke="#91a19a"
                strokeDasharray="4 4"
                label={{ value: 'Study rate', fontSize: 11 }}
              />

              <Bar dataKey="rate" radius={4}>
                <Cell fill="#d1785a" />
                <Cell fill="#3f9b7c" />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>

      <section className="card">
        <header className="card-head">
          <h3>Classification metrics (held-out test set)</h3>
        </header>

        <p className="note">
          Accuracy alone is misleading at {sample.copd_percent}% prevalence:
          predicting “no COPD” for everyone scores{' '}
          {cls.majority_baseline_accuracy_percent}%. Screening decisions depend
          on sensitivity and NPV at the referral cutoff.
        </p>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Metric</th>
                <th>At referral cutoff ({cls.referral_cutoff.threshold_percent}%)</th>
                <th>At default 0.5</th>
              </tr>
            </thead>

            <tbody>
              {[
                ['Confusion matrix (TP / FP / FN / TN)', (c) => `${c.tp} / ${c.fp} / ${c.fn} / ${c.tn}`],
                ['Accuracy', (c) => `${c.accuracy_percent}%`],
                ['Sensitivity (recall)', (c) => `${c.sensitivity_percent}%`],
                ['Specificity', (c) => `${c.specificity_percent}%`],
                ['Precision (PPV)', (c) => (c.precision_percent == null ? '—' : `${c.precision_percent}%`)],
                ['Negative predictive value', (c) => `${c.npv_percent}%`],
                ['F1-score', (c) => f2(c.f1)],
                ['Balanced accuracy', (c) => f2(c.balanced_accuracy)],
                ['Matthews correlation (MCC)', (c) => f2(c.mcc)],
              ].map(([label, fn]) => (
                <tr key={label}>
                  <td>{label}</td>
                  <td>{fn(cls.referral_cutoff)}</td>
                  <td>{fn(cls.default_0_5)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <p className="note">
          Brier score {f2(cls.brier, 4)} against{' '}
          {f2(cls.brier_prevalence_baseline, 4)} for predicting the prevalence
          for everyone (lower is better).
        </p>
      </section>

      <section className="card">
        <header className="card-head">
          <h3>Model comparison</h3>
        </header>

        <p className="note">{info.model?.deployed_rule}</p>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Model</th>
                <th>CV ROC-AUC</th>
                <th>Test ROC-AUC</th>
                <th>Test PR-AUC</th>
                <th>Test Brier</th>
              </tr>
            </thead>

            <tbody>
              {Object.entries(cmp).map(([name, m]) => (
                <tr key={name}>
                  <td>
                    {name}
                    {name === 'Ensemble (soft vote)' ? ' (deployed)' : ''}
                  </td>
                  <td>{f2(m.cv_roc_auc_mean)} ± {f2(m.cv_roc_auc_sd)}</td>
                  <td>{f2(m.test_roc_auc)}</td>
                  <td>{f2(m.test_pr_auc)}</td>
                  <td>{f2(m.test_brier, 4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <p className="note">
          The ensemble matched logistic regression; it did not measurably improve
          discrimination. Factor directions are taken from the logistic member.
        </p>
      </section>

      <section className="card">
        <header className="card-head">
          <h3>Risk phenotypes</h3>
        </header>

        <p className="note">
          Unsupervised k-means on the five inputs (training data only). Phenotypes
          describe patient profiles and overlap substantially, so treat them as
          descriptive. COPD rates are observed rates, not used for fitting.
        </p>

        <ChartCard title="Observed COPD rate by phenotype">
          <ResponsiveContainer
            width="100%"
            height={Math.max(180, phenData.length * 60)}
          >
            <BarChart
              data={phenData}
              layout="vertical"
              margin={{ top: 4, right: 24, left: 8, bottom: 4 }}
            >
              <CartesianGrid horizontal={false} stroke="#e7eee9" />

              <XAxis
                type="number"
                tickFormatter={(v) => `${v}%`}
              />

              <YAxis
                type="category"
                dataKey="name"
                width={230}
                tick={{ fontSize: 12 }}
              />

              <Tooltip formatter={(v) => `${Number(v).toFixed(1)}%`} />

              <Bar
                dataKey="copd"
                name="COPD rate"
                radius={4}
                fill="#d1785a"
              />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Phenotype</th>
                <th>Adults</th>
                <th>COPD rate</th>
                <th>Mean age</th>
                <th>Ever smoked</th>
                <th>Current smoker</th>
                <th>Asthma</th>
                <th>Mean BMI</th>
              </tr>
            </thead>

            <tbody>
              {phen.map((p) => (
                <tr key={p.id}>
                  <td>{p.name}</td>
                  <td>{n0(p.n)}</td>
                  <td>{p.copd_percent}%</td>
                  <td>{p.mean_age}</td>
                  <td>{p.ever_smoked_percent}%</td>
                  <td>{p.current_smoker_percent}%</td>
                  <td>{p.asthma_percent}%</td>
                  <td>{p.mean_bmi}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <header className="card-head">
          <h3>Label coverage across 200 calibration splits</h3>
        </header>

        <div className="kpis kpis-small">
          <Kpi
            label="Mean coverage"
            value={`${rs.coverage_mean_percent}%`}
            sub={`SD ${rs.coverage_sd_percent} points`}
            tone="violet"
          />

          <Kpi
            label="Lowest / highest"
            value={`${rs.coverage_min_percent}% / ${rs.coverage_max_percent}%`}
            sub="across splits"
            tone="slate"
          />

          <Kpi
            label="Single-label sets"
            value={`${rs.single_label_mean_percent}%`}
            sub="of test patients, mean"
            tone="teal"
          />

          <Kpi
            label="Empty sets"
            value={`${rs.empty_mean_percent}%`}
            sub="inconclusive, mean"
            tone="amber"
          />
        </div>

        <p className="note">
          Two-label sets cannot occur at this target (threshold below 0.5), so{' '}
          {rs.both_mean_percent}% of patients received both labels.
        </p>
      </section>

      <section className="card">
        <header className="card-head">
          <h3>Subgroup performance</h3>
        </header>

        <p className="note">
          Groups with fewer than 10 COPD cases are not scored. Results describe
          variation in this sample and do not establish fairness.
        </p>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Group type</th>
                <th>Group</th>
                <th>n</th>
                <th>Cases</th>
                <th>ROC-AUC</th>
                <th>PR-AUC</th>
              </tr>
            </thead>

            <tbody>
              {subgroups.map((g) => (
                <tr key={`${g.group_type}-${g.group}`}>
                  <td>{g.group_type}</td>
                  <td>{g.group}</td>
                  <td>{n0(g.n)}</td>
                  <td>{g.cases}</td>

                  {g.roc_auc == null ? (
                    <td colSpan={2} className="too-few">
                      Too few cases to score
                    </td>
                  ) : (
                    <>
                      <td>{f2(g.roc_auc)}</td>
                      <td>{f2(g.pr_auc)}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="method-grid">
        <MethodCard
          title="Layer 1 · Probability interval"
          text={`200 bootstrap refits of the deployed ensemble give a 95% range for each estimate. A referral is flagged as uncertain when the range spans the ${cut}% cutoff.`}
        />

        <MethodCard
          title="Layer 2 · Label sets (conformal)"
          text={`Split-conformal sets at a ${conformal.target_coverage_percent}% target, calibrated on ${n0(conformal.calibration_n)} training patients. Coverage is checked across ${rs.n_splits} calibration splits.`}
        />

        <MethodCard
          title="Referral rule"
          text={`Cutoff ${cut}% chosen on the calibration split for ${screen.target_sensitivity_percent}% sensitivity, then evaluated on the held-out test set.`}
        />
      </section>

      <p className="disclaimer">
        Research prototype only. Not a diagnostic tool. Performance on a study
        sample does not establish clinical usefulness.
      </p>
    </div>
  );
}

const LABEL = {
  RIDAGEYR: 'Age (per SD)',
  SMQ020_ever: 'Ever smoked 100+ cigs',
  MCQ010_asthma: 'Asthma',
  BMXBMI: 'BMI (per SD)',
  current_smoker: 'Currently smoking',
};

function Kpi({ label, value, sub, tone }) {
  return (
    <article className={`kpi kpi-${tone}`}>
      <span className="kpi-label">{label}</span>
      <strong className="kpi-value">{value}</strong>
      <span className="kpi-sub">{sub}</span>
    </article>
  );
}

function ChartCard({ title, note, children }) {
  return (
    <section className="card">
      <header className="card-head">
        <h3>{title}</h3>
      </header>
      {children}
      {note && <p className="note">{note}</p>}
    </section>
  );
}

function MethodCard({ title, text }) {
  return (
    <article className="card soft">
      <h3>{title}</h3>
      <p className="muted">{text}</p>
    </article>
  );
}
