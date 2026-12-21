"""Regression checks for atomic exposure publication."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from astropy.io import fits
import rubin_data as rubin


class MetadataCacheTests(unittest.TestCase):
    def test_dataset_switch_preserves_inflight_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for dataset, value in [('first', 1), ('second', 2)]:
                inputs = root / dataset
                inputs.mkdir()
                for role in ('visit', 'difference'):
                    fits.HDUList([
                        fits.PrimaryHDU(),
                        fits.ImageHDU(np.full((4, 4), value, dtype=np.float32), name='IMAGE'),
                        fits.ImageHDU(np.zeros((4, 4), dtype=np.int32), name='MASK'),
                        fits.ImageHDU(np.ones((4, 4)), name='VARIANCE'),
                    ]).writeto(inputs / (role + '.fits'))
            with patch.object(rubin, 'CACHE', {}), patch.object(rubin, 'roots', side_effect=lambda key: (root / key, root)):
                first = rubin.exposures('first')
                second = rubin.exposures('second')
                self.assertEqual(first['dataset_id'], 'first')
                np.testing.assert_array_equal(first['visit']['image'], 1)
                self.assertEqual(second['dataset_id'], 'second')
                with patch.object(rubin.fits, 'open', side_effect=OSError('unavailable')):
                    with self.assertRaises(OSError):
                        rubin.exposures('third')
                self.assertIs(rubin.exposures('second'), second)


if __name__ == '__main__':
    unittest.main()
