-- Histórico de chat do Agente: sessões + mensagens (soft delete).

create table if not exists public.agent_chat_messages (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.agent_chat_sessions(id),
  tenant_id uuid not null references public.contas(id),
  user_id uuid not null references auth.users(id),
  role text not null check (role in ('user', 'assistant', 'system')),
  content text not null default '',
  meta jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create index if not exists agent_chat_messages_session_idx
  on public.agent_chat_messages (session_id, created_at)
  where deleted_at is null;

create index if not exists agent_chat_sessions_tenant_user_idx
  on public.agent_chat_sessions (tenant_id, user_id, updated_at desc)
  where deleted_at is null;

revoke all on table public.agent_chat_messages from anon, authenticated;

create or replace function public.agent_criar_sessao(
  p_domain text default 'vendas',
  p_title text default null
)
returns public.agent_chat_sessions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_chat_sessions;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if v_conta is null then raise exception 'sem conta'; end if;

  insert into public.agent_chat_sessions(tenant_id, user_id, domain, title)
  values (
    v_conta,
    v_uid,
    coalesce(nullif(trim(p_domain), ''), 'vendas'),
    nullif(trim(coalesce(p_title, '')), '')
  )
  returning * into r;
  return r;
end;
$$;

create or replace function public.agent_listar_sessoes(p_limite integer default 40)
returns setof public.agent_chat_sessions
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
  from public.agent_chat_sessions s
  where s.tenant_id = v_conta
    and s.user_id = v_uid
    and s.deleted_at is null
  order by s.updated_at desc
  limit least(greatest(coalesce(p_limite, 40), 1), 100);
end;
$$;

create or replace function public.agent_obter_sessao(p_id uuid)
returns public.agent_chat_sessions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_chat_sessions;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  select * into r from public.agent_chat_sessions s
  where s.id = p_id and s.tenant_id = v_conta and s.user_id = v_uid and s.deleted_at is null;
  if not found then raise exception 'sessão não encontrada'; end if;
  return r;
end;
$$;

create or replace function public.agent_excluir_sessao(p_id uuid)
returns public.agent_chat_sessions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_chat_sessions;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  update public.agent_chat_sessions s
  set deleted_at = now(), deleted_by = v_uid
  where s.id = p_id and s.tenant_id = v_conta and s.user_id = v_uid and s.deleted_at is null
  returning * into r;
  if not found then raise exception 'sessão não encontrada'; end if;
  update public.agent_chat_messages m
  set deleted_at = now(), deleted_by = v_uid
  where m.session_id = p_id and m.tenant_id = v_conta and m.deleted_at is null;
  return r;
end;
$$;

create or replace function public.agent_listar_mensagens(
  p_session_id uuid,
  p_limite integer default 200
)
returns setof public.agent_chat_messages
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
  if not exists (
    select 1 from public.agent_chat_sessions s
    where s.id = p_session_id and s.tenant_id = v_conta and s.user_id = v_uid and s.deleted_at is null
  ) then
    raise exception 'sessão não encontrada';
  end if;
  return query
  select msg.*
  from public.agent_chat_messages msg
  where msg.session_id = p_session_id
    and msg.tenant_id = v_conta
    and msg.deleted_at is null
  order by msg.created_at asc
  limit least(greatest(coalesce(p_limite, 200), 1), 500);
end;
$$;

create or replace function public.agent_salvar_mensagem(
  p_session_id uuid,
  p_role text,
  p_content text,
  p_meta jsonb default '{}'::jsonb
)
returns public.agent_chat_messages
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  r public.agent_chat_messages;
  v_title text;
begin
  if v_uid is null then raise exception 'não autenticado'; end if;
  if p_role not in ('user', 'assistant', 'system') then
    raise exception 'role inválido';
  end if;
  select m.conta_id into v_conta from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null limit 1;
  if not exists (
    select 1 from public.agent_chat_sessions s
    where s.id = p_session_id and s.tenant_id = v_conta and s.user_id = v_uid and s.deleted_at is null
  ) then
    raise exception 'sessão não encontrada';
  end if;

  insert into public.agent_chat_messages(session_id, tenant_id, user_id, role, content, meta)
  values (
    p_session_id, v_conta, v_uid, p_role, coalesce(p_content, ''), coalesce(p_meta, '{}'::jsonb)
  )
  returning * into r;

  update public.agent_chat_sessions
  set updated_at = now(),
      title = case
        when title is null and p_role = 'user' and nullif(trim(p_content), '') is not null
          then left(trim(p_content), 80)
        else title
      end
  where id = p_session_id;

  return r;
end;
$$;

grant execute on function public.agent_criar_sessao(text, text) to authenticated, service_role;
grant execute on function public.agent_listar_sessoes(integer) to authenticated, service_role;
grant execute on function public.agent_obter_sessao(uuid) to authenticated, service_role;
grant execute on function public.agent_excluir_sessao(uuid) to authenticated, service_role;
grant execute on function public.agent_listar_mensagens(uuid, integer) to authenticated, service_role;
grant execute on function public.agent_salvar_mensagem(uuid, text, text, jsonb) to authenticated, service_role;
