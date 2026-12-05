-- Evita overload ambíguo no PostgREST (assinatura antiga sem p_meta)
drop function if exists public.agent_debitar_creditos(integer, text, text, text, integer, integer, numeric);
grant execute on function public.agent_debitar_creditos(integer, text, text, text, integer, integer, numeric, jsonb) to authenticated, service_role;
