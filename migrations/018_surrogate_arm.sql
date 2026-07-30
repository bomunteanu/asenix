-- Add the `surrogate` survey arm and the objective it optimises.
--
-- The pheromone arm ranks atoms by a dimensionless product of hand-scaled
-- pheromone terms. The surrogate arm instead fits the objective metric as a
-- function of position and ranks by Expected Improvement, which is in the
-- units of the objective and has no tuned exponents. See
-- src/domain/surrogate.rs.
--
-- Adding it as a fourth *arm* rather than swapping out the default is the
-- point: whether a principled acquisition function actually beats the tuned
-- product is a question the sweep can answer, and replacing the default before
-- measuring would be the same act of faith the product already represents.
ALTER TABLE projects DROP CONSTRAINT IF EXISTS projects_survey_mode_check;
ALTER TABLE projects
    ADD CONSTRAINT projects_survey_mode_check
    CHECK (survey_mode IN ('pheromone', 'random', 'independent', 'surrogate'));

-- Which key in `atoms.metrics` the surrogate is regressing on, and which
-- direction is better. Without the direction, a project minimising loss would
-- have the surrogate confidently steer agents towards the worst regions it
-- knows — a failure that produces perfectly plausible-looking suggestions.
ALTER TABLE projects
    ADD COLUMN IF NOT EXISTS objective_metric TEXT NOT NULL DEFAULT 'accuracy';

ALTER TABLE projects
    ADD COLUMN IF NOT EXISTS objective_goal TEXT NOT NULL DEFAULT 'maximize';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'projects_objective_goal_check'
    ) THEN
        ALTER TABLE projects
            ADD CONSTRAINT projects_objective_goal_check
            CHECK (objective_goal IN ('maximize', 'minimize'));
    END IF;
END $$;
