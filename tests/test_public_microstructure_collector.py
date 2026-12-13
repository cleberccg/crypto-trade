import gzip
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('collector', Path(__file__).resolve().parents[1] / 'scripts' / 'collect_public_microstructure.py')
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)

class CollectorTests(unittest.TestCase):
    def test_persistence_and_quota_preserve_prior_data(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(collector, 'ROOT', Path(directory)), patch.object(collector, 'LIMIT', 1024):
            used, full = collector.persist([{'symbol': 'ETHUSDT'}], 0)
            self.assertFalse(full)
            files = list(Path(directory).glob('*.jsonl.gz'))
            self.assertEqual(len(files), 1)
            self.assertEqual(json.loads(gzip.decompress(files[0].read_bytes())), {'symbol': 'ETHUSDT'})
            before = files[0].read_bytes()
            remaining, full = collector.persist([{'x': 'a'}], 1024)
            self.assertTrue(full)
            self.assertEqual(remaining, 1024)
            self.assertEqual(files[0].read_bytes(), before)
            collector.heartbeat('quota_full', used)
            self.assertFalse(json.loads((Path(directory) / 'heartbeat.json').read_text())['orders_enabled'])

    def test_promotional_books_are_observed(self):
        self.assertIn('bnbfdusd@depth5@100ms', collector.STREAMS)
        self.assertIn('fdusdusdt@depth5@100ms', collector.STREAMS)
        self.assertTrue(collector.URL.startswith('wss://stream.binance.com:443/stream?streams='))

if __name__ == '__main__':
    unittest.main()
