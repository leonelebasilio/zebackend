-- Zé Agente: créditos, modelos, configs, pending actions, knowledge, schedules, storage.
-- Soft delete + sem grants de tabela a anon/authenticated (service_role / RPCs).

create extension if not exists vector with schema extensions;

-- ---------- Catálogo de modelos ----------
create table if not exists public.ai_models_catalog (
  code text primary key,
  display_name text not null,
  provider text not null default 'google',
  is_active boolean not null default true,
  is_user_selectable boolean not null default true,
  input_per_1k numeric(12,6) not null default 0,
  output_per_1k numeric(12,6) not null default 0,
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

-- ---------- Buckets de crédito (FIFO por expires_at) ----------
create table if not exists public.tenant_credit_buckets (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  credits_remaining integer not null check (credits_remaining >= 0),
  credits_original integer not null check (credits_original >= 0),
  expires_at timestamptz not null,
  source text not null default 'manual_grant',
  note text null,
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create index if not exists tenant_credit_buckets_fifo_idx
  on public.tenant_credit_buckets (tenant_id, expires_at)
  where deleted_at is null and credits_remaining > 0;

-- ---------- Ledger de uso ----------
create table if not exists public.ai_usage_ledger (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  user_id uuid null references auth.users(id),
  session_id text null,
  agent_domain text not null default 'vendas',
  model_code text null,
  input_tokens integer not null default 0,
  output_tokens integer not null default 0,
  credits_charged integer not null default 0,
  margin_factor numeric(8,4) not null default 1.5,
  created_at timestamptz not null default now()
);

create index if not exists ai_usage_ledger_tenant_idx
  on public.ai_usage_ledger (tenant_id, created_at desc);

-- ---------- Config do agente por domínio ----------
create table if not exists public.agent_configs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  domain text not null default 'vendas',
  business_rules text not null default '',
  model_code text null references public.ai_models_catalog(code),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create unique index if not exists agent_configs_tenant_domain_uidx
  on public.agent_configs (tenant_id, domain)
  where deleted_at is null;

-- ---------- Pending actions (HITL) ----------
create table if not exists public.agent_pending_actions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  requested_by_user_id uuid not null references auth.users(id),
  approved_by_user_id uuid null references auth.users(id),
  agent_domain text not null default 'vendas',
  tool_name text not null,
  action_summary text not null,
  payload_json jsonb not null default '{}'::jsonb,
  result_json jsonb null,
  status text not null default 'pending'
    check (status in ('pending', 'approved', 'rejected', 'executed', 'expired', 'failed')),
  session_id text null,
  decision_note text null,
  decided_at timestamptz null,
  executed_at timestamptz null,
  expires_at timestamptz not null default (now() + interval '24 hours'),
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create index if not exists agent_pending_actions_queue_idx
  on public.agent_pending_actions (tenant_id, status, created_at desc)
  where deleted_at is null;

-- ---------- Knowledge (MVP RAG) ----------
create table if not exists public.agent_knowledge_docs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  title text not null,
  domain text not null default 'vendas',
  storage_path text not null,
  status text not null default 'uploaded',
  mime_type text null,
  byte_size integer null,
  created_by uuid null references auth.users(id),
  meta jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create table if not exists public.agent_knowledge_chunks (
  id uuid primary key default gen_random_uuid(),
  doc_id uuid not null references public.agent_knowledge_docs(id),
  tenant_id uuid not null references public.contas(id),
  chunk_index integer not null default 0,
  content text not null,
  embedding extensions.vector(768) null,
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create index if not exists agent_knowledge_chunks_tenant_idx
  on public.agent_knowledge_chunks (tenant_id)
  where deleted_at is null;

-- ---------- Schedules (Etapa 4 stubs schema) ----------
create table if not exists public.agent_scheduled_actions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  title text not null,
  domain text not null default 'vendas',
  cron text null,
  run_at timestamptz null,
  payload_json jsonb not null default '{}'::jsonb,
  require_approval boolean not null default true,
  is_active boolean not null default true,
  created_by uuid null references auth.users(id),
  created_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create table if not exists public.agent_scheduled_runs (
  id uuid primary key default gen_random_uuid(),
  schedule_id uuid not null references public.agent_scheduled_actions(id),
  tenant_id uuid not null references public.contas(id),
  status text not null default 'queued',
  started_at timestamptz null,
  finished_at timestamptz null,
  result_json jsonb null,
  created_at timestamptz not null default now()
);

-- ---------- Sessões ADK (referência leve) ----------
create table if not exists public.agent_chat_sessions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.contas(id),
  user_id uuid not null references auth.users(id),
  domain text not null default 'vendas',
  title text null,
  meta jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

-- Sem privilégios de tabela para anon/authenticated
revoke all on table public.ai_models_catalog from anon, authenticated;
revoke all on table public.tenant_credit_buckets from anon, authenticated;
revoke all on table public.ai_usage_ledger from anon, authenticated;
revoke all on table public.agent_configs from anon, authenticated;
revoke all on table public.agent_pending_actions from anon, authenticated;
revoke all on table public.agent_knowledge_docs from anon, authenticated;
revoke all on table public.agent_knowledge_chunks from anon, authenticated;
revoke all on table public.agent_scheduled_actions from anon, authenticated;
revoke all on table public.agent_scheduled_runs from anon, authenticated;
revoke all on table public.agent_chat_sessions from anon, authenticated;

-- RPCs de leitura/aprovação (JWT do usuário) — backend também usa service_role
create or replace function public.listar_pending_actions(
  p_status text default 'pending',
  p_domain text default null
)
returns setof public.agent_pending_actions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
begin
  if v_uid is null then
    raise exception 'não autenticado';
  end if;
  select m.conta_id into v_conta
  from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null
  limit 1;
  if v_conta is null then
    raise exception 'sem conta';
  end if;
  return query
  select a.*
  from public.agent_pending_actions a
  where a.tenant_id = v_conta
    and a.deleted_at is null
    and (p_status is null or p_status = 'all' or a.status = p_status)
    and (p_domain is null or a.agent_domain = p_domain)
  order by a.created_at desc
  limit 100;
end;
$$;

create or replace function public.buscar_base_conhecimento(
  p_consulta text,
  p_dominio text default 'vendas'
)
returns table (id uuid, doc_id uuid, chunk_index int, content text)
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
begin
  if v_uid is null then
    raise exception 'não autenticado';
  end if;
  select m.conta_id into v_conta
  from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null
  limit 1;
  if v_conta is null then
    return;
  end if;
  return query
  select c.id, c.doc_id, c.chunk_index, c.content
  from public.agent_knowledge_chunks c
  join public.agent_knowledge_docs d on d.id = c.doc_id and d.deleted_at is null
  where c.tenant_id = v_conta
    and c.deleted_at is null
    and (p_dominio is null or d.domain = p_dominio)
    and c.content ilike '%' || coalesce(p_consulta, '') || '%'
  order by c.chunk_index
  limit 8;
end;
$$;

grant execute on function public.listar_pending_actions(text, text) to authenticated, service_role;
grant execute on function public.buscar_base_conhecimento(text, text) to authenticated, service_role;

-- Buckets de storage do agente
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  ('ze-knowledge-base', 'ze-knowledge-base', false, 5242880, null),
  ('ze-chat-attachments', 'ze-chat-attachments', false, 10485760, null),
  ('ze-generated-exports', 'ze-generated-exports', false, 20971520, null)
on conflict (id) do update set public = false;

-- Seed modelos
insert into public.ai_models_catalog (code, display_name, provider, is_user_selectable, input_per_1k, output_per_1k)
values
  ('gemini-2.0-flash', 'Gemini 2.0 Flash', 'google', true, 0.1, 0.4),
  ('gemini-2.0-flash-lite', 'Gemini 2.0 Flash Lite', 'google', true, 0.05, 0.2),
  ('gemini-2.5-pro', 'Gemini 2.5 Pro', 'google', true, 1.25, 10.0)
on conflict (code) do nothing;

-- Seed créditos de teste para contas existentes (100 créditos / 30 dias)
insert into public.tenant_credit_buckets (tenant_id, credits_remaining, credits_original, expires_at, source, note)
select c.id, 100, 100, now() + interval '30 days', 'seed_teste', 'créditos iniciais agente'
from public.contas c
where c.deleted_at is null
  and not exists (
    select 1 from public.tenant_credit_buckets b
    where b.tenant_id = c.id and b.source = 'seed_teste' and b.deleted_at is null
  );
