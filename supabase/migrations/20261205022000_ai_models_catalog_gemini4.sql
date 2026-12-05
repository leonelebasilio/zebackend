-- Catálogo Gemini atualizado + default custo-benefício: gemini-4-hydrogen

alter table public.ai_models_catalog
  add column if not exists category text not null default 'chat',
  add column if not exists notes text null,
  add column if not exists sort_order int not null default 100;

update public.ai_models_catalog
set is_active = false, is_user_selectable = false, deleted_at = coalesce(deleted_at, now())
where code in ('gemini-2.0-flash', 'gemini-2.0-flash-lite', 'gemini-2.5-pro');

insert into public.ai_models_catalog as t (
  code, display_name, provider, is_active, is_user_selectable,
  input_per_1k, output_per_1k, category, notes, sort_order
) values
  ('gemini-4-hydrogen', 'Gemini 4 Hydrogen', 'google', true, true, 0.08, 0.32, 'chat',
   'Padrão recomendado: rápido, econômico, agentes e multimodal geral.', 10),
  ('gemini-4-neon', 'Gemini 4 Neon', 'google', true, true, 0.20, 0.80, 'chat',
   'Fronteira com bom equilíbrio velocidade/custo para agentes complexos.', 20),
  ('gemini-4-carbon', 'Gemini 4 Carbon', 'google', true, true, 1.00, 4.00, 'chat',
   'Raciocínio máximo: engenharia complexa, pesquisa, cibersegurança.', 30),
  ('gemini-3.5-flash-lite', 'Gemini 3.5 Flash-Lite', 'google', true, true, 0.03, 0.12, 'chat',
   'Ultra-rápido e barato: alto volume, extração e tarefas simples.', 40),
  ('gemini-2.5-flash-lite', 'Gemini 2.5 Flash-Lite', 'google', true, true, 0.04, 0.15, 'chat',
   'Legado econômico da geração anterior.', 50),
  ('gemini-embedding-2', 'Gemini Embedding 2', 'google', true, false, 0.02, 0, 'embedding',
   'Embedding multimodal (texto, imagem, PDF, áudio, vídeo) para RAG.', 60),
  ('gemini-embedding-001', 'Gemini Embedding', 'google', true, false, 0.01, 0, 'embedding',
   'Embedding focado em texto para RAG e classificação.', 70),
  ('gemini-decision-1', 'Gemini Decision 1', 'google', true, false, 0.05, 0, 'decision',
   'Classificação, roteamento e guardrails com probabilidades calibradas.', 80),
  ('gemini-4-live', 'Gemini 4 Live', 'google', true, false, 0.30, 1.20, 'live',
   'Áudio/vídeo bidirecional em tempo real.', 90),
  ('gemini-3.5-transcribe', 'Gemini 3.5 Transcribe', 'google', true, false, 0.06, 0, 'audio',
   'Transcrição de áudio em lote.', 100),
  ('gemini-3.5-transcribe-live', 'Gemini 3.5 Transcribe Live', 'google', true, false, 0.08, 0, 'audio',
   'Transcrição de áudio em tempo real.', 110),
  ('gemini-nano-banana-2.1', 'Nano Banana 2.1', 'google', true, false, 0.10, 0.40, 'image',
   'Geração/edição de imagens com alto custo-benefício.', 120),
  ('gemini-3-pro-image', 'Nano Banana Pro', 'google', true, false, 0.40, 1.60, 'image',
   'Imagens profissionais, design e texto preciso.', 130),
  ('gemini-3.1-flash-image', 'Nano Banana 2', 'google', true, false, 0.12, 0.48, 'image',
   'Geração rápida de imagens (geração anterior).', 140),
  ('gemini-3.1-flash-lite-image', 'Nano Banana 2 Lite', 'google', true, false, 0.06, 0.24, 'image',
   'Imagens com latência ultrabaixa / alto volume.', 150),
  ('gemini-omni-1.2-flash', 'Gemini Omni Flash', 'google', true, false, 0.50, 2.00, 'video',
   'Geração e edição de vídeo com áudio.', 160),
  ('lyria-3.5', 'Lyria 3.5', 'google', true, false, 0.40, 1.60, 'music',
   'Geração de músicas a partir de texto ou imagem.', 170),
  ('gemini-robotics-er-2-preview', 'Gemini Robotics ER 2', 'google', true, false, 0.80, 3.20, 'robotics',
   'Raciocínio espacial / robótica (preview).', 180)
on conflict (code) do update set
  display_name = excluded.display_name,
  provider = excluded.provider,
  is_active = excluded.is_active,
  is_user_selectable = excluded.is_user_selectable,
  input_per_1k = excluded.input_per_1k,
  output_per_1k = excluded.output_per_1k,
  category = excluded.category,
  notes = excluded.notes,
  sort_order = excluded.sort_order,
  deleted_at = null;

update public.agent_configs
set model_code = 'gemini-4-hydrogen', updated_at = now()
where deleted_at is null
  and (model_code is null or model_code in ('gemini-2.0-flash', 'gemini-2.0-flash-lite', 'gemini-2.5-pro'));

create or replace function public.agent_listar_modelos()
returns setof public.ai_models_catalog
language sql
security definer
set search_path = public
as $$
  select * from public.ai_models_catalog
  where deleted_at is null and is_active = true
  order by sort_order asc, display_name asc;
$$;
