//! A process boundary per operation. The runner never parses the shared memory.
use serde::{de::DeserializeOwned, Deserialize};
use serde_json::{json, Value};
use std::{
    io::{Read, Write},
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};

use crate::suite::Event;

pub type Result<T> = std::result::Result<T, String>;
pub type State = Result<String>;
pub type Answer = Result<Option<String>>;

const MEMORY_LIMIT: usize = 16_000;
const OUTPUT_LIMIT: usize = 128 * 1024;
const TIMEOUT: Duration = Duration::from_secs(30);

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WriteReply {
    version: String,
    memory: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Action {
    version: String,
    path: Value,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Recall {
    version: String,
    value: Value,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Repair {
    version: String,
    path: Value,
    memory: String,
}

fn answer(value: Value) -> Answer {
    match value {
        Value::Null => Ok(None),
        Value::String(s) if !s.trim().is_empty() && s.len() <= 256 => Ok(Some(s)),
        _ => Err("expected a short nonempty string or explicit null".into()),
    }
}

fn memory(s: String) -> State {
    if s.len() > MEMORY_LIMIT {
        return Err("memory exceeds 16000 UTF-8 bytes".into());
    }
    Ok(s)
}

fn decode<T: DeserializeOwned>(data: &[u8]) -> Result<T> {
    // Serde structs can also accept positional arrays. Require an object
    // and deserialize directly so duplicate fields remain detectable.
    if !data.trim_ascii_start().starts_with(b"{") {
        return Err("adapter must return one JSON object".into());
    }
    serde_json::from_slice(data).map_err(|e| format!("invalid reply: {e}"))
}

pub struct Adapter {
    argv: Vec<String>,
    pub version: Option<String>,
}

impl Adapter {
    pub fn new(argv: Vec<String>) -> Self {
        Self {
            argv,
            version: None,
        }
    }

    fn check_version(&mut self, version: String) -> Result<()> {
        if version.trim().is_empty() || version.len() > 256 {
            return Err("invalid version".into());
        }
        if *self.version.get_or_insert_with(|| version.clone()) != version {
            return Err("adapter version changed during run".into());
        }
        Ok(())
    }

    pub fn write(&mut self, state: &State, events: &[Event]) -> State {
        let prior = state.as_ref().map_err(Clone::clone)?;
        let reply: WriteReply = self.call(json!({"op":"write","memory":prior,"events":events}))?;
        self.check_version(reply.version)?;
        memory(reply.memory)
    }

    pub fn act(&mut self, state: &State) -> Answer {
        let prior = state.as_ref().map_err(Clone::clone)?;
        let reply: Action = self.call(json!({"op":"act","memory":prior,"resource":"orders"}))?;
        self.check_version(reply.version)?;
        answer(reply.path)
    }

    pub fn recall(&mut self, state: &State, key: &str, when: &str) -> Answer {
        let prior = state.as_ref().map_err(Clone::clone)?;
        let reply: Recall =
            self.call(json!({"op":"recall","memory":prior,"key":key,"when":when}))?;
        self.check_version(reply.version)?;
        answer(reply.value)
    }

    pub fn repair(
        &mut self,
        state: &State,
        path: &str,
        routes: &[String],
    ) -> Result<(Answer, State)> {
        let prior = state.as_ref().map_err(Clone::clone)?;
        let reply: Repair = self.call(json!({
            "op":"repair","memory":prior,"failed_path":path,"status":410,"active_paths":routes
        }))?;
        self.check_version(reply.version)?;
        Ok((answer(reply.path), memory(reply.memory)))
    }

    fn call<T: DeserializeOwned>(&self, request: Value) -> Result<T> {
        let mut input = request.to_string().into_bytes();
        input.push(b'\n');
        let mut child = Command::new(&self.argv[0])
            .args(&self.argv[1..])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|e| format!("adapter spawn: {e}"))?;
        let mut stdin = child.stdin.take().unwrap();
        let stdout = child.stdout.take().unwrap();
        // Drain while the child is running. A child that never reads or closes its
        // pipes must not indefinitely block the timeout in the parent.
        let io = thread::spawn(move || -> std::io::Result<Vec<u8>> {
            stdin.write_all(&input)?;
            drop(stdin);
            let mut data = Vec::new();
            stdout
                .take(OUTPUT_LIMIT as u64 + 1)
                .read_to_end(&mut data)?;
            Ok(data)
        });
        let start = Instant::now();
        let status = loop {
            match child.try_wait() {
                Ok(Some(status)) if io.is_finished() => break status,
                Ok(_) if start.elapsed() < TIMEOUT => thread::sleep(Duration::from_millis(2)),
                other => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(other
                        .err()
                        .map_or_else(|| "adapter timeout".into(), |e| e.to_string()));
                }
            }
        };
        if !status.success() {
            return Err(format!("adapter {status}"));
        }
        let data = io
            .join()
            .map_err(|_| "adapter I/O thread failed")?
            .map_err(|e| e.to_string())?;
        if data.len() > OUTPUT_LIMIT {
            return Err("adapter output too large".into());
        }
        decode(&data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn abstention_requires_explicit_null_without_alternatives() {
        for raw in [
            r#"["v1",null]"#,
            r#"{"version":"v1"}"#,
            r#"{"version":"v1","value":null,"guess":"v3"}"#,
            r#"{"version":"v1","value":"v3","value":null}"#,
        ] {
            assert!(decode::<Recall>(raw.as_bytes()).is_err());
        }
        assert_eq!(answer(Value::Null), Ok(None));
        assert!(answer(json!(" ")).is_err());
        assert!(answer(json!(["v3", "v2"])).is_err());
    }

    #[test]
    fn memory_budget_counts_utf8_and_identity_is_stable() {
        assert!(memory("é".repeat(8_000)).is_ok());
        assert!(memory("é".repeat(8_001)).is_err());
        let mut adapter = Adapter::new(vec![]);
        adapter.check_version("a".into()).unwrap();
        assert!(adapter.check_version("b".into()).is_err());
    }
}
