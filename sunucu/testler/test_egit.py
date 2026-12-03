"""Eğitim hattının değerlendirme kısmı: aynı gün kalibrasyonunun bulunması, oturum / gün / kişi bazlı bölmeler, rapor.

Hızlı olsun diye yalnız kural tabanlı ve Random Forest çalıştırılır (TensorFlow yüklenmez).
"""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

KLASOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KLASOR)
# Tek başına çalıştırılsa da gerçek veri/ klasörüne dokunulmasın. test_sunucu.py ile birlikte çalışınca onun geçici
# klasörü geçerli olur: egit (dolayısıyla ayarlar) burada değil setUpClass'ta yüklenir.
_VERI = tempfile.mkdtemp(prefix="als_test_egit_")
os.environ.setdefault("ALS_VERI", _VERI)

from yz import sentetik as S, veri as V  # noqa: E402


def tearDownModule():
    shutil.rmtree(_VERI, ignore_errors=True)


def kayit_yaz(klasor, ad, tur, baslangic, kisi_ozellik, rng, sonuc="tamam"):
    eog, gyro, et = S.oturum_uret(kisi_ozellik, S.plan_olustur(tur, 6, rng), rng, tur=tur)
    V.kayit_yaz(os.path.join(klasor, ad + ".csv"), eog, gyro, et,
                meta=dict(kisi="a", tur=tur, baslangic=baslangic, sonuc=sonuc))


class DegerlendirmeTesti(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import egit
        cls.egit = egit
        cls.gecici = tempfile.mkdtemp(prefix="als_egit_")
        cls.kayitlar = os.path.join(cls.gecici, "kayitlar")
        os.makedirs(cls.kayitlar)
        rng = np.random.default_rng(3)
        ks = S.Kisi(rng, ters=1)
        ks2 = copy.copy(ks)
        ks2.sakkad *= 1.1                                  # gün içinde genlik biraz kaymış
        # 1. gün: cihazda tutmayan kalibrasyon, başarılı kalibrasyon, veri toplama. 2. gün: kalibrasyonsuz veri toplama.
        kayit_yaz(cls.kayitlar, "a_20261201_095000_kalibrasyon", "kalibrasyon", "2026-12-01T09:50:00", ks, rng,
                  sonuc="kalibrasyon_hatasi")
        kayit_yaz(cls.kayitlar, "a_20261201_100000_kalibrasyon", "kalibrasyon", "2026-12-01T10:00:00", ks, rng)
        kayit_yaz(cls.kayitlar, "a_20261201_100500_veri", "veri", "2026-12-01T10:05:00", ks2, rng)
        kayit_yaz(cls.kayitlar, "a_20261202_100000_veri", "veri", "2026-12-02T10:00:00", ks, rng)
        cls.veri = egit.veri_seti(V.kayitlari_listele(cls.kayitlar), yazdir=lambda *_: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, "gecici", ""), ignore_errors=True)

    def test_ayni_gun_kalibrasyonu(self):
        bul = self.egit.ayni_gun_kalibrasyonu

        def k(kisi, zaman):
            return dict(kisi=kisi, gun=zaman[:10], zaman=zaman, ad=f"{kisi} {zaman}")

        kal = [k("a", "2026-12-01T09:00:00"), k("a", "2026-12-01T12:00:00"), k("a", "2026-12-02T10:00:00"),
               k("b", "2026-12-01T09:30:00")]
        self.assertEqual(bul(k("a", "2026-12-01T11:00:00"), kal)["ad"], "a 2026-12-01T09:00:00")
        self.assertEqual(bul(k("a", "2026-12-01T13:00:00"), kal)["ad"], "a 2026-12-01T12:00:00")
        self.assertEqual(bul(k("a", "2026-12-01T08:00:00"), kal)["ad"], "a 2026-12-01T09:00:00")  # önce yoksa ilki
        self.assertEqual(bul(k("b", "2026-12-01T10:00:00"), kal)["ad"], "b 2026-12-01T09:30:00")  # başkasınınki değil
        self.assertIsNone(bul(k("a", "2026-12-03T10:00:00"), kal))
        self.assertIsNone(bul(dict(kisi="a", gun="?", zaman=""), kal))

    def test_zaman_ve_tur_dosya_adindan(self):
        kayit = dict(meta={}, ad="denek1_20261202_185512_kalibrasyon")
        self.assertEqual(self.egit.kayit_zamani(kayit), "2026-12-02T18:55:12")
        self.assertEqual(self.egit.kayit_turu(kayit), "kalibrasyon")
        self.assertEqual(self.egit.kayit_turu(dict(meta={}, ad="x_20261202_185512_serbest")), "serbest")

    def test_test_pencereleri_kalibrasyon_kaydindan(self):
        v = self.veri
        ot = {o["ad"]: (i, o) for i, o in enumerate(v["oturumlar"])}
        self.assertNotIn("a_20261201_095000_kalibrasyon", ot)          # cihazda tutmayan kalibrasyon kullanılmaz
        i_kal, kal = ot["a_20261201_100000_kalibrasyon"]
        i_v1, v1 = ot["a_20261201_100500_veri"]
        i_v2, v2 = ot["a_20261202_100000_veri"]
        self.assertEqual(kal["test_kalibrasyonu"], "kendisi")
        self.assertEqual(v1["test_kalibrasyonu"], "a_20261201_100000_kalibrasyon")
        self.assertIsNone(v2["test_kalibrasyonu"])                     # o gün kalibrasyon yok: kendi etiketleri
        self.assertIs(v["kal_test"][i_v1], v["kal_egitim"][i_kal])
        self.assertIs(v["kal_test"][i_v2], v["kal_egitim"][i_v2])
        # eğitimde veri oturumu kendi etiketleriyle normalleştirilir: gün içindeki genlik kayması orada görünür
        self.assertGreater(abs(v["kal_egitim"][i_v1].sakkad - v["kal_egitim"][i_kal].sakkad), 1.0)
        for kume in ("egitim", "test"):
            self.assertEqual(len(v[kume]["W"]), len(v[kume]["y"]))
            self.assertEqual(v[kume]["W"].shape[1:], (150,))
        self.assertEqual(len(v["test"]["y"]), sum(o["test_pencere"] for o in v["oturumlar"]))

    def test_katlar(self):
        v = self.veri
        bolum, _ = self.egit.katlar(v, "gun", 0)
        self.assertEqual(len(bolum), 2)                                # 1 kişi x 2 gün
        for eg, te, kume in bolum:
            self.assertEqual(kume, "test")
            egitim_ot = set(v["egitim"]["grup"][eg].tolist())
            test_ot = set(v["test"]["grup"][te].tolist())
            self.assertFalse(egitim_ot & test_ot)
            test_gun = {v["oturumlar"][g]["gun"] for g in test_ot}
            self.assertEqual(len(test_gun), 1)
            self.assertFalse(test_gun & {v["oturumlar"][g]["gun"] for g in egitim_ot})
        bolum, neden = self.egit.katlar(v, "kisi", 0)
        self.assertIsNone(bolum)
        self.assertIn("tek kişi", neden)
        bolum, _ = self.egit.katlar(v, "oturum", 0)
        test_hepsi = np.concatenate([te for _, te, _ in bolum])
        self.assertEqual(sorted(test_hepsi.tolist()), list(range(len(v["test"]["y"]))))   # her test penceresi bir kez

    def test_tek_kisi_raporu(self):
        rapor_klasoru = os.path.join(self.gecici, "model_tek")
        r = self.egit.egit(self.kayitlar, model_turu="rf", aktar=False, rapor_klasoru=rapor_klasoru,
                           yazdir=lambda *_: None)
        self.assertIsNone(r["sonuclar"]["kisi"]["sonuc"])
        self.assertIsNotNone(r["sonuclar"]["gun"]["sonuc"])
        self.assertEqual(r["secim_olcutu"], "gun")
        with open(os.path.join(rapor_klasoru, "rapor.md"), encoding="utf-8") as f:
            self.assertIn("Yapılamadı: tek kişinin kaydı var.", f.read())

    def test_uc_degerlendirme_ve_rapor(self):
        """2 sentetik kişi x 2 gün: üç değerlendirme de yapılır, rapor yazılır, model.h'a dokunulmaz."""
        rapor_klasoru = os.path.join(self.gecici, "model")
        os.makedirs(rapor_klasoru)
        eski = os.path.join(rapor_klasoru, "karisiklik_rf.png")       # önceki eğitimden kalan resim silinmeli
        open(eski, "wb").close()
        model_h = os.path.join(self.gecici, "model.h")
        r = self.egit.egit(os.path.join(self.gecici, "yok"), model_turu="rf", sentetik_kisi=2, aktar=False,
                           model_h=model_h, rapor_klasoru=rapor_klasoru, yazdir=lambda *_: None)
        self.assertFalse(os.path.exists(model_h))
        self.assertFalse(os.path.exists(eski))
        self.assertEqual((r["veri"]["kisi"], r["veri"]["gun"], r["veri"]["oturum"]), (2, 4, 8))
        self.assertEqual(r["veri"]["kalibrasyonsuz"], [])
        toplam_test = sum(o["test_pencere"] for o in r["veri"]["oturumlar"])
        for tur in ("oturum", "gun", "kisi"):
            s = r["sonuclar"][tur]["sonuc"]
            self.assertIsNotNone(s, tur)
            self.assertEqual(set(s), {"kural", "rf"})
            self.assertEqual(s["rf"]["pencere"], toplam_test, tur)    # her test penceresi bir kez sınandı
            self.assertTrue(os.path.exists(os.path.join(rapor_klasoru, f"karisiklik_{tur}_rf.png")))
        self.assertEqual(r["secim_olcutu"], "gun")
        self.assertIs(r["sonuc"], r["sonuclar"]["gun"]["sonuc"])
        with open(os.path.join(rapor_klasoru, "rapor.md"), encoding="utf-8") as f:
            md = f.read()
        for baslik in ("## Oturum bazlı", "## Gün bazlı", "## Kişi bazlı", "## Oturumlar", "SENTETİK"):
            self.assertIn(baslik, md)
        with open(os.path.join(rapor_klasoru, "rapor.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["secilen"], "rf")


if __name__ == "__main__":
    unittest.main()
