-- Super Admin: resumo com custo/cobrado + período + top empresas;
-- histórico de créditos; paginação (offset + total_count) nas listagens.

-- Grant passa a registrar no ledger (histórico unificado)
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

  insert into public.ai_usage_ledger (
    tenant_id, user_id, session_id, agent_domain, model_code,
    input_tokens, output_tokens, credits_charged, margin_factor, meta
  ) values (
    p_conta_id, auth.uid(), null, 'billing', null,
    0, 0, 0, 1,
    jsonb_build_object(
      'origem', 'super_admin_grant',
      'tipo', 'compra',
      'credits', p_credits,
      'bucket_id', v_id,
      'note', p_note,
      'expires_days', greatest(coalesce(p_expires_days, 30), 1)
    )
  );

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
    jsonb_build_object(
      'origem', 'super_admin_revoke',
      'tipo', 'retirada',
      'credits', v_need,
      'note', p_note
    )
  );
  return jsonb_build_object('ok', true, 'credits_removed', v_need);
end;
$$;

-- Resumo com período personalizado, custo e cobrado, top 10 empresas
drop function if exists public.super_resumo_uso();

create or replace function public.super_resumo_uso(
  p_de timestamptz default null,
  p_ate timestamptz default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_cfg record;
  v_de timestamptz := coalesce(p_de, now() - interval '30 days');
  v_ate timestamptz := coalesce(p_ate, now());
  v_periodo jsonb;
  v_24 jsonb;
  v_30 jsonb;
  v_top jsonb;
  v_cfg_json jsonb;
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;

  select * into v_cfg
  from public.agente_billing_config
  where deleted_at is null
  order by updated_at desc
  limit 1;

  select jsonb_build_object(
    'creditos', coalesce(sum(l.credits_charged), 0),
    'input_tokens', coalesce(sum(l.input_tokens), 0),
    'output_tokens', coalesce(sum(l.output_tokens), 0),
    'linhas', count(*),
    'custo_brl', coalesce(sum(
      coalesce(
        (l.meta->>'preco_real_brl')::numeric,
        case
          when m.custo_input_usd_1m is null and m.custo_output_usd_1m is null then 0
          else (
            (l.input_tokens::numeric / 1000000.0) * coalesce(m.custo_input_usd_1m, 0)
            + (l.output_tokens::numeric / 1000000.0) * coalesce(m.custo_output_usd_1m, 0)
          ) * coalesce((l.meta->>'cotacao_usd_brl')::numeric, v_cfg.cotacao_usd_brl, 5.70)
        end
      )
    ), 0),
    'cobrado_brl', coalesce(sum(
      coalesce(
        (l.meta->>'preco_consumidor_brl')::numeric,
        l.credits_charged::numeric * coalesce((l.meta->>'valor_credito_brl')::numeric, v_cfg.valor_credito_brl, 0.01)
      )
    ), 0)
  ) into v_periodo
  from public.ai_usage_ledger l
  left join public.ai_models_catalog m on m.code = l.model_code
  where l.created_at >= v_de
    and l.created_at <= v_ate
    and coalesce(l.agent_domain, '') <> 'billing'
    and coalesce(l.meta->>'origem', '') not in ('super_admin_grant', 'super_admin_revoke');

  select jsonb_build_object(
    'creditos', coalesce(sum(credits_charged),0),
    'input_tokens', coalesce(sum(input_tokens),0),
    'output_tokens', coalesce(sum(output_tokens),0),
    'linhas', count(*),
    'custo_brl', coalesce(sum((meta->>'preco_real_brl')::numeric), 0),
    'cobrado_brl', coalesce(sum(
      coalesce(
        (meta->>'preco_consumidor_brl')::numeric,
        credits_charged::numeric * coalesce(v_cfg.valor_credito_brl, 0.01)
      )
    ), 0)
  ) into v_24
  from public.ai_usage_ledger
  where created_at >= now() - interval '24 hours'
    and coalesce(agent_domain, '') <> 'billing'
    and coalesce(meta->>'origem', '') not in ('super_admin_grant', 'super_admin_revoke');

  select jsonb_build_object(
    'creditos', coalesce(sum(credits_charged),0),
    'input_tokens', coalesce(sum(input_tokens),0),
    'output_tokens', coalesce(sum(output_tokens),0),
    'linhas', count(*),
    'custo_brl', coalesce(sum((meta->>'preco_real_brl')::numeric), 0),
    'cobrado_brl', coalesce(sum(
      coalesce(
        (meta->>'preco_consumidor_brl')::numeric,
        credits_charged::numeric * coalesce(v_cfg.valor_credito_brl, 0.01)
      )
    ), 0)
  ) into v_30
  from public.ai_usage_ledger
  where created_at >= now() - interval '30 days'
    and coalesce(agent_domain, '') <> 'billing'
    and coalesce(meta->>'origem', '') not in ('super_admin_grant', 'super_admin_revoke');

  select coalesce(jsonb_agg(row_to_json(t)::jsonb), '[]'::jsonb) into v_top
  from (
    select
      x.empresa_id,
      x.empresa_nome,
      x.conta_id,
      x.conta_nome,
      x.creditos,
      x.linhas,
      x.custo_brl,
      x.cobrado_brl
    from (
      select
        coalesce(
          nullif(l.meta->'empresa_ids'->>0, '')::uuid,
          null
        ) as empresa_id,
        coalesce(
          nullif(trim(both from split_part(coalesce(l.meta->>'empresa_nomes', ''), ',', 1)), ''),
          (
            select coalesce(nullif(e.nome_fantasia, ''), e.razao_social)
            from public.empresas e
            where e.id = nullif(l.meta->'empresa_ids'->>0, '')::uuid
              and e.deleted_at is null
          ),
          c.nome,
          'Sem empresa'
        )::text as empresa_nome,
        l.tenant_id as conta_id,
        coalesce(c.nome, l.tenant_id::text)::text as conta_nome,
        coalesce(sum(l.credits_charged), 0)::integer as creditos,
        count(*)::integer as linhas,
        coalesce(sum(
          coalesce(
            (l.meta->>'preco_real_brl')::numeric,
            case
              when m.custo_input_usd_1m is null and m.custo_output_usd_1m is null then 0
              else (
                (l.input_tokens::numeric / 1000000.0) * coalesce(m.custo_input_usd_1m, 0)
                + (l.output_tokens::numeric / 1000000.0) * coalesce(m.custo_output_usd_1m, 0)
              ) * coalesce((l.meta->>'cotacao_usd_brl')::numeric, v_cfg.cotacao_usd_brl, 5.70)
            end
          )
        ), 0) as custo_brl,
        coalesce(sum(
          coalesce(
            (l.meta->>'preco_consumidor_brl')::numeric,
            l.credits_charged::numeric * coalesce((l.meta->>'valor_credito_brl')::numeric, v_cfg.valor_credito_brl, 0.01)
          )
        ), 0) as cobrado_brl
      from public.ai_usage_ledger l
      left join public.contas c on c.id = l.tenant_id
      left join public.ai_models_catalog m on m.code = l.model_code
      where l.created_at >= v_de
        and l.created_at <= v_ate
        and coalesce(l.agent_domain, '') <> 'billing'
        and coalesce(l.meta->>'origem', '') not in ('super_admin_grant', 'super_admin_revoke')
      group by 1, 2, 3, 4
    ) x
    order by x.cobrado_brl desc, x.creditos desc
    limit 10
  ) t;

  select to_jsonb(v_cfg) into v_cfg_json;

  return jsonb_build_object(
    'periodo', v_periodo,
    'de', v_de,
    'ate', v_ate,
    'ultimas_24h', v_24,
    'ultimos_30d', v_30,
    'top_empresas', v_top,
    'config', v_cfg_json
  );
end;
$$;

-- Histórico compra/retirada de créditos
create or replace function public.super_listar_historico_creditos(
  p_limite integer default 20,
  p_offset integer default 0,
  p_de timestamptz default null,
  p_ate timestamptz default null
)
returns table (
  id text,
  created_at timestamptz,
  tipo text,
  conta_id uuid,
  conta_nome text,
  credits integer,
  note text,
  origem text,
  operador_email text,
  total_count bigint
)
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_limite integer := least(greatest(coalesce(p_limite, 20), 1), 200);
  v_offset integer := greatest(coalesce(p_offset, 0), 0);
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;

  return query
  with hist as (
    -- buckets históricos (compras/grants sem ledger antigo)
    select
      ('bucket:' || b.id::text) as id,
      b.created_at,
      'compra'::text as tipo,
      b.tenant_id as conta_id,
      coalesce(c.nome, b.tenant_id::text)::text as conta_nome,
      b.credits_original as credits,
      b.note,
      coalesce(b.source, 'manual_grant')::text as origem,
      null::text as operador_email
    from public.tenant_credit_buckets b
    left join public.contas c on c.id = b.tenant_id
    where b.deleted_at is null
      and (p_de is null or b.created_at >= p_de)
      and (p_ate is null or b.created_at <= p_ate)
      and not exists (
        select 1 from public.ai_usage_ledger l
        where l.meta->>'bucket_id' = b.id::text
          and l.meta->>'origem' = 'super_admin_grant'
      )

    union all

    select
      ('ledger:' || l.id::text) as id,
      l.created_at,
      case
        when coalesce(l.meta->>'origem', '') = 'super_admin_grant' then 'compra'
        else 'retirada'
      end::text as tipo,
      l.tenant_id as conta_id,
      coalesce(c.nome, l.tenant_id::text)::text as conta_nome,
      case
        when coalesce(l.meta->>'origem', '') = 'super_admin_grant'
          then coalesce((l.meta->>'credits')::integer, 0)
        else coalesce((l.meta->>'credits')::integer, l.credits_charged, 0)
      end as credits,
      l.meta->>'note' as note,
      coalesce(l.meta->>'origem', l.agent_domain)::text as origem,
      u.email::text as operador_email
    from public.ai_usage_ledger l
    left join public.contas c on c.id = l.tenant_id
    left join auth.users u on u.id = l.user_id
    where l.agent_domain = 'billing'
      and coalesce(l.meta->>'origem', '') in ('super_admin_grant', 'super_admin_revoke')
      and (p_de is null or l.created_at >= p_de)
      and (p_ate is null or l.created_at <= p_ate)
  )
  select
    h.id,
    h.created_at,
    h.tipo,
    h.conta_id,
    h.conta_nome,
    h.credits,
    h.note,
    h.origem,
    h.operador_email,
    count(*) over() as total_count
  from hist h
  order by h.created_at desc
  limit v_limite
  offset v_offset;
end;
$$;

-- Uso com offset + total_count
drop function if exists public.super_listar_uso(integer, uuid, text, text, timestamptz, timestamptz);

create or replace function public.super_listar_uso(
  p_limite integer default 50,
  p_offset integer default 0,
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
  meta jsonb,
  total_count bigint
)
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_cfg record;
  v_limite integer := least(greatest(coalesce(p_limite, 50), 1), 200);
  v_offset integer := greatest(coalesce(p_offset, 0), 0);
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
    l.meta,
    count(*) over() as total_count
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
  limit v_limite
  offset v_offset;
end;
$$;

-- Contas com paginação
drop function if exists public.super_listar_contas_creditos();

create or replace function public.super_listar_contas_creditos(
  p_limite integer default 50,
  p_offset integer default 0
)
returns table (
  conta_id uuid,
  conta_nome text,
  saldo integer,
  buckets_ativos integer,
  total_count bigint
)
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_limite integer := least(greatest(coalesce(p_limite, 50), 1), 200);
  v_offset integer := greatest(coalesce(p_offset, 0), 0);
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
    ), 0),
    count(*) over() as total_count
  from public.contas c
  where c.deleted_at is null
  order by c.nome nulls last
  limit v_limite
  offset v_offset;
end;
$$;

-- Modelos com paginação
drop function if exists public.super_listar_modelos();

create or replace function public.super_listar_modelos(
  p_limite integer default 50,
  p_offset integer default 0
)
returns table (
  code text,
  display_name text,
  provider text,
  is_active boolean,
  is_user_selectable boolean,
  custo_input_usd_1m numeric,
  custo_output_usd_1m numeric,
  input_per_1k numeric,
  output_per_1k numeric,
  precos_modalidade jsonb,
  notas_preco text,
  category text,
  notes text,
  sort_order integer,
  total_count bigint
)
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_limite integer := least(greatest(coalesce(p_limite, 50), 1), 200);
  v_offset integer := greatest(coalesce(p_offset, 0), 0);
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  return query
  select
    m.code,
    m.display_name,
    m.provider,
    m.is_active,
    m.is_user_selectable,
    m.custo_input_usd_1m,
    m.custo_output_usd_1m,
    m.input_per_1k,
    m.output_per_1k,
    m.precos_modalidade,
    m.notas_preco,
    m.category,
    m.notes,
    m.sort_order,
    count(*) over() as total_count
  from public.ai_models_catalog m
  where m.deleted_at is null
  order by m.sort_order nulls last, m.display_name
  limit v_limite
  offset v_offset;
end;
$$;

-- Equipe com paginação
drop function if exists public.super_listar_admins();

create or replace function public.super_listar_admins(
  p_limite integer default 50,
  p_offset integer default 0
)
returns table (
  user_id uuid,
  email text,
  nome text,
  created_at timestamptz,
  total_count bigint
)
language plpgsql
security definer
set search_path = public, private
as $$
declare
  v_limite integer := least(greatest(coalesce(p_limite, 50), 1), 200);
  v_offset integer := greatest(coalesce(p_offset, 0), 0);
begin
  if not private.eh_super_admin() then raise exception 'apenas super_admin'; end if;
  return query
  select
    a.user_id,
    u.email::text,
    coalesce(p.nome, u.email)::text,
    a.created_at,
    count(*) over() as total_count
  from public.plataforma_admins a
  join auth.users u on u.id = a.user_id
  left join public.profiles p on p.id = a.user_id
  where a.deleted_at is null
  order by a.created_at
  limit v_limite
  offset v_offset;
end;
$$;

grant execute on function public.super_resumo_uso(timestamptz, timestamptz) to authenticated, service_role;
grant execute on function public.super_listar_historico_creditos(integer, integer, timestamptz, timestamptz) to authenticated, service_role;
grant execute on function public.super_listar_uso(integer, integer, uuid, text, text, timestamptz, timestamptz) to authenticated, service_role;
grant execute on function public.super_listar_contas_creditos(integer, integer) to authenticated, service_role;
grant execute on function public.super_listar_modelos(integer, integer) to authenticated, service_role;
grant execute on function public.super_listar_admins(integer, integer) to authenticated, service_role;
grant execute on function public.super_adicionar_creditos(uuid, integer, integer, text) to authenticated, service_role;
grant execute on function public.super_retirar_creditos(uuid, integer, text) to authenticated, service_role;
