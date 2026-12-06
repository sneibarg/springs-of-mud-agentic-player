import os
import sys
import unittest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.control.PlayerControl import PlayerControl
from som_agentic_player.memory.ExploreState import ExploreState
from som_agentic_player.memory.SessionRoom import SessionRoom
from som_agentic_player.evidence.RoomAssertion import room_assertions
from som_agentic_player.observe.ScanReading import ScanReading


class TestExplore(unittest.TestCase):
    def test_a_directional_scan_is_occupied_through_three_rooms(self):
        nearby = ScanReading.parse(["You peer intently north.", "a goblin, nearby to the north."])
        distant = ScanReading.parse(["You peer intently east.", "a dragon, off in the distance east."])
        middle = ScanReading.parse(["You peer intently south.", "a wolf, not far south."])
        clear = ScanReading.parse(["You peer intently west."])

        self.assertEqual((nearby.direction, nearby.occupied, nearby.names), ("north", True, ["a goblin"]))
        self.assertEqual(distant.names, ["a dragon"])
        self.assertTrue(distant.occupied)
        self.assertTrue(middle.occupied)
        self.assertEqual((clear.direction, clear.occupied), ("west", False))
        self.assertIsNone(ScanReading.parse(["Which way do you want to scan?"]))
        self.assertIsNone(ScanReading.parse(["Looking around you see:", "a goblin, nearby to the north."]))

    def test_a_bare_scan_names_who_is_nearby_in_each_direction(self):
        survey = ScanReading.survey(["Looking around you see:", "a guard, right here.", "a goblin, nearby to the north.", "a rabbit, nearby to the east."])

        self.assertEqual(survey, {"north": ["a goblin"], "east": ["a rabbit"]})
        self.assertEqual(ScanReading.survey(["Looking around you see:"]), {})
        self.assertIsNone(ScanReading.survey(["You peer intently north."]))

    def test_a_new_room_becomes_player_assertion_expressions(self):
        room = SessionRoom(name="The Temple of Mota", room_id="Room-temple")
        room.update(room.name, exits=["north", "east"])

        stored = "\n".join(room_assertions("Player-test-Example", [room]))

        self.assertIn("(instance-of (Som-Explored-Room))", stored)
        self.assertIn('(som-place-name ("The Temple of Mota"))', stored)
        self.assertIn("(instance-of (Som-Room-Exit))", stored)
        self.assertIn("(som-exit-direction (north))", stored)
        self.assertIn("(som-explored-room", stored)
        self.assertIn("*Player-test-Example", stored)

    def test_explore_stays_off_until_the_control_command_enables_it(self):
        control = PlayerControl(writer=lambda _text: None)

        self.assertFalse(control.memory.session.explore.enabled)
        self.assertEqual(control.handle("explore"), PlayerControl.EXPLORE_OFF)
        self.assertEqual(control.mode, PlayerControl.IDLE)
        self.assertEqual(control.handle("explore on"), PlayerControl.EXPLORE_ON)
        self.assertTrue(control.memory.session.explore.enabled)
        self.assertEqual(control.memory.session.explore.risk, "cautious")
        self.assertEqual(control.handle("explore cautious"), PlayerControl.EXPLORE_ON)
        self.assertEqual(control.handle("explore steady"), "Explore on. Risk steady.")
        self.assertEqual(control.memory.session.explore.risk, "steady")
        self.assertEqual(control.handle("explore bold"), "Explore on. Risk bold.")
        self.assertEqual(control.memory.session.explore.risk, "bold")
        self.assertEqual(control.handle("explore off"), PlayerControl.EXPLORE_OFF)
        self.assertFalse(control.memory.session.explore.enabled)

    def test_explore_state_round_trips_and_rejects_another_risk(self):
        state = ExploreState()
        state.enable()
        state.note_direction("Visit-1", "north", True)
        state.note_direction("Visit-1", "east", False)
        state.room_ids.append("Room-1")
        state.assertions.append("(*Player now-has (som-explored-room ((:seq *Room))))")

        restored = ExploreState.from_json(state.to_review())

        self.assertEqual(restored.to_review(), state.to_review())
        self.assertEqual(restored.occupied_directions, ["north"])
        self.assertEqual(restored.clear_directions, ["east"])
        with self.assertRaises(ValueError):
            ExploreState.from_json({"enabled": True, "risk": "wild"})


if __name__ == "__main__":
    unittest.main()
