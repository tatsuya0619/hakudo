import json
import mmap
import os
import sys
import time
import unittest

import macos


class MacCounters(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "requires macOS counters")
    def test_process_cpu_and_host(self):
        json.dumps(macos.calibrate())
        before = macos.host()
        cpu0 = macos.process(os.getpid())[0]
        start = time.process_time_ns()
        while time.process_time_ns() - start < 30_000_000:
            sum(range(100_000))
        elapsed = time.process_time_ns() - start
        cpu = macos.process(os.getpid())[0] - cpu0
        self.assertAlmostEqual(cpu / elapsed, 1.0, delta=0.05)
        for _ in range(60):
            after = macos.host()
            if before != after:
                break
            time.sleep(0.05)
        self.assertTrue(0 <= macos.busy(before, after) <= 100)

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS counters")
    def test_memory_and_fds(self):
        pid = os.getpid()
        _, rss, fds = macos.process(pid)
        with open(os.devnull, "rb"), mmap.mmap(-1, 8 << 20) as data:
            for offset in range(0, len(data), mmap.PAGESIZE):
                data[offset] = 1
            _, new_rss, new_fds = macos.process(pid)
            self.assertGreater(new_rss - rss, len(data) // 2)
            self.assertEqual(new_fds, fds + 1)
        self.assertEqual(macos.process(pid)[2], fds)

    def test_host_wrap(self):
        self.assertEqual(macos.busy((2**32 - 1, 0, 1, 0), (1, 1, 7, 1)), 40.0)

    def test_bad_samples(self):
        with self.assertRaises(ValueError):
            macos.process(0)
        with self.assertRaises(ValueError):
            macos.process(2**32 + os.getpid())
        with self.assertRaises(ValueError):
            macos.busy((1, 0, 0, 0), (1, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
