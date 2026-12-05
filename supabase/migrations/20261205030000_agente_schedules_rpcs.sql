-- Etapa 4: RPCs de agendamentos (JWT) + claim due (service_role).

create or replace function public.agent_listar_schedules()
returns setof public.agent_scheduled_actions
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
  if v_conta is null then raise exception 'sem conta'; end if;
  return query
  select s.*
  from public.agent_scheduled_actions s
  where s.tenant_id = v_conta
    and s.deleted_at is null
  order by coalesce(s.run_at, s.created_at) asc;
end;
$$;

create or replace function public.agent_criar_schedule(
  p_title text,
  p_domain text default 'vendas',
  p_cron text default null,
  p_run_at timestamptz default null,
  p_payload jsonb default '{}'::jsonb,
  p_require_approval boolean default true
)
returns public.agent_scheduled_actions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_scheduled_actions;
  v_tool text;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if v_conta is null then raise exception 'sem conta'; end if;
  if nullif(trim(p_title), '') is null then
    raise exception 'título obrigatório';
  end if;
  if p_run_at is null and nullif(trim(coalesce(p_cron, '')), '') is null then
    raise exception 'informe run_at ou cron';
  end if;
  v_tool := coalesce(p_payload->>'tool_name', '');
  if v_tool = '' then
    raise exception 'payload.tool_name obrigatório';
  end if;
  if p_payload->'rpc' is null or jsonb_typeof(p_payload->'rpc') <> 'object' then
    raise exception 'payload.rpc (objeto com args p_*) obrigatório';
  end if;

  insert into public.agent_scheduled_actions(
    tenant_id, title, domain, cron, run_at, payload_json, require_approval, created_by
  ) values (
    v_conta,
    trim(p_title),
    coalesce(nullif(trim(p_domain), ''), 'vendas'),
    nullif(trim(coalesce(p_cron, '')), ''),
    p_run_at,
    coalesce(p_payload, '{}'::jsonb),
    coalesce(p_require_approval, true),
    v_uid
  )
  returning * into r;
  return r;
end;
$$;

create or replace function public.agent_excluir_schedule(p_id uuid)
returns public.agent_scheduled_actions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_scheduled_actions;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if v_conta is null then raise exception 'sem conta'; end if;

  update public.agent_scheduled_actions s
  set deleted_at = now(),
      deleted_by = v_uid,
      is_active = false
  where s.id = p_id
    and s.tenant_id = v_conta
    and s.deleted_at is null
  returning * into r;
  if not found then raise exception 'agendamento não encontrado'; end if;
  return r;
end;
$$;

create or replace function public.agent_listar_schedule_runs(p_schedule_id uuid)
returns setof public.agent_scheduled_runs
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
  if v_conta is null then raise exception 'sem conta'; end if;
  if not exists (
    select 1 from public.agent_scheduled_actions s
    where s.id = p_schedule_id and s.tenant_id = v_conta and s.deleted_at is null
  ) then
    raise exception 'agendamento não encontrado';
  end if;
  return query
  select r.*
  from public.agent_scheduled_runs r
  where r.schedule_id = p_schedule_id
    and r.tenant_id = v_conta
  order by r.created_at desc
  limit 100;
end;
$$;

-- Worker: processa vencidos. Só service_role.
-- Cria run + pending_action (HITL) e desativa o agendamento (MVP one-shot / cron sem recálculo).
create or replace function public.agent_process_due_schedules(p_limit integer default 20)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_limit integer := least(greatest(coalesce(p_limit, 20), 1), 100);
  s record;
  v_run_id uuid;
  v_pending_id uuid;
  v_summary text;
  v_tool text;
  v_rpc jsonb;
  v_items jsonb := '[]'::jsonb;
  v_count integer := 0;
begin
  if auth.role() is distinct from 'service_role' then
    raise exception 'somente service_role';
  end if;

  for s in
    select *
    from public.agent_scheduled_actions
    where deleted_at is null
      and is_active = true
      and run_at is not null
      and run_at <= now()
    order by run_at asc
    limit v_limit
    for update skip locked
  loop
    v_tool := coalesce(s.payload_json->>'tool_name', '');
    v_rpc := coalesce(s.payload_json->'rpc', '{}'::jsonb);
    v_summary := coalesce(
      nullif(s.payload_json->>'summary', ''),
      'Agendamento: ' || s.title || ' (' || v_tool || ')'
    );
    if v_tool = '' then
      update public.agent_scheduled_actions set is_active = false where id = s.id;
      continue;
    end if;

    v_run_id := gen_random_uuid();
    v_pending_id := gen_random_uuid();

    insert into public.agent_scheduled_runs(
      id, schedule_id, tenant_id, status, started_at
    ) values (
      v_run_id, s.id, s.tenant_id, 'running', now()
    );

    insert into public.agent_pending_actions(
      id, tenant_id, requested_by_user_id, agent_domain, tool_name,
      action_summary, payload_json, status, session_id, expires_at
    ) values (
      v_pending_id,
      s.tenant_id,
      s.created_by,
      s.domain,
      v_tool,
      v_summary,
      v_rpc,
      'pending',
      null,
      now() + interval '24 hours'
    );

    update public.agent_scheduled_runs
    set status = 'awaiting_approval',
        finished_at = now(),
        result_json = jsonb_build_object(
          'pending_action_id', v_pending_id,
          'summary', v_summary,
          'schedule_id', s.id
        )
    where id = v_run_id;

    update public.agent_scheduled_actions
    set is_active = false
    where id = s.id;

    v_items := v_items || jsonb_build_array(jsonb_build_object(
      'schedule_id', s.id,
      'run_id', v_run_id,
      'pending_action_id', v_pending_id,
      'title', s.title,
      'tool_name', v_tool
    ));
    v_count := v_count + 1;
  end loop;

  return jsonb_build_object('processed', v_count, 'items', v_items);
end;
$$;

grant execute on function public.agent_listar_schedules() to authenticated, service_role;
grant execute on function public.agent_criar_schedule(text, text, text, timestamptz, jsonb, boolean) to authenticated, service_role;
grant execute on function public.agent_excluir_schedule(uuid) to authenticated, service_role;
grant execute on function public.agent_listar_schedule_runs(uuid) to authenticated, service_role;
grant execute on function public.agent_process_due_schedules(integer) to service_role;
