
import { useMemo, useState } from 'react';
import axios from 'axios';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  Cell,
  CartesianGrid,
  ReferenceLine,
} from 'recharts';
import { FIELDS } from '../config/features';
import { API_URL } from '../config/api';
import '../styles/Predict.css';

const EMPTY = Object.fromEntries(FIELDS.map((f) => [f.key, '']));

const isVisible = (f, vals) =>
  !f.required_if || vals[f.required_if.key] === String(f.required_if.value);

const pct = (v) => (v < 1 ? v.toFixed(2) : v.toFixed(1));

function decision(result) {
  if (result.refer_to_spirometry) {
    return {
      tone: 'refer',
      title: 'Refer for spirometry',
      text: 'The estimate is at or above the screening cutoff.',
    };
  }

  if (result.referral_uncertain) {
    return {
      tone: 'uncertain',
      title: 'Referral decision uncertain',
      text: 'The estimate is below the cutoff, but its 95% range includes the cutoff.',
    };
  }

  return {
    tone: 'clear',
    title: 'No referral on this estimate',
    text: 'The estimate is below the cutoff and its 95% range is entirely below it.',
  };
}

// Probability scale with interval, point estimate and referral cutoff.
function RangeScale({ point, lo, hi, cutoff }) {
  const max = Math.min(100, Math.max(5, hi * 1.3, cutoff * 3));
  const x = (v) => `${Math.min(100, (v / max) * 100)}%`;

  return (
    <div
      className="scale"
      role="img"
      aria-label={`Estimate ${pct(point)}%, 95% range ${pct(lo)}% to ${pct(hi)}%, referral cutoff ${cutoff}%`}
    >
      <div className="scale-track">
        <div
          className="scale-interval"
          style={{
            left: x(lo),
            width: `calc(${x(hi)} - ${x(lo)})`,
          }}
        />
        <div className="scale-cutoff" style={{ left: x(cutoff) }}>
          <span>Cutoff {cutoff}%</span>
        </div>
        <div className="scale-point" style={{ left: x(point) }} />
      </div>

      <div className="scale-axis">
        <span>0%</span>
        <span>{max.toFixed(max < 10 ? 1 : 0)}%</span>
      </div>
    </div>
  );
}

function FactorChart({ factors }) {
  const data = factors.map((f) => ({
    name: f.name,
    value: f.contribution ?? 0,
  }));

  const height = Math.max(180, data.length * 46);

  return (
    <div className="chart-box" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={data}
          layout="vertical"
          margin={{ top: 4, right: 24, left: 8, bottom: 4 }}
        >
          <CartesianGrid horizontal={false} stroke="#e7eee9" />
          <XAxis
            type="number"
            tick={{ fontSize: 11, fill: '#667770' }}
          />
          <YAxis
            type="category"
            dataKey="name"
            width={170}
            tick={{ fontSize: 12, fill: '#2a4a42' }}
          />
          <Tooltip
            formatter={(v) => [v.toFixed(3), 'Contribution (log-odds)']}
          />
          <ReferenceLine x={0} stroke="#91a19a" />
          <Bar dataKey="value" radius={4}>
            {data.map((d) => (
              <Cell
                key={d.name}
                fill={d.value >= 0 ? '#d1785a' : '#3f9b7c'}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function Result({ result }) {
  const d = decision(result);
  const labels = result.prediction_set;

  return (
    <section className="result" aria-live="polite">
      <div className={`decision decision-${d.tone}`}>
        <span className="decision-kicker">Recommendation</span>
        <h2>{d.title}</h2>
        <p>{d.text}</p>

        <div className="decision-meta">
          Estimated probability <strong>{pct(result.percent)}%</strong> · cutoff{' '}
          <strong>{result.referral_cutoff_percent}%</strong>
        </div>
      </div>

      <div className="grid-2">
        <article className="card">
          <header className="card-head">
            <h3>Estimated probability</h3>
            <span className="pill">Research estimate</span>
          </header>

          <div className="big-number">
            {pct(result.percent)}
            <span>%</span>
          </div>

          <p className="muted">
            95% range {pct(result.probability_interval_percent[0])}% to{' '}
            {pct(result.probability_interval_percent[1])}%.
            Study population rate: {result.population_percent}%.
          </p>

          <RangeScale
            point={result.percent}
            lo={result.probability_interval_percent[0]}
            hi={result.probability_interval_percent[1]}
            cutoff={result.referral_cutoff_percent}
          />

          <p className="note">
            The shaded band is the 95% range from resampling the study data.
            It shows precision, not error on a new population.
          </p>
        </article>

        <article className="card">
          <header className="card-head">
            <h3>Label reliability</h3>
            <span className="pill">
              {result.coverage_target_percent}% coverage
            </span>
          </header>

          <div className="label-chips" aria-label="Plausible labels">
            {['No COPD', 'COPD'].map((l) => (
              <span
                key={l}
                className={`chip ${labels.includes(l) ? 'chip-on' : ''}`}
              >
                {l}
              </span>
            ))}
          </div>

          <p className="muted">{result.prediction_set_text}</p>

          <p className="note">
            Label sets are split-conformal sets calibrated on training data
            and checked across 200 calibration splits. Prototype output,
            pending external validation.
          </p>
        </article>
      </div>

      <article className="card">
        <header className="card-head">
          <h3>Risk phenotype</h3>
          <span className="pill">Phenotype {result.phenotype.id + 1}</span>
        </header>

        <div className="big-number small">
          {result.phenotype.name}
        </div>

        <p className="muted">
          Adults with a similar profile in NHANES:{' '}
          {result.phenotype.n_adults.toLocaleString()}.
          Observed COPD rate in that profile:{' '}
          <strong>{result.phenotype.copd_percent}%</strong>
          {' '}(study rate {result.population_percent}%).
        </p>

        <p className="note">{result.phenotype.note}</p>
      </article>

      <article className="card">
        <header className="card-head">
          <h3>What drove this estimate</h3>
        </header>

        <p className="muted">
          Each bar shows how a factor moved the estimate relative to an
          average adult in the study. Orange raises the estimate, green
          lowers it. These are associations, not causes.
        </p>

        <FactorChart factors={result.factors} />
      </article>

      <p className="disclaimer">{result.disclaimer}</p>
    </section>
  );
}

export default function Predict() {
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [apiError, setApiError] = useState(null);

  const visibleFields = useMemo(
    () => FIELDS.filter((f) => isVisible(f, values)),
    [values]
  );

  const answered = visibleFields.filter(
    (f) => values[f.key] !== ''
  ).length;

  const handleChange = (key, value) => {
    const next = { ...values, [key]: value };

    FIELDS.forEach((f) => {
      if (!isVisible(f, next)) next[f.key] = '';
    });

    setValues(next);
    setErrors((e) => ({ ...e, [key]: undefined }));
    setResult(null);
  };

  const validate = () => {
    const next = {};

    for (const f of visibleFields) {
      const raw = values[f.key];

      if (raw === '') {
        next[f.key] = 'Please answer this question.';
        continue;
      }

      if (f.type === 'number') {
        const n = Number(raw);

        if (Number.isNaN(n) || n < f.min || n > f.max) {
          next[f.key] = `Enter a value between ${f.min} and ${f.max}.`;
        }
      }
    }

    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();

    if (!validate()) return;

    const body = {};

    for (const f of FIELDS) {
      body[f.key] =
        isVisible(f, values) && values[f.key] !== ''
          ? Number(values[f.key])
          : null;
    }

    setLoading(true);
    setApiError(null);
    setResult(null);

    try {
      const { data } = await axios.post(`${API_URL}/predict`, body);
      setResult(data);
    } catch (err) {
      const detail = err.response?.data?.detail;

      setApiError(
        typeof detail === 'string'
          ? detail
          : err.response
            ? 'Check the entries and try again.'
            : `Cannot reach the research API at ${API_URL}. Is the backend running?`
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="predict">
      <section className="hero">
        <div className="eyebrow">
          <span className="eyebrow-dot" />
          COPD SCREENING ESTIMATE
        </div>

        <h1>
          Chronic Obstructive Pulmonary Disease Phenotyping – Using
          Explainable Ensemble Learning with Uncertainty Quantification
        </h1>

        <p>
          Answer five questions. An ensemble model trained on NHANES
          2021–2023 adults aged 20 and over estimates the probability of
          COPD, places the patient in a risk phenotype, and shows how
          reliable the estimate is. It is built to rule out, not to diagnose.
        </p>

        <div className="steps">
          <span><b>1</b> Answer the questions</span>
          <span><b>2</b> Get the estimate</span>
          <span><b>3</b> Read the recommendation and its uncertainty</span>
        </div>
      </section>

      <div className="predict-grid">
        <form className="card form" onSubmit={handleSubmit} noValidate>
          <header className="card-head">
            <h3>Patient information</h3>
            <span className="pill">
              {answered}/{visibleFields.length} answered
            </span>
          </header>

          <div className="progress" aria-hidden="true">
            <span
              style={{
                width: `${(answered / visibleFields.length) * 100}%`,
              }}
            />
          </div>

          {visibleFields.map((f, i) => (
            <div className="field" key={f.key}>
              <label htmlFor={f.key}>
                <span className="field-index">
                  {String(i + 1).padStart(2, '0')}
                </span>
                {f.label}
              </label>

              {f.type === 'number' ? (
                <input
                  id={f.key}
                  type="number"
                  inputMode="decimal"
                  min={f.min}
                  max={f.max}
                  step={f.step}
                  value={values[f.key]}
                  aria-invalid={!!errors[f.key]}
                  placeholder={
                    f.min !== undefined ? `${f.min}–${f.max}` : ''
                  }
                  onChange={(e) => handleChange(f.key, e.target.value)}
                />
              ) : (
                <select
                  id={f.key}
                  value={values[f.key]}
                  aria-invalid={!!errors[f.key]}
                  onChange={(e) => handleChange(f.key, e.target.value)}
                >
                  <option value="">Choose an answer</option>
                  {f.options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              )}

              {errors[f.key] ? (
                <small className="field-error">{errors[f.key]}</small>
              ) : (
                f.min !== undefined && (
                  <small className="hint">
                    Allowed range: {f.min}–{f.max}
                  </small>
                )
              )}
            </div>
          ))}

          <button
            className="btn-primary"
            type="submit"
            disabled={loading}
          >
            {loading ? 'Estimating…' : 'Estimate probability'}
          </button>

          <p className="form-foot">
            Sex and race are not inputs to the model. Nothing you enter is
            stored.
          </p>
        </form>

        <aside className="side">
          <div className="card soft">
            <h3>Before you start</h3>
            <ul>
              <li>
                Use the information requested, as recorded in your medical
                history.
              </li>
              <li>
                The estimate is a screening aid for deciding who needs
                spirometry.
              </li>
              <li>
                It is not a diagnosis, and it does not replace clinical
                judgment.
              </li>
            </ul>
          </div>

          <div className="card soft">
            <h3>Reading the result</h3>
            <ul>
              <li>
                <b>Recommendation:</b> is the estimate above the referral
                cutoff?
              </li>
              <li><b>95% range:</b> how precise the estimate is.</li>
              <li>
                <b>Label reliability:</b> which outcomes remain plausible.
              </li>
            </ul>
          </div>
        </aside>
      </div>

      <section className="results-wrap">
        {apiError && (
          <div className="message error-message" role="alert">
            {apiError}
          </div>
        )}

        {loading && (
          <p className="loading-state">Calculating estimate…</p>
        )}

        {result && <Result result={result} />}
      </section>
    </div>
  );
}
