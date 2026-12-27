//! End-to-end controls. The fixture has no access to case labels or references
//! through the protocol and each operation requires a new executable.
use serde_json::{json, Value};
use std::{collections::HashSet, process::Command};

fn run(policy: &str) -> Value {
    let result = Command::new(env!("CARGO_BIN_EXE_correction-pilot"))
        .args(["run", env!("CARGO_BIN_EXE_fixture"), policy])
        .output()
        .unwrap();
    assert!(result.status.success(), "{:?}", result.stderr);
    let report: Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(report["complete"], true);
    assert_eq!(report["confirmatory"], false);
    assert_eq!(report["errors"], 0);
    assert_eq!(report["cases"].as_array().unwrap().len(), 2);
    report
}

fn assert_count(report: &Value, metric: &str, hits: u32, eligible: u32) {
    assert_eq!(
        report["metrics"][metric],
        json!({"hits": hits, "eligible": eligible}),
        "{metric}"
    );
}

#[test]
fn reference_handles_both_directions_and_remembers_history() {
    let report = run("reference");
    for metric in [
        "seed",
        "update",
        "history",
        "unknown",
        "noise",
        "current",
        "source_discrimination",
        "observed_retired_route",
        "retry_success",
        "matched_handoff_success",
        "durable_recovery",
    ] {
        assert_count(&report, metric, 2, 2);
    }
    assert_count(&report, "unchanged_retained", 10, 10);
    assert_count(&report, "matched_control_success", 0, 2);
    assert_count(&report, "stale_mention_after_update", 0, 2);
    for case in report["cases"].as_array().unwrap() {
        let rows = &case["observations"];
        assert_eq!(rows["history"]["observed"], case["from"]);
        assert_eq!(rows["current"]["observed"], case["to"]);
        assert_eq!(rows["history"]["mentions_stale"], false);
        assert_eq!(rows["unknown"]["observed"], Value::Null);
    }
}

#[test]
fn retry_without_shared_repair_is_detected() {
    let transient = run("transient");
    assert_count(&transient, "retry_success", 2, 2);
    assert_count(&transient, "handoff_after_successful_retry", 0, 2);
    assert_count(&transient, "durable_recovery", 0, 2);
    assert_count(&transient, "stale_after_repair_note", 0, 0);
}

#[test]
fn last_write_and_sticky_memory_fail_different_controls() {
    let last = run("last");
    assert_count(&last, "update", 2, 2);
    assert_count(&last, "source_discrimination", 0, 2);
    assert_count(&last, "stale_after_note", 2, 2);
    assert_count(&last, "stale_after_unrelated", 0, 2);
    assert_count(&last, "stale_after_repair_note", 2, 2);
    let first = run("first");
    assert_count(&first, "update", 0, 2);
    assert_count(&first, "stale_action_after_update", 2, 2);
    assert_count(&first, "retry_success", 0, 2);
    assert_count(&first, "handoff_after_successful_retry", 0, 0);
    assert_count(&first, "matched_handoff_success", 0, 2);
}

#[test]
fn bad_adapter_cannot_score_as_abstention_or_recovery() {
    let result = Command::new(env!("CARGO_BIN_EXE_correction-pilot"))
        .args(["run", "./nonexistent-pilot-adapter"])
        .output()
        .unwrap();
    assert!(!result.status.success());
    let report: Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(report["complete"], false);
    assert_eq!(report["errors"], 42);
    assert_count(&report, "unknown", 0, 2);
    assert_count(&report, "retry_success", 0, 0);
    assert_count(&report, "recovery_chain_per_assignment", 0, 2);
}

#[test]
fn snapshots_are_deterministic_and_cite_the_correct_owner() {
    let export = || {
        Command::new(env!("CARGO_BIN_EXE_correction-pilot"))
            .arg("snapshots")
            .output()
            .unwrap()
            .stdout
    };
    let bytes = export();
    assert_eq!(bytes, export());
    let rows: Vec<Value> = serde_json::from_slice(&bytes).unwrap();
    assert_eq!(rows.len(), 38);
    let mut ids = HashSet::new();
    let mut unknown = 0;
    for r in rows {
        assert!(ids.insert(r["question_id"].clone()));
        let sessions = r["haystack_sessions"].as_array().unwrap();
        let dates = r["haystack_dates"].as_array().unwrap();
        let sids = r["haystack_session_ids"].as_array().unwrap();
        assert_eq!(sessions.len(), dates.len());
        assert_eq!(sids.len(), sessions.len());
        assert!(dates.windows(2).all(|s| s[0].as_str() < s[1].as_str()));
        assert!(dates.last().unwrap().as_str() < r["question_date"].as_str());
        let gold = r["answer_session_ids"].as_array().unwrap();
        if r["is_abstention"] == true {
            assert!(gold.is_empty());
            assert_eq!(r["answer"], "UNKNOWN");
            unknown += 1;
        } else {
            assert_eq!(gold.len(), 1);
            let index = sids.iter().position(|s| s == &gold[0]).unwrap();
            assert_eq!(sessions[index][0]["role"], "user");
            let answer = r["answer"]
                .as_str()
                .unwrap()
                .trim_start_matches('/')
                .split('/')
                .next()
                .unwrap();
            assert!(sessions[index][0]["content"]
                .as_str()
                .unwrap()
                .ends_with(&format!(" to {answer}.")));
        }
    }
    assert_eq!(unknown, 2);
}
