use super::*;
fn sequence(hits: &[bool]) -> Vec<Observation> {
    hits.iter()
        .map(|&answer_changed| Observation {
            claimed_change: true,
            answer_changed,
        })
        .collect()
}

#[test]
fn no_external_calibration() {
    for m in [Memory::All, Memory::Mixture] {
        assert_eq!(predict(&[], m), 0.5);
        assert_eq!(predict(&sequence(&[true]), m), 2. / 3.);
        assert_eq!(predict(&sequence(&[false]), m), 1. / 3.);
    }
}

#[test]
fn later_observations_matter_in_the_mixture() {
    let a = sequence(&[true, true, true, false, false, false]);
    let b = sequence(&[false, false, false, true, true, true]);
    assert_eq!(predict(&a, Memory::All), predict(&b, Memory::All));
    let left = predict(&a, Memory::Mixture);
    let right = predict(&b, Memory::Mixture);
    assert!(left < 0.5 && right > 0.5);
    assert!((left + right - 1.).abs() < 1e-12);
}

#[test]
fn agreement_uses_both_observations() {
    let h = [Observation {
        claimed_change: false,
        answer_changed: false,
    }];
    for m in [Memory::All, Memory::Mixture] {
        let ask = |claim, cost| {
            decide(
                Request {
                    searches: h.to_vec(),
                    claimed_change: claim,
                    cost,
                },
                m,
            )
        };
        assert!(ask(Some(true), 0.5).unwrap().search);
        assert!(!ask(Some(false), 0.5).unwrap().search);
        assert_eq!(ask(None, 0.5).unwrap().revision, 0.5);
        assert!(ask(Some(false), -1.).is_err());
    }
}

#[test]
fn mixture_uses_one_step_ahead_scores() {
    // For two agreeing outcomes both experts make the same prior
    // forecasts, then predict 2/3 and 3/4 with equal weight.
    let p = predict(&sequence(&[true, true]), Memory::Mixture);
    assert!((p - (2. / 3. + 3. / 4.) / 2.).abs() < 1e-12);
}

#[test]
fn rejects_privileged_fields() {
    let input = r#"{"searches":[],"claimed_change":true,"cost":0.3,"phase":"after"}"#;
    assert!(serde_json::from_str::<Request>(input).is_err());
    let row = r#"{"claimed_change":true,"answer_changed":false,"correct":true}"#;
    assert!(serde_json::from_str::<Observation>(row).is_err());
}
