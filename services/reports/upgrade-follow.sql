-- Apply once to the original reference schema as migration owner, while paused.
BEGIN;
ALTER TABLE coordination.binding
    ADD COLUMN automatic boolean NOT NULL DEFAULT false CHECK (NOT automatic OR cadence IS NOT NULL);
ALTER TABLE coordination.task DROP CONSTRAINT task_action_check;
ALTER TABLE coordination.task ADD CONSTRAINT task_action_check CHECK (action IN ('verify','reconcile','follow'));
ALTER TABLE coordination.task ADD COLUMN progress jsonb;
GRANT UPDATE(progress) ON coordination.task TO report_control;
COMMIT;
