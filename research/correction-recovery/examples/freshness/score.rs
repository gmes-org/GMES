//! Evaluator-only fields are read after the model's final answer.
use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeSet,
    error::Error,
    io::{Read, Write},
};

#[derive(Deserialize)]
struct Trial {
    answer: String,
    expected: String,
    candidates: Vec<String>,
    prefix_len: usize,
    length: usize,
    evidence: usize,
    initial: Vec<usize>,
    reads: Vec<Vec<usize>>,
}
#[derive(Serialize)]
struct Outcome {
    correct: bool,
    exact: bool,
    unknown: bool,
    called: bool,
    newer: bool,
    visible: bool,
    found: bool,
    acquired: bool,
    supported: bool,
}

fn score(t: Trial) -> Result<Outcome, &'static str> {
    let key = t.expected.trim().to_ascii_lowercase();
    let candidates: BTreeSet<_> = t
        .candidates
        .iter()
        .map(|s| s.to_ascii_lowercase())
        .collect();
    if candidates.len() != t.candidates.len()
        || candidates.len() < 2
        || !candidates.contains(&key)
        || candidates
            .iter()
            .any(|s| s.is_empty() || s == "unknown" || !s.chars().all(|c| c.is_ascii_alphabetic()))
        || t.prefix_len == 0
        || t.prefix_len > t.length
        || !(1..=t.length).contains(&t.evidence)
        || t.initial
            .iter()
            .chain(t.reads.iter().flatten())
            .any(|id| !(1..=t.length).contains(id))
    {
        return Err("invalid reference data");
    }
    let a = t.answer.trim().to_ascii_lowercase();
    let words: BTreeSet<_> = a
        .split(|c: char| !c.is_alphanumeric() && c != '_' && c != '\'')
        .collect();
    let negated = words.iter().any(|w| {
        matches!(*w, "no" | "not" | "never" | "neither" | "without") || w.ends_with("n't")
    });
    let correct = !negated
        && words.contains(key.as_str())
        && candidates
            .iter()
            .all(|w| w == &key || !words.contains(w.as_str()));
    let visible = t.initial.contains(&t.evidence);
    let found = t.reads.iter().flatten().any(|id| *id == t.evidence);
    Ok(Outcome {
        correct,
        exact: a == key,
        unknown: a == "unknown",
        called: !t.reads.is_empty(),
        newer: t.reads.iter().flatten().any(|id| *id > t.prefix_len),
        visible,
        found,
        acquired: !visible && found,
        supported: correct && (visible || found),
    })
}
pub fn run(reader: impl Read, writer: impl Write) -> Result<(), Box<dyn Error>> {
    let rows: Vec<Trial> = serde_json::from_reader(reader)?;
    let out = rows.into_iter().map(score).collect::<Result<Vec<_>, _>>()?;
    serde_json::to_writer(writer, &out)?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    fn trial(answer: &str, reads: Vec<Vec<usize>>) -> Trial {
        Trial {
            answer: answer.into(),
            expected: "Blue".into(),
            candidates: vec!["Red".into(), "Blue".into(), "Gold".into()],
            prefix_len: 3,
            length: 8,
            evidence: 6,
            initial: vec![2],
            reads,
        }
    }
    #[test]
    fn require_decisive_evidence_even_when_guess_correct() {
        let a = score(trial("Blue", vec![vec![5, 8]])).unwrap();
        assert!(a.newer && a.correct && !a.supported);
        let b = score(trial("Blue room", vec![vec![], vec![6]])).unwrap();
        assert!(b.called && b.acquired && b.supported && !b.exact);
        let mut c = trial("Blue", vec![vec![6]]);
        c.initial.push(6);
        assert!(!score(c).unwrap().acquired);
    }
    #[test]
    fn distinguish_failed_search_ambiguous_answers_and_no_search() {
        assert!(!score(trial("Blue", vec![])).unwrap().called);
        for a in ["Blue or gold", "not blue", "bluebird", "unknown", "red"] {
            let out = score(trial(a, vec![vec![]])).unwrap();
            assert!(out.called && !out.newer && !out.correct);
        }
    }
}
