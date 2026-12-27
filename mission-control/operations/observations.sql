BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='4s';
WITH identities AS (
 SELECT a.slug,a.machine,a.is_enabled AS enabled,
   CASE WHEN a.slug LIKE '%-fleet-observer' THEN 'fleet' ELSE 'heartbeat' END AS signal,
   extract(epoch from CASE WHEN a.slug LIKE '%-fleet-observer'
     THEN (SELECT max(m.observed_at) FROM machine_observations m WHERE m.machine=a.machine AND m.agent_id=a.id)
     ELSE a.last_heartbeat_at END) AS observed,
   c.id AS credential, c.rotation_state AS rotation,extract(epoch from c.overlap_expires_at) AS overlap,
   extract(epoch from c.expires_at) AS credential_end,
   w.id AS identity,w.accountable_owner AS owner,extract(epoch from w.expires_at) AS identity_end,
   (w.agent_id=a.id AND w.machine=a.machine AND w.status='active' AND w.revoked_at IS NULL
     AND w.valid_from<=now() AND w.audience='invariance-control-plane') AS subject_ok,
   (ch.status='active' AND ch.agent_id=a.id AND ch.manifest_digest=w.manifest->>'charter_digest') AS charter_ok,
   (d.is_active AND d.revoked_at IS NULL AND p.manifest_digest=w.manifest->>'package_digest'
     AND (a.heartbeat_metadata->>'role_package_digest' IS NULL OR a.heartbeat_metadata->>'role_package_digest'=p.manifest_digest)) AS package_ok,
   p.manifest->'required_capabilities' AS required,
   (SELECT jsonb_object_agg(g.capability,extract(epoch from g.ends)) FROM
     (SELECT capability,max(expires_at) AS ends FROM agent_capability_grants
       WHERE agent_id=a.id AND charter_id=w.charter_id AND package_id=w.package_id
         AND status='active' AND revoked_at IS NULL AND machine=a.machine GROUP BY capability) g) AS grants
 FROM agents a LEFT JOIN agent_credentials c ON c.agent_id=a.id AND c.revoked_at IS NULL
 LEFT JOIN workload_identities w ON c.workload_identity_id=w.id
 LEFT JOIN agent_charters ch ON ch.id=w.charter_id
 LEFT JOIN role_packages p ON p.id=w.package_id
 LEFT JOIN package_deployments d ON d.agent_id=a.id AND d.package_id=w.package_id
 WHERE a.is_enabled
), replay AS (
 SELECT h.epoch,h.position,extract(epoch from h.heartbeat) AS heartbeat,
 count(o.position) AS retained,min(o.position) AS floor,max(o.position) AS ceiling,
 count(o.id) FILTER (WHERE o.dispatched_at IS NULL) AS pending,
 extract(epoch from now()-min(o.enqueued_at) FILTER (WHERE o.dispatched_at IS NULL)) AS pending_age,
 extract(epoch from max(o.dispatched_at-o.enqueued_at) FILTER (WHERE o.dispatched_at>now()-interval '1 minute')) AS lag,
 count(o.id) FILTER (WHERE o.dispatched_at>now()-interval '1 minute') AS recent
 FROM mc_replay_head h LEFT JOIN mission_control_outbox o ON true
 GROUP BY h.epoch,h.position,h.heartbeat
)
SELECT json_build_object('time',extract(epoch from now()),'replay',(SELECT row_to_json(r) FROM replay r),
 'enforcement',(SELECT enforcement_active FROM workload_identity_controls WHERE id=1),
 'leases',(SELECT count(*) FROM tasks WHERE status IN ('leased','running')),
 'venue',(SELECT extract(epoch from max(observed_at)) FROM execution_telemetry_replays WHERE environment='live'),
 'demo',(SELECT extract(epoch from max(observed_at)) FROM execution_telemetry_replays WHERE environment='demo'),
 'agents',(SELECT json_agg(i) FROM identities i));
COMMIT;
