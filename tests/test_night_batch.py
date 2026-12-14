import unittest
from datetime import timedelta
from research_platform.night_batch import CUTOFF,expired

class DeadlineTests(unittest.TestCase):
    def test_cutoff_is_inclusive(self):
        self.assertFalse(expired(CUTOFF-timedelta(microseconds=1)))
        self.assertTrue(expired(CUTOFF))
        self.assertTrue(expired(CUTOFF+timedelta(seconds=1)))

if __name__=='__main__':unittest.main()
