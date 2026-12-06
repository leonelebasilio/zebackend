-- Config da Conversa ao Vivo por empresa (voz, personagem, saudação).
-- Espelho da migration aplicada no projeto Supabase (Ze Agente).
create table if not exists public.agent_live_config_empresa (
  id uuid primary key default gen_random_uuid(),
  empresa_id uuid not null references public.empresas(id),
  conta_id uuid not null references public.contas(id),
  voice_name text not null default 'Aoede',
  character_name text not null default 'Zé',
  persona_text text not null default '',
  greeting_text text not null default '',
  language_code text not null default 'pt-BR',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz null,
  deleted_by uuid null references auth.users(id)
);

create unique index if not exists agent_live_config_empresa_ativa_uidx
  on public.agent_live_config_empresa (empresa_id)
  where deleted_at is null;

create index if not exists agent_live_config_empresa_conta_idx
  on public.agent_live_config_empresa (conta_id)
  where deleted_at is null;

alter table public.agent_live_config_empresa enable row level security;

revoke all on table public.agent_live_config_empresa from anon, authenticated;

create or replace function private.agent_live_voice_ok(p_voice text)
returns boolean
language sql
immutable
set search_path to 'public'
as $$
  select lower(coalesce(nullif(trim(p_voice), ''), 'aoede')) in (
    'aoede','charon','fenrir','kore','leda','orus','puck','zephyr',
    'achernar','achird','algenib','algieba','alnilam','autonoe',
    'callirrhoe','despina','enceladus','erinome','gacrux','iapetus',
    'laomedeia','rasalgethi','sadachbia','schedar','sulafat','umbriel',
    'vindemiatrix'
  );
$$;

create or replace function public.agent_obter_live_config(p_empresa_id uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to 'public', 'private'
as $$
declare
  v_uid uuid := auth.uid();
  v_conta uuid;
  v_emp public.empresas;
  r public.agent_live_config_empresa;
begin
  if v_uid is null then
    raise exception 'não autenticado';
  end if;
  if p_empresa_id is null then
    raise exception 'empresa obrigatória';
  end if;

  select m.conta_id into v_conta
  from public.membros_conta m
  where m.user_id = v_uid and m.deleted_at is null
  limit 1;
  if v_conta is null then
    raise exception 'sem conta';
  end if;

  select * into v_emp
  from public.empresas e
  where e.id = p_empresa_id and e.deleted_at is null;
  if not found or v_emp.conta_id is distinct from v_conta then
    raise exception 'empresa inválida';
  end if;

  select * into r
  from public.agent_live_config_empresa c
  where c.empresa_id = p_empresa_id and c.deleted_at is null
  limit 1;

  if not found then
    return jsonb_build_object(
      'empresa_id', p_empresa_id,
      'conta_id', v_conta,
      'voice_name', 'Aoede',
      'character_name', 'Zé',
      'persona_text', '',
      'greeting_text', '',
      'language_code', 'pt-BR'
    );
  end if;

  return jsonb_build_object(
    'id', r.id,
    'empresa_id', r.empresa_id,
    'conta_id', r.conta_id,
    'voice_name', r.voice_name,
    'character_name', r.character_name,
    'persona_text', r.persona_text,
    'greeting_text', r.greeting_text,
    'language_code', r.language_code,
    'updated_at', r.updated_at
  );
end;
$$;

create or replace function public.agent_salvar_live_config(
  p_empresa_id uuid,
  p_voice_name text default 'Aoede',
  p_character_name text default 'Zé',
  p_persona_text text default '',
  p_greeting_text text default '',
  p_language_code text default 'pt-BR'
)
returns jsonb
language plpgsql
security definer
set search_path to 'public', 'private'
as $$
declare
  v_uid uuid := auth.uid();
  v_emp public.empresas;
  v_voice text := coalesce(nullif(trim(p_voice_name), ''), 'Aoede');
  v_char text := left(coalesce(nullif(trim(p_character_name), ''), 'Zé'), 40);
  v_persona text := left(coalesce(p_persona_text, ''), 2000);
  v_greet text := left(coalesce(p_greeting_text, ''), 500);
  v_lang text := left(coalesce(nullif(trim(p_language_code), ''), 'pt-BR'), 16);
  v_id uuid;
begin
  if v_uid is null then
    raise exception 'não autenticado';
  end if;
  if p_empresa_id is null then
    raise exception 'empresa obrigatória';
  end if;

  select * into v_emp
  from public.empresas e
  where e.id = p_empresa_id and e.deleted_at is null;
  if not found then
    raise exception 'empresa inválida';
  end if;

  if not private.eh_admin_conta(v_emp.conta_id) then
    raise exception 'Apenas administrador configura a conversa ao vivo';
  end if;

  if not private.agent_live_voice_ok(v_voice) then
    raise exception 'voz inválida: %', v_voice;
  end if;

  case lower(v_voice)
    when 'aoede' then v_voice := 'Aoede';
    when 'charon' then v_voice := 'Charon';
    when 'fenrir' then v_voice := 'Fenrir';
    when 'kore' then v_voice := 'Kore';
    when 'leda' then v_voice := 'Leda';
    when 'orus' then v_voice := 'Orus';
    when 'puck' then v_voice := 'Puck';
    when 'zephyr' then v_voice := 'Zephyr';
    when 'achernar' then v_voice := 'Achernar';
    when 'achird' then v_voice := 'Achird';
    when 'algenib' then v_voice := 'Algenib';
    when 'algieba' then v_voice := 'Algieba';
    when 'alnilam' then v_voice := 'Alnilam';
    when 'autonoe' then v_voice := 'Autonoe';
    when 'callirrhoe' then v_voice := 'Callirrhoe';
    when 'despina' then v_voice := 'Despina';
    when 'enceladus' then v_voice := 'Enceladus';
    when 'erinome' then v_voice := 'Erinome';
    when 'gacrux' then v_voice := 'Gacrux';
    when 'iapetus' then v_voice := 'Iapetus';
    when 'laomedeia' then v_voice := 'Laomedeia';
    when 'rasalgethi' then v_voice := 'Rasalgethi';
    when 'sadachbia' then v_voice := 'Sadachbia';
    when 'schedar' then v_voice := 'Schedar';
    when 'sulafat' then v_voice := 'Sulafat';
    when 'umbriel' then v_voice := 'Umbriel';
    when 'vindemiatrix' then v_voice := 'Vindemiatrix';
    else v_voice := initcap(lower(v_voice));
  end case;

  insert into public.agent_live_config_empresa (
    empresa_id, conta_id, voice_name, character_name, persona_text, greeting_text, language_code
  ) values (
    p_empresa_id, v_emp.conta_id, v_voice, v_char, v_persona, v_greet, v_lang
  )
  on conflict (empresa_id) where deleted_at is null do update set
    voice_name = excluded.voice_name,
    character_name = excluded.character_name,
    persona_text = excluded.persona_text,
    greeting_text = excluded.greeting_text,
    language_code = excluded.language_code,
    updated_at = now()
  returning id into v_id;

  return public.agent_obter_live_config(p_empresa_id);
end;
$$;

grant execute on function public.agent_obter_live_config(uuid) to authenticated, service_role;
grant execute on function public.agent_salvar_live_config(uuid, text, text, text, text, text) to authenticated, service_role;
