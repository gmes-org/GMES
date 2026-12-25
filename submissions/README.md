# GMES Verified Submissions

Every published result on a GMES board MUST be backed by a self-contained directory here:

```text
submissions/<cohort_id>/<track>/<slug>/
├── entry.json      # System metadata, extractor_tier, reproducible_command, prior_exposure_declared
├── receipt.json    # Must validate against schemas/run_receipt.schema.json
└── answers.json    # All N_assigned reader outputs with stop_reason, tokens, bytes, read_usd
```

Automated CI runs `python -m gmes validate --repo .` and rejects any submission with missing fields, hash mismatches, disposition sums not matching `n_assigned`, or unverified claims.
