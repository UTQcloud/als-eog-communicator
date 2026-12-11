"""ei_aktar.py: Edge Impulse CSV dosyaları doğru biçimde ve doğru kümelere yazılıyor mu."""
import glob
import os
import sys
import tempfile
import unittest

os.environ.setdefault("ALS_VERI", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class EiAktarTesti(unittest.TestCase):
    def test_sentetik_aktarim(self):
        import ei_aktar
        from yz import eog_isleme as E
        with tempfile.TemporaryDirectory() as d:
            bos = os.path.join(d, "bos")
            os.makedirs(bos)
            cikti = os.path.join(d, "ei")
            sayac = ei_aktar.aktar(bos, cikti, sentetik_kisi=2, yazdir=lambda *a: None)
            egitim = glob.glob(os.path.join(cikti, "training", "*.csv"))
            test = glob.glob(os.path.join(cikti, "testing", "*.csv"))
            self.assertEqual(len(egitim), sayac["training"].sum())
            self.assertEqual(len(test), sayac["testing"].sum())
            self.assertTrue(len(test) > 0 and len(egitim) > len(test))
            # test günü eğitimde yok
            gun = lambda yol: "_".join(os.path.basename(yol).split(".")[1].split("_")[:2])   # kişi_günN
            self.assertFalse({gun(y) for y in test} & {gun(y) for y in egitim})
            for yol in egitim[:3] + test[:3]:
                self.assertIn(os.path.basename(yol).split(".")[0], E.SINIF_ADI)
                with open(yol, encoding="utf-8") as f:
                    satirlar = f.read().split()
                self.assertEqual(satirlar[0], "timestamp,eog,gyro")
                self.assertEqual(len(satirlar), E.PENCERE + 1)
                self.assertEqual(satirlar[-1].split(",")[0], str((E.PENCERE - 1) * 1000 // E.EOG_FS))


if __name__ == "__main__":
    unittest.main()
