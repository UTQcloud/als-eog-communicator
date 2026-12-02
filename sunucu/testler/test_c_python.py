"""Cihazdaki C kodu ile Python karşılığı aynı sonucu veriyor mu?

C kodu (als/cihaz/include/eog_isleme.h + siniflandirici.h) bilgisayarda g++ ile derlenir, aynı sentetik
sinyal iki tarafa verilir; olayların yeri, öznitelikler, kural tabanlı sınıf ve model çıktıları karşılaştırılır.
Böylece eğitimde ölçülen başarının cihazda da geçerli olduğu güvence altına alınır.
g++ yoksa (MSYS2 kurulu değilse) test atlanır.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

KLASOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KLASOR)
from yz import eog_isleme as E, model_c as M, sentetik as S, veri as V  # noqa: E402

CIHAZ_INCLUDE = os.path.normpath(os.path.join(KLASOR, "..", "cihaz", "include"))
SURUCU = os.path.join(os.path.dirname(os.path.abspath(__file__)), "c_surucu.cpp")


def gpp_bul():
    for aday in [shutil.which("g++"), r"C:\msys64\mingw64\bin\g++.exe", r"C:\msys64\ucrt64\bin\g++.exe"]:
        if aday and os.path.exists(aday):
            return aday
    return None


class CPythonKarsilastirma(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gpp = gpp_bul()
        if not cls.gpp:
            raise unittest.SkipTest("g++ bulunamadı")
        cls.gecici = tempfile.mkdtemp(prefix="als_c_")
        rng = np.random.default_rng(7)
        cls.kayitlar = []
        for i in range(3):
            kisi = S.Kisi(rng)
            eog, gyro, et = S.oturum_uret(kisi, S.plan_olustur("veri", 6, rng), rng)
            kayit = dict(eog=eog.astype(float), gyro=gyro.astype(float), etiket=et, lo=np.zeros(len(eog), int))
            kal, hata = V.kalibrasyon_kayittan(kayit)
            assert kal is not None, hata
            cls.kayitlar.append((kayit, kal))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, "gecici", ""), ignore_errors=True)

    def derle(self, ad, model_h=None):
        exe = os.path.join(self.gecici, ad + ".exe")
        komut = [self.gpp, "-O2", "-static", "-I", CIHAZ_INCLUDE, SURUCU, "-o", exe]
        if model_h:
            komut.insert(1, f'-DMODEL_DOSYASI="{model_h.replace(os.sep, "/")}"')
        r = subprocess.run(komut, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return exe

    def calistir(self, exe, kayit, kal):
        girdi = f"{kal.sakkad} {kal.kirpma} {kal.gurultu} {kal.isaret} {kal.kirpma_yonu}\n"
        girdi += "\n".join(f"{int(e)} {int(g)}" for e, g in zip(kayit["eog"], kayit["gyro"])) + "\n"
        r = subprocess.run([exe], input=girdi, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        sonuc = []
        for satir in r.stdout.strip().splitlines():
            sol, sag = satir.split("|")
            a = sol.split()
            b = sag.split()
            sonuc.append(dict(tetik=int(a[0]), kural=int(a[1]), oz=np.array([float(x) for x in a[2:]]),
                              model=int(b[0]), olas=np.array([float(x) for x in b[1:]])))
        return sonuc

    def python_olaylari(self, kayit, kal):
        return E.olaylari_bul(kayit["eog"], kayit["gyro"], kal)

    def test_tespit_oznitelik_kural(self):
        bos = os.path.join(self.gecici, "model_bos.h")     # cihazdaki model.h ne olursa olsun: modelsiz
        with open(bos, "w", encoding="utf-8") as f:
            f.write(M.bos_model_h_metni())
        exe = self.derle("yalin", bos)
        toplam = 0
        for kayit, kal in self.kayitlar:
            c = self.calistir(exe, kayit, kal)
            p = self.python_olaylari(kayit, kal)
            self.assertEqual([o["tetik"] for o in c], [t for t, _, _ in p], "olayların yeri farklı")
            for co, (t, w, gw) in zip(c, p):
                oz = E.ozellik_cikar(w, gw)
                np.testing.assert_allclose(co["oz"], oz, rtol=2e-4, atol=2e-4)
                self.assertEqual(co["kural"], E.kural_sinifla(w, kal)[0])
                self.assertEqual(co["model"], -1)      # model yok
            toplam += len(c)
        self.assertGreater(toplam, 60)

    def _pencereler(self):
        W, G, y = [], [], []
        for kayit, kal in self.kayitlar:
            for w, gw, s, _, _ in V.pencereleri_cikar(kayit, kal):
                W.append(w)
                G.append(gw)
                y.append(s)
        return np.asarray(W, np.float32), np.asarray(G, np.float32), np.asarray(y)

    def test_random_forest_ayni(self):
        from sklearn.ensemble import RandomForestClassifier
        W, G, y = self._pencereler()
        X = np.stack([E.ozellik_cikar(w, g) for w, g in zip(W, G)])
        rf = RandomForestClassifier(n_estimators=8, max_depth=6, random_state=0).fit(X, y)
        m = M.rf_disa_aktar(rf)
        # Dışa aktarılan orman scikit-learn ile aynı kararı vermeli
        ayni = np.mean([M.rf_tahmin(m, x)[0] == p for x, p in zip(X, rf.predict(X))])
        self.assertGreater(ayni, 0.99)
        yol = os.path.join(self.gecici, "model_rf.h")
        M.model_h_yaz(yol, "rf", m, "test")
        exe = self.derle("rf", yol)
        # Ağaç geçişi C'nin kendi öznitelikleriyle karşılaştırılır: öznitelikler zaten test_tespit_oznitelik_kural'da
        # (küçük toleransla) eşleştiriliyor. Python'un özniteliğiyle karşılaştırınca, eşiğe 1e-8 kadar yakın düşen bir
        # değer yuvarlama yüzünden bir ağaçta öbür dala gidebiliyor (2026-12-02'de oldu); bu bir hata değil.
        for kayit, kal in self.kayitlar:
            for co in self.calistir(exe, kayit, kal):
                s, olas = M.rf_tahmin(m, co["oz"])
                self.assertEqual(co["model"], s)
                np.testing.assert_allclose(co["olas"], olas, atol=1e-6)

    def test_cnn_ayni(self):
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        try:
            import keras
        except ImportError:
            self.skipTest("keras yok")
        W, G, y = self._pencereler()
        keras.utils.set_random_seed(0)
        model = M.cnn_olustur(keras)
        model.compile(optimizer="adam", loss="sparse_categorical_crossentropy")
        model.fit(np.stack([W, G], axis=2), y, epochs=3, verbose=0)
        q = M.cnn_disa_aktar(model)
        # int8 ağırlıklı Python hesabı Keras'a çok yakın olmalı
        p_keras = model.predict(np.stack([W, G], axis=2), verbose=0)
        p_c = np.stack([M.cnn_tahmin(q, w, g)[1] for w, g in zip(W, G)])
        self.assertLess(np.abs(p_keras - p_c).max(), 0.08)
        yol = os.path.join(self.gecici, "model_cnn.h")
        M.model_h_yaz(yol, "cnn", q, "test")
        exe = self.derle("cnn", yol)
        for kayit, kal in self.kayitlar:
            for co, (t, w, gw) in zip(self.calistir(exe, kayit, kal), self.python_olaylari(kayit, kal)):
                s, olas = M.cnn_tahmin(q, w, gw)
                np.testing.assert_allclose(co["olas"], olas, atol=2e-4)
                if abs(np.sort(olas)[-1] - np.sort(olas)[-2]) > 1e-3:
                    self.assertEqual(co["model"], s)


if __name__ == "__main__":
    unittest.main()
