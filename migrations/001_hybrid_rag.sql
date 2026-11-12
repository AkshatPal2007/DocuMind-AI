begin;

create schema if not exists extensions;
create extension if not exists vector with schema extensions;
grant usage on schema extensions to authenticated, service_role;

create table public.rag_documents (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    file_name text not null check (length(file_name) between 1 and 255),
    content_hash text not null check (content_hash ~ '^[0-9a-f]{64}$'),
    embedding_model text,
    size integer not null check (size between 1 and 5242880),
    pages integer not null check (pages between 1 and 80),
    chunks integer not null check (chunks between 1 and 100),
    created_at timestamptz not null default now(),
    unique (user_id, file_name),
    unique (id, user_id)
);

create table public.rag_chunks (
    id bigint generated always as identity primary key,
    document_id uuid not null,
    user_id uuid not null,
    position integer not null,
    page integer check (page >= 1),
    content text not null check (length(content) between 1 and 1100),
    embedding extensions.vector(768),
    fts tsvector generated always as (to_tsvector('english', content)) stored,
    foreign key (document_id, user_id)
        references public.rag_documents (id, user_id) on delete cascade,
    unique (document_id, position)
);

create index rag_chunks_user_idx on public.rag_chunks (user_id);
create index rag_chunks_fts_idx on public.rag_chunks using gin (fts);

create table public.rag_usage (
    day date not null,
    operation text not null,
    scope text not null,
    used integer not null,
    primary key (day, operation, scope)
);

alter table public.rag_documents enable row level security;
alter table public.rag_chunks enable row level security;
alter table public.rag_usage enable row level security;

create policy rag_documents_owner on public.rag_documents for select
    to authenticated using (user_id = (select auth.uid()));
create policy rag_chunks_owner on public.rag_chunks for select
    to authenticated using (user_id = (select auth.uid()));

revoke all on public.rag_documents, public.rag_chunks, public.rag_usage
    from public, anon, authenticated;
grant select on public.rag_documents, public.rag_chunks to authenticated;
grant select, insert, update, delete on public.rag_documents, public.rag_chunks, public.rag_usage
    to service_role;
grant usage on sequence public.rag_chunks_id_seq to service_role;

create function public.rag_search(
    p_query text, p_embedding extensions.vector, p_embedding_model text,
    p_file_name text, p_count integer
) returns table(content text, source text, page integer, score double precision)
language sql stable security invoker set search_path = ''
as $$
    with terms as (
        select string_agg(quote_literal(term), ' | ')::tsquery as query
        from unnest(tsvector_to_array(to_tsvector('english', left(p_query, 2000)))) as term
    ),
    lexical as (
        select c.id, row_number() over (order by ts_rank_cd(c.fts, terms.query) desc, c.id) as rank
        from public.rag_chunks c
        join public.rag_documents d on d.id = c.document_id and d.user_id = c.user_id
        cross join terms
        where c.user_id = (select auth.uid())
          and (p_file_name is null or d.file_name = p_file_name)
          and c.fts @@ terms.query
        order by rank
        limit 40
    ),
    semantic as (
        select c.id, row_number() over (
            order by c.embedding operator(extensions.<=>) p_embedding, c.id
        ) as rank
        from public.rag_chunks c
        join public.rag_documents d on d.id = c.document_id and d.user_id = c.user_id
        where c.user_id = (select auth.uid())
          and (p_file_name is null or d.file_name = p_file_name)
          and p_embedding is not null and c.embedding is not null
          and d.embedding_model = p_embedding_model
        order by rank
        limit 40
    )
    select c.content, d.file_name, c.page,
           coalesce(1.0 / (50 + l.rank), 0)::double precision +
           coalesce(1.0 / (50 + s.rank), 0)::double precision as score
    from lexical l full join semantic s on l.id = s.id
    join public.rag_chunks c on c.id = coalesce(l.id, s.id)
    join public.rag_documents d on d.id = c.document_id and d.user_id = c.user_id
    order by score desc, c.id
    limit greatest(1, least(coalesce(p_count, 6), 20));
$$;

create function public.rag_put_document(
    p_user_id uuid, p_file_name text, p_hash text, p_size integer,
    p_pages integer, p_model text, p_chunks jsonb
) returns uuid
language plpgsql security invoker set search_path = ''
as $$
declare
    document public.rag_documents%rowtype;
begin
    perform pg_advisory_xact_lock(hashtextextended('documind.documents', 0));
    select * into document from public.rag_documents
      where user_id = p_user_id and file_name = p_file_name for update;

    if found then
        if document.content_hash = p_hash and document.embedding_model is not distinct from p_model then
            return document.id;
        end if;
        update public.rag_documents
          set content_hash = p_hash, size = p_size, pages = p_pages,
              embedding_model = p_model, chunks = jsonb_array_length(p_chunks)
          where id = document.id;
        delete from public.rag_chunks where document_id = document.id;
    else
        if (select count(*) from public.rag_documents where user_id = p_user_id) >= 20
           or (select count(*) from public.rag_documents) >= 200 then
            raise sqlstate 'PT429' using message = 'Document capacity reached.';
        end if;
        insert into public.rag_documents(user_id, file_name, content_hash, size, pages, embedding_model, chunks)
        values (p_user_id, p_file_name, p_hash, p_size, p_pages, p_model, jsonb_array_length(p_chunks))
        returning id into document.id;
    end if;

    insert into public.rag_chunks(document_id, user_id, position, page, content, embedding)
    select document.id, p_user_id, chunk.position, chunk.page, chunk.content, chunk.embedding
    from jsonb_to_recordset(p_chunks) as chunk(
        position integer, page integer, content text, embedding extensions.vector(768)
    );
    return document.id;
end;
$$;

create function public.rag_take_budget(
    p_user_id uuid, p_operation text, p_user_limit integer, p_global_limit integer
) returns boolean
language plpgsql security invoker set search_path = ''
as $$
declare
    today date := (now() at time zone 'UTC')::date;
    owner_scope text := p_user_id::text;
begin
    perform pg_advisory_xact_lock(hashtextextended('documind.budget.' || p_operation, 0));
    delete from public.rag_usage where day < today and operation = p_operation;

    if p_user_limit <= 0 or p_global_limit <= 0 or exists (
        select 1 from public.rag_usage
        where day = today and operation = p_operation
          and ((scope = '*' and used >= p_global_limit) or (scope = owner_scope and used >= p_user_limit))
    ) then
        return false;
    end if;

    insert into public.rag_usage(day, operation, scope, used)
    values (today, p_operation, '*', 1), (today, p_operation, owner_scope, 1)
    on conflict (day, operation, scope) do update set used = public.rag_usage.used + 1;
    return true;
end;
$$;

revoke all on function public.rag_search(text, extensions.vector, text, text, integer)
    from public, anon, authenticated;
grant execute on function public.rag_search(text, extensions.vector, text, text, integer) to authenticated;
revoke all on function public.rag_put_document(uuid, text, text, integer, integer, text, jsonb)
    from public, anon, authenticated;
grant execute on function public.rag_put_document(uuid, text, text, integer, integer, text, jsonb)
    to service_role;
revoke all on function public.rag_take_budget(uuid, text, integer, integer)
    from public, anon, authenticated;
grant execute on function public.rag_take_budget(uuid, text, integer, integer) to service_role;

notify pgrst, 'reload schema';
commit;
