-- Lote de aprovações HITL: várias pending_actions do mesmo turno/tool compartilham batch_id.
alter table public.agent_pending_actions
  add column if not exists batch_id uuid null;

create index if not exists agent_pending_actions_batch_idx
  on public.agent_pending_actions (tenant_id, batch_id)
  where deleted_at is null and batch_id is not null;

-- Sobrecarga nova (com p_batch_id). Mantém a assinatura antiga via default null.
drop function if exists public.agent_criar_pending_action(text, text, text, jsonb, text);

create or replace function public.agent_criar_pending_action(
  p_domain text,
  p_tool_name text,
  p_summary text,
  p_payload jsonb,
  p_session_id text default null,
  p_batch_id uuid default null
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
    action_summary, payload_json, status, session_id, batch_id, expires_at
  ) values (
    v_id, v_conta, v_uid, coalesce(p_domain,'vendas'), p_tool_name,
    p_summary, coalesce(p_payload,'{}'::jsonb), 'pending', p_session_id, p_batch_id,
    now() + interval '24 hours'
  );
  return jsonb_build_object(
    'pending_action_id', v_id,
    'id', v_id,
    'status', 'pending',
    'tool_name', p_tool_name,
    'action_summary', p_summary,
    'batch_id', p_batch_id,
    'requires_approval', true,
    'payload_json', coalesce(p_payload, '{}'::jsonb),
    'created_at', now()
  );
end;
$$;

grant execute on function public.agent_criar_pending_action(text, text, text, jsonb, text, uuid)
  to authenticated, service_role;
