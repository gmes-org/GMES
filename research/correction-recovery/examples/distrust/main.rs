//! Learn how often a second read disagrees using only prior paired reads.
//! Input columns must be in [0,1]. No evidence labels or reference answers.
use serde::{Deserialize, Serialize};
use std::{error::Error, io};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Fold {
    practice: Vec<Vec<f64>>,
    disagreement: Vec<bool>,
    held_out: Vec<Vec<f64>>,
}

#[derive(Debug, Serialize)]
struct Fit {
    intercept: f64,
    slopes: Vec<f64>,
    risks: Vec<f64>,
}

fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

// Cholesky elimination. The matrix is positive definite because of unit ridge.
fn solve(mut a: Vec<Vec<f64>>, mut b: Vec<f64>) -> Vec<f64> {
    for i in 0..b.len() {
        for j in 0..=i {
            let x = a[i][j] - dot(&a[i][..j], &a[j][..j]);
            a[i][j] = if i == j { x.sqrt() } else { x / a[j][j] };
        }
        b[i] = (b[i] - dot(&a[i][..i], &b[..i])) / a[i][i];
    }
    for i in (0..b.len()).rev() {
        let tail: f64 = (i + 1..b.len()).map(|j| a[j][i] * b[j]).sum();
        b[i] = (b[i] - tail) / a[i][i];
    }
    b
}

fn fit(f: Fold) -> Result<Fit, &'static str> {
    let n = f.practice.len();
    if n == 0 || n != f.disagreement.len() {
        return Err("one feedback bit required per practice example");
    }
    let p = f.practice[0].len();
    if p == 0
        || f.held_out.is_empty()
        || f.practice
            .iter()
            .chain(&f.held_out)
            .any(|x| x.len() != p || x.iter().any(|v| !(0.0..=1.0).contains(v)))
    {
        return Err("expected aligned rows of finite unit interval values");
    }
    let mut mean = vec![0.; p];
    for row in &f.practice {
        for (m, x) in mean.iter_mut().zip(row) {
            *m += x / n as f64;
        }
    }
    let rate = f.disagreement.iter().filter(|&&d| d).count() as f64 / n as f64;
    let mut a = vec![vec![0.; p]; p];
    let mut b = vec![0.; p];
    for (row, changed) in f.practice.iter().zip(f.disagreement) {
        for i in 0..p {
            let x = row[i] - mean[i];
            b[i] += x * (f64::from(changed) - rate);
            for j in 0..=i {
                a[i][j] += x * (row[j] - mean[j]);
            }
        }
    }
    for (i, row) in a.iter_mut().enumerate() {
        row[i] += 1.;
    }
    let slopes = solve(a, b);
    let intercept = rate - dot(&mean, &slopes);
    let risks = f
        .held_out
        .iter()
        .map(|x| (intercept + dot(x, &slopes)).clamp(0., 1.))
        .collect();
    Ok(Fit {
        intercept,
        slopes,
        risks,
    })
}

fn main() -> Result<(), Box<dyn Error>> {
    let folds: Vec<Fold> = serde_json::from_reader(io::stdin().lock())?;
    let results: Result<Vec<_>, _> = folds.into_iter().map(fit).collect();
    serde_json::to_writer(io::stdout().lock(), &results?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Fold {
        Fold {
            practice: vec![vec![0.], vec![1.]],
            disagreement: vec![false, true],
            held_out: vec![vec![0.], vec![1.]],
        }
    }
    #[test]
    fn learns_direction_from_feedback() {
        let r = fit(sample()).unwrap();
        assert!((r.slopes[0] - 1. / 3.).abs() < 1e-12);
        let mut f = sample();
        f.disagreement.reverse();
        let inverse = fit(f).unwrap();
        for (a, b) in r.risks.iter().zip(inverse.risks.iter().rev()) {
            assert!((a - b).abs() < 1e-12);
        }
    }
    #[test]
    fn holds_test_examples_apart() {
        let mut f = sample();
        f.held_out.push(vec![0.7]);
        assert_eq!(fit(sample()).unwrap().risks, fit(f).unwrap().risks[..2]);
    }
    #[test]
    fn correlated_columns_and_constant_column_are_safe() {
        let f = Fold {
            practice: vec![vec![0., 0., 1.], vec![1., 1., 1.]],
            disagreement: vec![false, true],
            held_out: vec![vec![0., 0., 1.]],
        };
        let r = fit(f).unwrap();
        assert!((r.risks[0] - 0.25).abs() < 1e-12);
        assert_eq!(r.slopes[2], 0.);
    }
    #[test]
    fn rejects_out_of_range_ragged_or_missing_feedback() {
        for x in [vec![f64::NAN], vec![1.1], vec![], vec![0., 0.]] {
            let mut f = sample();
            f.held_out[0] = x;
            assert!(fit(f).is_err());
        }
        let mut f = sample();
        f.disagreement.clear();
        assert!(fit(f).is_err());
    }
    #[test]
    fn rejects_hidden_labels() {
        let input = r#"{"practice":[[0]],"disagreement":[true],"held_out":[[1]],"expected":true}"#;
        assert!(serde_json::from_str::<Fold>(input).is_err());
    }
}
