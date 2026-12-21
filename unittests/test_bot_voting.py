"""Tests for voting, poll closing, results and voter/vote views."""

from __future__ import annotations

import unittest

from database import PollVoters, Polls, VoteRankings, PollWinners
from helpers import constants
from unittests.base import BotTestCase
from helpers.commands import Command


class TestVoting(BotTestCase):
    def test_vote_with_colon_and_arrows(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.vote(voters[0], poll_id, "2 > 1")
        self.assert_text_contains(response, "vote has been registered")
        self.assert_text_contains(response, "1 / 2 voted")

        voter_row = PollVoters.get(
            (PollVoters.poll == poll_id)
            & (PollVoters.user == self._user_db_id(voters[0]))
        )
        self.assertTrue(voter_row.voted)

    def test_vote_without_colon_and_arrows(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.h.command(
            f"/{Command.VOTE} {poll_id} 1 > 2", user=voters[0]
        )
        self.assert_text_contains(response, "vote has been registered")

    def test_vote_space_separated_format(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.h.command(
            f"/{Command.VOTE} {poll_id} 1 2", user=voters[0]
        )
        self.assert_text_contains(response, "vote has been registered")

    def test_vote_replaces_previous_vote_without_double_counting(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.vote(voters[0], poll_id, "1 > 2")
        response = self.vote(voters[0], poll_id, "2 > 1")
        self.assert_ok(response)
        self.assertIn("1 / 2 voted", response.last_text)

        poll = Polls.get_by_id(poll_id)
        self.assertEqual(1, poll.num_votes)
        rankings = (
            VoteRankings.select()
            .join(PollVoters, on=(PollVoters.id == VoteRankings.poll_voter))
            .where(PollVoters.poll == poll_id)
        )
        self.assertEqual(2, len(list(rankings)))

    def test_withhold_special_vote(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.vote(voters[0], poll_id, "1 > withhold")
        self.assert_text_contains(response, "vote has been registered")

        response = self.close_poll(creator, poll_id)
        self.assert_ok(response)
        response = self.h.command(
            f"/{Command.VIEW_VOTES} {poll_id}", user=creator
        )
        self.assertIn("1 > withhold", response.last_text)

    def test_abstain_special_vote(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.vote(voters[0], poll_id, "abstain")
        self.close_poll(creator, poll_id)
        response = self.h.command(
            f"/{Command.VIEW_VOTES} {poll_id}", user=creator
        )
        self.assertIn("abstain", response.last_text)

    def test_vote_by_registered_user_id(self):
        creator = self.user(32_000, "creator")
        voter = self.user(32_001, "id_voter")
        poll_id, _ = self.create_poll(creator=creator, voters=[f"#{voter.id}"])
        response = self.vote(voter, poll_id, "1 > 2")
        self.assert_text_contains(response, "vote has been registered")

    def test_vote_by_whitelisted_username_auto_registers(self):
        creator = self.user(32_002, "creator")
        alice = self.user(32_003, "alice")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.vote(alice, poll_id, "2 > 1")
        self.assert_text_contains(response, "vote has been registered")
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(alice))
        )

    def test_vote_from_whitelisted_group_chat_self_registers(self):
        creator = self.user(32_004, "creator")
        voter = self.user(32_005, "group_voter")
        group = self.group()
        poll_id, _ = self.create_group_poll(creator=creator, chat=group)
        response = self.vote(voter, poll_id, "1 > 2", chat=group)
        self.assert_text_contains(response, "vote has been registered")
        self.assertIn("1 / 1 voted", response.last_text)
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(voter))
        )

    def test_vote_from_unwhitelisted_group_chat_is_rejected(self):
        creator = self.user(32_006, "creator")
        voter = self.user(32_007, "group_voter")
        group = self.group()
        poll_id, _ = self.create_group_poll(creator=creator, chat=group)
        other_group = self.group(-1_000_000_777)
        response = self.vote(voter, poll_id, "1", chat=other_group)
        self.assert_text_contains(
            response, f"You're not a voter of poll {poll_id}"
        )

    def test_non_voter_cannot_vote(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        stranger = self.user(32_008, "stranger")
        response = self.vote(stranger, poll_id, "1")
        self.assert_text_contains(
            response, f"You're not a voter of poll {poll_id}"
        )

    def test_vote_on_nonexistent_poll(self):
        voter = self.user(32_009, "voter")
        response = self.vote(voter, 999, "1")
        self.assert_text_contains(response, "does not exist")

    def test_vote_on_closed_poll_is_rejected(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.close_poll(creator, poll_id)
        response = self.vote(voters[0], poll_id, "1")
        self.assert_text_contains(response, "Poll has already been closed")

    def test_vote_with_invalid_option_number(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.vote(voters[0], poll_id, "9")
        self.assert_text_contains(response, "invalid vote number: 9")

    def test_vote_with_duplicate_rankings(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.vote(voters[0], poll_id, "1 > 1")
        self.assert_text_contains(response, "vote rankings must be unique")

    def test_vote_with_invalid_format(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.h.command(
            f"/{Command.VOTE} {poll_id} not-a-number", user=voters[0]
        )
        self.assert_text_contains(response, "input format is invalid")

    def test_vote_without_poll_id(self):
        voter = self.user(32_010, "voter")
        response = self.h.command(f"/{Command.VOTE}", user=voter)
        self.assert_text_contains(
            response, "Enter the poll ID of the poll you want to vote for"
        )

    def test_interactive_vote_flow(self):
        creator = self.user(32_011, "creator")
        alice = self.user(32_012, "alice")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            options=["A option", "B option", "C option"],
        )
        response = self.h.command(f"/{Command.VOTE}", user=alice)
        self.assert_text_contains(
            response, "Enter the poll ID of the poll you want to vote for"
        )

        response = self.h.send(str(poll_id), user=alice)
        self.assert_text_contains(
            response, "Enter the poll option no. you want to rank #1"
        )

        response = self.h.send("2", user=alice)
        self.assert_text_contains(response, "Current vote for Poll")

        response = self.h.send("1", user=alice)
        self.assert_text_contains(response, "2 > 1")

        response = self.h.command(f"/{Command.DONE}", user=alice)
        self.assert_text_contains(response, "vote has been registered")
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(alice))
        )

    def test_interactive_vote_rejects_invalid_option(self):
        creator = self.user(32_013, "creator")
        alice = self.user(32_014, "alice")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
        )
        self.h.command(f"/{Command.VOTE}", user=alice)
        self.h.send(str(poll_id), user=alice)
        response = self.h.send("99", user=alice)
        self.assert_text_contains(response, "Please enter an option from 1 to")

    def test_interactive_vote_rejects_duplicate_option(self):
        creator = self.user(32_015, "creator")
        alice = self.user(32_016, "alice")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
        )
        self.h.command(f"/{Command.VOTE}", user=alice)
        self.h.send(str(poll_id), user=alice)
        self.h.send("1", user=alice)
        response = self.h.send("1", user=alice)
        self.assert_text_contains(response, "Duplicate vote rankings")

    def test_start_resumes_vote_context(self):
        creator = self.user(32_017, "creator")
        alice = self.user(32_018, "alice")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            options=["A option", "B option"],
        )
        response = self.h.command(f"/{Command.VOTE} {poll_id}", user=alice)
        self.assert_ok(response)
        self.assertIn(
            "Enter the poll option no. you want to rank #1", response.last_text
        )

        response = self.h.command(f"/{Command.START}", user=alice)
        self.assert_ok(response)
        self.assertIn("Bot started", response.texts)
        self.assertIn(f"Poll #{poll_id}", response.texts[1])
        self.assertIn(
            "Enter the poll option no. you want to rank #1", response.last_text
        )

    def _user_db_id(self, user) -> int:
        from database import Users

        return Users.get(Users.tele_id == user.id).get_user_id()


class TestHasVoted(BotTestCase):
    def test_has_voted_before_voting(self):
        creator = self.user(33_000, "creator")
        alice = self.user(33_001, "alice")
        poll_id, _ = self.create_poll(creator=creator, voters=[f"#{alice.id}"])
        response = self.h.command(
            f"/{Command.HAS_VOTED} {poll_id}", user=alice
        )
        self.assert_text_contains(response, "you haven't voted")

    def test_has_voted_after_voting(self):
        creator = self.user(33_002, "creator")
        alice = self.user(33_003, "alice")
        poll_id, _ = self.create_poll(creator=creator, voters=[f"#{alice.id}"])
        self.vote(alice, poll_id, "1")
        response = self.h.command(
            f"/{Command.HAS_VOTED} {poll_id}", user=alice
        )
        self.assert_text_contains(response, "you've voted already")

    def test_has_voted_as_non_voter(self):
        creator = self.user(33_004, "creator")
        alice = self.user(33_005, "alice")
        stranger = self.user(33_006, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.HAS_VOTED} {poll_id}", user=stranger
        )
        self.assert_text_contains(
            response, f"You're not a voter of poll {poll_id}"
        )

    def test_has_voted_without_poll_id(self):
        response = self.h.command(f"/{Command.HAS_VOTED}")
        self.assert_text_contains(response, "Poll ID not specified")

    def test_has_voted_with_invalid_poll_id(self):
        # ``has_voted`` collapses every extract_poll_id error into this text.
        response = self.h.command(f"/{Command.HAS_VOTED} nope")
        self.assert_text_contains(response, "Poll ID not specified")


class TestPollResultsAndClose(BotTestCase):
    def test_close_poll_by_creator(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.vote(voters[0], poll_id, "1 > 2")
        self.vote(voters[1], poll_id, "1")
        response = self.close_poll(creator, poll_id)
        self.assert_ok(response)
        self.assertIn(f"poll {poll_id} closed", response.texts)
        self.assertIn("Poll winner is:", response.last_text)
        self.assertTrue(Polls.get_by_id(poll_id).closed)

    def test_close_poll_by_non_creator(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.close_poll(voters[0], poll_id)
        self.assert_text_contains(
            response, "You're not the creator of this poll"
        )
        self.assertFalse(Polls.get_by_id(poll_id).closed)

    def test_close_poll_without_poll_id_uses_context(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.h.command(f"/{Command.CLOSE_POLL}", user=creator)
        self.assert_text_contains(
            response, "Enter the poll ID for the poll you want to close"
        )
        response = self.h.send(str(poll_id), user=creator)
        self.assert_ok(response)
        self.assertIn(f"poll {poll_id} closed", response.texts)
        self.assertTrue(Polls.get_by_id(poll_id).closed)

    def test_close_poll_with_invalid_format(self):
        creator = self.user(33_010, "creator")
        response = self.h.command(
            f"/{Command.CLOSE_POLL} not_an_id", user=creator
        )
        self.assert_text_contains(response, "Input format is invalid")

    def test_done_is_not_supported_while_closing_poll(self):
        creator = self.user(33_011, "creator")
        self.h.command(f"/{Command.CLOSE_POLL}", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_text_contains(response, "not supported for closing polls")

    def test_poll_results_after_close(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.vote(voters[0], poll_id, "1 > 2")
        self.vote(voters[1], poll_id, "1 > 2")
        self.close_poll(creator, poll_id)
        response = self.h.command(
            f"/{Command.POLL_RESULTS} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn("Poll winner is:", response.last_text)

    def test_poll_results_with_no_winner(self):
        creator = self.user(33_012, "creator")
        voter = self.user(33_013, "voter")
        poll_id, _ = self.create_poll(creator=creator, voters=[f"#{voter.id}"])
        self.vote(voter, poll_id, "withhold")
        self.assert_ok(self.close_poll(creator, poll_id))

        cached_winner = PollWinners.get(PollWinners.poll == poll_id)
        self.assertIsNone(cached_winner.option_id)

        for _ in range(2):
            """
            Regression: reading a cached no-winner result used to raise
            AttributeError in PollWinners.read_poll_winner_id, so we
            call the command to read the winner a second time to invoke
            the cached result
            """
            response = self.h.command(
                f"/{Command.POLL_RESULTS} {poll_id}", user=creator
            )
            self.assert_text_contains(response, "Poll has no winner")

    def test_poll_results_for_open_poll(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.vote(voters[0], poll_id, "1 > 2")
        self.vote(voters[1], poll_id, "1 > 2")
        response = self.h.command(
            f"/{Command.POLL_RESULTS} {poll_id}", user=creator
        )
        self.assert_text_contains(response, "Poll winner is:")

    def test_poll_results_without_access(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        stranger = self.user(33_014, "stranger")
        response = self.h.command(
            f"/{Command.POLL_RESULTS} {poll_id}", user=stranger
        )
        self.assert_text_contains(
            response, f"You have no access to poll {poll_id}"
        )

    def test_poll_results_without_poll_id(self):
        response = self.h.command(f"/{Command.POLL_RESULTS}")
        self.assert_text_contains(response, "No poll id found")

    def test_poll_results_with_invalid_poll_id(self):
        response = self.h.command(f"/{Command.POLL_RESULTS} nope")
        self.assert_text_contains(response, "invalid poll id")


class TestVoteAndVoterViews(BotTestCase):
    def test_view_voters_lists_voted_and_not_voted(self):
        creator = self.user(34_000, "creator")
        alice = self.user(34_001, "alice")
        bobby = self.user(34_002, "bobby")
        poll_id, _ = self.create_poll(
            creator=creator, voters=["@alice", "@bobby"]
        )
        self.vote(alice, poll_id, "1")
        response = self.h.command(
            f"/{Command.VIEW_VOTERS} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn("voted:\nalice", response.last_text)
        self.assertIn("not voted:\nbobby", response.last_text)

    def test_view_voters_without_access(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        stranger = self.user(34_003, "stranger")
        response = self.h.command(
            f"/{Command.VIEW_VOTERS} {poll_id}", user=stranger
        )
        self.assert_text_contains(
            response, f"You have no access to poll {poll_id}"
        )

    def test_view_voters_caps_large_vote_counts(self):
        creator = self.user(34_004, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        Polls.update(num_votes=constants.MAX_DISPLAY_VOTE_COUNT).where(
            Polls.id == poll_id
        ).execute()
        response = self.h.command(
            f"/{Command.VIEW_VOTERS} {poll_id}", user=creator
        )
        self.assert_text_contains(
            response,
            f"Can only display voters when vote count is under "
            f"{constants.MAX_DISPLAY_VOTE_COUNT}",
        )

    def test_view_votes_requires_closed_poll(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        response = self.h.command(
            f"/{Command.VIEW_VOTES} {poll_id}", user=creator
        )
        self.assert_text_contains(
            response, "poll votes can only be viewed after closing"
        )

    def test_view_votes_after_close(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.vote(voters[0], poll_id, "2 > 1")
        self.vote(voters[1], poll_id, "1 2")
        self.close_poll(creator, poll_id)
        response = self.h.command(
            f"/{Command.VIEW_VOTES} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn("votes recorded:", response.last_text)
        self.assertIn("2 > 1", response.last_text)
        self.assertIn("1 > 2", response.last_text)

    def test_view_votes_without_access(self):
        creator, voters, poll_id = self.make_poll_with_voters()
        self.close_poll(creator, poll_id)
        stranger = self.user(34_005, "stranger")
        response = self.h.command(
            f"/{Command.VIEW_VOTES} {poll_id}", user=stranger
        )
        self.assert_text_contains(
            response, f"You have no access to poll {poll_id}"
        )

    def test_view_votes_without_poll_id(self):
        response = self.h.command(f"/{Command.VIEW_VOTES}")
        self.assert_text_contains(response, "No poll id found")

    def test_view_voters_without_poll_id(self):
        response = self.h.command(f"/{Command.VIEW_VOTERS}")
        self.assert_text_contains(response, "No poll id found")


class TestStartVoteParam(BotTestCase):
    def test_start_poll_id_shows_poll_and_webapp_keyboard(self):
        creator = self.user(35_000, "creator")
        alice = self.user(35_001, "alice")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            question="Start param poll",
            options=["A option", "B option"],
        )
        response = self.h.command(
            f"/{Command.START} poll_id={poll_id}", user=alice
        )
        self.assert_ok(response)
        self.assertIn(f"Poll #{poll_id}", response.last_text)
        self.assertIn("Start param poll", response.last_text)
        markup = response.last_message_call.params.get("reply_markup")
        self.assertIn("keyboard", markup)
        self.assertIn("web_app", markup["keyboard"][0][0])

    def test_start_poll_id_without_access(self):
        creator = self.user(35_002, "creator")
        stranger = self.user(35_003, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.START} poll_id={poll_id}", user=stranger
        )
        self.assert_text_contains(
            response, f"You have no access to poll {poll_id}"
        )

    def test_start_whitelist_poll_id_whitelists_chat(self):
        from database import ChatWhitelist

        creator = self.user(35_004, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.START} whitelist_poll={poll_id}",
            user=creator,
            chat=group,
        )
        self.assert_ok(response)
        self.assertIn(
            "Whitelisted chat for user self-registration", response.texts
        )
        self.assertTrue(ChatWhitelist.is_whitelisted(poll_id, group.id))


if __name__ == "__main__":
    unittest.main()
