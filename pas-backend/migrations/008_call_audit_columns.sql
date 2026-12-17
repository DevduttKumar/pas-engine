-- 008_call_audit_columns.sql
-- Full call-attempt audit: the IVR now logs every call that reaches it, not
-- only completed broadcasts. Failed-auth and abandoned calls have no passkey
-- (so no officer name) — these columns carry the caller's number and, for
-- failures, why it failed (pin / zone / no_amp), so the row is still meaningful.
--
-- Additive and idempotent — safe to re-run (matches the update-appliance policy).

ALTER TABLE announcement_logs ADD COLUMN IF NOT EXISTS caller_number VARCHAR(50);
ALTER TABLE announcement_logs ADD COLUMN IF NOT EXISTS fail_reason   VARCHAR(50);
