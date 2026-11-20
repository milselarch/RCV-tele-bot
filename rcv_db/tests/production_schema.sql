-- Production schema (from live MariaDB/peewee source of truth).
-- Applied by the integration test to a TEST database (rcv_test) before tests.


-- Drop any existing tables (reverse dependency order) so this fixture is
-- authoritative regardless of prior state in the test database.
DROP TABLE IF EXISTS voterankings;
DROP TABLE IF EXISTS pollwinners;
DROP TABLE IF EXISTS pollvoters;
DROP TABLE IF EXISTS polloptions;
DROP TABLE IF EXISTS chatwhitelist;
DROP TABLE IF EXISTS usernamewhitelist;
DROP TABLE IF EXISTS callbackcontextstate;
DROP TABLE IF EXISTS messagecontextstate;
DROP TABLE IF EXISTS payments;
DROP TABLE IF EXISTS supporttickets;
DROP TABLE IF EXISTS polls;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    id            BIGINT AUTO_INCREMENT PRIMARY KEY,
    tele_id       BIGINT NOT NULL,
    username      VARCHAR(255),
    credits       INT NOT NULL,
    subscription_tier INT NOT NULL,
    deleted_at    DATETIME,
    UNIQUE KEY users_tele_id (tele_id),
    KEY users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE polls (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    desc          TEXT NOT NULL,
    creator_id    BIGINT NOT NULL,
    max_voters    INT NOT NULL,
    num_voters    INT NOT NULL,
    num_votes     INT NOT NULL,
    deleted_voters INT NOT NULL,
    open_registration BOOL NOT NULL,
    auto_refill   BOOL NOT NULL,
    closed        BOOL NOT NULL,
    open_time     DATETIME NOT NULL,
    close_time    DATETIME NOT NULL,
    vote_algorithm SMALLINT NOT NULL,
    KEY polls_creator_id (creator_id),
    CONSTRAINT polls_ibfk_1 FOREIGN KEY (creator_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE polloptions (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    poll_id       INT NOT NULL,
    option_name   VARCHAR(255) NOT NULL,
    option_number INT NOT NULL,
    KEY polloptions_poll_id (poll_id),
    CONSTRAINT polloptions_ibfk_1 FOREIGN KEY (poll_id) REFERENCES polls (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE pollvoters (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    poll_id       INT NOT NULL,
    user_id       BIGINT,
    voted         BOOL NOT NULL,
    UNIQUE KEY pollvoters_poll_id_user_id (poll_id, user_id),
    KEY pollvoters_user_id (user_id),
    CONSTRAINT pollvoters_ibfk_1 FOREIGN KEY (poll_id) REFERENCES polls (id) ON DELETE CASCADE,
    CONSTRAINT pollvoters_ibfk_2 FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE voterankings (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    poll_voter_id   INT NOT NULL,
    option_id       INT,
    special_value   INT,
    ranking         INT NOT NULL,
    KEY voterankings_poll_voter_id (poll_voter_id),
    KEY voterankings_option_id (option_id),
    CONSTRAINT voterankings_ibfk_1 FOREIGN KEY (poll_voter_id) REFERENCES pollvoters (id) ON DELETE CASCADE,
    CONSTRAINT voterankings_ibfk_2 FOREIGN KEY (option_id) REFERENCES polloptions (id) ON DELETE CASCADE,
    CONSTRAINT chk_special_value CHECK (special_value < 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE pollwinners (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    poll_id     INT NOT NULL,
    option_id   INT,
    KEY pollwinners_poll_id (poll_id),
    KEY pollwinners_option_id (option_id),
    CONSTRAINT pollwinners_ibfk_1 FOREIGN KEY (poll_id) REFERENCES polls (id) ON DELETE CASCADE,
    CONSTRAINT pollwinners_ibfk_2 FOREIGN KEY (option_id) REFERENCES polloptions (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE chatwhitelist (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    poll_id       INT NOT NULL,
    chat_id       BIGINT NOT NULL,
    broadcasted   BOOL NOT NULL,
    UNIQUE KEY chatwhitelist_poll_id_chat_id (poll_id, chat_id),
    KEY chatwhitelist_poll_id2 (poll_id),
    CONSTRAINT chatwhitelist_ibfk_1 FOREIGN KEY (poll_id) REFERENCES polls (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE usernamewhitelist (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    poll_id     INT NOT NULL,
    username    VARCHAR(255) NOT NULL,
    user_id     BIGINT,
    UNIQUE KEY usernamewhitelist_poll_id_username (poll_id, username),
    KEY usernamewhitelist_user_id (user_id),
    CONSTRAINT usernamewhitelist_ibfk_1 FOREIGN KEY (poll_id) REFERENCES polls (id) ON DELETE CASCADE,
    CONSTRAINT usernamewhitelist_ibfk_2 FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE payments (
    id                          INT AUTO_INCREMENT PRIMARY KEY,
    user_id                     BIGINT NOT NULL,
    telegram_payment_charge_id  VARCHAR(255) NOT NULL,
    amount                      INT NOT NULL,
    paid                        BOOL NOT NULL,
    processed                   BOOL NOT NULL,
    invoice_payload             TEXT NOT NULL,
    created_at                  DATETIME NOT NULL,
    refunded_at                 DATETIME,
    refund_amount               INT NOT NULL,
    KEY payments_charge_id (telegram_payment_charge_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE supporttickets (
    id                  BIGINT AUTO_INCREMENT PRIMARY KEY,
    info                TEXT NOT NULL,
    is_payment_support  BOOL NOT NULL,
    resolved            BOOL NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE callbackcontextstate (
    id              BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id         BIGINT NOT NULL,
    chat_id         BIGINT NOT NULL,
    context_type    VARCHAR(64) NOT NULL,
    state           TEXT NOT NULL,
    last_updated_at DATETIME NOT NULL,
    KEY callbackcontextstate_user_id (user_id),
    CONSTRAINT callbackcontextstate_ibfk_1 FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE messagecontextstate (
    id              BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id         BIGINT NOT NULL,
    message_id      BIGINT NOT NULL,
    context_type    VARCHAR(64) NOT NULL,
    state           TEXT NOT NULL,
    last_updated_at DATETIME NOT NULL,
    KEY messagecontextstate_user_id (user_id),
    CONSTRAINT messagecontextstate_ibfk_1 FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
