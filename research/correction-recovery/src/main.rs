mod adapter;
mod experiment;
mod suite;

use std::{env, io, process::ExitCode};

fn main() -> ExitCode {
    let args: Vec<_> = env::args().skip(1).collect();
    let (output, has_errors) = match args.as_slice() {
        [op] if op == "snapshots" => (serde_json::Value::Array(suite::snapshots()), false),
        [op, cmd @ ..] if op == "run" && !cmd.is_empty() => {
            experiment::run(&mut adapter::Adapter::new(cmd.to_vec()))
        }
        _ => {
            eprintln!("usage: correction-pilot snapshots | run ADAPTER [ARG ...]");
            return ExitCode::from(2);
        }
    };
    if let Err(e) = serde_json::to_writer_pretty(io::stdout().lock(), &output) {
        eprintln!("report write failed: {e}");
        return ExitCode::FAILURE;
    }
    println!();
    if has_errors {
        ExitCode::FAILURE
    } else {
        ExitCode::SUCCESS
    }
}
