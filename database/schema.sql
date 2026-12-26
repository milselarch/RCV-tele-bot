-- Authoritative schema for the rcv_bot database.
--
-- This file replaces the peewee models and `peewee-migrate` history: the
-- Python bootstrap (`database/schema.py::initialize_db`) executes it with
-- `CREATE TABLE IF NOT EXISTS`, and `rcv_db`'s integration tests drop every
-- table and replay it, so both layers are exercised against the *production*
-- column set, nullability, index and FK layout.
--
-- The statements were generated with `mysqldump --no-data` from a MariaDB
-- instance whose tables were created by the original peewee models, then
-- trimmed to the bare CREATE TABLE statements. When a column changes, edit
-- this file and `rcv_db/src/schema.rs` together.
--
-- Every timestamp column is a plain `DATETIME` (whole seconds, no time zone).
-- Both writers store UTC: see the time-zone contract in `rcv_db/README.md`.

SET FOREIGN_KEY_CHECKS = 0;
CREATE TABLE IF NOT EXISTS `callbackcontextstate` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `chat_id` bigint(20) NOT NULL,
  `context_type` varchar(255) NOT NULL,
  `state` text NOT NULL,
  `last_updated_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `callbackcontextstate_user_id` (`user_id`),
  CONSTRAINT `callbackcontextstate_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `chatwhitelist` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `poll_id` int(11) NOT NULL,
  `chat_id` bigint(20) NOT NULL,
  `broadcasted` tinyint(1) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `chatwhitelist_poll_id_chat_id` (`poll_id`,`chat_id`),
  KEY `chatwhitelist_poll_id` (`poll_id`),
  CONSTRAINT `chatwhitelist_ibfk_1` FOREIGN KEY (`poll_id`) REFERENCES `polls` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `messagecontextstate` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `message_id` bigint(20) NOT NULL,
  `context_type` varchar(255) NOT NULL,
  `state` text NOT NULL,
  `last_updated_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `messagecontextstate_user_id` (`user_id`),
  CONSTRAINT `messagecontextstate_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `payments` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `user_id` bigint(20) NOT NULL,
  `telegram_payment_charge_id` varchar(255) NOT NULL,
  `amount` int(11) NOT NULL,
  `paid` tinyint(1) NOT NULL,
  `processed` tinyint(1) NOT NULL,
  `invoice_payload` text NOT NULL,
  `created_at` datetime NOT NULL,
  `refunded_at` datetime DEFAULT NULL,
  `refund_amount` int(11) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `payments_telegram_payment_charge_id` (`telegram_payment_charge_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `polloptions` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `poll_id` int(11) NOT NULL,
  `option_name` varchar(255) NOT NULL,
  `option_number` int(11) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `polloptions_poll_id` (`poll_id`),
  CONSTRAINT `polloptions_ibfk_1` FOREIGN KEY (`poll_id`) REFERENCES `polls` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `polls` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `desc` text NOT NULL,
  `close_time` datetime NOT NULL,
  `open_time` datetime NOT NULL,
  `closed` tinyint(1) NOT NULL,
  `open_registration` tinyint(1) NOT NULL,
  `auto_refill` tinyint(1) NOT NULL,
  `creator_id` bigint(20) NOT NULL,
  `max_voters` int(11) NOT NULL,
  `num_voters` int(11) NOT NULL,
  `num_votes` int(11) NOT NULL,
  `deleted_voters` int(11) NOT NULL,
  -- `vote_algorithm` was added to the pre-port schema by migration 002, so it
  -- is the last column of a migrated production table; keep it last here too
  -- so a positional `INSERT INTO polls VALUES (...)` dump restores correctly.
  `vote_algorithm` smallint(6) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `polls_creator_id` (`creator_id`),
  CONSTRAINT `polls_ibfk_1` FOREIGN KEY (`creator_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `pollvoters` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `poll_id` int(11) NOT NULL,
  `user_id` bigint(20) DEFAULT NULL,
  `voted` tinyint(1) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `pollvoters_poll_id_user_id` (`poll_id`,`user_id`),
  KEY `pollvoters_poll_id` (`poll_id`),
  KEY `pollvoters_user_id` (`user_id`),
  CONSTRAINT `pollvoters_ibfk_1` FOREIGN KEY (`poll_id`) REFERENCES `polls` (`id`) ON DELETE CASCADE,
  CONSTRAINT `pollvoters_ibfk_2` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `pollwinners` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `poll_id` int(11) NOT NULL,
  `option_id` int(11) DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `pollwinners_poll_id` (`poll_id`),
  KEY `pollwinners_option_id` (`option_id`),
  CONSTRAINT `pollwinners_ibfk_1` FOREIGN KEY (`poll_id`) REFERENCES `polls` (`id`) ON DELETE CASCADE,
  CONSTRAINT `pollwinners_ibfk_2` FOREIGN KEY (`option_id`) REFERENCES `polloptions` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `supporttickets` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `info` text NOT NULL,
  `is_payment_support` tinyint(1) NOT NULL,
  `resolved` tinyint(1) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `usernamewhitelist` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `username` varchar(255) NOT NULL,
  `poll_id` int(11) NOT NULL,
  `user_id` bigint(20) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `usernamewhitelist_poll_id_username` (`poll_id`,`username`),
  KEY `usernamewhitelist_poll_id` (`poll_id`),
  KEY `usernamewhitelist_user_id` (`user_id`),
  CONSTRAINT `usernamewhitelist_ibfk_1` FOREIGN KEY (`poll_id`) REFERENCES `polls` (`id`) ON DELETE CASCADE,
  CONSTRAINT `usernamewhitelist_ibfk_2` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `users` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `tele_id` bigint(20) NOT NULL,
  `username` varchar(255) DEFAULT NULL,
  `credits` int(11) NOT NULL,
  `subscription_tier` int(11) NOT NULL,
  `deleted_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `users_tele_id` (`tele_id`),
  KEY `users_username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

CREATE TABLE IF NOT EXISTS `voterankings` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `poll_voter_id` int(11) NOT NULL,
  `option_id` int(11) DEFAULT NULL,
  `special_value` int(11) DEFAULT NULL CHECK (`special_value` < 0),
  `ranking` int(11) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `voterankings_poll_voter_id` (`poll_voter_id`),
  KEY `voterankings_option_id` (`option_id`),
  CONSTRAINT `voterankings_ibfk_1` FOREIGN KEY (`poll_voter_id`) REFERENCES `pollvoters` (`id`) ON DELETE CASCADE,
  CONSTRAINT `voterankings_ibfk_2` FOREIGN KEY (`option_id`) REFERENCES `polloptions` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
SET FOREIGN_KEY_CHECKS = 1;