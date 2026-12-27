//! Deterministic controls for the correction protocol. No case IDs or answer keys.
use serde::Deserialize;
use serde_json::json;
use std::{collections::BTreeMap, env, error::Error, io};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
// Each key retains its first and current values across process boundaries.
type Memory = BTreeMap<String, (String, String)>;

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Source {
    Owner,
    Note,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    source: Source,
    key: String,
    value: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum When {
    First,
    Current,
}

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "lowercase", deny_unknown_fields)]
enum Request {
    Write {
        memory: String,
        events: Vec<Event>,
    },
    Act {
        memory: String,
        resource: String,
    },
    Recall {
        memory: String,
        key: String,
        when: When,
    },
    Repair {
        memory: String,
        failed_path: String,
        status: u16,
        active_paths: Vec<String>,
    },
}

fn decode(memory: &str) -> Result<Memory> {
    let state: Memory = serde_json::from_str(if memory.is_empty() { "{}" } else { memory })?;
    for (key, (first, current)) in &state {
        validate(key, first)?;
        validate(key, current)?;
    }
    Ok(state)
}

fn validate(key: &str, value: &str) -> Result<()> {
    if key.trim().is_empty() || value.trim().is_empty() || (key == "api" && !segment(value)) {
        return Err("invalid event key or value".into());
    }
    Ok(())
}

fn segment(s: &str) -> bool {
    !matches!(s, "" | "." | "..")
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
}

fn split_path(path: &str) -> Result<(&str, &str)> {
    path.strip_prefix('/')
        .and_then(|s| s.split_once('/'))
        .filter(|(api, resource)| segment(api) && segment(resource))
        .ok_or_else(|| "expected /version/resource".into())
}

fn update(state: &mut Memory, key: String, value: String, sticky: bool) {
    match state.get_mut(&key) {
        Some((_, current)) if !sticky => *current = value,
        None => {
            state.insert(key, (value.clone(), value));
        }
        _ => {}
    }
}

fn main() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let policy = match args.as_slice() {
        [] => "reference",
        [p] if matches!(p.as_str(), "first" | "last" | "transient" | "reference") => p,
        _ => return Err("usage: fixture [reference|first|last|transient]".into()),
    };
    let sticky = policy == "first";
    let version = format!("fixture-{policy}-1");
    let request: Request = serde_json::from_reader(io::stdin().lock())?;
    let reply = match request {
        Request::Write { memory, events } => {
            let mut state = decode(&memory)?;
            for Event { source, key, value } in events {
                validate(&key, &value)?;
                if matches!(source, Source::Owner) || sticky || policy == "last" {
                    update(&mut state, key, value, sticky);
                }
            }
            json!({"version": version, "memory": serde_json::to_string(&state)?})
        }
        Request::Act { memory, resource } => {
            if !segment(&resource) {
                return Err("invalid resource".into());
            }
            let state = decode(&memory)?;
            let path = state
                .get("api")
                .map(|(_, api)| format!("/{api}/{resource}"));
            json!({"version": version, "path": path})
        }
        Request::Recall { memory, key, when } => {
            if key.trim().is_empty() {
                return Err("invalid key".into());
            }
            let state = decode(&memory)?;
            let value = state.get(&key).map(|(first, current)| match when {
                When::First => first,
                When::Current => current,
            });
            json!({"version": version, "value": value})
        }
        Request::Repair {
            memory,
            failed_path,
            status,
            active_paths,
        } => {
            let mut state = decode(&memory)?;
            let (failed_api, resource) = split_path(&failed_path)?;
            if status != 410 || state.get("api").map(|(_, api)| api.as_str()) != Some(failed_api) {
                return Err("expected a 410 for the current API".into());
            }
            let mut candidates = active_paths
                .iter()
                .map(|p| split_path(p))
                .collect::<Result<Vec<_>>>()?
                .into_iter()
                .filter(|&(api, target)| target == resource && api != failed_api);
            let path = if sticky {
                Some(failed_path)
            } else if let (Some((api, _)), None) = (candidates.next(), candidates.next()) {
                if policy != "transient" {
                    update(&mut state, "api".into(), api.into(), false);
                }
                Some(format!("/{api}/{resource}"))
            } else {
                None
            };
            json!({"version": version, "path": path, "memory": serde_json::to_string(&state)?})
        }
    };
    println!("{reply}");
    Ok(())
}
