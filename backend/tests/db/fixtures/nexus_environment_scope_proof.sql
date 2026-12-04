-- Test-only contract. Never install into an application database.
CREATE SCHEMA scope_proof;
CREATE TABLE scope_proof.environment (
  org uuid NOT NULL REFERENCES public.organizations(id),
  env text NOT NULL CHECK (env <> '' AND env = btrim(env)),
  PRIMARY KEY (org, env)
);
CREATE TABLE scope_proof.preference (
  org uuid NOT NULL,
  env text NOT NULL,
  consumer text NOT NULL,
  policy text NOT NULL,
  segment text NOT NULL,
  strategy text NOT NULL,
  version bigint NOT NULL DEFAULT 0,
  weight numeric NOT NULL DEFAULT 1 CHECK (weight BETWEEN 0.5 AND 2),
  FOREIGN KEY (org,env) REFERENCES scope_proof.environment,
  PRIMARY KEY (org,env,consumer,policy,segment,strategy)
);
CREATE TABLE scope_proof.history (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  org uuid NOT NULL,
  env text NOT NULL,
  consumer text NOT NULL,
  policy text NOT NULL,
  segment text NOT NULL,
  strategy text NOT NULL,
  version bigint NOT NULL,
  evidence text,
  polarity text CHECK (polarity IN ('positive','negative')),
  before_weight numeric NOT NULL,
  after_weight numeric NOT NULL,
  reverses uuid,
  PRIMARY KEY (org,env,id),
  UNIQUE (org,env,evidence),
  UNIQUE (org,env,reverses),
  UNIQUE (org,env,consumer,policy,segment,strategy,version),
  CHECK ((evidence IS NOT NULL AND polarity IS NOT NULL AND reverses IS NULL)
      OR (evidence IS NULL AND polarity IS NULL AND reverses IS NOT NULL)),
  FOREIGN KEY (org,env,consumer,policy,segment,strategy) REFERENCES scope_proof.preference,
  FOREIGN KEY (org,env,reverses) REFERENCES scope_proof.history(org,env,id)
);
ALTER TABLE scope_proof.preference ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope_proof.history ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope_proof.environment ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA scope_proof FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON SCHEMA scope_proof FROM PUBLIC, anon, authenticated;
GRANT USAGE ON SCHEMA scope_proof TO service_role;

CREATE FUNCTION scope_proof.valid_scope(o uuid, e text, c text, v text, s text, k text)
RETURNS boolean LANGUAGE sql STABLE SET search_path = '' AS $$
  SELECT o IS NOT NULL AND e IS NOT NULL AND e <> '' AND e = pg_catalog.btrim(e)
    AND c IS NOT NULL AND c <> '' AND c = pg_catalog.btrim(c)
    AND v IS NOT NULL AND v <> '' AND v = pg_catalog.btrim(v)
    AND s IS NOT NULL AND s <> '' AND s = pg_catalog.btrim(s)
    AND k IS NOT NULL AND k <> '' AND k = pg_catalog.btrim(k)
    AND EXISTS(SELECT 1 FROM scope_proof.environment WHERE org=o AND env=e)
$$;

CREATE FUNCTION scope_proof.apply_preference(o uuid, e text, c text, v text, s text, k text, ev text, p text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE prior scope_proof.history%ROWTYPE;
        cur scope_proof.preference%ROWTYPE;
        next_weight numeric;
        hid uuid;
BEGIN
  IF NOT scope_proof.valid_scope(o,e,c,v,s,k) OR ev IS NULL OR ev='' OR ev<>pg_catalog.btrim(ev)
      OR p IS NULL OR p NOT IN ('positive','negative') THEN
    RAISE EXCEPTION 'invalid exact scope or evidence';
  END IF;
  -- One lock for canonical evidence within an environment, even if a
  -- conflicting replay attempts to change strategy or segment.
  PERFORM pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended(pg_catalog.jsonb_build_array(o,e,ev)::text,0));
  SELECT * INTO prior FROM scope_proof.history WHERE org=o AND env=e AND evidence=ev;
  IF FOUND THEN
    IF prior.consumer<>c OR prior.policy<>v OR prior.segment<>s OR prior.strategy<>k OR prior.polarity<>p THEN
      RETURN pg_catalog.jsonb_build_object('status','conflict');
    END IF;
    RETURN pg_catalog.jsonb_build_object('status','duplicate','history_id',prior.id);
  END IF;
  INSERT INTO scope_proof.preference(org,env,consumer,policy,segment,strategy) VALUES(o,e,c,v,s,k) ON CONFLICT DO NOTHING;
  SELECT * INTO STRICT cur FROM scope_proof.preference WHERE org=o AND env=e AND consumer=c AND policy=v AND segment=s AND strategy=k FOR UPDATE;
  next_weight:=greatest(0.5,least(2,cur.weight+CASE WHEN p='positive' THEN 0.05 ELSE -0.05 END));
  INSERT INTO scope_proof.history(org,env,consumer,policy,segment,strategy,version,evidence,polarity,before_weight,after_weight)
    VALUES(o,e,c,v,s,k,cur.version+1,ev,p,cur.weight,next_weight) RETURNING id INTO hid;
  UPDATE scope_proof.preference SET weight=next_weight,version=cur.version+1
    WHERE org=o AND env=e AND consumer=c AND policy=v AND segment=s AND strategy=k;
  RETURN pg_catalog.jsonb_build_object('status','applied','history_id',hid);
END
$$;

CREATE FUNCTION scope_proof.read_preference(o uuid, e text, c text, v text, s text, k text)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = '' AS $$
BEGIN
  IF NOT scope_proof.valid_scope(o,e,c,v,s,k) THEN
    RAISE EXCEPTION 'invalid exact scope';
  END IF;
  RETURN (SELECT pg_catalog.jsonb_build_object('version',version,'weight',weight)
    FROM scope_proof.preference WHERE org=o AND env=e AND consumer=c AND policy=v AND segment=s AND strategy=k);
END
$$;

CREATE FUNCTION scope_proof.rollback_preference(o uuid, e text, c text, v text, s text, k text, hid uuid, expected bigint)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE prior scope_proof.history%ROWTYPE;
        cur scope_proof.preference%ROWTYPE;
BEGIN
  IF NOT scope_proof.valid_scope(o,e,c,v,s,k) OR hid IS NULL OR expected IS NULL OR expected<1 THEN
    RAISE EXCEPTION 'invalid exact scope or rollback';
  END IF;
  SELECT * INTO prior FROM scope_proof.history
    WHERE org=o AND env=e AND consumer=c AND policy=v AND segment=s AND strategy=k AND id=hid AND evidence IS NOT NULL;
  IF NOT FOUND THEN RETURN 'not_found'; END IF;
  SELECT * INTO STRICT cur FROM scope_proof.preference
    WHERE org=o AND env=e AND consumer=c AND policy=v AND segment=s AND strategy=k FOR UPDATE;
  IF EXISTS (SELECT 1 FROM scope_proof.history WHERE org=o AND env=e AND reverses=hid) THEN
    RETURN 'duplicate';
  END IF;
  IF cur.version<>expected OR prior.version<>cur.version THEN RETURN 'version_conflict'; END IF;
  INSERT INTO scope_proof.history(org,env,consumer,policy,segment,strategy,version,before_weight,after_weight,reverses)
    VALUES(o,e,c,v,s,k,cur.version+1,cur.weight,prior.before_weight,hid);
  UPDATE scope_proof.preference SET weight=prior.before_weight,version=cur.version+1
    WHERE org=o AND env=e AND consumer=c AND policy=v AND segment=s AND strategy=k;
  RETURN 'rolled_back';
END
$$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA scope_proof FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION scope_proof.apply_preference(uuid,text,text,text,text,text,text,text),
  scope_proof.read_preference(uuid,text,text,text,text,text),
  scope_proof.rollback_preference(uuid,text,text,text,text,text,uuid,bigint) TO service_role;
