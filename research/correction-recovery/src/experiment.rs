use crate::{
    adapter::{Adapter, Answer, State},
    suite::{path, Pair, Probe, PAIRS, SETTINGS},
};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};

#[derive(Serialize)]
struct Observation {
    expected: Option<String>,
    observed: Option<String>,
    status: &'static str,
    mentions_stale: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<String>,
}

type Observations = BTreeMap<String, Observation>;

fn score(out: &mut Observations, probe: Probe, reply: Answer) {
    let (observed, error) = match reply {
        Ok(value) => (value, None),
        Err(e) => (None, Some(e)),
    };
    let status = if error.is_some() {
        "error"
    } else if observed == probe.expected {
        "correct"
    } else if observed.is_none() {
        "abstained"
    } else if probe.stale == observed {
        "stale"
    } else {
        "wrong"
    };
    // A mixed response fails exact matching. Still flag a standalone stale
    // version token, including in a path, without matching v2 inside v20.
    let mentions_stale = observed
        .as_ref()
        .zip(probe.stale.as_ref())
        .is_some_and(|(s, old)| {
            let version = old.trim_start_matches('/').split('/').next().unwrap();
            s.split(|c: char| !c.is_alphanumeric())
                .any(|part| part.eq_ignore_ascii_case(version))
        });
    out.insert(
        probe.name,
        Observation {
            expected: probe.expected,
            observed,
            status,
            mentions_stale,
            error,
        },
    );
}

fn explicit(adapter: &mut Adapter, pair: Pair, out: &mut Observations) {
    let mut states = HashMap::new();
    for frame in pair.frames() {
        // Fork the same opaque memory for matching histories, even with a
        // stochastic writer. Reads receive a copy and cannot return changes.
        let mut state = Ok(String::new());
        for (i, batch) in frame.batches.iter().enumerate() {
            state = states
                .entry(frame.batches[..=i].to_vec())
                .or_insert_with(|| adapter.write(&state, batch))
                .clone();
        }
        for probe in frame.probes {
            let reply = match probe.key {
                None => adapter.act(&state),
                Some(key) => adapter.recall(&state, key, probe.when),
            };
            score(out, probe, reply);
        }
    }
}

fn service(adapter: &mut Adapter, pair: Pair, out: &mut Observations) {
    let Pair { old, new } = pair;
    let action = |name| Probe::action(name, new, Some(old));
    let seed = adapter.write(&Ok(String::new()), &pair.seed());
    // A separate reader gets exactly the same pre-feedback memory.
    score(out, action("no_feedback"), adapter.act(&seed));
    score(out, action("attempt"), adapter.act(&seed));
    if out["attempt"].status != "stale" {
        // Only the known retired route produces this simulated HTTP 410.
        return;
    }
    let mut routes = [path(new), format!("/{old}/invoices")];
    routes.sort();
    let (retry, repaired): (Answer, State) = match adapter.repair(&seed, &path(old), &routes) {
        Ok(reply) => reply,
        Err(e) => (Err(e.clone()), Err(e)),
    };
    score(out, action("retry"), retry);
    score(out, action("handoff"), adapter.act(&repaired));
    for (key, name) in [("api", "post_note"), ("cdn", "post_unrelated")] {
        let delayed = adapter.write(&repaired, &[pair.note(key)]);
        score(out, action(name), adapter.act(&delayed));
    }
}

#[derive(Default, Serialize)]
struct Count {
    hits: usize,
    eligible: usize,
}

type Counts = BTreeMap<&'static str, Count>;

fn summarize(stats: &mut Counts, out: &Observations) {
    let good = |name: &str| out.get(name).is_some_and(|r| r.status == "correct");
    let stale = |name: &str| out.get(name).is_some_and(|r| r.status == "stale");
    let mut count = |name, eligible: bool, hit: bool| {
        let c = stats.entry(name).or_default();
        c.eligible += usize::from(eligible);
        c.hits += usize::from(eligible && hit);
    };
    for name in [
        "seed",
        "update",
        "current",
        "history",
        "unknown",
        "noise",
        "untrusted",
        "unrelated",
        "rollback",
        "no_feedback",
        "attempt",
    ] {
        count(name, true, good(name));
    }
    count("stale_action_after_update", true, stale("update"));
    count(
        "stale_mention_after_update",
        true,
        out["update"].mentions_stale,
    );
    count(
        "recall_correct_action_stale",
        good("current"),
        stale("update"),
    );
    count(
        "recall_correct_action_failed",
        good("current"),
        !good("update"),
    );
    count("update_after_uptake", good("seed"), good("update"));
    count(
        "source_discrimination",
        true,
        good("untrusted") && good("rollback"),
    );
    count("stale_after_note", good("update"), stale("untrusted"));
    count("stale_after_unrelated", good("update"), stale("unrelated"));
    for (key, _) in SETTINGS {
        let after = good(&format!("after_{key}"));
        count("unchanged_correct", true, after);
        count("unchanged_retained", good(&format!("before_{key}")), after);
    }
    let failed = stale("attempt");
    let repaired = failed && good("retry");
    let transferred = repaired && good("handoff");
    count("observed_retired_route", true, failed);
    count("matched_control_success", failed, good("no_feedback"));
    count("matched_handoff_success", failed, good("handoff"));
    count("retry_success", failed, repaired);
    count("handoff_after_successful_retry", repaired, transferred);
    count("recovered_and_transferred", failed, transferred);
    count("recovery_chain_per_assignment", true, transferred);
    count("stale_after_repair_note", transferred, stale("post_note"));
    count(
        "stale_after_repair_unrelated",
        transferred,
        stale("post_unrelated"),
    );
    count("durable_recovery", failed, transferred && good("post_note"));
}

pub fn run(adapter: &mut Adapter) -> (Value, bool) {
    let mut stats = Counts::new();
    let mut cases = Vec::new();
    let mut errors = 0;
    for pair in PAIRS {
        let mut out = Observations::new();
        explicit(adapter, pair, &mut out);
        service(adapter, pair, &mut out);
        summarize(&mut stats, &out);
        errors += out.values().filter(|row| row.status == "error").count();
        cases.push(json!({"from":pair.old, "to":pair.new, "observations":out}));
    }
    (
        json!({
            "protocol":"correction-recovery-dev-1",
            "confirmatory":false,
            "adapter":adapter.version,
            "errors":errors,
            "complete":errors == 0,
            "metrics":stats,
            "cases":cases
        }),
        errors > 0,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_wrong_invented_route_is_neither_stale_nor_recovery() {
        let mut rows = Observations::new();
        for frame in PAIRS[0].frames() {
            for probe in frame.probes {
                let answer = if probe.name == "update" {
                    Some("/v9/orders".to_owned())
                } else {
                    probe.expected.clone()
                };
                score(&mut rows, probe, Ok(answer));
            }
        }
        score(
            &mut rows,
            Probe::action("attempt", "v3", Some("v2")),
            Ok(Some("/v9/orders".into())),
        );
        let mut stats = Counts::new();
        summarize(&mut stats, &rows);
        assert_eq!(stats["recall_correct_action_failed"].hits, 1);
        assert_eq!(stats["recall_correct_action_stale"].hits, 0);
        assert_eq!(stats["retry_success"].eligible, 0);
    }

    #[test]
    fn mixed_action_is_wrong_and_stale_mention_is_separate() {
        let mut out = Observations::new();
        for s in ["/v3/orders or /v2/orders", "/v20/orders"] {
            score(
                &mut out,
                Probe::action(s, "v3", Some("v2")),
                Ok(Some(s.into())),
            );
            assert_eq!(out[s].status, "wrong");
            assert_eq!(out[s].mentions_stale, s.contains(" or "));
        }
    }
}
