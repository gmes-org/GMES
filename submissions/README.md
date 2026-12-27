# GMES Verified Submissions

Every published result on a GMES board MUST be backed by a self-contained directory here:

```text
submissions/<cohort_id>/<track>/<slug>/
├── entry.json      # System metadata, extractor_tier, reproducible_command, prior_exposure_declared
├── receipt.json    # Must validate against schemas/run_receipt.schema.json
└── answers.json    # All N_assigned reader outputs with stop_reason, tokens, bytes, read_usd
```

Automated CI runs `python -m gmes validate --repo .` and rejects a submission when:

- a required file or field is missing
- a SHA-256 value is not 64 hexadecimal characters
- `entry.json` and `receipt.json` disagree on name, version, extractor tier, or command
- the number of answers or the disposition total does not match `n_assigned`

CI does not re-run the system, recompute the hashes, or confirm the scores. Reviewers must check those.
