-- Selected table definitions at creation time. Reference only, not a migration.

create table public.batch_run_log (
    id bigserial primary key,
    started_at timestamp without time zone default current_timestamp,
    finished_at timestamp without time zone,
    status text not null,
    error_message text,
    constraint batch_run_log_status_check
        check (status = any (array['running'::text, 'success'::text, 'failed'::text]))
);

create table public.batch_error_log (
    id bigserial primary key,
    message_id text not null,
    error_message text not null,
    created_at timestamp without time zone default current_timestamp
);

create table public.dashboard_payment_statuses (
    event_id text primary key,
    paid boolean not null default false,
    updated_at timestamp without time zone not null default current_timestamp
);

create table public.message_management (
    id bigserial not null,
    message_id text not null,
    status text not null,
    raw_body text not null,
    received_at timestamp without time zone,
    created_at timestamp without time zone default current_timestamp,
    constraint message_management_pkey primary key (id, message_id),
    constraint message_management_status_check
        check (status = any (array['unprocessed'::text, 'processed'::text, 'error'::text]))
);

create table public.transaction_details (
    id bigserial primary key,
    message_id text,
    usage_date timestamp without time zone not null,
    amount integer not null,
    merchant text not null,
    is_edited boolean not null default false,
    created_at timestamp without time zone default current_timestamp,
    transaction_id text,
    merchant_normalized text,
    category text,
    category_source text,
    category_score double precision,
    needs_review boolean default false,
    deleted boolean not null default false,
    deleted_at timestamp without time zone,
    deletion_reason text,
    category_feedback_status text,
    category_feedback_updated_at timestamp without time zone,
    source text,
    source_record_id text,
    scope text
);

create table public.salary_payslips (
    id bigserial primary key,
    source_record_id text not null unique,
    canonical_transaction_id text not null unique,
    source_file text not null unique,
    pay_date date not null,
    employee_code text,
    employee_name text,
    net_pay integer not null,
    gross_total integer,
    deduction_total integer,
    in_kind_total integer,
    page_count integer,
    layout_version text,
    created_at timestamp without time zone default current_timestamp,
    updated_at timestamp without time zone default current_timestamp
);

create table public.salary_payslip_items (
    id bigserial primary key,
    payslip_id bigint not null references public.salary_payslips(id) on delete cascade,
    category text not null,
    item_name text not null,
    amount integer not null,
    page_no integer,
    y_top numeric(10, 3),
    source_method text
);

create table public.salary_bank_transfers (
    id bigserial primary key,
    payslip_id bigint not null references public.salary_payslips(id) on delete cascade,
    method text,
    bank text,
    branch text,
    account_type text,
    account_no text,
    amount integer,
    page_no integer
);

create table public.user_profiles (
    profile_key text primary key,
    user_name text not null,
    partner_name text not null,
    icon_image_base64 text,
    created_at timestamp without time zone not null default current_timestamp,
    updated_at timestamp without time zone not null default current_timestamp
);

create table if not exists public.groups (
    id bigserial primary key,
    group_id text not null unique,
    group_name text not null,
    active boolean not null default true,
    created_at timestamp without time zone not null default current_timestamp,
    updated_at timestamp without time zone not null default current_timestamp
);

create table if not exists public.users (
    id bigserial primary key,
    user_id text not null unique,
    email text not null,
    google_sub text,
    display_name text not null,
    avatar_image_base64 text,
    group_id text,
    active boolean not null default true,
    created_at timestamp without time zone not null default current_timestamp,
    updated_at timestamp without time zone not null default current_timestamp
);

create table public.payment_statuses (
    group_id text not null,
    payment_id text not null,
    status text not null,
    updated_by text not null,
    updated_at timestamp with time zone not null default current_timestamp,
    constraint payment_statuses_pkey primary key (group_id, payment_id),
    constraint payment_statuses_status_check check (status in ('paid', 'unpaid'))
);

create table if not exists public.card_types (
    card_type_id text primary key,
    display_name text not null,
    source_definition text not null,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint card_types_id_not_blank check (btrim(card_type_id) <> ''),
    constraint card_types_display_name_not_blank check (btrim(display_name) <> ''),
    constraint card_types_source_definition_not_blank check (btrim(source_definition) <> '')
);

create table if not exists public.card_type_gmail_targets (
    id bigint generated always as identity primary key,
    card_type_id text not null references public.card_types(card_type_id) on delete cascade,
    target_key text not null,
    gmail_query text not null,
    processed_label_name text,
    display_order integer not null default 0,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint card_type_gmail_targets_key_not_blank check (btrim(target_key) <> ''),
    constraint card_type_gmail_targets_query_not_blank check (btrim(gmail_query) <> ''),
    constraint card_type_gmail_targets_label_not_blank check (
        processed_label_name is null or btrim(processed_label_name) <> ''
    ),
    constraint card_type_gmail_targets_card_key_unique unique (card_type_id, target_key)
);

create table if not exists public.user_credit_cards (
    id bigint generated always as identity primary key,
    user_id text not null references public.users(user_id) on delete cascade,
    card_type_id text not null references public.card_types(card_type_id) on delete restrict,
    account_id text not null,
    display_name text not null,
    payment_config jsonb not null default '{}'::jsonb,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint user_credit_cards_account_id_not_blank check (btrim(account_id) <> ''),
    constraint user_credit_cards_display_name_not_blank check (btrim(display_name) <> ''),
    constraint user_credit_cards_payment_config_object check (jsonb_typeof(payment_config) = 'object'),
    constraint user_credit_cards_user_card_account_unique unique (user_id, card_type_id, account_id)
);

create table if not exists public.source_documents (
    id bigserial primary key,
    document_id text not null unique,
    owner_user_id text not null,
    group_id text not null,
    kind text not null,
    source text not null,
    external_id text not null,
    content bytea not null,
    content_sha256 text not null,
    media_type text,
    statement_batch_id text,
    superseded_by text,
    received_at timestamp without time zone,
    created_at timestamp without time zone not null default current_timestamp,
    updated_at timestamp without time zone not null default current_timestamp,
    constraint source_documents_kind_check
        check (kind = any (array['gmail'::text, 'csv'::text, 'pdf'::text])),
    constraint source_documents_owner_not_blank_check
        check (owner_user_id <> '' and group_id <> ''),
    
    
    constraint source_documents_owner_source_checksum_key
        unique (owner_user_id, source, content_sha256)
);

create table if not exists public.ingest_messages (
    owner_user_id text not null,
    message_id text not null,
    source text not null,
    status text not null,
    document_id text,
    attempts integer not null default 0,
    gmail_label_name text,
    labeled_at timestamp without time zone,
    error_message text,
    received_at timestamp without time zone,
    queued_at timestamp without time zone not null default current_timestamp,
    processed_at timestamp without time zone,
    updated_at timestamp without time zone not null default current_timestamp,
    constraint ingest_messages_pkey primary key (owner_user_id, message_id),
    constraint ingest_messages_owner_not_blank_check
        check (owner_user_id <> ''),
    
    
    
    constraint ingest_messages_status_check
        check (status = any (array['unprocessed'::text, 'ingested'::text, 'processed'::text, 'error'::text]))
);

create table if not exists public.canonical_transactions (
    id bigserial primary key,
    transaction_id text not null unique,
    owner_user_id text not null,
    group_id text not null,
    source text not null,
    source_record_id text not null,
    document_id text,
    account_id text,
    account_name text,
    occurred_at timestamp without time zone not null,
    merchant_name text not null,
    merchant_normalized text,
    amount numeric(18, 2) not null,
    currency text not null default 'JPY',
    statement_batch_id text,
    parser_version text,
    superseded_at timestamp without time zone,
    created_at timestamp without time zone not null default current_timestamp,
    updated_at timestamp without time zone not null default current_timestamp,
    constraint canonical_transactions_owner_not_blank_check
        check (owner_user_id <> '' and group_id <> ''),
    constraint canonical_transactions_owner_source_record_key
        unique (owner_user_id, source, source_record_id)
);

create table if not exists public.category_catalog (
    group_id text not null,
    key text not null,
    label text not null,
    emoji text,
    cashflow_group text not null,
    active boolean not null default true,
    sort_order integer,
    created_at timestamp without time zone not null default current_timestamp,
    updated_at timestamp without time zone not null default current_timestamp,
    constraint category_catalog_pkey primary key (group_id, key),
    constraint category_catalog_group_not_blank_check
        check (group_id <> '')
);

create table if not exists public.category_feedback (
    group_id text not null,
    merchant_normalized text not null,
    category text not null,
    status text not null,
    merchant_name text,
    actor_user_id text,
    updated_at timestamp without time zone not null default current_timestamp,
    constraint category_feedback_pkey primary key (group_id, merchant_normalized, category),
    constraint category_feedback_group_not_blank_check
        check (group_id <> ''),
    constraint category_feedback_status_check
        check (status = any (array['success'::text, 'failure'::text]))
);

create table if not exists public.ui_photos (
    photo_id text primary key,
    group_id text not null,
    filename text not null,
    media_type text not null,
    content bytea not null,
    caption text,
    sort_order integer,
    created_at timestamp without time zone not null default current_timestamp,
    constraint ui_photos_group_not_blank_check
        check (group_id <> '')
);

create table if not exists public.group_personal_ledger_grants (
    group_id         text not null references public.groups (group_id),
    viewer_user_id   text not null references public.users (user_id),
    target_user_id   text not null references public.users (user_id),
    status           text not null,
    requested_by     text references public.users (user_id),
    approver_user_id text references public.users (user_id),
    requested_at     timestamp without time zone,
    decided_at       timestamp without time zone,
    updated_at       timestamp without time zone not null default current_timestamp,
    constraint group_personal_ledger_grants_pkey
        primary key (group_id, viewer_user_id, target_user_id),
    constraint group_personal_ledger_grants_status_check
        check (status in ('disabled', 'pending', 'enabled')),
    
    
    
    constraint group_personal_ledger_grants_not_self_check
        check (viewer_user_id <> target_user_id),
    
    
    
    
    constraint group_personal_ledger_grants_pending_parties_check
        check (
            (status = 'pending') = (
                requested_by is not null
                and approver_user_id is not null
            )
        )
    
    
    
    
    
    
    
    
);

create table if not exists public.category_merchant_rules (
    group_id          text not null,
    merchant_contains text not null,
    category          text not null,
    sort_order        integer not null default 0,
    active            boolean not null default true,
    created_at        timestamp without time zone not null default current_timestamp,
    updated_at        timestamp without time zone not null default current_timestamp,
    constraint category_merchant_rules_pkey primary key (group_id, merchant_contains),
    constraint category_merchant_rules_group_not_blank check (btrim(group_id) <> ''),
    constraint category_merchant_rules_contains_not_blank check (btrim(merchant_contains) <> ''),
    constraint category_merchant_rules_category_not_blank check (btrim(category) <> '')
);

create table if not exists public.category_examples (
    group_id   text not null,
    key        text not null,
    example    text not null,
    created_at timestamp without time zone not null default current_timestamp,
    constraint category_examples_pkey primary key (group_id, key, example),
    constraint category_examples_group_not_blank check (btrim(group_id) <> ''),
    constraint category_examples_key_not_blank check (btrim(key) <> ''),
    constraint category_examples_example_not_blank check (btrim(example) <> '')
);

create table if not exists public.ingest_entry_rules (
    group_id       text not null,
    source         text not null,
    entry_contains text not null,
    
    
    fixed_amount   bigint,
    sort_order     integer not null default 0,
    active         boolean not null default true,
    note           text,
    created_at     timestamp without time zone not null default current_timestamp,
    updated_at     timestamp without time zone not null default current_timestamp,
    constraint ingest_entry_rules_pkey primary key (group_id, source, entry_contains),
    constraint ingest_entry_rules_group_not_blank check (btrim(group_id) <> ''),
    constraint ingest_entry_rules_source_not_blank check (btrim(source) <> ''),
    constraint ingest_entry_rules_contains_not_blank check (btrim(entry_contains) <> ''),
    
    constraint ingest_entry_rules_amount_positive check (fixed_amount is null or fixed_amount > 0)
);

create table if not exists public.advance_groups (
    advance_group_id      text primary key,
    group_id              text not null references public.groups (group_id),
    payer_user_id         text not null references public.users (user_id),
    total_amount          integer not null,
    member_count          integer not null,
    row_count             integer not null,
    source_transaction_id text,
    registered_by         text not null references public.users (user_id),
    registered_at         timestamp without time zone not null default current_timestamp,
    constraint advance_groups_total_positive_check
        check (total_amount > 0),
    constraint advance_groups_member_count_check
        check (member_count > 0),
    
    
    constraint advance_groups_row_count_check
        check (row_count > 0 and row_count <= member_count)
);

create table if not exists public.user_gmail_targets (
    id                   bigserial primary key,
    user_id              text not null references public.users (user_id),
    
    source               text not null,
    
    target_key           text not null,
    gmail_query          text not null,
    processed_label_name text,
    display_order        integer not null default 10,
    active               boolean not null default true,
    note                 text,
    created_at           timestamp with time zone not null default current_timestamp,
    updated_at           timestamp with time zone not null default current_timestamp,
    constraint user_gmail_targets_unique unique (user_id, source, target_key),
    constraint user_gmail_targets_source_not_blank check (btrim(source) <> ''),
    constraint user_gmail_targets_key_not_blank check (btrim(target_key) <> ''),
    constraint user_gmail_targets_query_not_blank check (btrim(gmail_query) <> '')
);

create table if not exists public.statement_preview_approvals (
    token_sha256      text primary key,
    
    
    asker_user_id     text not null references public.users (user_id),
    owner_user_id     text not null references public.users (user_id),
    
    
    
    
    group_id          text not null,
    source            text not null,
    batch_key         text not null,
    
    
    content_sha256    text not null,
    plan_fingerprint  text not null,
    expires_at        timestamp without time zone not null,
    consumed_at       timestamp without time zone,
    created_at        timestamp without time zone not null default current_timestamp,
    constraint statement_preview_approvals_parties_not_blank
        check (btrim(asker_user_id) <> '' and btrim(owner_user_id) <> '' and btrim(group_id) <> ''),
    constraint statement_preview_approvals_period_not_blank
        check (btrim(source) <> '' and btrim(batch_key) <> ''),
    constraint statement_preview_approvals_expiry_after_creation
        check (expires_at > created_at)
);

create table if not exists public.transaction_line_items (
    id                 bigserial primary key,
    
    transaction_id     text not null,
    group_id           text not null,
    owner_user_id      text not null,
    
    line_number        integer not null,
    name               text not null,
    amount             integer not null,

    
    category           text,
    
    category_source    text,

    
    ai_category        text,
    ai_confidence      double precision,
    
    
    ai_model           text,
    ai_prompt_version  text,

    
    confirmed_by       text,
    confirmed_at       timestamp with time zone,

    
    memo               text,

    created_at         timestamp with time zone not null default current_timestamp,
    updated_at         timestamp with time zone not null default current_timestamp,

    constraint transaction_line_items_unique unique (transaction_id, line_number),
    constraint transaction_line_items_line_positive check (line_number >= 1),
    constraint transaction_line_items_name_not_blank check (btrim(name) <> ''),
    constraint transaction_line_items_group_not_blank check (btrim(group_id) <> ''),
    
    constraint transaction_line_items_confirmed_together
        check ((confirmed_by is null) = (confirmed_at is null))
);

create table if not exists public.receipts (
    receipt_id      text primary key,
    group_id        text not null,
    owner_user_id   text not null,

    
    object_name     text not null,
    content_type    text not null,
    byte_size       bigint not null,
    
    content_sha256  text not null,

    
    transaction_id  text,

    uploaded_at     timestamp with time zone not null default current_timestamp,
    created_at      timestamp with time zone not null default current_timestamp,
    updated_at      timestamp with time zone not null default current_timestamp,

    
    
    constraint receipts_same_bytes_once unique (owner_user_id, content_sha256),
    constraint receipts_group_not_blank check (btrim(group_id) <> ''),
    constraint receipts_object_not_blank check (btrim(object_name) <> ''),
    constraint receipts_size_positive check (byte_size > 0)
);

create table if not exists public.nl_statement_uploads (
    upload_id         text primary key,
    
    
    
    
    asker_user_id     text not null references public.users (user_id),
    owner_user_id     text not null references public.users (user_id),
    
    
    
    group_id          text not null,
    source            text not null,
    
    
    scope             text not null,
    
    
    content_sha256    text not null,
    parser_version    text not null,
    
    
    
    validated_rows    jsonb,
    row_count         integer not null,
    total_amount      bigint not null,
    state             text not null,
    
    
    
    inserted_count    integer,
    
    already_present_count integer,
    transaction_ids   jsonb,
    
    
    months            jsonb,
    registered_at     timestamp without time zone,
    expires_at        timestamp without time zone not null,
    created_at        timestamp without time zone not null default current_timestamp,
    constraint nl_statement_uploads_parties_not_blank
        check (btrim(asker_user_id) <> '' and btrim(owner_user_id) <> '' and btrim(group_id) <> ''),
    
    
    
    
    
    
    
    constraint nl_statement_uploads_scope_known
        check (scope = any (array['shared'::text, 'personal'::text])),
    
    
    
    constraint nl_statement_uploads_state_known
        check (state = any (array['validated'::text, 'registered'::text])),
    
    constraint nl_statement_uploads_unregistered_holds_its_rows
        check (registered_at is not null or validated_rows is not null),
    
    
    constraint nl_statement_uploads_registered_carries_its_result
        check (
            (state <> 'registered' and registered_at is null and inserted_count is null and months is null)
            or (state = 'registered' and registered_at is not null and inserted_count is not null
                and months is not null)
        )
    
    
    
    
    
);

create table if not exists public.household_cards (
    card_id       text primary key,
    
    
    
    group_id      text not null,
    card_type_id  text not null references public.card_types (card_type_id),
    label         text not null,
    active        boolean not null default true,
    created_at    timestamp without time zone not null default current_timestamp,
    constraint household_cards_not_blank
        check (btrim(card_id) <> '' and btrim(group_id) <> '' and btrim(label) <> ''),
    
    
    constraint household_cards_card_type_key unique (card_id, card_type_id),
    constraint household_cards_card_group_key unique (card_id, group_id)
);

create table if not exists public.household_card_members (
    card_id       text not null,
    user_id       text not null,
    card_type_id  text not null,
    account_id    text not null,
    primary key (user_id, card_type_id, account_id),
    
    constraint household_card_members_card_of_the_same_type
        foreign key (card_id, card_type_id)
        references public.household_cards (card_id, card_type_id),
    constraint household_card_members_names_a_user_card
        foreign key (user_id, card_type_id, account_id)
        references public.user_credit_cards (user_id, card_type_id, account_id)
);

create table if not exists public.household_card_sections (
    card_id             text not null references public.household_cards (card_id),
    section_fingerprint text not null,
    primary key (card_id, section_fingerprint),
    constraint household_card_sections_fingerprint_shape
        check (section_fingerprint ~ '^[0-9a-f]{32}$')
);

create table if not exists public.nl_reconciliation_plans (
    plan_id             text primary key,
    asker_user_id       text not null references public.users (user_id),
    group_id            text not null,
    card_id             text not null,
    currency            text not null,
    
    payment_month       date not null,
    content_sha256      text not null,
    parser_version      text not null,
    rule_version        text not null,
    preview_version     integer not null default 1,
    window_from         date not null,
    window_to_exclusive date not null,
    lines               jsonb not null,
    matching            jsonb not null,
    
    
    population_digest   text not null,
    blocked_reasons     jsonb not null default '[]'::jsonb,
    state               text not null,
    expires_at          timestamp without time zone not null,
    created_at          timestamp without time zone not null default current_timestamp,
    constraint nl_reconciliation_plans_parties_not_blank
        check (btrim(asker_user_id) <> '' and btrim(group_id) <> ''),
    
    constraint nl_reconciliation_plans_card_of_the_same_group
        foreign key (card_id, group_id)
        references public.household_cards (card_id, group_id),
    constraint nl_reconciliation_plans_month_is_first_day
        check (extract(day from payment_month) = 1),
    constraint nl_reconciliation_plans_window_is_ordered
        check (window_from < window_to_exclusive),
    
    constraint nl_reconciliation_plans_state_known
        check (state = any (array['compared'::text]))
    
    
);

create table if not exists public.nl_reconciliation_comparisons (
    id             bigserial primary key,
    asker_user_id  text not null references public.users (user_id),
    group_id       text not null,
    card_id        text not null,
    payment_month  date not null,
    line_count     integer not null,
    created_at     timestamp without time zone not null default current_timestamp
);

create table if not exists public.transaction_observation_links (
    id           bigint generated always as identity primary key,
    group_id     text not null,
    detail_id    bigint not null,
    canonical_id bigint not null,
    
    basis        text not null,
    created_at   timestamp without time zone not null default current_timestamp,
    
    released_at  timestamp without time zone,
    constraint transaction_observation_links_parties_not_blank
        check (btrim(group_id) <> '' and btrim(basis) <> ''),
    constraint transaction_observation_links_row_of_the_same_group
        foreign key (detail_id, group_id)
        references public.transaction_details (id, group_id) on delete cascade,
    constraint transaction_observation_links_canonical_fkey
        foreign key (canonical_id) references public.canonical_transactions (id) on delete cascade
);

create table if not exists public.nl_statements (
    id            bigint generated always as identity primary key,
    group_id      text not null,
    card_id       text not null,
    currency      text not null,
    payment_month date not null,
    created_at    timestamp without time zone not null default current_timestamp,
    constraint nl_statements_month_is_a_first_day
        check (extract(day from payment_month) = 1),
    constraint nl_statements_currency_shape
        check (currency ~ '^[A-Z]{3}$'),
    constraint nl_statements_key
        unique (group_id, card_id, currency, payment_month),
    
    constraint nl_statements_id_group_key
        unique (id, group_id),
    
    constraint nl_statements_card_of_the_same_group
        foreign key (card_id, group_id) references public.household_cards (card_id, group_id)
);

create table if not exists public.nl_statement_versions (
    id             bigint generated always as identity primary key,
    statement_id   bigint not null,
    version_no     integer not null,
    content_sha256 text not null,
    parser_version text not null,
    line_count     integer not null,
    signed_total   bigint not null,
    created_at     timestamp without time zone not null default current_timestamp,
    constraint nl_statement_versions_number_positive
        check (version_no >= 1),
    constraint nl_statement_versions_sha256_shape
        check (content_sha256 ~ '^[0-9a-f]{64}$'),
    constraint nl_statement_versions_has_lines
        check (line_count >= 1),
    constraint nl_statement_versions_parser_not_blank
        check (btrim(parser_version) <> ''),
    constraint nl_statement_versions_key
        unique (statement_id, version_no),
    constraint nl_statement_versions_id_statement_key
        unique (id, statement_id),
    constraint nl_statement_versions_statement_fkey
        foreign key (statement_id) references public.nl_statements (id)
);

create table if not exists public.nl_statement_lines (
    id            bigint generated always as identity primary key,
    statement_id  bigint not null,
    group_id      text not null,
    usage_day     date not null,
    signed_amount bigint not null,
    merchant      text not null,
    occurrence    integer not null,
    created_at    timestamp without time zone not null default current_timestamp,
    constraint nl_statement_lines_occurrence_not_negative
        check (occurrence >= 0),
    constraint nl_statement_lines_key
        unique (statement_id, usage_day, signed_amount, merchant, occurrence),
    constraint nl_statement_lines_id_group_key
        unique (id, group_id),
    constraint nl_statement_lines_id_statement_key
        unique (id, statement_id),
    constraint nl_statement_lines_statement_of_the_same_group
        foreign key (statement_id, group_id) references public.nl_statements (id, group_id)
);

create table if not exists public.nl_statement_version_lines (
    version_id   bigint not null,
    statement_id bigint not null,
    line_no      integer not null,
    line_id      bigint not null,
    constraint nl_statement_version_lines_pkey
        primary key (version_id, line_no),
    constraint nl_statement_version_lines_line_once
        unique (version_id, line_id),
    constraint nl_statement_version_lines_number_positive
        check (line_no >= 1),
    constraint nl_statement_version_lines_version_of_the_same_statement
        foreign key (version_id, statement_id) references public.nl_statement_versions (id, statement_id),
    constraint nl_statement_version_lines_line_of_the_same_statement
        foreign key (line_id, statement_id) references public.nl_statement_lines (id, statement_id)
);

create table if not exists public.nl_statement_memberships (
    id           bigint generated always as identity primary key,
    statement_id bigint not null,
    group_id     text not null,
    detail_id    bigint not null,
    line_id      bigint,
    basis        text not null,
    
    day_diff     smallint not null default 0,
    
    plan_id      text not null,
    created_at   timestamp without time zone not null default current_timestamp,
    released_at  timestamp without time zone,
    constraint nl_statement_memberships_basis_known
        check (basis = any (array['paired'::text, 'created'::text, 'reserved'::text,
                                  'kept_by_user'::text, 'kept_dependent'::text])),
    constraint nl_statement_memberships_line_goes_with_the_basis
        check ((line_id is null) = (basis = any (array['kept_by_user'::text, 'kept_dependent'::text]))),
    constraint nl_statement_memberships_plan_not_blank
        check (btrim(plan_id) <> ''),
    constraint nl_statement_memberships_statement_of_the_same_group
        foreign key (statement_id, group_id) references public.nl_statements (id, group_id),
    constraint nl_statement_memberships_detail_of_the_same_group
        foreign key (detail_id, group_id) references public.transaction_details (id, group_id),
    constraint nl_statement_memberships_line_of_the_same_statement
        foreign key (line_id, statement_id) references public.nl_statement_lines (id, statement_id)
);

create table if not exists public.nl_reconciliation_applications (
    plan_id                text primary key,
    asker_user_id          text not null references public.users (user_id),
    group_id               text not null,
    idempotency_key_sha256 text not null,
    statement_id           bigint not null,
    statement_version_no   integer not null,
    payment_month          date not null,
    created_count          integer not null,
    updated_count          integer not null,
    unchanged_count        integer not null,
    deleted_count          integer not null,
    
    updates_declined       integer not null,
    deletes_kept           integer not null,
    deletes_withheld       integer not null,
    merchants_kept         integer not null,
    lines_skipped          integer not null,
    applied_at             timestamp without time zone not null default current_timestamp,
    constraint nl_reconciliation_applications_plan_shape
        check (plan_id ~ '^nlrp_[A-Za-z0-9_-]{8,64}$'),
    constraint nl_reconciliation_applications_parties_not_blank
        check (btrim(asker_user_id) <> '' and btrim(group_id) <> ''),
    constraint nl_reconciliation_applications_key_shape
        check (idempotency_key_sha256 ~ '^[0-9a-f]{64}$'),
    constraint nl_reconciliation_applications_month_is_a_first_day
        check (extract(day from payment_month) = 1),
    constraint nl_reconciliation_applications_counts_not_negative
        check (least(created_count, updated_count, unchanged_count, deleted_count, updates_declined,
                     deletes_kept, deletes_withheld, merchants_kept, lines_skipped) >= 0),
    
    constraint nl_reconciliation_applications_statement_of_the_same_group
        foreign key (statement_id, group_id) references public.nl_statements (id, group_id),
    constraint nl_reconciliation_applications_version_of_the_statement
        foreign key (statement_id, statement_version_no)
        references public.nl_statement_versions (statement_id, version_no),
    
    constraint nl_reconciliation_applications_plan_group_key
        unique (plan_id, group_id)
);

create table if not exists public.nl_reconciliation_events (
    id           bigint generated always as identity primary key,
    plan_id      text not null,
    group_id     text not null,
    statement_id bigint not null,
    kind         text not null,
    detail_id    bigint not null,
    line_id      bigint,
    changed      text[] not null default '{}'::text[],
    created_at   timestamp without time zone not null default current_timestamp,
    constraint nl_reconciliation_events_kind_known
        check (kind = any (array['created'::text, 'updated'::text, 'adopted'::text, 'deleted'::text,
                                 'update_declined'::text, 'delete_kept'::text, 'delete_withheld'::text])),
    
    constraint nl_reconciliation_events_changed_names_only
        check (changed <@ array['merchant'::text, 'scope'::text]),
    constraint nl_reconciliation_events_application_of_the_same_group
        foreign key (plan_id, group_id) references public.nl_reconciliation_applications (plan_id, group_id),
    constraint nl_reconciliation_events_statement_of_the_same_group
        foreign key (statement_id, group_id) references public.nl_statements (id, group_id),
    constraint nl_reconciliation_events_line_of_the_same_statement
        foreign key (line_id, statement_id) references public.nl_statement_lines (id, statement_id)
);

create table if not exists public.nl_reconciliation_history_outbox (
    plan_id      text primary key,
    group_id     text not null,
    payload      jsonb not null,
    enqueued_at  timestamp without time zone not null default current_timestamp,
    exported_at  timestamp without time zone,
    attempts     integer not null default 0,
    last_failure text,
    
    constraint nl_reconciliation_history_outbox_application_of_the_same_group
        foreign key (plan_id, group_id) references public.nl_reconciliation_applications (plan_id, group_id),
    constraint nl_reconciliation_history_outbox_attempts_not_negative
        check (attempts >= 0),
    
    constraint nl_reconciliation_history_outbox_failure_is_a_known_kind
        check (last_failure is null or last_failure = any (array[
            'payload_invalid'::text, 'bigquery_rejected'::text, 'bigquery_unavailable'::text,
            'duplicate_rows'::text, 'unexpected'::text])),
    
    constraint nl_reconciliation_history_outbox_payload_names_its_plan
        check (payload ->> 'plan_id' = plan_id and payload ->> 'group_id' = group_id),
    
    constraint nl_reconciliation_history_outbox_payload_keys
        check (
            jsonb_typeof(payload) = 'object'
            and payload ?& array['schema', 'plan_id', 'group_id', 'asker_user_id', 'statement_id',
                                 'statement_version_no', 'payment_month', 'applied_at', 'counts', 'events']
            and (payload - array['schema', 'plan_id', 'group_id', 'asker_user_id', 'statement_id',
                                 'statement_version_no', 'payment_month', 'applied_at', 'counts', 'events']) = '{}'::jsonb
            and payload -> 'schema' = '1'::jsonb
        ),
    
    constraint nl_reconciliation_history_outbox_counts
        check (
            jsonb_typeof(payload -> 'counts') = 'object'
            and (payload -> 'counts') ?& array['created', 'updated', 'unchanged', 'deleted', 'updates_declined',
                                               'deletes_kept', 'deletes_withheld', 'merchants_kept', 'lines_skipped']
            and ((payload -> 'counts') - array['created', 'updated', 'unchanged', 'deleted', 'updates_declined',
                                               'deletes_kept', 'deletes_withheld', 'merchants_kept',
                                               'lines_skipped']) = '{}'::jsonb
            and not coalesce(jsonb_path_exists(payload,
                'strict $.counts.* ? (@.type() != "number" || @ < 0 || @ != @.floor())', '{}', true), true)
        ),
    
    
    constraint nl_reconciliation_history_outbox_events
        check (
            jsonb_typeof(payload -> 'events') = 'array'
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*] ? (@.type() != "object")', '{}', true), true)
            and not jsonb_path_exists(payload, '$.events[*] ? (!exists(@.kind) || !exists(@.detail_id) || !exists(@.line_id) || !exists(@.transaction_id) || !exists(@.changed))')
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].keyvalue() ? (@.key != "kind" && @.key != "detail_id" && @.key != "line_id" && @.key != "transaction_id" && @.key != "changed")', '{}', true), true)
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].kind ? (@.type() != "string" || (@ != "created" && @ != "updated" && @ != "adopted" && @ != "deleted" && @ != "update_declined" && @ != "delete_kept" && @ != "delete_withheld"))', '{}', true), true)
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].detail_id ? (@.type() != "number" || @ != @.floor() || @ < 1)', '{}', true), true)
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].line_id ? (@.type() != "null" && (@.type() != "number" || @ != @.floor() || @ < 1))', '{}', true), true)
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].transaction_id ? (@.type() != "null" && (@.type() != "string" || !(@ like_regex "^[A-Za-z0-9_-]{1,128}$")))', '{}', true), true)
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].changed ? (@.type() != "array")', '{}', true), true)
            and not coalesce(jsonb_path_exists(payload,
                'strict $.events[*].changed[*] ? (@.type() != "string" || (@ != "merchant" && @ != "scope"))', '{}', true), true)
        ),
    
    constraint nl_reconciliation_history_outbox_scalars
        check (
            jsonb_typeof(payload -> 'plan_id') = 'string'
            and jsonb_typeof(payload -> 'group_id') = 'string'
            and jsonb_typeof(payload -> 'asker_user_id') = 'string'
            
            and jsonb_typeof(payload -> 'statement_id') = 'number'
            and (payload ->> 'statement_id') ~ '^[1-9][0-9]*$'
            and jsonb_typeof(payload -> 'statement_version_no') = 'number'
            and (payload ->> 'statement_version_no') ~ '^[1-9][0-9]*$'
            and jsonb_typeof(payload -> 'payment_month') = 'string'
            and (payload ->> 'payment_month') ~ '^[0-9]{4}-(0[1-9]|1[0-2])-01$'
            and jsonb_typeof(payload -> 'applied_at') = 'string'
            
            and (payload ->> 'applied_at')
                ~ '^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{6}Z$'
            and (payload ->> 'asker_user_id') ~ '^[A-Za-z0-9_-]{1,128}$'
        )
);

create table if not exists public.old_nl_sign_corrections (
    canonical_id bigint primary key references public.canonical_transactions (id) on delete cascade,
    group_id text not null,
    old_amount numeric not null,
    new_amount numeric not null,
    corrected_at timestamp with time zone not null default current_timestamp,
    constraint old_nl_sign_corrections_is_a_flip check (new_amount = - old_amount)
);

create table if not exists public.transaction_ownership_events (
    id             bigint generated always as identity primary key,
    group_id       text not null,
    transaction_id text not null,
    actor_user_id  text not null,
    
    from_scope     text,
    from_owner     text not null,
    to_scope       text not null,
    to_owner       text not null,
    created_at     timestamp without time zone not null default current_timestamp,
    constraint transaction_ownership_events_scopes_known
        check ((from_scope is null or from_scope = any (array['shared'::text, 'personal'::text]))
               and to_scope = any (array['shared'::text, 'personal'::text]))
);

create table if not exists public.rent_properties (
    property_id           text primary key,
    group_id              text not null references public.groups (group_id),
    property_name         text not null,
    rent_amount           integer not null,
    due_day               smallint not null default 27,
    transfer_account_name text not null,
    start_month           date not null,
    active                boolean not null default true,
    created_at            timestamp without time zone not null default current_timestamp,
    updated_at            timestamp without time zone not null default current_timestamp,
    constraint rent_properties_id_shape check (property_id ~ '^[a-z0-9][a-z0-9-]{0,62}$'),
    constraint rent_properties_amount_positive check (rent_amount > 0),
    constraint rent_properties_due_day_in_month check (due_day between 1 and 31),
    constraint rent_properties_start_is_a_month check (extract(day from start_month) = 1),
    constraint rent_properties_name_present check (length(btrim(property_name)) > 0),
    constraint rent_properties_account_present check (length(btrim(transfer_account_name)) > 0)
);

create table if not exists public.rent_property_shares (
    property_id text not null references public.rent_properties (property_id) on delete cascade,
    user_id     text not null references public.users (user_id),
    ratio_bp    integer not null,
    primary key (property_id, user_id),
    constraint rent_property_shares_ratio_range check (ratio_bp > 0 and ratio_bp <= 10000)
);
