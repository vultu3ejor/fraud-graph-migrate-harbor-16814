# Checkpoint M3: Crash-Resumable Dual-Write Backfill

Applies `m3.patch` (adding cursor-checkpointed chunked backfill in `graph_backfill.py` on top of M2) and verifies M1 + M2 + M3 invariants (crash at chunk 5, resume to COMPLETED, 16 parallel live scoring calls, 0 duplicate and 0 missing edges across range partitions) plus the M4 boundary.
