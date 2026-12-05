-- RPCs do agente com JWT (backend local sem service_role).
-- Espelho do que foi aplicado no projeto remoto; ver também 20261205020000_agente_creditos_hitl.sql.

create or replace function public.agent_saldo_creditos()
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_saldo integer;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if v_conta is null then return 0; end if;
  select coalesce(sum(b.credits_remaining), 0)::integer into v_saldo
  from public.tenant_credit_buckets b
  where b.tenant_id = v_conta
    and b.deleted_at is null
    and b.credits_remaining > 0
    and b.expires_at > now();
  return v_saldo;
end;
$$;

create or replace function public.agent_debitar_creditos(
  p_credits integer,
  p_session_id text default null,
  p_agent_domain text default 'vendas',
  p_model_code text default null,
  p_input_tokens integer default 0,
  p_output_tokens integer default 0,
  p_margin numeric default 1.5
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_need integer := greatest(coalesce(p_credits, 1), 1);
  v_left integer;
  r record;
  v_use integer;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if v_conta is null then raise exception 'sem conta'; end if;
  v_left := v_need;
  for r in
    select id, credits_remaining
    from public.tenant_credit_buckets
    where tenant_id = v_conta
      and deleted_at is null
      and credits_remaining > 0
      and expires_at > now()
    order by expires_at asc
    for update
  loop
    exit when v_left <= 0;
    v_use := least(r.credits_remaining, v_left);
    update public.tenant_credit_buckets
      set credits_remaining = credits_remaining - v_use
      where id = r.id;
    v_left := v_left - v_use;
  end loop;
  if v_left > 0 then
    raise exception 'créditos insuficientes';
  end if;
  insert into public.ai_usage_ledger(
    tenant_id, user_id, session_id, agent_domain, model_code,
    input_tokens, output_tokens, credits_charged, margin_factor
  ) values (
    v_conta, v_uid, p_session_id, p_agent_domain, p_model_code,
    coalesce(p_input_tokens,0), coalesce(p_output_tokens,0), v_need, p_margin
  );
  return jsonb_build_object('credits_charged', v_need, 'tenant_id', v_conta);
end;
$$;

create or replace function public.agent_criar_pending_action(
  p_domain text,
  p_tool_name text,
  p_summary text,
  p_payload jsonb,
  p_session_id text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_id uuid := gen_random_uuid();
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if v_conta is null then raise exception 'sem conta'; end if;
  insert into public.agent_pending_actions(
    id, tenant_id, requested_by_user_id, agent_domain, tool_name,
    action_summary, payload_json, status, session_id, expires_at
  ) values (
    v_id, v_conta, v_uid, coalesce(p_domain,'vendas'), p_tool_name,
    p_summary, coalesce(p_payload,'{}'::jsonb), 'pending', p_session_id,
    now() + interval '24 hours'
  );
  return jsonb_build_object(
    'pending_action_id', v_id,
    'id', v_id,
    'status', 'pending',
    'tool_name', p_tool_name,
    'action_summary', p_summary,
    'requires_approval', true
  );
end;
$$;

create or replace function public.agent_obter_pending_action(p_id uuid)
returns public.agent_pending_actions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_pending_actions;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  select * into r from public.agent_pending_actions a
  where a.id = p_id and a.tenant_id = v_conta and a.deleted_at is null;
  if not found then raise exception 'ação não encontrada'; end if;
  return r;
end;
$$;

create or replace function public.agent_decidir_pending_action(
  p_id uuid,
  p_status text,
  p_note text default null,
  p_result jsonb default null
)
returns public.agent_pending_actions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_pending_actions;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  if p_status not in ('approved','rejected','executed','failed') then
    raise exception 'status inválido';
  end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  update public.agent_pending_actions a
  set status = p_status,
      approved_by_user_id = v_uid,
      decision_note = coalesce(p_note, a.decision_note),
      decided_at = case when p_status in ('approved','rejected') then now() else a.decided_at end,
      executed_at = case when p_status = 'executed' then now() else a.executed_at end,
      result_json = coalesce(p_result, a.result_json)
  where a.id = p_id and a.tenant_id = v_conta and a.deleted_at is null
  returning * into r;
  if not found then raise exception 'ação não encontrada'; end if;
  return r;
end;
$$;

create or replace function public.agent_listar_modelos()
returns setof public.ai_models_catalog
language sql
security definer
set search_path = public
as $$
  select * from public.ai_models_catalog
  where deleted_at is null and is_active = true
  order by display_name;
$$;

create or replace function public.agent_listar_uso(p_limite integer default 50)
returns setof public.ai_usage_ledger
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  return query
  select l.* from public.ai_usage_ledger l
  where l.tenant_id = v_conta
  order by l.created_at desc
  limit least(coalesce(p_limite,50), 200);
end;
$$;

create or replace function public.agent_obter_config(p_domain text default 'vendas')
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_configs;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  select * into r from public.agent_configs c
  where c.tenant_id = v_conta and c.domain = p_domain and c.deleted_at is null
  limit 1;
  if not found then
    return jsonb_build_object('tenant_id', v_conta, 'domain', p_domain, 'business_rules', '', 'model_code', null);
  end if;
  return to_jsonb(r);
end;
$$;

create or replace function public.agent_salvar_config(
  p_domain text,
  p_business_rules text,
  p_model_code text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_id uuid;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  select id into v_id from public.agent_configs
  where tenant_id = v_conta and domain = p_domain and deleted_at is null;
  if v_id is null then
    insert into public.agent_configs(tenant_id, domain, business_rules, model_code)
    values (v_conta, p_domain, coalesce(p_business_rules,''), p_model_code)
    returning id into v_id;
  else
    update public.agent_configs
      set business_rules = coalesce(p_business_rules,''),
          model_code = p_model_code,
          updated_at = now()
      where id = v_id;
  end if;
  return jsonb_build_object('ok', true, 'id', v_id);
end;
$$;

create or replace function public.agent_listar_docs(p_domain text default null)
returns setof public.agent_knowledge_docs
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  return query
  select d.* from public.agent_knowledge_docs d
  where d.tenant_id = v_conta and d.deleted_at is null
    and (p_domain is null or d.domain = p_domain)
  order by d.created_at desc;
end;
$$;

create or replace function public.agent_registrar_doc(
  p_title text,
  p_domain text,
  p_path text,
  p_status text default 'uploaded',
  p_mime text default null,
  p_bytes integer default null,
  p_meta jsonb default '{}'::jsonb
)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_id uuid := gen_random_uuid();
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  insert into public.agent_knowledge_docs(
    id, tenant_id, title, domain, storage_path, status, mime_type, byte_size, created_by, meta
  ) values (
    v_id, v_conta, p_title, coalesce(p_domain,'vendas'), p_path, p_status, p_mime, p_bytes, v_uid, coalesce(p_meta,'{}'::jsonb)
  );
  return v_id;
end;
$$;

grant execute on function public.agent_saldo_creditos() to authenticated, service_role;
grant execute on function public.agent_debitar_creditos(integer, text, text, text, integer, integer, numeric) to authenticated, service_role;
grant execute on function public.agent_criar_pending_action(text, text, text, jsonb, text) to authenticated, service_role;
grant execute on function public.agent_obter_pending_action(uuid) to authenticated, service_role;
grant execute on function public.agent_decidir_pending_action(uuid, text, text, jsonb) to authenticated, service_role;
grant execute on function public.agent_listar_modelos() to authenticated, service_role;
grant execute on function public.agent_listar_uso(integer) to authenticated, service_role;
grant execute on function public.agent_obter_config(text) to authenticated, service_role;
grant execute on function public.agent_salvar_config(text, text, text) to authenticated, service_role;
grant execute on function public.agent_listar_docs(text) to authenticated, service_role;
grant execute on function public.agent_registrar_doc(text, text, text, text, text, integer, jsonb) to authenticated, service_role;
