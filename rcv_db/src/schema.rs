// @generated automatically by diesel (hand-maintained: mirrors the peewee
// models in rcv_bot/database and the 001/002 pem migrations).


diesel::table! {
    users (id) {
        /// `id` -> BIGINT UNSIGNED NOT NULL AUTO_INCREMENT
        id -> BigInt,
        /// `tele_id` -> BIGINT NOT NULL
        tele_id -> BigInt,
        /// `username` -> VARCHAR(255)
        username -> Nullable<Varchar>,
        /// `credits` -> INTEGER DEFAULT 0
        credits -> Integer,
        /// `subscription_tier` -> INTEGER DEFAULT 0
        subscription_tier -> Integer,
        /// `deleted_at` -> DATETIME
        deleted_at -> Nullable<Timestamp>,
    }
}

diesel::table! {
    polls (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `desc` -> TEXT DEFAULT ''
        desc -> Text,
        /// `close_time` -> DATETIME
        close_time -> Nullable<Timestamp>,
        /// `open_time` -> DATETIME
        open_time -> Timestamp,
        /// `closed` -> BOOLEAN DEFAULT false
        closed -> Bool,
        /// `vote_algorithm` -> SMALLINT DEFAULT 0
        vote_algorithm -> SmallInt,
        /// `open_registration` -> BOOLEAN DEFAULT false
        open_registration -> Bool,
        /// `auto_refill` -> BOOLEAN DEFAULT false
        auto_refill -> Bool,
        /// `creator_id` -> BIGINT NOT NULL (FK users.id)
        creator_id -> BigInt,
        /// `max_voters` -> INTEGER DEFAULT 10
        max_voters -> Integer,
        /// `num_voters` -> INTEGER DEFAULT 0
        num_voters -> Integer,
        /// `num_votes` -> INTEGER DEFAULT 0
        num_votes -> Integer,
        /// `deleted_voters` -> INTEGER DEFAULT 0
        deleted_voters -> Integer,
    }
}

diesel::table! {
    chatwhitelist (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `poll_id` -> INTEGER NOT NULL
        poll_id -> Integer,
        /// `chat_id` -> BIGINT NOT NULL
        chat_id -> BigInt,
        /// `broadcasted` -> BOOLEAN DEFAULT false
        broadcasted -> Bool,
    }
}

diesel::table! {
    pollvoters (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `poll_id` -> INTEGER NOT NULL
        poll_id -> Integer,
        /// `user_id` -> BIGINT (FK users.id, nullable)
        user_id -> Nullable<BigInt>,
        /// `voted` -> BOOLEAN DEFAULT false
        voted -> Bool,
    }
}

diesel::table! {
    usernamewhitelist (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `username` -> VARCHAR(255) NOT NULL
        username -> Varchar,
        /// `poll_id` -> INTEGER NOT NULL
        poll_id -> Integer,
        /// `user_id` -> BIGINT (FK users.id, nullable)
        user_id -> Nullable<BigInt>,
    }
}

diesel::table! {
    polloptions (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `poll_id` -> INTEGER NOT NULL
        poll_id -> Integer,
        /// `option_name` -> VARCHAR(255) NOT NULL
        option_name -> Varchar,
        /// `option_number` -> INTEGER NOT NULL
        option_number -> Integer,
    }
}

diesel::table! {
    voterrankings (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `poll_voter_id` -> INTEGER NOT NULL
        poll_voter_id -> Integer,
        /// `option_id` -> INTEGER
        option_id -> Nullable<Integer>,
        /// `special_value` -> INTEGER
        special_value -> Nullable<Integer>,
        /// `ranking` -> INTEGER NOT NULL
        ranking -> Integer,
    }
}

diesel::table! {
    pollwinners (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `poll_id` -> INTEGER NOT NULL
        poll_id -> Integer,
        /// `option_id` -> INTEGER
        option_id -> Nullable<Integer>,
    }
}

diesel::table! {
    callbackcontextstate (id) {
        /// `id` -> BIGINT NOT NULL AUTO_INCREMENT
        id -> BigInt,
        /// `user_id` -> BIGINT NOT NULL (FK users.id)
        user_id -> BigInt,
        /// `chat_id` -> BIGINT NOT NULL
        chat_id -> BigInt,
        /// `context_type` -> VARCHAR(255) NOT NULL
        context_type -> Varchar,
        /// `state` -> TEXT NOT NULL
        state -> Text,
        /// `last_updated_at` -> DATETIME NOT NULL
        last_updated_at -> Timestamp,
    }
}

diesel::table! {
    messagecontextstate (id) {
        /// `id` -> BIGINT NOT NULL AUTO_INCREMENT
        id -> BigInt,
        /// `user_id` -> BIGINT NOT NULL (FK users.id)
        user_id -> BigInt,
        /// `message_id` -> BIGINT NOT NULL
        message_id -> BigInt,
        /// `context_type` -> VARCHAR(255) NOT NULL
        context_type -> Varchar,
        /// `state` -> TEXT NOT NULL
        state -> Text,
        /// `last_updated_at` -> DATETIME NOT NULL
        last_updated_at -> Timestamp,
    }
}

diesel::table! {
    /// TABLE: `payments`
    payments (id) {
        /// `id` -> INTEGER NOT NULL AUTO_INCREMENT
        id -> Integer,
        /// `user_id` -> BIGINT NOT NULL
        /// (plain column in the live schema; app-level FK to users.id)
        user_id -> BigInt,
        /// `telegram_payment_charge_id` -> VARCHAR(255) NOT NULL
        telegram_payment_charge_id -> Varchar,
        /// `amount` -> INTEGER NOT NULL
        amount -> Integer,
        /// `paid` -> BOOLEAN NOT NULL
        paid -> Bool,
        /// `processed` -> BOOLEAN NOT NULL
        processed -> Bool,
        /// `invoice_payload` -> TEXT NOT NULL
        invoice_payload -> Text,
        /// `created_at` -> DATETIME NOT NULL
        created_at -> Timestamp,
        /// `refunded_at` -> DATETIME NULL
        refunded_at -> Nullable<Timestamp>,
        /// `refund_amount` -> INTEGER NOT NULL
        refund_amount -> Integer,
    }
}

diesel::table! {
    supporttickets (id) {
        /// `id` -> BIGINT NOT NULL AUTO_INCREMENT
        id -> BigInt,
        /// `info` -> TEXT NOT NULL
        info -> Text,
        /// `is_payment_support` -> BOOLEAN DEFAULT false
        is_payment_support -> Bool,
        /// `resolved` -> BOOLEAN DEFAULT false
        resolved -> Bool,
    }
}

// Foreign keys (peewee ForeignKeyField(column_name='...', on_delete='CASCADE'))
diesel::joinable!(polls -> users (creator_id));
diesel::joinable!(chatwhitelist -> polls (poll_id));
diesel::joinable!(pollvoters -> polls (poll_id));
diesel::joinable!(pollvoters -> users (user_id));
diesel::joinable!(usernamewhitelist -> polls (poll_id));
diesel::joinable!(usernamewhitelist -> users (user_id));
diesel::joinable!(polloptions -> polls (poll_id));
diesel::joinable!(voterrankings -> pollvoters (poll_voter_id));
diesel::joinable!(voterrankings -> polloptions (option_id));
diesel::joinable!(pollwinners -> polls (poll_id));
diesel::joinable!(pollwinners -> polloptions (option_id));
diesel::joinable!(callbackcontextstate -> users (user_id));
diesel::joinable!(messagecontextstate -> users (user_id));

diesel::allow_tables_to_appear_in_same_query!(
    users,
    polls,
    chatwhitelist,
    pollvoters,
    usernamewhitelist,
    polloptions,
    voterrankings,
    pollwinners,
    callbackcontextstate,
    messagecontextstate,
    payments,
    supporttickets,
);
