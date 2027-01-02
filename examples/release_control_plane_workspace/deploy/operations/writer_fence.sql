-- Install once, offline, as the dedicated non-login application table owner.
-- Provision plane_writer and plane_observer as separate NOLOGIN groups first.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL lock_timeout = '2s';
CREATE SCHEMA plane_guard;
REVOKE ALL ON SCHEMA plane_guard FROM PUBLIC;

-- Never recycle a login, even when returning to the same physical host.
CREATE TABLE plane_guard.appointments (
    epoch bigint PRIMARY KEY CHECK (epoch > 0),
    writer name UNIQUE NOT NULL,
    observer name UNIQUE NOT NULL,
    CHECK (writer <> observer)
);
CREATE TABLE plane_guard.authority (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    epoch bigint REFERENCES plane_guard.appointments,
    started timestamptz,
    renewed timestamptz,
    expires timestamptz,
    lifetime interval,
    pulse bigint NOT NULL DEFAULT 0
);
INSERT INTO plane_guard.authority DEFAULT VALUES;

-- Only the operator (owner) can nominate a candidate. It starts disarmed.
CREATE FUNCTION plane_guard.nominate(previous bigint, candidate regrole, witness regrole,
                                     seconds integer DEFAULT 45) RETURNS bigint
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    prior plane_guard.authority;
    stamp timestamptz;
BEGIN
    SELECT * INTO STRICT prior FROM plane_guard.authority FOR UPDATE;
    stamp := clock_timestamp();
    IF previous IS DISTINCT FROM coalesce(prior.epoch, 0)
       OR (prior.started = pg_postmaster_start_time() AND stamp < prior.expires) THEN
        RAISE EXCEPTION 'epoch mismatch or appointment still live';
    END IF;
    IF seconds IS NULL OR seconds NOT BETWEEN 6 AND 120
       OR (SELECT count(*) FROM pg_roles WHERE oid IN (candidate, witness)
           AND rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
           AND pg_has_role(oid, 'plane_writer', 'USAGE') = (oid = candidate)
           AND pg_has_role(oid, 'plane_observer', 'USAGE') = (oid = witness)) <> 2 THEN
        RAISE EXCEPTION 'invalid writer, observer or lease duration';
    END IF;
    INSERT INTO plane_guard.appointments
        SELECT previous + 1, w.rolname, o.rolname FROM pg_roles w, pg_roles o
        WHERE w.oid = candidate AND o.oid = witness;
    UPDATE plane_guard.authority
       SET epoch = previous + 1, started = pg_postmaster_start_time(),
           renewed = stamp, pulse = 0, lifetime = make_interval(secs => seconds),
           expires = stamp + make_interval(secs => seconds);
    RETURN previous + 1;
END
$$;

-- One advancing manager observation per extension. No grace or revival.
CREATE FUNCTION plane_guard.renew(term bigint, observed bigint) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    prior plane_guard.authority;
    until_time timestamptz;
BEGIN
    SELECT a.* INTO STRICT prior FROM plane_guard.authority a
        JOIN plane_guard.appointments p USING (epoch)
        WHERE a.epoch = term AND p.observer = session_user FOR UPDATE OF a;
    until_time := statement_timestamp() + prior.lifetime;
    IF prior.started <> pg_postmaster_start_time() OR statement_timestamp() < prior.renewed
       OR clock_timestamp() >= least(prior.expires, until_time)
       OR observed IS NULL OR observed <= 0 OR observed < prior.pulse THEN
        RAISE EXCEPTION 'expired appointment or stale watchdog observation';
    END IF;
    IF NOT plane_guard.guards_intact() THEN
        RAISE EXCEPTION 'incomplete writer fence';
    END IF;
    IF observed = prior.pulse THEN
        RETURN 'unchanged';
    END IF;
    UPDATE plane_guard.authority SET renewed = statement_timestamp(),
        expires = until_time, pulse = observed;
    RETURN 'renewed';
END
$$;

CREATE FUNCTION plane_guard.attach(term bigint) RETURNS boolean
LANGUAGE plpgsql AS $$
BEGIN
    IF term IS NULL OR term <= 0 OR NOT pg_has_role(session_user,'plane_writer','USAGE')
       OR pg_has_role(session_user,'plane_observer','USAGE') THEN
        RAISE EXCEPTION 'invalid writer session';
    END IF;
    PERFORM set_config('nebula.writer_epoch', term::text, false);
    PERFORM set_config('search_path', 'pg_catalog, public, pg_temp', false);
    RETURN plane_guard.ready();
END
$$;

-- Hold the shared row lock through commit. A handover or renewal cannot
-- overtake an admitted write, including one already in flight at expiry.
CREATE FUNCTION plane_guard.before_write() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM 1 FROM plane_guard.authority FOR SHARE;
    IF NOT FOUND OR NOT plane_guard.ready() THEN
        RAISE EXCEPTION 'writer inactive' USING ERRCODE = '42501';
    END IF;
    RETURN NULL;
END
$$;

-- Keep the permission and trigger coverage tied to the installed schema.
CREATE FUNCTION plane_guard.relations() RETURNS SETOF regclass
LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
    SELECT unnest(ARRAY[
        'public.release_states', 'public.approval_decisions', 'public.apply_runs',
        'public.audit_events', 'public.config_entries', 'public.config_revisions',
        'public.release_revisions', 'public.workflow_definitions', 'public.workflow_runs',
        'public.workflow_stage_runs', 'public.workflow_event_receipts',
        'public.schedule_definitions', 'public.broker_outbox_messages',
        'public.workflow_stage_result_payloads'
    ]::regclass[])
$$;
DO $$
DECLARE
    relation regclass;
    sequence_name regclass;
BEGIN
    FOR relation IN SELECT plane_guard.relations() LOOP
        EXECUTE format('CREATE TRIGGER require_writer BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON %s
                        FOR EACH STATEMENT EXECUTE FUNCTION plane_guard.before_write()', relation);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %s TO plane_writer', relation);
        FOR sequence_name IN
            SELECT pg_get_serial_sequence(relation::text, attname)::regclass
            FROM pg_attribute WHERE attrelid = relation AND attnum > 0 AND NOT attisdropped
        LOOP
            IF sequence_name IS NOT NULL THEN
                EXECUTE format('GRANT USAGE ON SEQUENCE %s TO plane_writer', sequence_name);
            END IF;
        END LOOP;
    END LOOP;
END
$$;

CREATE FUNCTION plane_guard.guards_intact() RETURNS boolean
LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
    SELECT NOT EXISTS (
        SELECT FROM plane_guard.relations() AS r(id) WHERE NOT EXISTS (
            SELECT FROM pg_trigger WHERE tgrelid = r.id AND tgname = 'require_writer'
              AND tgenabled IN ('O','A') AND tgfoid = 'plane_guard.before_write()'::regprocedure
              -- BEFORE (2) + INSERT (4) + DELETE (8) + UPDATE (16) + TRUNCATE (32).
              AND tgtype = 62 AND tgqual IS NULL AND tgattr = ''::int2vector
        )
    )
$$;

CREATE FUNCTION plane_guard.ready() RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT plane_guard.guards_intact() AND EXISTS (
        SELECT 1 FROM plane_guard.authority a JOIN plane_guard.appointments p USING (epoch)
        WHERE p.writer = session_user AND a.pulse > 0
          AND a.epoch::text = current_setting('nebula.writer_epoch', true)
          AND a.started = pg_postmaster_start_time()
          AND a.renewed <= clock_timestamp() AND clock_timestamp() < a.expires
    )
$$;

CREATE FUNCTION plane_guard.check_installation() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT plane_guard.guards_intact() OR EXISTS (
        SELECT FROM public.config_entries s WHERE NOT EXISTS (
            SELECT FROM public.config_revisions r WHERE r.action = 'put'
              AND (r.app, r.channel, r.key, r.revision_id, r.description, r.kind, r.string_value,
                   r.bool_value, r.int_value, r.updated_by, r.updated_unix_ms) =
                  (s.app, s.channel, s.key, s.revision_id, s.description, s.kind, s.string_value,
                   s.bool_value, s.int_value, s.updated_by, s.updated_unix_ms)
        )
    ) OR EXISTS (
        SELECT FROM public.release_states s WHERE NOT EXISTS (
            SELECT FROM public.release_revisions r
            WHERE (r.app, r.channel, r.revision_id, r.version, r.config_revision, r.description,
                   r.updated_by, r.updated_unix_ms) =
                  (s.app, s.channel, s.revision_id, s.version, s.config_revision, s.description,
                   s.updated_by, s.updated_unix_ms)
        )
    ) THEN
        RAISE EXCEPTION 'incomplete writer fence or missing release history';
    END IF;
END
$$;
SELECT plane_guard.check_installation();
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA plane_guard FROM PUBLIC;
GRANT USAGE ON SCHEMA plane_guard TO plane_writer, plane_observer;
GRANT USAGE ON SCHEMA public TO plane_writer;
GRANT SELECT ON public.__nebula_schema_migrations TO plane_writer;
GRANT EXECUTE ON FUNCTION plane_guard.attach(bigint), plane_guard.ready(),
    plane_guard.check_installation() TO plane_writer;
GRANT EXECUTE ON FUNCTION plane_guard.renew(bigint,bigint) TO plane_observer;
COMMIT;
