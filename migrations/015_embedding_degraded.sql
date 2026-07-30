-- Record, per atom, whether its embedding's semantic half is a real embedding
-- or the statement-hash fallback.
--
-- HybridEncoder substitutes a deterministic hash of the statement whenever the
-- semantic endpoint is missing or failing. The resulting vector has the right
-- dimension and normalises correctly, so once written it is indistinguishable
-- from a real one — but it carries no semantic signal, which makes every cosine
-- distance involving it noise. Without this column a corpus that was embedded
-- during an outage can never be told apart from a clean one, and the only way
-- to recover is to re-embed everything.
--
-- With it: radius calibration measures over clean atoms only, and a poisoned
-- corpus can be repaired with
--
--   UPDATE atoms SET embedding_status = 'pending' WHERE embedding_degraded;
--
-- Existing rows default to FALSE. That is a deliberate optimistic default for
-- history we cannot reconstruct — atoms embedded before this migration are
-- unknown, not known-good. Operators who suspect an earlier outage should
-- re-embed rather than trust the back-fill.
ALTER TABLE atoms
    ADD COLUMN IF NOT EXISTS embedding_degraded BOOLEAN NOT NULL DEFAULT FALSE;

-- Calibration and neighbourhood queries filter on this alongside the existing
-- embedding_status/retracted/archived predicates, so it belongs in the same
-- partial index shape. Only degraded rows are indexed: they are expected to be
-- rare, and this keeps the clean-corpus scans off the index entirely.
CREATE INDEX IF NOT EXISTS idx_atoms_embedding_degraded
    ON atoms (embedding_degraded)
    WHERE embedding_degraded;
