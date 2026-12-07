import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concert_alert import schedule  # noqa: E402

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


class ScheduleXmlTest(unittest.TestCase):
    def test_xml(self):
        x = schedule.task_xml(r"C:\Users\anton\AppData\Local\Python\pythoncore-3.14-64\pythonw.exe",
                              r"C:\Users\anton\concert-notification",
                              r"C:\Users\anton\concert-notification\config.toml",
                              start=datetime(2026, 12, 7, 20, 45))
        root = ET.fromstring(x.split("\n", 1)[1])  # drop the UTF-16 declaration for parsing as str
        g = lambda p: root.find(p, NS).text  # noqa: E731
        self.assertEqual(g(".//t:Repetition/t:Interval"), "PT6H")
        self.assertEqual(g(".//t:StartBoundary"), "2026-12-07T20:45:00")
        self.assertEqual(g(".//t:StartWhenAvailable"), "true")
        self.assertEqual(g(".//t:DisallowStartIfOnBatteries"), "false")
        self.assertTrue(g(".//t:Exec/t:Command").endswith("pythonw.exe"))
        self.assertEqual(g(".//t:Exec/t:WorkingDirectory"), r"C:\Users\anton\concert-notification")
        self.assertIn("-m concert_alert -c", g(".//t:Exec/t:Arguments"))
        self.assertTrue(g(".//t:Exec/t:Arguments").endswith(" run"))


if __name__ == "__main__":
    unittest.main()
