-- Renomear sessão do chat + salvar chunks de conhecimento (RAG) + busca multi-termo.

create or replace function public.agent_renomear_sessao(
  p_id uuid,
  p_title text
)
returns public.agent_chat_sessions
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_clean text := left(trim(coalesce(p_title, '')), 120);
  r public.agent_chat_sessions;
begin
  if v_uid is null then
    raise exception 'não autenticado';
  end if;
  if v_clean = '' then
    raise exception 'título obrigatório';
  end if;
  select m.conta_id into v_conta
  from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null
  limit 1;
  if v_conta is null then
    raise exception 'sem conta';
  end if;

  update public.agent_chat_sessions s
  set title = v_clean,
      updated_at = now()
  where s.id = p_id
    and s.tenant_id = v_conta
    and s.user_id = v_uid
    and s.deleted_at is null
  returning * into r;

  if not found then
    raise exception 'sessão não encontrada';
  end if;
  return r;
end;
$$;

create or replace function public.agent_salvar_chunks_doc(
  p_doc_id uuid,
  p_chunks text[]
)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_idx integer := 0;
  v_chunk text;
  v_saved integer := 0;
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

  if not exists (
    select 1 from public.agent_knowledge_docs d
    where d.id = p_doc_id and d.tenant_id = v_conta and d.deleted_at is null
  ) then
    raise exception 'documento não encontrado';
  end if;

  update public.agent_knowledge_chunks c
  set deleted_at = now(), deleted_by = v_uid
  where c.doc_id = p_doc_id and c.tenant_id = v_conta and c.deleted_at is null;

  if p_chunks is not null then
    foreach v_chunk in array p_chunks loop
      v_chunk := trim(coalesce(v_chunk, ''));
      if v_chunk <> '' then
        v_idx := v_idx + 1;
        insert into public.agent_knowledge_chunks(doc_id, tenant_id, chunk_index, content)
        values (p_doc_id, v_conta, v_idx, left(v_chunk, 4000));
        v_saved := v_saved + 1;
      end if;
    end loop;
  end if;

  update public.agent_knowledge_docs d
  set status = case when v_saved > 0 then 'indexed' else d.status end
  where d.id = p_doc_id and d.tenant_id = v_conta and d.deleted_at is null;

  return v_saved;
end;
$$;

create or replace function public.buscar_base_conhecimento(
  p_consulta text,
  p_dominio text default 'vendas'
)
returns table(id uuid, doc_id uuid, chunk_index integer, content text)
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_q text := trim(coalesce(p_consulta, ''));
  v_terms text[];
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

  select array_agg(t) into v_terms
  from (
    select distinct lower(w) as t
    from regexp_split_to_table(v_q, '[^[:alnum:]áàâãéêíóôõúçÁÀÂÃÉÊÍÓÔÕÚÇ]+') as w
    where length(w) >= 3
    limit 6
  ) s;

  return query
  select c.id, c.doc_id, c.chunk_index, c.content
  from public.agent_knowledge_chunks c
  join public.agent_knowledge_docs d on d.id = c.doc_id and d.deleted_at is null
  where c.tenant_id = v_conta
    and c.deleted_at is null
    and (p_dominio is null or d.domain = p_dominio)
    and (
      v_q = ''
      or c.content ilike '%' || v_q || '%'
      or d.title ilike '%' || v_q || '%'
      or (
        v_terms is not null
        and exists (
          select 1 from unnest(v_terms) term
          where c.content ilike '%' || term || '%' or d.title ilike '%' || term || '%'
        )
      )
    )
  order by
    case when v_q <> '' and c.content ilike '%' || v_q || '%' then 0 else 1 end,
    d.created_at desc,
    c.chunk_index asc
  limit 8;
end;
$$;

grant execute on function public.agent_renomear_sessao(uuid, text) to authenticated, service_role;
grant execute on function public.agent_salvar_chunks_doc(uuid, text[]) to authenticated, service_role;
grant execute on function public.buscar_base_conhecimento(text, text) to authenticated, service_role;
