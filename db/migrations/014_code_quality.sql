-- Code-quality round (Q0–Q16): what a task's change was, and how it was
-- judged. Idempotent; mirrored in db/schema.sql.

-- Q3: the size of the change against its base commit (a run that changes
-- nothing is red and never pushed).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS changed_files int;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS changed_lines int;

-- Q4: the pull request the pushed branch became (PR_OPENED carries it too).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS pr_number int;

-- Q5: the types stage of a repository's checks profile (.swarm/checks.toml).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS gate_types_ms int;

-- Q6: protected files (existing tests, the checks profile, CI) a task's runs
-- changed and the sandbox restored from the base before the gate.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS protected_restored int NOT NULL DEFAULT 0;
