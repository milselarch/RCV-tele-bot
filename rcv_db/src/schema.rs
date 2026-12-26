// Hand-maintained: generated once with `diesel print-schema` against the
// production schema and then corrected by hand.
//
// Column set, nullability and column order mirror the live production schema
// (created by `database/setup.py::initialize_db` from the peewee models after
// migrations 001/002), validated against a real MariaDB instance. There are no
// audit/`created_at` columns anywhere: the only timestamp columns are
// `payments.created_at`, `polls.open_time`, `polls.close_time`,
// `users.deleted_at`, `payments.refunded_at` and the two context tables'
// `last_updated_at`.
// `voterankings` (not `voterrankings`) is the production table name.
//
// `basemodel` and `typedmodel` are *abstract* peewee mixins
// (`database/setup.py`) with no physical table, so they have no `table!`
// definition here — their `id` column is inherited by each concrete model.

diesel::table! {
    callbackcontextstate (id) {
        id -> BigInt,
        user_id -> BigInt,
        chat_id -> BigInt,
        context_type -> Varchar,
        state -> Text,
        last_updated_at -> Timestamp,
    }
}

diesel::table! {
    chatwhitelist (id) {
        id -> Integer,
        poll_id -> Integer,
        chat_id -> BigInt,
        broadcasted -> Bool,
    }
}

diesel::table! {
    messagecontextstate (id) {
        id -> BigInt,
        user_id -> BigInt,
        message_id -> BigInt,
        context_type -> Varchar,
        state -> Text,
        last_updated_at -> Timestamp,
    }
}

diesel::table! {
    payments (id) {
        id -> Integer,
        // Plain `bigint` reference in the live schema, no FK constraint.
        user_id -> BigInt,
        telegram_payment_charge_id -> Varchar,
        amount -> Integer,
        paid -> Bool,
        processed -> Bool,
        invoice_payload -> Text,
        created_at -> Timestamp,
        refunded_at -> Nullable<Timestamp>,
        refund_amount -> Integer,
    }
}

diesel::table! {
    polloptions (id) {
        id -> Integer,
        poll_id -> Integer,
        option_name -> Varchar,
        option_number -> Integer,
    }
}

diesel::table! {
    polls (id) {
        id -> Integer,
        desc -> Text,
        // NOT NULL in the live schema (peewee `default=None` does not
        // imply nullability in the DDL it emits).
        close_time -> Timestamp,
        open_time -> Timestamp,
        closed -> Bool,
        open_registration -> Bool,
        auto_refill -> Bool,
        creator_id -> BigInt,
        max_voters -> Integer,
        num_voters -> Integer,
        num_votes -> Integer,
        deleted_voters -> Integer,
        // Last in a migrated production table too: migration 002 added this
        // column with `ALTER TABLE`, which appends it (see
        // `database/schema.sql`).
        vote_algorithm -> SmallInt,
    }
}

diesel::table! {
    pollvoters (id) {
        id -> Integer,
        poll_id -> Integer,
        user_id -> Nullable<BigInt>,
        voted -> Bool,
    }
}

diesel::table! {
    pollwinners (id) {
        id -> Integer,
        poll_id -> Integer,
        option_id -> Nullable<Integer>,
    }
}

diesel::table! {
    supporttickets (id) {
        id -> BigInt,
        info -> Text,
        is_payment_support -> Bool,
        resolved -> Bool,
    }
}

diesel::table! {
    usernamewhitelist (id) {
        id -> Integer,
        username -> Varchar,
        poll_id -> Integer,
        user_id -> Nullable<BigInt>,
    }
}

diesel::table! {
    users (id) {
        id -> BigInt,
        tele_id -> BigInt,
        username -> Nullable<Varchar>,
        credits -> Integer,
        subscription_tier -> Integer,
        deleted_at -> Nullable<Timestamp>,
    }
}

diesel::table! {
    voterankings (id) {
        id -> Integer,
        poll_voter_id -> Integer,
        option_id -> Nullable<Integer>,
        special_value -> Nullable<Integer>,
        ranking -> Integer,
    }
}

diesel::joinable!(polloptions -> polls (poll_id));
diesel::joinable!(chatwhitelist -> polls (poll_id));
diesel::joinable!(pollvoters -> polls (poll_id));
diesel::joinable!(pollvoters -> users (user_id));
diesel::joinable!(pollwinners -> polls (poll_id));
diesel::joinable!(pollwinners -> polloptions (option_id));
diesel::joinable!(usernamewhitelist -> polls (poll_id));
diesel::joinable!(usernamewhitelist -> users (user_id));
diesel::joinable!(voterankings -> pollvoters (poll_voter_id));
diesel::joinable!(voterankings -> polloptions (option_id));
diesel::joinable!(callbackcontextstate -> users (user_id));
diesel::joinable!(messagecontextstate -> users (user_id));

diesel::allow_tables_to_appear_in_same_query!(
    callbackcontextstate,
    chatwhitelist,
    messagecontextstate,
    payments,
    polloptions,
    polls,
    pollvoters,
    pollwinners,
    supporttickets,
    usernamewhitelist,
    users,
    voterankings,
);
