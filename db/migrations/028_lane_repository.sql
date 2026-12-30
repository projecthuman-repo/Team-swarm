-- PHC-fit round, integration: each repository that is served has engine lanes of its own
-- (make engine-lane ENGINE= REPO=), and `make status` says whose a lane is.
ALTER TABLE hosted_lanes ADD COLUMN IF NOT EXISTS repo text NOT NULL DEFAULT '';
