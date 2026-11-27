-- Add the `leaderboard` survey arm.
--
-- The greedy baseline for the stage-0 simulation: survey returns the `limit`
-- best atoms by the project's objective (objective_metric, oriented by
-- objective_goal), with no pheromone input, no seen-penalty and no claim
-- damping. Comparing it against `pheromone` asks whether the stigmergic
-- ranking beats simply showing everyone the current best results.
ALTER TABLE projects DROP CONSTRAINT IF EXISTS projects_survey_mode_check;
ALTER TABLE projects
    ADD CONSTRAINT projects_survey_mode_check
    CHECK (survey_mode IN ('pheromone', 'random', 'independent', 'surrogate', 'leaderboard'));
