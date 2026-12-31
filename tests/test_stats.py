import unittest

from spark_switch import stats


class Meters(unittest.TestCase):
    def test_nvidia(self):
        got = stats.nvidia("NVIDIA GeForce RTX 5090, 87, 20480, 32768, 66, 412.31\nOne, with comma, [N/A], [N/A], [N/A], 41, [N/A]\nnonsense\n")
        self.assertEqual(got[0], {"name": "NVIDIA GeForce RTX 5090", "busy": 87, "used": 20 << 30, "total": 32 << 30, "temp": 66, "watts": 412})
        self.assertEqual(got[1], {"name": "One, with comma", "busy": None, "used": None, "total": None, "temp": 41, "watts": None})
        self.assertEqual(len(got), 2)

    def test_apple(self):
        self.assertEqual(stats.apple('"model" = "Apple M4"\n "PerformanceStatistics" = {"Device Utilization %"=37,"x"=1}')[0]["busy"], 37)
        self.assertEqual(stats.apple("nothing"), [])
        text = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 5.\nPages wired down: 100.\nPages purgeable: 10.\n"Translation faults": 9.\nAnonymous pages: 300.\nPages occupied by compressor: 50.\n'
        self.assertEqual(stats.vm_stat(text, 1 << 30), {"used": 440 * 16384, "total": 1 << 30})
        self.assertIsNone(stats.vm_stat("", 1 << 30))

    def test_linux(self):
        self.assertEqual(stats.meminfo("MemTotal:  1000 kB\nMemFree: 1 kB\nMemAvailable:   400 kB\n"), {"used": 600 << 10, "total": 1000 << 10})
        self.assertIsNone(stats.meminfo("MemTotal: 5 kB\n"))

    def test_this_computer(self):
        got = stats.read()
        self.assertEqual(set(got), {"gpus", "memory"})
        if got["memory"]:
            self.assertTrue(0 < got["memory"]["used"] < got["memory"]["total"])

    def test_numbers_from_elsewhere_are_checked(self):
        self.assertEqual(stats.tidy({"gpus": [{"name": "G" * 99, "busy": "<b>", "used": -1, "total": True, "temp": 50, "watts": 1e99}, 5], "memory": {"used": 1, "total": "x"}}),
                         {"gpus": [{"name": "G" * 60, "busy": None, "used": None, "total": None, "temp": 50, "watts": None}], "memory": None})
        self.assertEqual(stats.tidy({"gpus": 5, "memory": 5}), {"gpus": [], "memory": None})


if __name__ == "__main__":
    unittest.main()
