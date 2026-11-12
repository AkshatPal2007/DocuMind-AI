begin;

create function public.rag_prepare_query(
    p_user_id uuid, p_file_name text, p_embedding_model text,
    p_user_limit integer, p_global_limit integer
) returns jsonb
language plpgsql security invoker set search_path = ''
as $$
declare
    result jsonb;
begin
    if not public.rag_take_budget(p_user_id, 'query', p_user_limit, p_global_limit) then
        return jsonb_build_object('allowed', false);
    end if;

    select jsonb_build_object(
        'allowed', true,
        'has_documents', count(*) > 0,
        'has_embeddings', coalesce(bool_or(d.embedding_model = p_embedding_model), false)
    )
    into result
    from public.rag_documents d
    where d.user_id = p_user_id and (p_file_name is null or d.file_name = p_file_name);
    return result;
end;
$$;

create function public.rag_search_evidence(
    p_query text, p_embedding extensions.vector, p_embedding_model text,
    p_file_name text, p_count integer, p_anchors text[]
) returns table(content text, source text, page integer, score double precision)
language sql stable security invoker set search_path = ''
as $$
    with terms as (
        select string_agg(quote_literal(term), ' | ')::tsquery as any_term,
               plainto_tsquery('english', left(p_query, 2000)) as all_terms,
               phraseto_tsquery('english', left(p_query, 2000)) as phrase
        from unnest(tsvector_to_array(to_tsvector('english', left(p_query, 2000)))) as term
    ),
    scope as not materialized (
        select c.id, c.document_id, c.content, c.page, c.fts, c.embedding,
               d.file_name, d.embedding_model
        from public.rag_chunks c
        join public.rag_documents d on d.id = c.document_id and d.user_id = c.user_id
        where c.user_id = (select auth.uid())
          and (p_file_name is null or d.file_name = p_file_name)
    ),
    requested_anchors as (
        select distinct anchor
        from unnest(p_anchors[1:8]) as anchor
        where length(anchor) between 1 and 25
    ),
    anchor_tokens as materialized (
        select s.id, regexp_split_to_array(
            lower(translate(s.file_name || ' ' || s.content, '‐‑‒–—−', '------')),
            '[^[:alnum:]_-]+'
        ) as tokens
        from scope s
        where exists (select 1 from requested_anchors)
    ),
    anchor_matches as (
        select s.id, array_agg(a.anchor) as anchors
        from requested_anchors a
        join anchor_tokens s on a.anchor = any (s.tokens)
        group by s.id
    ),
    anchor_representatives as (
        select distinct on (anchor) a.id
        from anchor_matches a
        join scope s on s.id = a.id
        cross join terms t
        cross join unnest(a.anchors) as anchor
        order by anchor, ts_rank_cd(s.fts, t.any_term) desc nulls last, a.id
    ),
    lexical as (
        select s.id, row_number() over (
            order by (s.id in (select id from anchor_representatives)) desc,
                     cardinality(a.anchors) desc nulls last,
                     (s.fts @@ t.phrase) desc,
                     (s.fts @@ t.all_terms) desc,
                     ts_rank_cd(s.fts, t.any_term) desc nulls last,
                     s.id
        ) as rank
        from scope s cross join terms t
        left join anchor_matches a on a.id = s.id
        where s.fts @@ t.any_term or a.id is not null
        order by rank
        limit 40
    ),
    semantic as (
        select s.id, row_number() over (
            order by s.embedding operator(extensions.<=>) p_embedding, s.id
        ) as rank
        from scope s
        where p_embedding is not null and s.embedding is not null
          and s.embedding_model = p_embedding_model
        order by rank
        limit 40
    ),
    fused as (
        select coalesce(l.id, s.id) as id,
               (coalesce(1.0 / (50 + l.rank), 0) + coalesce(1.0 / (50 + s.rank), 0))::double precision as score
        from lexical l full join semantic s on l.id = s.id
    ),
    anchor_winners as (
        select distinct on (anchor) f.id
        from anchor_matches a
        join fused f on f.id = a.id
        cross join unnest(a.anchors) as anchor
        order by anchor, f.score desc, f.id
    ),
    ranked as (
        select s.content, s.file_name, s.page, f.score, f.id,
               f.id in (select id from anchor_winners) as covers_anchor,
               coalesce(cardinality(a.anchors), 0) as anchor_count,
               row_number() over (
                   partition by s.document_id, s.page, s.content order by f.score desc, f.id
               ) as duplicate_rank
        from fused f join scope s on s.id = f.id
        left join anchor_matches a on a.id = f.id
    )
    select r.content, r.file_name, r.page, r.score
    from ranked r
    where r.duplicate_rank = 1
    order by r.covers_anchor desc, r.anchor_count desc, r.score desc, r.id
    limit greatest(1, least(coalesce(p_count, 6), 20));
$$;

revoke all on function public.rag_prepare_query(uuid, text, text, integer, integer)
    from public, anon, authenticated;
grant execute on function public.rag_prepare_query(uuid, text, text, integer, integer) to service_role;
revoke all on function public.rag_search_evidence(text, extensions.vector, text, text, integer, text[])
    from public, anon, authenticated;
grant execute on function public.rag_search_evidence(text, extensions.vector, text, text, integer, text[])
    to authenticated;

notify pgrst, 'reload schema';
commit;
