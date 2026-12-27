//! Predict the agreement of a bulletin with a verification, using only past searches.
//! The caller owns independent histories per source and policy. Input order is chronological.
use serde::{Deserialize, Serialize};
use std::{env, error::Error, io};

#[derive(Clone, Copy, Deserialize)]
#[serde(deny_unknown_fields)]
struct Observation {
    claimed_change: bool,
    answer_changed: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    searches: Vec<Observation>,
    claimed_change: Option<bool>,
    cost: f64,
}

#[derive(Debug, Serialize)]
struct Decision {
    agreement: f64,
    revision: f64,
    search: bool,
}

#[derive(Clone, Copy)]
enum Memory {
    All,
    Mixture,
}

fn predict(history: &[Observation], memory: Memory) -> f64 {
    let mut counts = vec![0usize];
    for s in history {
        let hit = usize::from(s.claimed_change == s.answer_changed);
        counts.push(counts.last().unwrap() + hit);
    }
    // Add-one smoothing is the posterior mean under a uniform Bernoulli prior.
    let estimate = |end: usize, width: usize| {
        let start = end.saturating_sub(width);
        (counts[end] - counts[start] + 1) as f64 / (end - start + 2) as f64
    };
    let n = history.len();
    if n == 0 || matches!(memory, Memory::All) {
        return estimate(n, n);
    }

    // Give each possible lookback the same prior weight. Compare them by how
    // well they predicted earlier observations without seeing the next one.
    let mut experts = Vec::with_capacity(n);
    let mut best = f64::NEG_INFINITY;
    for width in 1..=n {
        let mut log_likelihood = 0.;
        for i in 0..n {
            let p = estimate(i, width);
            log_likelihood += if counts[i + 1] > counts[i] {
                p.ln()
            } else {
                (-p).ln_1p()
            };
        }
        best = best.max(log_likelihood);
        experts.push((log_likelihood, estimate(n, width)));
    }
    let mut sum = 0.;
    let mut norm = 0.;
    for (score, p) in experts {
        let w = (score - best).exp();
        sum += w * p;
        norm += w;
    }
    sum / norm
}

fn decide(req: Request, memory: Memory) -> Result<Decision, &'static str> {
    if !req.cost.is_finite() || req.cost < 0. {
        return Err("expected a finite nonnegative search cost");
    }
    let agreement = predict(&req.searches, memory);
    let revision = match req.claimed_change {
        Some(true) => agreement,
        Some(false) => 1. - agreement,
        None => 0.5,
    };
    Ok(Decision {
        agreement,
        revision,
        search: revision > req.cost,
    })
}

fn main() -> Result<(), Box<dyn Error>> {
    let memory = match env::args().nth(1).as_deref() {
        Some("all") => Memory::All,
        Some("mixture") => Memory::Mixture,
        _ => return Err("expected all or mixture and a JSON array on stdin".into()),
    };
    let rows: Vec<Request> = serde_json::from_reader(io::stdin().lock())?;
    let output = rows
        .into_iter()
        .map(|x| decide(x, memory))
        .collect::<Result<Vec<_>, _>>()?;
    serde_json::to_writer(io::stdout().lock(), &output)?;
    Ok(())
}

#[cfg(test)]
mod tests;
