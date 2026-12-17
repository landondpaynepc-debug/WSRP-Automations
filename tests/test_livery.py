import unittest

from livery import LiveryMonitor, missing_livery_owners


def snapshot(at, *, team="Police", texture=None, include_texture=True):
    car = {"Owner": "Officer_123", "Name": "Patrol Car", "Plate": "123"}
    if include_texture:
        car["Texture"] = texture
    return {"_livery_observed_at": at,
            "Players": [{"Player": "Officer_123:12345", "Team": team}],
            "Vehicles": [car]}


class LiveryTests(unittest.TestCase):
    def test_grace_period_then_message_then_wanted_once(self):
        monitor = LiveryMonitor()
        for t in (0, 15, 30, 45):
            self.assertEqual(monitor.observe(snapshot(t)), [])
        self.assertEqual(monitor.observe(snapshot(60)), [("12345", "Officer_123", "message")])
        monitor.complete("12345", "message", True)
        self.assertEqual(monitor.observe(snapshot(75)), [("12345", "Officer_123", "wanted")])
        monitor.complete("12345", "wanted", True)
        self.assertEqual(monitor.observe(snapshot(90)), [])

    def test_standard_texture_counts_as_no_custom_livery(self):
        self.assertIn("12345", missing_livery_owners(snapshot(0, texture="Standard")))
        self.assertIn("12345", missing_livery_owners(snapshot(0, texture="Undercover")))

    def test_livery_or_team_change_cancels(self):
        monitor = LiveryMonitor()
        for t in (0, 15, 30, 45, 60):
            actions = monitor.observe(snapshot(t))
        self.assertTrue(actions)
        monitor.complete("12345", "message", True)
        self.assertEqual(monitor.observe(snapshot(75, texture="Marked")), [])
        self.assertEqual(monitor.observe(snapshot(90, team="Civilian")), [])

    def test_unknown_or_ambiguous_vehicle_is_not_punished(self):
        self.assertEqual(missing_livery_owners(snapshot(0, include_texture=False)), {})
        self.assertEqual(missing_livery_owners(snapshot(0, team="Civilian")), {})
        data = snapshot(0)
        data["Vehicles"].append(dict(data["Vehicles"][0], Name="Other Car"))
        self.assertEqual(missing_livery_owners(data), {})
        self.assertIsNone(missing_livery_owners({"Players": []}))

    def test_long_gap_and_duplicate_snapshot_do_not_count(self):
        monitor = LiveryMonitor()
        self.assertEqual(monitor.observe(snapshot(0)), [])
        self.assertEqual(monitor.observe(snapshot(0)), [])
        self.assertEqual(monitor.observe(snapshot(100)), [])
        self.assertEqual(monitor.observe(snapshot(115)), [])
        self.assertEqual(monitor.observe(snapshot(130)), [])
        self.assertEqual(monitor.observe(snapshot(145)), [])
        self.assertEqual(monitor.observe(snapshot(160)), [("12345", "Officer_123", "message")])


if __name__ == "__main__":
    unittest.main()
