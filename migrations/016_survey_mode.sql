-- Make `survey` swappable per project, so the coordination mechanism can be
-- ablated instead of assumed.
--
-- The central claim of this system is that pheromone-ranked survey suggestions
-- make a colony of agents find better results per unit of spend than the same
-- agents working without them. Nothing in the hub could test that: survey had
-- exactly one implementation, so every run was the treatment arm and there was
-- no control to compare it against.
--
-- Putting the mode on the *project* rather than in the survey call is
-- deliberate. The arm is a property of the environment the agents live in, not
-- a parameter they pass — so an agent cannot select its own arm, forget to
-- pass it, or drift between arms mid-run. One project is one experimental cell.
--
--   pheromone   — the full mechanism: attraction x novelty x disagreement,
--                 repulsion- and claim-damped, temperature-sampled.
--   random      — suggestions are a uniform random sample of the project's
--                 atoms. Agents still see each other's work; the stigmergic
--                 ranking is what is removed.
--   independent — survey returns nothing. Agents never see each other's atoms
--                 through discovery at all.
ALTER TABLE projects
    ADD COLUMN IF NOT EXISTS survey_mode TEXT NOT NULL DEFAULT 'pheromone';

-- A typo in an arm name would otherwise silently fall through to the default
-- and quietly turn a control cell into another treatment cell — a failure that
-- would only be visible as a suspiciously small effect size.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'projects_survey_mode_check'
    ) THEN
        ALTER TABLE projects
            ADD CONSTRAINT projects_survey_mode_check
            CHECK (survey_mode IN ('pheromone', 'random', 'independent'));
    END IF;
END $$;
