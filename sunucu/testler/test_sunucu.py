"""Sunucu testleri: MQTT aracısı, cihaz ↔ sunucu ↔ panel akışı, kayıt, dosya tutarlılığı.

Çalıştır (als/sunucu klasöründe):  %USERPROFILE%\\als_venv\\Scripts\\python.exe -m unittest discover -s testler
"""
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest

GECICI = tempfile.mkdtemp(prefix="als_test_")
os.environ["ALS_VERI"] = GECICI                      # gerçek veri/ klasörüne dokunulmasın
KLASOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KLASOR)

import paho.mqtt.client as mqtt  # noqa: E402

import ayarlar  # noqa: E402
from mqtt_broker import MiniBroker, konu_eslesir  # noqa: E402
from yz import veri as V  # noqa: E402


def bos_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def istemci(kimlik, kullanici, sifre, port, will=None):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=kimlik)
    c.username_pw_set(kullanici, sifre)
    if will:
        c.will_set(*will, qos=1, retain=True)
    gelen, bagli = [], threading.Event()
    c.on_message = lambda _c, _u, m: gelen.append((m.topic, m.payload.decode(), m.retain))
    c.on_connect = lambda _c, _u, _f, kod, _p: bagli.set() if not kod.is_failure else None
    c.connect("127.0.0.1", port, keepalive=10)
    c.loop_start()
    return c, gelen, bagli


def bekle(kosul, sure=5.0):
    bitis = time.time() + sure
    while time.time() < bitis:
        if kosul():
            return True
        time.sleep(0.05)
    return False


class BrokerTesti(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = bos_port()
        cls.broker = MiniBroker(cls.port, {"cihaz": "c-sifre", "panel": "p-sifre"}, adres="127.0.0.1").baslat()

    def test_joker(self):
        self.assertTrue(konu_eslesir("als/#", "als/als1/durum"))
        self.assertTrue(konu_eslesir("als/+/komut", "als/als1/komut"))
        self.assertFalse(konu_eslesir("als/+/komut", "als/als1/durum"))
        self.assertFalse(konu_eslesir("als/als1", "als/als1/durum"))

    def test_yanlis_sifre_reddedilir(self):
        c, _, bagli = istemci("kotu", "cihaz", "yanlis", self.port)
        self.assertFalse(bagli.wait(1.5))
        c.loop_stop()

    def test_yayin_abonelik_saklanan_ve_son_arzu(self):
        p, gelen, pb = istemci("p1", "panel", "p-sifre", self.port)
        self.assertTrue(pb.wait(3))
        p.subscribe("als/#", qos=1)
        time.sleep(0.2)
        c, _, cb = istemci("c1", "cihaz", "c-sifre", self.port, will=("als/x/baglanti", "0"))
        self.assertTrue(cb.wait(3))
        c.publish("als/x/durum", '{"a":1}', qos=1, retain=True).wait_for_publish(3)
        c.publish("als/x/olay", "q0", qos=0)
        self.assertTrue(bekle(lambda: ("als/x/durum", '{"a":1}', False) in gelen and any(g[1] == "q0" for g in gelen)))
        # Saklanan mesaj sonradan abone olana da gelir
        p2, gelen2, pb2 = istemci("p2", "panel", "p-sifre", self.port)
        self.assertTrue(pb2.wait(3))
        p2.subscribe("als/+/durum")
        self.assertTrue(bekle(lambda: ("als/x/durum", '{"a":1}', True) in gelen2))
        # Cihaz habersiz koparsa "son arzusu" yayınlanır
        c._sock.close()
        self.assertTrue(bekle(lambda: ("als/x/baglanti", "0", False) in gelen, 6))
        for x in (p, p2, c):
            x.loop_stop()


class SistemTesti(unittest.TestCase):
    """Gerçek CihazYoneticisi + Flask uygulaması; cihaz yerine bir MQTT istemcisi."""

    @classmethod
    def setUpClass(cls):
        ayarlar.MQTT_PORTU = bos_port()
        cls.broker = MiniBroker(ayarlar.MQTT_PORTU, {ayarlar.CIHAZ_ADI: ayarlar.CIHAZ_ANAHTARI,
                                                     ayarlar.PANEL_MQTT_KULLANICI: ayarlar.PANEL_MQTT_SIFRESI},
                                adres="127.0.0.1").baslat()
        import app as uygulama
        from cihaz import CihazYoneticisi
        from veritabani import Veritabani

        os.makedirs(ayarlar.KAYIT_KLASORU, exist_ok=True)
        cls.ayar = uygulama.PanelAyarlari(ayarlar.AYAR_DOSYASI)
        cls.db = Veritabani(ayarlar.VERITABANI)
        cls.cihaz = CihazYoneticisi(cls.db, cls.ayar)
        cls.web = uygulama.uygulama_olustur(cls.cihaz, cls.db, cls.ayar, uygulama.Egitici()).test_client()
        cls.dev, cls.komutlar, bagli = istemci(ayarlar.CIHAZ_ADI, ayarlar.CIHAZ_ADI, ayarlar.CIHAZ_ANAHTARI,
                                               ayarlar.MQTT_PORTU, will=(f"als/{ayarlar.CIHAZ_ADI}/baglanti", "0"))
        assert bagli.wait(3)
        cls.dev.subscribe(f"als/{ayarlar.CIHAZ_ADI}/komut")
        assert bekle(lambda: cls.cihaz.mqtt_bagli)
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        cls.dev.loop_stop()
        cls.cihaz.istemci.loop_stop()

    def yayin(self, alt, veri, sakla=False):
        self.dev.publish(f"als/{ayarlar.CIHAZ_ADI}/{alt}", json.dumps(veri, ensure_ascii=False) if not isinstance(veri, str)
                         else veri, qos=1, retain=sakla).wait_for_publish(3)

    def komut_geldi(self, k, **alanlar):
        def kontrol():
            for _t, v, _r in self.komutlar:
                d = json.loads(v)
                if d.get("k") == k and all(d.get(a) == b for a, b in alanlar.items()):
                    return True
            return False
        return bekle(kontrol)

    def test_1_durum_ve_mesaj_dongusu(self):
        self.yayin("baglanti", "1", True)
        self.yayin("durum", {"mod": "menu", "elektrot": True, "sic": 23.5, "nem": 40, "kal": {"gecerli": 1}}, True)
        self.assertTrue(bekle(lambda: self.web.get("/api/durum").get_json()["bagli"]))
        # Hasta "Su istiyorum" seçti → kayıt, cihaza onay
        self.yayin("mesaj", {"id": 4242, "tur": "cumle", "metin": "Su istiyorum"})
        self.assertTrue(self.komut_geldi("onay", id=4242))
        d = self.web.get("/api/durum").get_json()
        self.assertEqual(d["onaysiz"][0]["metin"], "Su istiyorum")
        # Aynı mesaj tekrar gelirse (onay kaybolduysa) ikinci kez kaydedilmez
        self.yayin("mesaj", {"id": 4242, "tur": "cumle", "metin": "Su istiyorum"})
        time.sleep(0.4)
        self.assertEqual(len([m for m in self.db.mesajlar() if m["cihaz_no"] == 4242]), 1)
        # Bakıcı panelden "Geliyorum" → cihaza "geliyor"
        mid = d["onaysiz"][0]["id"]
        r = self.web.post(f"/api/mesajlar/{mid}/onay", json={"kim": "Ayşe"}).get_json()
        self.assertTrue(r["ok"])
        self.assertTrue(self.komut_geldi("geliyor", kim="Ayşe"))
        self.assertEqual(self.web.get("/api/durum").get_json()["onaysiz"], [])

    def test_2_acil_cagri_uyarisi(self):
        self.yayin("mesaj", {"id": 777, "tur": "acil", "metin": "ACİL ÇAĞRI"})
        self.assertTrue(bekle(lambda: any(u["tur"] == "acil" for u in self.web.get("/api/durum").get_json()["uyarilar"])))
        self.assertEqual(self.web.get("/api/durum").get_json()["onaysiz"][0]["tur"], "acil")

    def test_3_komut_ve_gecersiz_komut(self):
        self.assertEqual(self.web.post("/api/komut", json={"k": "bilinmeyen"}).status_code, 400)
        self.assertEqual(self.web.post("/api/komut", json={"k": "hareket", "s": "sag"}).status_code, 200)
        self.assertTrue(self.komut_geldi("hareket", s="sag"))

    def test_4_oturum_kaydi(self):
        self.yayin("oturum", {"durum": "basladi", "id": 555, "tur": "veri", "deneme": 3})
        n = 1000
        etiket = "-" * 20 + "L" * 20 + "-" * 20 + "C" * 20
        for parca in range(4):
            y = etiket[parca * 20:(parca + 1) * 20]
            self.yayin("ham", {"o": 555, "n": n, "e": [1650 + i for i in range(20)], "g": [0] * 20, "y": y, "l": 0})
            n += 20 if parca != 1 else 40                 # bir paket "kayboldu"
        self.yayin("oturum", {"durum": "bitti", "id": 555, "tur": "veri", "basari": True, "hata": "",
                              "kal": {"sakkad": 300, "kirpma": 250, "gurultu": 8, "isaret": 1, "yon": -1}})
        self.assertTrue(bekle(lambda: any(k["durum"] == "tamam" for k in self.web.get("/api/kayitlar").get_json())))
        kayit = [k for k in self.web.get("/api/kayitlar").get_json() if k["durum"] == "tamam"][0]
        k = V.kayit_oku(os.path.join(ayarlar.KAYIT_KLASORU, kayit["ad"] + ".csv"))
        self.assertEqual(len(k["eog"]), 100)              # 80 örnek + 20 kayıp yer tutucu
        self.assertEqual(k["etiket"][20:40], ["sol"] * 20)
        self.assertEqual(int(k["lo"][40:60].sum()), 20)   # kayıp kısım kullanılmaz işaretli
        self.assertEqual(k["meta"]["cihaz_kalibrasyonu"]["sakkad"], 300)
        self.assertEqual(self.web.delete(f"/api/kayitlar/{kayit['ad']}").status_code, 200)

    def test_6_cihaz_yeniden_baslayinca_grafik(self):
        # Cihaz yeniden başlayınca örnek sayacı sıfırlanır; panel eski (büyük) numarayla sorsa da yeni sinyali almalı.
        self.yayin("ham", {"o": 0, "n": 900000, "e": [1650] * 20, "g": [0] * 20, "y": "-" * 20, "l": 0})
        self.assertTrue(bekle(lambda: any(s[0] >= 900000 for s in self.web.get("/api/sinyal?son=0").get_json())))
        self.yayin("ham", {"o": 0, "n": 5, "e": [1600] * 20, "g": [0] * 20, "y": "-" * 20, "l": 0})
        cevap = lambda: self.web.get("/api/sinyal?son=900019").get_json()   # noqa: E731
        self.assertTrue(bekle(lambda: len(cevap()) > 0))
        self.assertTrue(all(s[0] < 100 for s in cevap()))                   # eski örnekler tekrar gelmez

    def test_5_ayarlar(self):
        r = self.web.post("/api/ayarlar", json={"sicaklik_ust": 27, "aktif_kisi": "numan", "bilinmeyen": 1})
        self.assertEqual(r.status_code, 200)
        a = self.web.get("/api/ayarlar").get_json()
        self.assertEqual(a["sicaklik_ust"], 27.0)
        self.assertEqual(a["aktif_kisi"], "numan")
        self.assertNotIn("bilinmeyen", a)                          # tanınmayan ayar kaydedilmez
        self.assertEqual(self.web.post("/api/ayarlar", json={"acil_tekrar_sn": "abc"}).status_code, 400)


class DosyaTutarliligi(unittest.TestCase):
    CIHAZ = os.path.normpath(os.path.join(KLASOR, "..", "cihaz", "include"))

    def test_uzun_bosluk_isaretlenir(self):
        # Wi-Fi uzun kopunca sunucu boşluğu dolduramaz, örnek numarası atlar. Boşluğun çevresinden pencere
        # çıkmasın diye o kısım "elektrot yok" sayılmalı; uzaktaki örnekler etkilenmemeli.
        yol = os.path.join(GECICI, "bosluk.csv")
        with open(yol, "w", newline="", encoding="utf-8") as f:
            f.write("n,eog,gyro,etiket,lo\n")
            for i in range(600):
                f.write(f"{i if i < 300 else i + 500},1650,0,-,0\n")      # 300. örnekten sonra 5 sn kayıp
        k = V.kayit_oku(yol)
        self.assertEqual(k["bosluk"], 1)
        self.assertEqual(int(k["lo"][:300 - V.BOSLUK_ONCE].sum()), 0)
        self.assertTrue(k["lo"][300 - V.BOSLUK_ONCE:300 + V.BOSLUK_SONRA].all())
        self.assertEqual(int(k["lo"][300 + V.BOSLUK_SONRA:].sum()), 0)

    def test_ses_dosyalari(self):
        sys.path.insert(0, os.path.join(KLASOR, "araclar"))
        import sesleri_olustur
        liste = sesleri_olustur.ses_listesi()
        numaralar = [n for n, _, _ in liste]
        self.assertEqual(numaralar, list(range(1, len(liste) + 1)))
        mp3 = os.path.normpath(os.path.join(KLASOR, "..", "sd_kart", "mp3"))
        eksik = [f"{n:04d}.mp3" for n in numaralar if not os.path.exists(os.path.join(mp3, f"{n:04d}.mp3"))]
        self.assertEqual(eksik, [], "araclar/sesleri_olustur.py çalıştırılmalı")

    def test_sozluk(self):
        with open(os.path.join(self.CIHAZ, "kelimeler.h"), encoding="utf-8") as f:
            kelimeler = re.findall(r'"([^"]*)"', f.read())
        self.assertGreater(len(kelimeler), 200)
        self.assertEqual(len(kelimeler), len(set(kelimeler)), "tekrar eden kelime")
        for k in kelimeler:
            self.assertRegex(k, r"^[A-ZÇĞİÖŞÜ]+$", f"büyük harf ve tek kelime olmalı: {k}")

    def test_cihaz_ve_sunucu_ayarlari_ayni(self):
        with open(os.path.join(self.CIHAZ, "ayarlar.h"), encoding="utf-8") as f:
            h = f.read()
        self.assertIn(f'"{ayarlar.CIHAZ_ADI}"', h)
        self.assertIn(f'"{ayarlar.CIHAZ_ANAHTARI}"', h)
        self.assertRegex(h, rf"KESIF_PORTU\s+{ayarlar.KESIF_PORTU}\b")


def tearDownModule():
    shutil.rmtree(GECICI, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
