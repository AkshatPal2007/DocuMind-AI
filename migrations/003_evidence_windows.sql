begin;

alter table public.rag_documents add column index_version integer not null default 1;
alter table public.rag_chunks add column page_offset integer check (page_offset >= 0);

create or replace function public.rag_put_document(
    p_user_id uuid, p_file_name text, p_hash text, p_size integer,
    p_pages integer, p_model text, p_chunks jsonb
) returns uuid
language plpgsql security invoker set search_path = ''
as $$
declare
    document public.rag_documents%rowtype;
    version integer := case when p_chunks->0 ? 'page_offset' then 2 else 1 end;
begin
    perform pg_advisory_xact_lock(hashtextextended('documind.documents', 0));
    select * into document from public.rag_documents
      where user_id = p_user_id and file_name = p_file_name for update;

    if found then
        if document.content_hash = p_hash and document.index_version >= version
           and (p_model is null or document.embedding_model is not distinct from p_model) then
            return document.id;
        end if;
        update public.rag_documents
          set index_version = version, content_hash = p_hash, size = p_size, pages = p_pages,
              embedding_model = p_model, chunks = jsonb_array_length(p_chunks)
          where id = document.id;
        delete from public.rag_chunks where document_id = document.id;
    else
        if (select count(*) from public.rag_documents where user_id = p_user_id) >= 20
           or (select count(*) from public.rag_documents) >= 200 then
            raise sqlstate 'PT429' using message = 'Document capacity reached.';
        end if;
        insert into public.rag_documents(user_id, file_name, content_hash, size, pages, embedding_model, chunks, index_version)
        values (p_user_id, p_file_name, p_hash, p_size, p_pages, p_model, jsonb_array_length(p_chunks), version)
        returning id into document.id;
    end if;

    insert into public.rag_chunks(document_id, user_id, position, page, content, embedding, page_offset)
    select document.id, p_user_id, chunk.position, chunk.page, chunk.content, chunk.embedding, chunk.page_offset
    from jsonb_to_recordset(p_chunks) as chunk(
        position integer, page integer, content text, embedding extensions.vector(768), page_offset integer
    );
    return document.id;
end;
$$;

create function public.rag_search_windows(
    p_query text, p_embedding extensions.vector, p_embedding_model text,
    p_file_name text, p_count integer, p_anchors text[]
) returns table(seed_rank bigint, source text, score double precision, center_pos integer, pieces jsonb)
language sql stable security invoker set search_path = ''
as $$
    with terms as (
        select string_agg(quote_literal(term), ' | ')::tsquery as any_term,
               plainto_tsquery('english', left(p_query, 2000)) as all_terms,
               phraseto_tsquery('english', left(p_query, 2000)) as phrase
        from unnest(tsvector_to_array(to_tsvector('english', left(p_query, 2000)))) as term
    ),
    scope as not materialized (
        select c.id, c.document_id, c.content, c.page, c.position, c.page_offset, c.fts, c.embedding,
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
    facet_best as (
        select distinct on (term) term, s.id
        from (select term from unnest(tsvector_to_array(to_tsvector('english', left(p_query, 2000)))) term
              order by length(term) desc, term limit 12) facets
        join scope s on s.fts @@ (quote_literal(term)::tsquery)
        cross join terms t
        order by term, ts_rank_cd(s.fts, t.any_term) desc, s.id
    ),
    lexical as (
        select s.id, row_number() over (
            order by (s.id in (select id from anchor_representatives)) desc,
                     cardinality(a.anchors) desc nulls last,
                     (s.id in (select id from facet_best)) desc,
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
        select s.document_id, s.position, s.content, s.file_name, s.page, f.score, f.id,
               f.id in (select id from anchor_winners) as covers_anchor,
               coalesce(cardinality(a.anchors), 0) as anchor_count,
               row_number() over (
                   partition by s.document_id, s.page, s.content order by f.score desc, f.id
               ) as duplicate_rank
        from fused f join scope s on s.id = f.id
        left join anchor_matches a on a.id = f.id
    ),
    seeds as (
        select r.*, row_number() over (
            order by r.covers_anchor desc, r.anchor_count desc, r.score desc, r.id
        ) as priority
        from ranked r where r.duplicate_rank = 1
        order by priority limit greatest(1, least(coalesce(p_count, 6), 20))
    )
    select s.priority, s.file_name, s.score, s.position,
           jsonb_agg(jsonb_build_object('position', c.position, 'page', c.page,
               'offset', c.page_offset, 'content', c.content) order by c.position)
    from seeds s cross join lateral (
        select n.* from public.rag_chunks n where n.document_id = s.document_id
          and n.user_id = (select auth.uid())
          and n.position between s.position - (s.priority <= 3)::int and s.position + (s.priority <= 3)::int
        union
        (select t.* from public.rag_chunks t cross join terms
         where s.priority <= 3 and t.document_id = s.document_id and t.user_id = (select auth.uid())
           and t.page = (regexp_match(s.content, '\mpage[[:space:]]+([1-9][0-9]?)\M', 'i'))[1]::integer
         order by ts_rank_cd(t.fts, terms.any_term) desc nulls last, t.position limit 1)
    ) c
    group by s.priority, s.file_name, s.score, s.position order by s.priority;
$$;

create function public.rag_reserve_spend(p_user_id uuid, p_amount integer, p_user_limit integer, p_global_limit integer)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
    today date := (now() at time zone 'UTC')::date;
begin
    if p_amount <= 0 or p_amount > least(p_user_limit, p_global_limit) then return false; end if;
    perform pg_advisory_xact_lock(hashtextextended('documind.spend', 0));
    delete from public.rag_usage where day < today and operation = 'model_usd_micro';
    if exists (select 1 from public.rag_usage where day = today and operation = 'model_usd_micro'
        and ((scope = '*' and used > p_global_limit - p_amount)
          or (scope = p_user_id::text and used > p_user_limit - p_amount))) then return false; end if;
    insert into public.rag_usage(day, operation, scope, used)
      values (today, 'model_usd_micro', '*', p_amount), (today, 'model_usd_micro', p_user_id::text, p_amount)
      on conflict (day, operation, scope) do update set used = public.rag_usage.used + excluded.used;
    return true;
end;
$$;

create function public.rag_attach_embeddings(p_user_id uuid, p_document_id uuid, p_hash text, p_model text, p_vectors jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare
    doc public.rag_documents%rowtype;
begin
    select * into doc from public.rag_documents where id = p_document_id and user_id = p_user_id for update;
    if not found or doc.content_hash <> p_hash or doc.index_version <> 2
       or doc.chunks <> jsonb_array_length(p_vectors) then return false; end if;
    update public.rag_chunks c set embedding = v.embedding::extensions.vector
      from jsonb_array_elements_text(p_vectors) with ordinality as v(embedding, ord)
      where c.document_id = doc.id and c.user_id = p_user_id and c.position = v.ord - 1;
    update public.rag_documents set embedding_model = p_model where id = doc.id;
    return true;
end;
$$;

revoke all on function public.rag_search_windows(text, extensions.vector, text, text, integer, text[]) from public, anon, authenticated;
grant execute on function public.rag_search_windows(text, extensions.vector, text, text, integer, text[]) to authenticated;
revoke all on function public.rag_reserve_spend(uuid, integer, integer, integer) from public, anon, authenticated;
grant execute on function public.rag_reserve_spend(uuid, integer, integer, integer) to service_role;
revoke all on function public.rag_attach_embeddings(uuid, uuid, text, text, jsonb) from public, anon, authenticated;
grant execute on function public.rag_attach_embeddings(uuid, uuid, text, text, jsonb) to service_role;

notify pgrst, 'reload schema';
commit;
