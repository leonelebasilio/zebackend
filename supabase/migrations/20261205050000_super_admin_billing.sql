-- Super Admin (plataforma) + billing config + preços USD Gemini + ledger meta
-- Leonel permanece owner da conta; super_admin é perfil EXTRA.

create schema if not exists private;

-- ---------- plataforma_admins ----------
create table if not exists public.plataforma_admins (
  user_id uuid primary key references auth.users(id),
  created_at timestamptz not null default now(),
  created_by uuid null references auth.users(id),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create unique index if not exists plataforma_admins_ativos_uidx
  on public.plataforma_admins (user_id)
  where deleted_at is null;

revoke all on table public.plataforma_admins from anon, authenticated;

-- Seed Leonel (não altera membros_conta)
insert into public.plataforma_admins (user_id)
values ('852aad07-9a54-4659-90cc-ee5510fb9997'::uuid)
on conflict (user_id) do update set deleted_at = null, deleted_by = null;

create or replace function private.eh_super_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.plataforma_admins a
    where a.user_id = auth.uid() and a.deleted_at is null
  );
$$;

-- ---------- billing config ----------
create table if not exists public.agente_billing_config (
  id uuid primary key default gen_random_uuid(),
  cotacao_usd_brl numeric(12,4) not null default 5.70 check (cotacao_usd_brl > 0),
  margem_multiplicador numeric(8,4) not null default 1.5 check (margem_multiplicador > 0),
  valor_credito_brl numeric(12,6) not null default 0.01 check (valor_credito_brl > 0),
  default_turn_credits integer not null default 1 check (default_turn_credits >= 1),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  updated_by uuid null references auth.users(id),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

revoke all on table public.agente_billing_config from anon, authenticated;

insert into public.agente_billing_config (cotacao_usd_brl, margem_multiplicador, valor_credito_brl, default_turn_credits)
select 5.70, 1.5, 0.01, 1
where not exists (
  select 1 from public.agente_billing_config where deleted_at is null
);

-- ---------- catálogo: colunas USD ----------
alter table public.ai_models_catalog
  add column if not exists custo_input_usd_1m numeric(14,6) null,
  add column if not exists custo_output_usd_1m numeric(14,6) null,
  add column if not exists precos_modalidade jsonb not null default '{}'::jsonb,
  add column if not exists notas_preco text null;

-- ---------- ledger meta ----------
alter table public.ai_usage_ledger
  add column if not exists meta jsonb not null default '{}'::jsonb;

-- ---------- helper: recalcular créditos/1k ----------
create or replace function private.recalc_model_credits(
  p_usd_1m numeric,
  p_cotacao numeric,
  p_margem numeric,
  p_valor_credito numeric
)
returns numeric
language sql
immutable
as $$
  select case
    when p_usd_1m is null or p_usd_1m <= 0 then 0::numeric
    else ceil(
      greatest(
        ((p_usd_1m / 1000.0) * p_cotacao * p_margem) / nullif(p_valor_credito, 0),
        0
      )
    )::numeric
  end;
$$;

create or replace function public.super_recalcular_precos_catalogo()
returns integer
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_cfg record;
  v_n integer := 0;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  select * into v_cfg from public.agente_billing_config where deleted_at is null order by updated_at desc limit 1;
  if v_cfg is null then raise exception 'billing config ausente'; end if;
  update public.ai_models_catalog m
  set
    input_per_1k = private.recalc_model_credits(m.custo_input_usd_1m, v_cfg.cotacao_usd_brl, v_cfg.margem_multiplicador, v_cfg.valor_credito_brl),
    output_per_1k = private.recalc_model_credits(m.custo_output_usd_1m, v_cfg.cotacao_usd_brl, v_cfg.margem_multiplicador, v_cfg.valor_credito_brl)
  where m.deleted_at is null;
  get diagnostics v_n = row_count;
  return v_n;
end;
$$;

-- ---------- seed modelos Gemini Paid Tier (USD / 1M) ----------
insert into public.ai_models_catalog as t (
  code, display_name, provider, is_active, is_user_selectable,
  custo_input_usd_1m, custo_output_usd_1m, precos_modalidade, notas_preco,
  category, notes, sort_order, input_per_1k, output_per_1k
) values
  ('gemini-4-carbon', 'Gemini 4 Carbon', 'google', true, true, 4.00, 20.00, '{}'::jsonb,
   'Thinking tokens cobrados como output. Sem tier gratuito.', 'chat', 'Raciocínio máximo', 10, 0, 0),
  ('gemini-4-neon', 'Gemini 4 Neon', 'google', true, true, 3.00, 15.00, '{}'::jsonb,
   'Thinking tokens cobrados como output. Sem tier gratuito.', 'chat', 'Fronteira custo-benefício', 20, 0, 0),
  ('gemini-4-hydrogen', 'Gemini 4 Hydrogen', 'google', true, true, 1.50, 7.50, '{}'::jsonb,
   'Padrão recomendado para agentes. Thinking no output.', 'chat', 'Padrão agentes', 30, 0, 0),
  ('gemini-3.8-flash', 'Gemini 3.8 Flash', 'google', true, true, 0.75, 3.75, '{}'::jsonb,
   'Promo até 31/12/26; em 2027 sobe para $1.50 / $7.50.', 'chat', 'Flash geração anterior', 40, 0, 0),
  ('gemini-3.6-flash', 'Gemini 3.6 Flash', 'google', true, true, 0.75, 3.75, '{}'::jsonb,
   'Promo até 31/12/26; em 2027 sobe para $1.50 / $7.50.', 'chat', 'Flash agêntico', 50, 0, 0),
  ('gemini-3.5-flash-lite', 'Gemini 3.5 Flash-Lite', 'google', true, true, 0.30, 2.50, '{}'::jsonb,
   'Alto volume / latência baixa.', 'chat', 'Flash-Lite atual', 60, 0, 0),
  ('gemini-3.1-flash-lite', 'Gemini 3.1 Flash-Lite', 'google', true, false, 0.25, 1.50,
   '{"input_audio_usd_1m":0.50}'::jsonb, 'Áudio input $0.50/1M.', 'chat', 'Flash-Lite anterior', 70, 0, 0),
  ('gemini-2.5-flash-lite', 'Gemini 2.5 Flash-Lite', 'google', true, false, 0.10, 0.40,
   '{"input_audio_usd_1m":0.30}'::jsonb, 'Legado econômico.', 'chat', 'Legado', 80, 0, 0),
  ('gemini-embedding-2', 'Gemini Embedding 2', 'google', true, false, 0.20, 0.00,
   '{"input_image_usd_1m":0.45,"input_audio_usd_1m":6.50,"input_video_usd_1m":12.00}'::jsonb,
   'Sem custo de saída. Multimodal.', 'embedding', 'RAG multimodal', 90, 0, 0),
  ('gemini-embedding-001', 'Gemini Embedding', 'google', true, false, 0.15, 0.00, '{}'::jsonb,
   'Embedding texto.', 'embedding', 'RAG texto', 100, 0, 0),
  ('gemini-decision-1', 'Gemini Decision 1', 'google', true, false, 0.10, 0.00, '{}'::jsonb,
   'Não gera tokens de saída. Até 1000 perguntas/req.', 'decision', 'Roteamento/guardrails', 110, 0, 0),
  ('gemini-4-live', 'Gemini 4 Live', 'google', true, false, 0.75, 4.50,
   '{"input_image_video_usd_1m":1.00,"input_audio_usd_1m":3.00,"output_audio_usd_1m":12.00}'::jsonb,
   'Live WebSocket áudio/vídeo.', 'live', 'Agentes tempo real', 120, 0, 0),
  ('gemini-4-live-translate', 'Gemini 4 Live Translate', 'google', true, false, 3.50, 21.00,
   '{"modality":"audio"}'::jsonb, 'Speech-to-speech +70 idiomas.', 'live', 'Tradução simultânea', 130, 0, 0),
  ('gemini-3.8-flash-tts', 'Gemini 3.8 Flash TTS', 'google', true, false, 0.50, 9.00, '{}'::jsonb,
   'Promo até 31/12/26; 2027 $1.00 / $18.00. Output áudio.', 'tts', 'TTS alta fidelidade', 140, 0, 0),
  ('gemini-3.8-flash-lite-tts', 'Gemini 3.8 Flash-Lite TTS', 'google', true, false, 0.50, 6.00, '{}'::jsonb,
   'Promo até 31/12/26; 2027 $1.00 / $12.00.', 'tts', 'TTS econômico', 150, 0, 0),
  ('gemini-3.5-transcribe', 'Gemini 3.5 Transcribe', 'google', true, false, 2.00, 12.00,
   '{"modality":"audio"}'::jsonb, 'STT com diarização.', 'stt', 'Transcrição', 160, 0, 0),
  ('gemini-3.5-transcribe-live', 'Gemini 3.5 Transcribe Live', 'google', true, false, 3.50, 21.00,
   '{"modality":"audio"}'::jsonb, 'STT streaming.', 'stt', 'Transcrição live', 170, 0, 0),
  ('gemini-nano-banana-2.1', 'Nano Banana 2.1', 'google', true, false, 1.50, 7.50,
   '{"output_image_usd_1m":30.00}'::jsonb, 'Geração/edição imagens.', 'image', 'Imagem eficiente', 180, 0, 0),
  ('gemini-3-pro-image', 'Nano Banana Pro', 'google', true, false, 2.00, 12.00,
   '{"output_image_usd_1m":120.00}'::jsonb, 'Imagem profissional.', 'image', 'Imagem pro', 190, 0, 0),
  ('gemini-3.1-flash-image', 'Nano Banana 2', 'google', true, false, 0.50, 3.00,
   '{"output_image_usd_1m":60.00}'::jsonb, 'Imagem rápida.', 'image', 'Imagem flash', 200, 0, 0),
  ('gemini-3.1-flash-lite-image', 'Nano Banana 2 Lite', 'google', true, false, 0.25, 1.50,
   '{"output_image_usd_1m":30.00}'::jsonb, 'Imagem baixa latência.', 'image', 'Imagem lite', 210, 0, 0),
  ('gemini-omni-1.2-flash', 'Gemini Omni 1.2 Flash', 'google', true, false, 1.50, 9.00,
   '{"output_video_usd_1m":12.00}'::jsonb, 'Vídeo até 15s.', 'video', 'Vídeo+áudio', 220, 0, 0),
  ('genie-4', 'Genie 4', 'google', true, false, 1.50, 9.00,
   '{"output_video_audio_usd_1m":17.50}'::jsonb, 'Mundos interativos 24fps.', 'video', 'Mundos', 230, 0, 0),
  ('lyria-3.5', 'Lyria 3.5', 'google', true, false, 0.00, 0.00,
   '{"por_musica_usd":0.08}'::jsonb, 'Cobrança fixa $0.08 por música.', 'audio', 'Música', 240, 0, 0),
  ('gemini-robotics-er-2-preview', 'Gemini Robotics ER 2', 'google', true, false, 1.00, 5.00, '{}'::jsonb,
   'Promo até 31/12/26; 2027 $2.00 / $10.00.', 'robotics', 'Visão espacial', 250, 0, 0),
  ('gemini-2.5-flash-preview-tts', 'Gemini 2.5 Flash Preview TTS', 'google', true, false, 0.50, 9.00, '{}'::jsonb,
   'Modelo TTS usado no backend atual (aprox. 3.8 flash TTS).', 'tts', 'TTS preview backend', 145, 0, 0)
on conflict (code) do update set
  display_name = excluded.display_name,
  is_active = excluded.is_active,
  is_user_selectable = excluded.is_user_selectable,
  custo_input_usd_1m = excluded.custo_input_usd_1m,
  custo_output_usd_1m = excluded.custo_output_usd_1m,
  precos_modalidade = excluded.precos_modalidade,
  notas_preco = excluded.notas_preco,
  category = excluded.category,
  notes = excluded.notes,
  sort_order = excluded.sort_order,
  deleted_at = null;

-- Recalcula créditos com config atual (sem exigir super_admin no seed)
do $$
declare
  v_cfg record;
begin
  select * into v_cfg from public.agente_billing_config where deleted_at is null order by updated_at desc limit 1;
  if v_cfg is null then return; end if;
  update public.ai_models_catalog m
  set
    input_per_1k = private.recalc_model_credits(m.custo_input_usd_1m, v_cfg.cotacao_usd_brl, v_cfg.margem_multiplicador, v_cfg.valor_credito_brl),
    output_per_1k = private.recalc_model_credits(m.custo_output_usd_1m, v_cfg.cotacao_usd_brl, v_cfg.margem_multiplicador, v_cfg.valor_credito_brl)
  where m.deleted_at is null;
end $$;

-- ---------- RPCs identidade ----------
create or replace function public.sou_super_admin()
returns boolean
language sql
security definer
set search_path = public, private
as $$
  select private.eh_super_admin();
$$;

create or replace function public.super_listar_admins()
returns table (
  user_id uuid,
  email text,
  nome text,
  created_at timestamptz
)
language plpgsql
security definer
set search_path = public, private
as $$
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  return query
  select a.user_id, u.email::text, coalesce(p.nome, u.email)::text, a.created_at
  from public.plataforma_admins a
  join auth.users u on u.id = a.user_id
  left join public.profiles p on p.id = a.user_id
  where a.deleted_at is null
  order by a.created_at;
end;
$$;

create or replace function public.super_adicionar_admin(p_user_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  if p_user_id is null then raise exception 'user_id obrigatório'; end if;
  insert into public.plataforma_admins (user_id, created_by)
  values (p_user_id, auth.uid())
  on conflict (user_id) do update
    set deleted_at = null, deleted_by = null, created_by = coalesce(public.plataforma_admins.created_by, auth.uid());
  return jsonb_build_object('ok', true, 'user_id', p_user_id);
end;
$$;

create or replace function public.super_remover_admin(p_user_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  if p_user_id = auth.uid() then raise exception 'não pode remover a si mesmo'; end if;
  update public.plataforma_admins
  set deleted_at = now(), deleted_by = auth.uid()
  where user_id = p_user_id and deleted_at is null;
  return jsonb_build_object('ok', true, 'user_id', p_user_id);
end;
$$;

-- ---------- billing config RPCs ----------
create or replace function public.super_obter_billing_config()
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
declare r record;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  select * into r from public.agente_billing_config where deleted_at is null order by updated_at desc limit 1;
  if r is null then raise exception 'config ausente'; end if;
  return to_jsonb(r);
end;
$$;

create or replace function public.super_salvar_billing_config(
  p_cotacao_usd_brl numeric,
  p_margem_multiplicador numeric,
  p_valor_credito_brl numeric,
  p_default_turn_credits integer default 1
)
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
declare r record;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  update public.agente_billing_config
  set
    cotacao_usd_brl = coalesce(p_cotacao_usd_brl, cotacao_usd_brl),
    margem_multiplicador = coalesce(p_margem_multiplicador, margem_multiplicador),
    valor_credito_brl = coalesce(p_valor_credito_brl, valor_credito_brl),
    default_turn_credits = coalesce(p_default_turn_credits, default_turn_credits),
    updated_at = now(),
    updated_by = auth.uid()
  where deleted_at is null
  returning * into r;
  if r is null then raise exception 'config ausente'; end if;
  perform public.super_recalcular_precos_catalogo();
  return to_jsonb(r);
end;
$$;

create or replace function public.super_listar_modelos()
returns setof public.ai_models_catalog
language plpgsql
security definer
set search_path = public, private
as $$
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  return query
  select * from public.ai_models_catalog
  where deleted_at is null
  order by sort_order nulls last, display_name;
end;
$$;

create or replace function public.agent_obter_modelo(p_code text)
returns public.ai_models_catalog
language plpgsql
security definer
set search_path = public
as $$
declare r public.ai_models_catalog;
begin
  if auth.uid() is null then raise exception 'não autenticado'; end if;
  select * into r from public.ai_models_catalog
  where code = p_code and deleted_at is null and is_active;
  return r;
end;
$$;

create or replace function public.agent_obter_billing_config_ativa()
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare r record;
begin
  if auth.uid() is null then raise exception 'não autenticado'; end if;
  select cotacao_usd_brl, margem_multiplicador, valor_credito_brl, default_turn_credits
    into r
  from public.agente_billing_config
  where deleted_at is null
  order by updated_at desc
  limit 1;
  if r is null then
    return jsonb_build_object(
      'cotacao_usd_brl', 5.70,
      'margem_multiplicador', 1.5,
      'valor_credito_brl', 0.01,
      'default_turn_credits', 1
    );
  end if;
  return to_jsonb(r);
end;
$$;

-- ---------- créditos admin ----------
create or replace function public.super_listar_contas_creditos()
returns table (
  conta_id uuid,
  conta_nome text,
  saldo integer,
  buckets_ativos integer
)
language plpgsql
security definer
set search_path = public, private
as $$
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  return query
  select
    c.id,
    coalesce(c.nome, c.id::text)::text,
    coalesce((
      select sum(b.credits_remaining)::integer
      from public.tenant_credit_buckets b
      where b.tenant_id = c.id and b.deleted_at is null and b.credits_remaining > 0 and b.expires_at > now()
    ), 0),
    coalesce((
      select count(*)::integer
      from public.tenant_credit_buckets b
      where b.tenant_id = c.id and b.deleted_at is null and b.credits_remaining > 0 and b.expires_at > now()
    ), 0)
  from public.contas c
  where c.deleted_at is null
  order by c.nome nulls last;
end;
$$;

create or replace function public.super_adicionar_creditos(
  p_conta_id uuid,
  p_credits integer,
  p_expires_days integer default 30,
  p_note text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
declare v_id uuid;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  if coalesce(p_credits, 0) <= 0 then raise exception 'créditos inválidos'; end if;
  insert into public.tenant_credit_buckets (
    tenant_id, credits_remaining, credits_original, expires_at, source, note
  ) values (
    p_conta_id, p_credits, p_credits,
    now() + make_interval(days => greatest(coalesce(p_expires_days, 30), 1)),
    'super_admin', p_note
  ) returning id into v_id;
  return jsonb_build_object('ok', true, 'bucket_id', v_id, 'credits', p_credits);
end;
$$;

create or replace function public.super_retirar_creditos(
  p_conta_id uuid,
  p_credits integer,
  p_note text default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_need integer := greatest(coalesce(p_credits, 0), 0);
  v_left integer;
  r record;
  v_use integer;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  if v_need <= 0 then raise exception 'créditos inválidos'; end if;
  v_left := v_need;
  for r in
    select id, credits_remaining
    from public.tenant_credit_buckets
    where tenant_id = p_conta_id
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
  if v_left > 0 then raise exception 'saldo insuficiente para retirar'; end if;
  insert into public.ai_usage_ledger (
    tenant_id, user_id, session_id, agent_domain, model_code,
    input_tokens, output_tokens, credits_charged, margin_factor, meta
  ) values (
    p_conta_id, auth.uid(), null, 'billing', null,
    0, 0, v_need, 1,
    jsonb_build_object('origem', 'super_admin_revoke', 'note', p_note)
  );
  return jsonb_build_object('ok', true, 'credits_removed', v_need);
end;
$$;

-- ---------- debitar com meta ----------
create or replace function public.agent_debitar_creditos(
  p_credits integer,
  p_session_id text default null,
  p_agent_domain text default 'vendas',
  p_model_code text default null,
  p_input_tokens integer default 0,
  p_output_tokens integer default 0,
  p_margin numeric default 1.5,
  p_meta jsonb default '{}'::jsonb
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
  v_ledger_id uuid;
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
    input_tokens, output_tokens, credits_charged, margin_factor, meta
  ) values (
    v_conta, v_uid, p_session_id, p_agent_domain, p_model_code,
    coalesce(p_input_tokens,0), coalesce(p_output_tokens,0), v_need, p_margin,
    coalesce(p_meta, '{}'::jsonb)
  ) returning id into v_ledger_id;
  return jsonb_build_object('credits_charged', v_need, 'tenant_id', v_conta, 'ledger_id', v_ledger_id);
end;
$$;

-- ---------- log global ----------
create or replace function public.super_listar_uso(
  p_limite integer default 100,
  p_conta_id uuid default null,
  p_model_code text default null,
  p_origem text default null,
  p_de timestamptz default null,
  p_ate timestamptz default null
)
returns table (
  id uuid,
  created_at timestamptz,
  conta_id uuid,
  conta_nome text,
  user_id uuid,
  usuario_email text,
  usuario_nome text,
  model_code text,
  model_name text,
  origem text,
  agent_domain text,
  input_tokens integer,
  output_tokens integer,
  credits_charged integer,
  preco_real_brl numeric,
  preco_consumidor_brl numeric,
  empresa_ids jsonb,
  empresa_nomes text,
  meta jsonb
)
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_cfg record;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  select * into v_cfg from public.agente_billing_config where deleted_at is null order by updated_at desc limit 1;
  return query
  select
    l.id,
    l.created_at,
    l.tenant_id,
    coalesce(c.nome, l.tenant_id::text)::text,
    l.user_id,
    u.email::text,
    coalesce(p.nome, u.email)::text,
    l.model_code,
    coalesce(m.display_name, l.model_code)::text,
    coalesce(l.meta->>'origem', l.agent_domain)::text,
    l.agent_domain,
    l.input_tokens,
    l.output_tokens,
    l.credits_charged,
    coalesce(
      (l.meta->>'preco_real_brl')::numeric,
      case
        when m.custo_input_usd_1m is null then null
        else (
          (l.input_tokens::numeric / 1000000.0) * coalesce(m.custo_input_usd_1m, 0)
          + (l.output_tokens::numeric / 1000000.0) * coalesce(m.custo_output_usd_1m, 0)
        ) * coalesce((l.meta->>'cotacao_usd_brl')::numeric, v_cfg.cotacao_usd_brl, 5.70)
      end
    ),
    coalesce(
      (l.meta->>'preco_consumidor_brl')::numeric,
      l.credits_charged::numeric * coalesce((l.meta->>'valor_credito_brl')::numeric, v_cfg.valor_credito_brl, 0.01)
    ),
    coalesce(l.meta->'empresa_ids', '[]'::jsonb),
    coalesce(l.meta->>'empresa_nomes', ''),
    l.meta
  from public.ai_usage_ledger l
  left join public.contas c on c.id = l.tenant_id
  left join auth.users u on u.id = l.user_id
  left join public.profiles p on p.id = l.user_id
  left join public.ai_models_catalog m on m.code = l.model_code
  where (p_conta_id is null or l.tenant_id = p_conta_id)
    and (p_model_code is null or l.model_code = p_model_code)
    and (p_origem is null or coalesce(l.meta->>'origem', l.agent_domain) = p_origem)
    and (p_de is null or l.created_at >= p_de)
    and (p_ate is null or l.created_at <= p_ate)
  order by l.created_at desc
  limit least(greatest(coalesce(p_limite, 100), 1), 500);
end;
$$;

create or replace function public.super_resumo_uso()
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_24 jsonb;
  v_30 jsonb;
  v_cfg jsonb;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  select jsonb_build_object(
    'creditos', coalesce(sum(credits_charged),0),
    'input_tokens', coalesce(sum(input_tokens),0),
    'output_tokens', coalesce(sum(output_tokens),0),
    'linhas', count(*)
  ) into v_24
  from public.ai_usage_ledger where created_at >= now() - interval '24 hours';

  select jsonb_build_object(
    'creditos', coalesce(sum(credits_charged),0),
    'input_tokens', coalesce(sum(input_tokens),0),
    'output_tokens', coalesce(sum(output_tokens),0),
    'linhas', count(*)
  ) into v_30
  from public.ai_usage_ledger where created_at >= now() - interval '30 days';

  select to_jsonb(c) into v_cfg
  from public.agente_billing_config c where deleted_at is null order by updated_at desc limit 1;

  return jsonb_build_object('ultimas_24h', v_24, 'ultimos_30d', v_30, 'config', v_cfg);
end;
$$;

grant execute on function private.eh_super_admin() to authenticated, service_role;
grant execute on function public.sou_super_admin() to authenticated, service_role;
grant execute on function public.super_listar_admins() to authenticated, service_role;
grant execute on function public.super_adicionar_admin(uuid) to authenticated, service_role;
grant execute on function public.super_remover_admin(uuid) to authenticated, service_role;
grant execute on function public.super_obter_billing_config() to authenticated, service_role;
grant execute on function public.super_salvar_billing_config(numeric, numeric, numeric, integer) to authenticated, service_role;
grant execute on function public.super_recalcular_precos_catalogo() to authenticated, service_role;
grant execute on function public.super_listar_modelos() to authenticated, service_role;
grant execute on function public.agent_obter_modelo(text) to authenticated, service_role;
grant execute on function public.agent_obter_billing_config_ativa() to authenticated, service_role;
grant execute on function public.super_listar_contas_creditos() to authenticated, service_role;
grant execute on function public.super_adicionar_creditos(uuid, integer, integer, text) to authenticated, service_role;
grant execute on function public.super_retirar_creditos(uuid, integer, text) to authenticated, service_role;
grant execute on function public.agent_debitar_creditos(integer, text, text, text, integer, integer, numeric, jsonb) to authenticated, service_role;
grant execute on function public.super_listar_uso(integer, uuid, text, text, timestamptz, timestamptz) to authenticated, service_role;
grant execute on function public.super_resumo_uso() to authenticated, service_role;

-- Evita overload amb�guo no PostgREST
drop function if exists public.agent_debitar_creditos(integer, text, text, text, integer, integer, numeric);

