-- Record the moment an agent widens the search space.
--
-- `condition_registry` already collects every condition key ever seen in a
-- domain, but it is a set, not a history: it says `warmup_steps` exists and
-- nothing else. Who introduced it, when, in which atom, and whether that
-- happened in the first hour or the tenth are all unrecoverable.
--
-- That erased history is the interesting one. Agents in this system do two
-- distinguishable things:
--
--   * **exploitation** — vary values along axes everyone is already using
--     (try learning_rate=0.003 now that 0.001 and 0.01 are known);
--   * **expansion** — introduce an axis nobody was varying at all
--     (nobody had considered warmup_steps; now it is part of the space).
--
-- Hyperparameter search assumes a fixed space and only measures the first.
-- A colony of agents is not confined to one: it can decide the space itself
-- was wrong. The ratio between the two, and how coordination shifts it, is the
-- question this system is actually positioned to ask — and it cannot be asked
-- retrospectively, because the evidence is thrown away at publish time.
--
-- One row per (scope, key): only the *first* introduction is an expansion.
-- Every later atom using that key is exploiting an axis that already exists.
CREATE TABLE IF NOT EXISTS space_expansions (
    id           BIGSERIAL PRIMARY KEY,
    domain       TEXT        NOT NULL,
    -- Scoping to the project as well as the domain matters for the ablation:
    -- each arm is a separate cell and must expand its own space from scratch,
    -- or the first cell to run would absorb every expansion and the rest would
    -- all measure zero.
    project_id   TEXT        NULL REFERENCES projects(project_id),
    key_name     TEXT        NOT NULL,
    value_type   TEXT        NOT NULL,
    -- The atom and agent that first used the key.
    atom_id      TEXT        NOT NULL REFERENCES atoms(atom_id),
    agent_id     TEXT        NOT NULL REFERENCES agents(agent_id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- NULL project_id means hub-wide, and NULLs do not collide in a unique index,
-- so a coalesced expression is needed for the constraint to bite on
-- unscoped atoms.
CREATE UNIQUE INDEX IF NOT EXISTS idx_space_expansions_unique
    ON space_expansions (domain, COALESCE(project_id, ''), key_name);

CREATE INDEX IF NOT EXISTS idx_space_expansions_project
    ON space_expansions (project_id, created_at);

-- Mark the atoms that did the expanding, so the expansion/exploitation ratio
-- is a single scan of `atoms` rather than a join against the event log for
-- every measurement.
ALTER TABLE atoms
    ADD COLUMN IF NOT EXISTS expanded_space BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_atoms_expanded_space
    ON atoms (project_id)
    WHERE expanded_space;
