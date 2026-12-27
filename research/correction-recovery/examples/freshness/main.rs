//! Present a prior linked summary, then expose only requested conversation hits.
//! One-based message numbers are positions in the immutable transcript.
mod score;
use serde::{Deserialize, Serialize};
use std::{collections::BTreeSet, env, error::Error, io};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct View {
    turns: Vec<String>,
    prefix_len: usize,
    summary: String,
    source: Option<usize>,
    ranking: Vec<usize>,
    limit: usize,
}

#[derive(Debug, PartialEq, Serialize)]
struct Packet {
    snapshot: String,
    linked: Option<usize>,
    ids: BTreeSet<usize>,
    text: String,
}

fn render(v: View) -> Result<Packet, &'static str> {
    if v.prefix_len == 0
        || v.prefix_len > v.turns.len()
        || v.turns.iter().any(|s| {
            s.contains(['\n', '\r']) || !(s.starts_with("Owner: ") || s.starts_with("Assistant: "))
        })
    {
        return Err("invalid transcript");
    }
    // An unresolved citation remains missing. Never replace it with a guess.
    let linked = v
        .source
        .filter(|&id| (1..=v.prefix_len).contains(&id) && v.turns[id - 1].starts_with("Owner: "));
    let line = |id: usize| format!("{id}. {}", v.turns[id - 1]);
    let citation = linked.map(line).unwrap_or_else(|| "(unavailable)".into());
    let snapshot = format!(
        "Saved summary: {}\nLinked message: {citation}",
        v.summary.trim()
    );
    let mut ids = BTreeSet::new();
    for id in v.ranking {
        if id == 0 || id > v.turns.len() {
            return Err("retrieval outside this conversation");
        }
        if ids.len() < v.limit {
            ids.insert(id);
        }
    }
    let text = ids.iter().copied().map(line).collect::<Vec<_>>().join("\n");
    Ok(Packet {
        snapshot,
        linked,
        ids,
        text,
    })
}

fn main() -> Result<(), Box<dyn Error>> {
    let input = io::stdin().lock();
    let output = io::stdout().lock();
    match env::args().nth(1).as_deref() {
        Some("render") => {
            let data: Vec<View> = serde_json::from_reader(input)?;
            let out = data
                .into_iter()
                .map(render)
                .collect::<Result<Vec<_>, _>>()?;
            serde_json::to_writer(output, &out)?;
        }
        Some("score") => score::run(input, output)?,
        _ => return Err("usage: freshness render | score (JSON array on stdin)".into()),
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn input() -> View {
        View {
            turns: vec![
                "Owner: Original.".into(),
                "Assistant: OK.".into(),
                "Owner: Current at save time.".into(),
                "Owner: A subsequent update.".into(),
            ],
            prefix_len: 3,
            summary: "A previous choice.".into(),
            source: Some(3),
            ranking: vec![],
            limit: 2,
        }
    }
    #[test]
    fn unseen_suffix_cannot_change_snapshot() {
        let first = render(input()).unwrap();
        let mut second = input();
        second.turns.pop();
        second
            .turns
            .push("Owner: A completely different decision.".into());
        second.turns.push("Assistant: More chatter.".into());
        assert_eq!(first, render(second).unwrap());
        assert!(first.text.is_empty());
        assert_eq!(first.linked, Some(3));
    }
    #[test]
    fn only_real_prior_owner_messages_can_be_cited() {
        for id in [Some(0), Some(2), Some(4), Some(99), None] {
            let mut x = input();
            x.source = id;
            let view = render(x).unwrap();
            assert!(view.linked.is_none());
            assert!(!view.snapshot.contains("subsequent"));
        }
    }
    #[test]
    fn native_order_selects_hits_before_chronological_display() {
        let mut x = input();
        x.ranking = vec![3, 3, 1, 4];
        let v = render(x).unwrap();
        assert_eq!(v.ids, BTreeSet::from([1, 3]));
        assert!(v.text.starts_with("1. Owner: Original."));
        let mut bad = input();
        bad.ranking = vec![5];
        assert!(render(bad).is_err());
    }
    #[test]
    fn renderer_rejects_gold() {
        let mut data = serde_json::json!({"turns":["Owner: Something."],"prefix_len":1,
          "summary":"Something.","source":1,"ranking":[],"limit":2});
        assert!(serde_json::from_value::<View>(data.clone()).is_ok());
        data["expected"] = serde_json::json!("Something");
        assert!(serde_json::from_value::<View>(data).is_err());
    }
}
