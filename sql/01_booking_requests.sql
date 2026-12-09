-- Booking request triage: one table for the extracted requests (demo data only).
-- Run once in the Supabase SQL Editor.
create table if not exists booking_requests (
  id                    bigint generated always as identity primary key,
  received_at           timestamptz not null default now(),
  sender                text,
  subject               text,
  raw_email             text not null,
  origin                text,
  destination           text,
  pieces                integer,
  gross_weight_kg       numeric(10,1),
  volumetric_weight_kg  numeric(10,1),
  chargeable_weight_kg  numeric(10,1),
  commodity             text,
  dangerous_goods       text check (dangerous_goods in ('yes','no')),
  ready_date            date,
  incoterm              text,
  status                text not null check (status in ('complete','missing_info','extraction_failed')),
  missing_fields        text[] not null default '{}',
  flags                 text[] not null default '{}',
  draft_reply           text,
  extracted             jsonb
);
alter table booking_requests enable row level security;   -- only the service key (n8n) can read/write
select 'booking_requests ready' as result;
