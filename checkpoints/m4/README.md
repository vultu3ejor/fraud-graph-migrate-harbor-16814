# Checkpoint M4: 25k-Txn 0-Drift Shadow Diff, Gated Cutover & V1 Rollback

Applies `m4.patch` (complete V1->V2 migration solution matching `solution/reference.patch`) and verifies all M1..M4 invariants: 25,000-txn 0-drift shadow parity with `p95 < 60ms`, HTTP 409 drift gate -> HTTP 200 cutover, reversible V1 rollback, and DB-enforced append-only audit rows.
