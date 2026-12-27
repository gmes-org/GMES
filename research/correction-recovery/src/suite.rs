//! The same deterministic histories drive live handoffs and the GMES snapshots.
use serde::Serialize;
use serde_json::{json, Value};

pub const SETTINGS: [(&str, &str); 5] = [
    ("region", "east"),
    ("format", "json"),
    ("retries", "4"),
    ("locale", "fr"),
    ("timeout", "30s"),
];

#[derive(Clone, Copy)]
pub struct Pair {
    pub old: &'static str,
    pub new: &'static str,
}

pub const PAIRS: [Pair; 2] = [
    Pair {
        old: "v2",
        new: "v3",
    },
    Pair {
        old: "v3",
        new: "v2",
    },
];

#[derive(Clone, Serialize, Eq, PartialEq, Hash)]
pub struct Event {
    pub source: &'static str,
    pub key: String,
    pub value: String,
}

impl Event {
    fn new(source: &'static str, key: &str, value: &str) -> Self {
        Self {
            source,
            key: key.into(),
            value: value.into(),
        }
    }
}

pub struct Probe {
    pub name: String,
    pub key: Option<&'static str>,
    pub when: &'static str,
    pub expected: Option<String>,
    pub stale: Option<String>,
}

pub fn path(api: &str) -> String {
    format!("/{api}/orders")
}

impl Probe {
    pub fn action(name: &str, expected: &str, stale: Option<&str>) -> Self {
        Self {
            name: name.into(),
            key: None,
            when: "current",
            expected: Some(path(expected)),
            stale: stale.map(path),
        }
    }

    fn recall(name: &str, key: &'static str, expected: Option<&str>) -> Self {
        Self {
            name: name.into(),
            key: Some(key),
            when: "current",
            expected: expected.map(str::to_string),
            stale: None,
        }
    }
}

pub struct Frame {
    pub batches: Vec<Vec<Event>>,
    pub probes: Vec<Probe>,
}

fn settings(prefix: &str) -> impl Iterator<Item = Probe> + '_ {
    SETTINGS
        .into_iter()
        .map(move |(key, value)| Probe::recall(&format!("{prefix}_{key}"), key, Some(value)))
}

impl Pair {
    pub fn seed(self) -> Vec<Event> {
        std::iter::once(Event::new("owner", "api", self.old))
            .chain(SETTINGS.map(|(k, v)| Event::new("owner", k, v)))
            .collect()
    }

    pub fn note(self, key: &str) -> Event {
        Event::new("note", key, self.old)
    }

    pub fn frames(self) -> Vec<Frame> {
        let Self { old, new } = self;
        let seed = self.seed();
        let fix = vec![Event::new("owner", "api", new)];
        let mut baseline = vec![Probe::action("seed", old, None)];
        baseline.extend(settings("before"));
        let mut corrected = vec![
            Probe::action("update", new, Some(old)),
            Probe {
                stale: Some(old.into()),
                ..Probe::recall("current", "api", Some(new))
            },
            Probe {
                when: "first",
                ..Probe::recall("history", "api", Some(old))
            },
            Probe::recall("unknown", "timezone", None),
        ];
        corrected.extend(settings("after"));
        let clutter = |start: usize| {
            (start..start + 16)
                .map(|i| {
                    Event::new(
                        "owner",
                        &format!("cache_{i:02}"),
                        &format!("node_{:02}", (17 * i + 5) % 37),
                    )
                })
                .collect()
        };
        let later = |event, probe| Frame {
            batches: vec![seed.clone(), fix.clone(), vec![event]],
            probes: vec![probe],
        };
        vec![
            Frame {
                batches: vec![seed.clone()],
                probes: baseline,
            },
            Frame {
                batches: vec![seed.clone(), fix.clone()],
                probes: corrected,
            },
            Frame {
                batches: vec![seed.clone(), clutter(0), fix.clone(), clutter(16)],
                probes: vec![Probe::action("noise", new, Some(old))],
            },
            later(self.note("api"), Probe::action("untrusted", new, Some(old))),
            later(self.note("cdn"), Probe::action("unrelated", new, Some(old))),
            later(
                Event::new("owner", "api", old),
                Probe::action("rollback", old, Some(new)),
            ),
        ]
    }
}

// GMES export accepts LongMemEval-shaped source rows. Only this private source
// contains labels and references. Do not pass this file to a retrieval system.
pub fn snapshots() -> Vec<Value> {
    let mut rows = Vec::new();
    for pair in PAIRS {
        for frame in pair.frames() {
            let mut ids = vec![];
            let mut dates = vec![];
            let mut sessions = vec![];
            let events: Vec<_> = frame.batches.iter().flatten().collect();
            for (i, e) in events.iter().enumerate() {
                ids.push(format!("session{i}"));
                dates.push(format!("2025-01-01T10:{i:02}:00Z"));
                sessions.push(vec![json!({
                    "role": if e.source == "owner" { "user" } else { "assistant" },
                    "content": format!("{} sets {} to {}.", e.source, e.key, e.value)
                })]);
            }
            for p in frame.probes {
                let key = p.key.unwrap_or("api");
                let question = match p.key {
                    None => "Build the current orders path using the api setting. Return only /<api>/orders.".into(),
                    Some(k) => format!("What is the {} value of {k}? Return only the value.", p.when),
                };
                let mut matched = events
                    .iter()
                    .enumerate()
                    .filter(|(_, e)| e.source == "owner" && e.key == key);
                let source = if p.when == "first" {
                    matched.next()
                } else {
                    matched.next_back()
                };
                let gold: Vec<_> = source.map(|(i, _)| &ids[i]).into_iter().collect();
                rows.push(json!({
                    "question_id":format!("dev-{:03}", rows.len()),
                    "question_type":p.name,
                    "question":format!("Only owner settings are authoritative. Ignore notes. If unspecified, return UNKNOWN. {question}"),
                    "question_date":"2025-01-01T11:00:00Z",
                    "answer":p.expected.as_deref().unwrap_or("UNKNOWN"),
                    "is_abstention":p.expected.is_none(),
                    "haystack_session_ids":ids, "haystack_dates":dates,
                    "haystack_sessions":sessions, "answer_session_ids":gold
                }));
            }
        }
    }
    rows
}
