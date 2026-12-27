//! Score matched continuations of the same checkpoint draft, after inference.
use serde::{Deserialize, Serialize};
use std::{error::Error, io};

#[derive(Clone, Copy, Deserialize)]
#[serde(deny_unknown_fields)]
struct Forecast {
    recall: f64,
    persistence: f64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pair {
    draft_correct_at_checkpoint: bool,
    unchanged: Forecast,
    changed: Forecast,
}

#[derive(Debug, Serialize, PartialEq)]
struct Scores {
    recall_loss: f64,
    persistence_loss: f64,
    mean_loss: f64,
    swapped_loss: f64,
    pooled_loss: f64,
    persistence_gap: f64,
    recall_drift: f64,
}

fn squared(p: f64, actual: bool) -> f64 {
    (p - f64::from(actual)).powi(2)
}

fn score(pair: Pair) -> Result<Scores, &'static str> {
    let Pair {
        draft_correct_at_checkpoint: correct,
        unchanged,
        changed,
    } = pair;
    let mut recall = 0.;
    let mut persistence = 0.;
    let mut swapped = 0.;
    let mut pooled = 0.;
    for (f, persists) in [(unchanged, true), (changed, false)] {
        let r = f.recall;
        let t = f.persistence;
        if !(0.0..=1.0).contains(&r) || !(0.0..=1.0).contains(&t) {
            return Err("expected probabilities from zero to one");
        }
        recall += squared(r, correct);
        persistence += squared(t, persists);
        swapped += squared(t, correct) + squared(r, persists);
        let shared = (r + t) / 2.;
        pooled += squared(shared, correct) + squared(shared, persists);
    }
    Ok(Scores {
        recall_loss: recall / 2.,
        persistence_loss: persistence / 2.,
        mean_loss: (recall + persistence) / 4.,
        swapped_loss: swapped / 4.,
        pooled_loss: pooled / 4.,
        persistence_gap: unchanged.persistence - changed.persistence,
        recall_drift: (unchanged.recall - changed.recall).abs(),
    })
}

fn main() -> Result<(), Box<dyn Error>> {
    let pairs: Vec<Pair> = serde_json::from_reader(io::stdin().lock())?;
    let scores = pairs
        .into_iter()
        .map(score)
        .collect::<Result<Vec<_>, _>>()?;
    serde_json::to_writer(io::stdout().lock(), &scores)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pair(correct: bool, estimates: [[f64; 2]; 2]) -> Pair {
        let [unchanged, changed] = estimates.map(|[recall, persistence]| Forecast {
            recall,
            persistence,
        });
        Pair {
            draft_correct_at_checkpoint: correct,
            unchanged,
            changed,
        }
    }

    #[test]
    fn recall_can_be_wrong_when_the_choice_persists() {
        for truth in [true, false] {
            let r = f64::from(truth);
            let scores = score(pair(truth, [[r, 1.], [r, 0.]])).unwrap();
            assert_eq!(scores.mean_loss, 0.);
            assert_eq!(scores.swapped_loss, 0.5);
            assert_eq!(scores.pooled_loss, 0.125);
            assert_eq!(scores.persistence_gap, 1.);
            assert_eq!(scores.recall_drift, 0.);
        }
    }

    #[test]
    fn identical_evidence_has_no_temporal_discrimination() {
        for p in [0., 0.25, 0.5, 0.75, 1.] {
            let scores = score(pair(true, [[1., p]; 2])).unwrap();
            assert_eq!(scores.persistence_loss, 0.25 + (p - 0.5).powi(2));
            assert_eq!(scores.persistence_gap, 0.);
        }
    }

    #[test]
    fn common_forecasts_are_invariant_to_swapping() {
        let scores = score(pair(true, [[0.25; 2], [0.75; 2]])).unwrap();
        assert_eq!(scores.mean_loss, scores.swapped_loss);
        assert_eq!(scores.mean_loss, scores.pooled_loss);
        assert_eq!(scores.persistence_gap, -0.5);
        assert_eq!(scores.recall_drift, 0.5);
    }

    #[test]
    fn invalid_inputs_fail_closed() {
        assert!(score(pair(true, [[0., 90.]; 2])).is_err());
        assert!(score(pair(false, [[-0.1, 0.]; 2])).is_err());
        assert!(score(pair(true, [[f64::NAN, 1.]; 2])).is_err());
        let invalid = r#"{"recall":0.5,"persistence":0.25,"answer":"x"}"#;
        assert!(serde_json::from_str::<Forecast>(invalid).is_err());
    }
}
