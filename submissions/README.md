# GMES Verified Submissions

Every published result on a GMES board MUST be backed by a self-contained directory here:

```text
submissions/<cohort_id>/<track>/<slug>/
├── entry.json      # System metadata, extractor_tier, reproducible_command, prior_exposure_declared
├── receipt.json    # Must validate against schemas/run_receipt.schema.json
└── answers.json    # All N_assigned reader outputs with stop_reason, tokens, bytes, read_usd
```

Automated CI runs `python -m gmes validate --repo .`. For each submission it finds, it checks:

- `entry.json`, `receipt.json`, and `answers.json` exist and can be parsed
- the receipt fields explicitly checked by the validator are present and valid; dataset, manifest, runner, and adapter hashes are checked against the lowercase hexadecimal SHA-256 pattern
- `reader_profile_sha256` is checked against that pattern if supplied and non-null; the validator also accepts a missing key, although the receipt schema requires the key
- the entry's name, version, extractor tier, and reproducible command match the receipt, and the entry's `prior_exposure_declared` is a boolean
- each answer has a nonempty `case_id` and a recognized `disposition`; the answer count and the receipt's disposition total each equal `n_assigned`

CI does not validate every schema or answer field, re-run the system, recompute the hashes, or confirm scores. Reviewers must check those separately.
