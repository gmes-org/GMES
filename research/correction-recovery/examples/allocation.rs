//! Evaluate an ordered lookup policy at a fixed budget without breaking ties by input order.
use serde::{Deserialize, Serialize};
use std::{error::Error, io};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Batch {
    gains: Vec<f64>,
    budget: usize,
}

#[derive(Debug, PartialEq, Serialize)]
struct Allocation {
    probabilities: Vec<f64>,
}

fn allocate(batch: Batch) -> Result<Allocation, &'static str> {
    let Batch { gains, budget } = batch;
    if budget > gains.len() || gains.iter().any(|x| !x.is_finite()) {
        return Err("invalid lookup budget or gain");
    }
    let mut indices: Vec<_> = (0..gains.len()).collect();
    let mut probabilities = vec![0.; gains.len()];
    if budget > 0 {
        indices.select_nth_unstable_by(budget - 1, |&a, &b| {
            // Inputs are finite. Ordinary equality keeps positive and negative zero tied.
            gains[b].partial_cmp(&gains[a]).unwrap()
        });
        let boundary = gains[indices[budget - 1]];
        let above = gains.iter().filter(|&&x| x > boundary).count();
        let tied = gains.iter().filter(|&&x| x == boundary).count();
        let share = (budget - above) as f64 / tied as f64;
        for (p, g) in probabilities.iter_mut().zip(gains) {
            *p = if g == boundary {
                share
            } else {
                f64::from(g > boundary)
            };
        }
    }
    Ok(Allocation { probabilities })
}

fn main() -> Result<(), Box<dyn Error>> {
    let batches: Vec<Batch> = serde_json::from_reader(io::stdin().lock())?;
    let out = batches
        .into_iter()
        .map(allocate)
        .collect::<Result<Vec<_>, _>>()?;
    serde_json::to_writer(io::stdout().lock(), &out)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(gains: &[f64], budget: usize) -> Vec<f64> {
        allocate(Batch {
            gains: gains.to_vec(),
            budget,
        })
        .unwrap()
        .probabilities
    }

    #[test]
    fn tied_scores_share_only_remaining_capacity() {
        assert_eq!(at(&[0.3, 0.1, 0.3, 0.7], 2), [0.5, 0., 0.5, 1.]);
        assert_eq!(at(&[0.7, 0.3, 0.1, 0.3], 2), [1., 0.5, 0., 0.5]);
        assert_eq!(at(&[0., -0., 0.], 1), [1. / 3.; 3]);
    }

    #[test]
    fn capacity_is_exact_even_for_negative_estimates() {
        let gains = [-1., -2., -4., -2., -5., -2.];
        for k in 0..=gains.len() {
            let allocation = at(&gains, k);
            assert!((allocation.iter().sum::<f64>() - k as f64).abs() < 1e-10);
            assert!(allocation.iter().all(|p| (0.0..=1.0).contains(p)));
        }
        assert_eq!(at(&gains, 1), [1., 0., 0., 0., 0., 0.]);
        assert!(at(&[], 0).is_empty());
    }

    #[test]
    fn malformed_forecasts_and_impossible_budgets_fail() {
        assert!(allocate(Batch {
            gains: vec![f64::NAN],
            budget: 0
        })
        .is_err());
        assert!(allocate(Batch {
            gains: vec![0.8],
            budget: 2
        })
        .is_err());
        assert!(
            serde_json::from_str::<Batch>(r#"{"gains":[0.8],"budget":1,"correct":true}"#).is_err()
        );
    }
}
