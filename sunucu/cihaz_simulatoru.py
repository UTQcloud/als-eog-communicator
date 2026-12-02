"""Sanal ALS cihazı: donanım yokken sistemi denemek ve sunum yapmak için.

Gerçek cihaz gibi davranır: sunucuyu UDP ile bulur, MQTT'ye cihaz kimliğiyle bağlanır, durum/ekran yayınlar,
komutlara (kalibrasyon, veri toplama, ham akış, geliyor...) cevap verir. Sinyal sentetik EOG'dir ve cihazdaki
algoritmanın Python karşılığıyla (olay tespiti + sınıflandırma) işlenir; yani tanıma hataları da gerçekçidir.

    python cihaz_simulatoru.py                    sanal hasta 30-60 sn'de bir hazır cümle seçer
    python cihaz_simulatoru.py --senaryo sessiz   hasta kendiliğinden bir şey yapmaz (panelden "hareket" ile sürülür)
    python cihaz_simulatoru.py --senaryo acil     20 sn sonra acil çağrı yapar
    python cihaz_simulatoru.py --model cnn        egit.py'nin eğittiği CNN ile sınıflandır (varsayılan: kural)
    python cihaz_simulatoru.py --hiz 3            oturumlar 3 kat hızlı (deneme için)
Gerçek cihazla AYNI ANDA çalıştırma (aynı MQTT kimliğini kullanırlar).
Takılı parçalar cihazın ayarlar.h'ından okunur: MPU_VAR 0 ise sanal hasta başını oynatmaz ve jiroskop 0 gönderilir,
DHT_VAR 0 ise oda sıcaklığı gönderilmez.
"""
import argparse
import json
import os
import random
import re
import socket
import sys
import threading
import time

import numpy as np
import paho.mqtt.client as mqtt

KLASOR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, KLASOR)
import ayarlar  # noqa: E402
from yz import eog_isleme as E, sentetik as S, veri as V  # noqa: E402

SESLER_H = os.path.join(KLASOR, "..", "cihaz", "include", "sesler.h")
AYARLAR_H = os.path.join(KLASOR, "..", "cihaz", "include", "ayarlar.h")
MENU = ["EVET", "HAYIR", "CÜMLELER", "YAZI YAZ", "ACİL ÇAĞRI", "DURAKLAT"]


def cumleleri_oku():
    """Hazır cümleler cihazdaki sesler.h'tan okunur (tek kaynak)."""
    with open(SESLER_H, encoding="utf-8") as f:
        return [(a, b) for a, b in re.findall(r'\{"([^"]+)",\s*"([^"]+)",\s*SES_\w+\}', f.read())]


def donanim_oku():
    """Cihazda hangi isteğe bağlı parçaların açık olduğu (ayarlar.h: MPU_VAR, DHT_VAR)."""
    with open(AYARLAR_H, encoding="utf-8") as f:
        h = f.read()
    return {ad: bool(int(m.group(1))) if (m := re.search(rf"^#define\s+{ad}\s+(\d)", h, re.M)) else False
            for ad in ("MPU_VAR", "DHT_VAR")}


def sunucu_bul(zaman_asimi=30):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(1.0)
    bitis = time.time() + zaman_asimi
    while time.time() < bitis:
        for hedef in ("255.255.255.255", "127.0.0.1"):
            try:
                s.sendto(b"ALS_KIM", (hedef, ayarlar.KESIF_PORTU))
            except OSError:
                pass
        try:
            veri, adres = s.recvfrom(64)
            m = re.match(rb"ALS_SUNUCU (\d+)", veri)
            if m:
                return adres[0], int(m.group(1))
        except socket.timeout:
            pass
    return None


class SanalArayuz:
    """Cihaz ekranının basit karşılığı: ana menü + cümleler + acil onay (yazı ekranı sadece görünüş için)."""

    def __init__(self, cihaz):
        self.c = cihaz
        self.cumleler = cumleleri_oku()
        self.alt = [("GERİ", "")] + self.cumleler[2:]
        self.ekran, self.imlec, self.alt_imlec = "menu", 0, 1
        self.bilgi_bitis, self.bilgi_metin, self.bilgi_donus = 0, "", "menu"
        self.ilk_cift = 0

    def ozet(self):
        if self.ekran == "menu":
            return dict(ekran="menu", baslik="ANA MENÜ", secili=MENU[self.imlec], sol=MENU[self.imlec - 1],
                        sag=MENU[(self.imlec + 1) % len(MENU)])
        if self.ekran == "cumle":
            n = len(self.alt)
            return dict(ekran="cumle", baslik="CÜMLELER", secili=self.alt[self.alt_imlec][0],
                        sol=self.alt[self.alt_imlec - 1][0], sag=self.alt[(self.alt_imlec + 1) % n][0])
        if self.ekran == "acil_onay":
            return dict(ekran="acil", baslik="ACİL ÇAĞRI", secili="Gönderilsin mi?")
        if self.ekran == "acil":
            return dict(ekran="acil", baslik="ACİL ÇAĞRI", secili="Bakıcı bekleniyor")
        if self.ekran == "duraklat":
            return dict(ekran="duraklat", baslik="DURAKLATILDI", secili="Devam: 2x çift kırp")
        return dict(ekran="bilgi", baslik="BİLGİ", secili=self.bilgi_metin)

    def bilgi(self, metin, sure=3.0, donus=None):
        self.bilgi_metin, self.bilgi_bitis = metin, time.time() + sure
        self.bilgi_donus = donus or (self.ekran if self.ekran != "bilgi" else "menu")
        self.ekran = "bilgi"

    def dongu(self):
        if self.ekran == "bilgi" and time.time() > self.bilgi_bitis:
            self.ekran = self.bilgi_donus

    def hareket(self, s):
        e = self.ekran
        if e == "menu":
            if s == E.SOL:
                self.imlec = (self.imlec - 1) % len(MENU)
            elif s == E.SAG:
                self.imlec = (self.imlec + 1) % len(MENU)
            else:
                secim = MENU[self.imlec]
                if secim in ("EVET", "HAYIR"):
                    self.c.mesaj("evet" if secim == "EVET" else "hayir", "Evet" if secim == "EVET" else "Hayır")
                    self.bilgi(secim)
                elif secim == "CÜMLELER":
                    self.ekran, self.alt_imlec = "cumle", 1
                elif secim == "ACİL ÇAĞRI":
                    self.ekran = "acil_onay"
                elif secim == "DURAKLAT":
                    self.ekran = "duraklat"
                else:
                    self.bilgi("Yazı ekranı simülatörde yok", 2)
        elif e == "cumle":
            n = len(self.alt)
            if s == E.SOL:
                self.alt_imlec = (self.alt_imlec - 1) % n
            elif s == E.SAG:
                self.alt_imlec = (self.alt_imlec + 1) % n
            elif self.alt_imlec == 0:
                self.ekran = "menu"
            else:
                ekran, metin = self.alt[self.alt_imlec]
                self.c.mesaj("cumle", metin)
                self.bilgi(ekran, donus="cumle")
        elif e == "acil_onay":
            if s == E.CIFT:
                self.c.mesaj("acil", "ACİL ÇAĞRI: Hasta acil yardım istiyor")
                self.ekran = "acil"
            else:
                self.bilgi("Vazgeçildi", 1.5, "menu")
        elif e == "acil" and s == E.CIFT:
            self.c.mesaj("acil_iptal", "Acil çağrı hasta tarafından iptal edildi")
            self.bilgi("İptal edildi", 2, "menu")
        elif e == "duraklat" and s == E.CIFT:
            if time.time() - self.ilk_cift < 5:
                self.ekran = "menu"
            else:
                self.ilk_cift = time.time()

    def hedefe_hareket(self, hedef):
        """Sanal hastanın bir sonraki hareketi: hedef cümleye/öğeye en kısa yoldan git, varınca çift kırp."""
        if self.ekran == "menu":
            hedef_menu = hedef if hedef in MENU else "CÜMLELER"
            fark = (MENU.index(hedef_menu) - self.imlec) % len(MENU)
            if fark == 0:
                return E.CIFT
            return E.SAG if fark <= len(MENU) // 2 else E.SOL
        if self.ekran == "cumle":
            adlar = [a for a, _ in self.alt]
            if hedef not in adlar:
                hedef = "GERİ"
            n = len(self.alt)
            fark = (adlar.index(hedef) - self.alt_imlec) % n
            if fark == 0:
                return E.CIFT
            return E.SAG if fark <= n // 2 else E.SOL
        if self.ekran == "acil_onay":
            return E.CIFT if hedef == "ACİL ÇAĞRI" else E.SOL
        return None


class SanalCihaz:
    def __init__(self, a):
        self.a = a
        self.rng = np.random.default_rng(a.tohum)
        donanim = donanim_oku()
        self.mpu, self.dht = donanim["MPU_VAR"], donanim["DHT_VAR"]
        self.kisi = S.Kisi(self.rng, ters=1)
        # MPU6050 yokken baş hareketi ölçülemez; sanal hasta (ALS) başını oynatmaz
        self.akis = S.SurekliEOG(self.kisi, self.rng, bas_hareketi=self.mpu)
        self.kal = E.Kalibrasyon(sakkad=self.kisi.sakkad * 0.85, kirpma=self.kisi.kirpma * 0.85,
                                 gurultu=self.kisi.gurultu, gecerli=1)
        self.tesp = E.Tespitci(self.kal)
        self.n = 0
        self.akis_bitis = 0
        self.oturum = None
        self.arayuz = SanalArayuz(self)
        self.bekleyen = {}
        self.mesaj_no = random.randint(1000, 900000)
        self.hedef, self.sonraki_hedef = None, time.time() + (20 if a.senaryo == "acil" else random.uniform(15, 25))
        self.sonraki_hareket = 0
        self.son_bakis, self.son_bakis_bitis = 0, -10 ** 9
        self.sinif_adi, self.model = "kural", None
        if a.model == "cnn":
            self._model_yukle()
        self.istemci = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=ayarlar.CIHAZ_ADI)
        self.istemci.username_pw_set(ayarlar.CIHAZ_ADI, ayarlar.CIHAZ_ANAHTARI)
        self.istemci.will_set(self.konu("baglanti"), "0", qos=1, retain=True)
        self.istemci.on_connect = self._baglandi
        self.istemci.on_message = self._komut
        self.kilit = threading.Lock()

    def _model_yukle(self):
        yol = os.path.join(ayarlar.MODEL_KLASORU, "cnn.keras")
        if not os.path.exists(yol):
            print("UYARI: veri/model/cnn.keras yok (önce egit.py). Kural tabanlı kullanılacak.")
            return
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        import keras
        from yz import model_c as M
        self.model = M.cnn_disa_aktar(keras.models.load_model(yol))
        self.sinif_adi = "cnn"

    def konu(self, alt):
        return f"als/{ayarlar.CIHAZ_ADI}/{alt}"

    def yayinla(self, alt, veri, sakla=False):
        self.istemci.publish(self.konu(alt), json.dumps(veri, ensure_ascii=False) if not isinstance(veri, str) else veri,
                             retain=sakla)

    # ------------------------------------------------------------ MQTT
    def _baglandi(self, istemci, *_):
        istemci.publish(self.konu("baglanti"), "1", qos=1, retain=True)
        istemci.subscribe(self.konu("komut"), qos=1)
        print("MQTT bağlandı")

    def _komut(self, _i, _u, msg):
        try:
            k = json.loads(msg.payload.decode())
        except ValueError:
            return
        ad = k.get("k")
        with self.kilit:
            if ad == "onay":
                if self.bekleyen.pop(k.get("id"), None):
                    print(f"  mesaj #{k.get('id')} bakıcıya iletildi")
            elif ad == "akis":
                self.akis_bitis = time.time() + k.get("sure", 30)
            elif ad == "geliyor":
                print(f"  >>> BAKICI GELİYOR: {k.get('kim')}")
                self.arayuz.bilgi(f"{k.get('kim') or 'Bakıcınız'} geliyor", 6,
                                  "menu" if self.arayuz.ekran in ("acil", "acil_onay", "bilgi") else None)
            elif ad in ("kalibrasyon", "veri"):
                self.oturum_baslat("kalibrasyon" if ad == "kalibrasyon" else "veri", k.get("tekrar", 10))
            elif ad == "iptal" and self.oturum:
                self.yayinla("oturum", {"durum": "iptal", "id": self.oturum["id"]})
                self.oturum = None
            elif ad == "hareket":
                s = {"sol": E.SOL, "sag": E.SAG, "cift": E.CIFT}.get(k.get("s"))
                if s:
                    self.arayuz.hareket(s)
            elif ad == "duraklat":
                self.arayuz.ekran = "duraklat"
            elif ad in ("devam", "menu"):
                self.arayuz.ekran = "menu"
            elif ad == "siniflandirici":
                print("  (simülatörde sınıflandırıcı --model ile seçilir)")
            elif ad == "kalibrasyon_sifirla":
                self.kal = E.Kalibrasyon()
                self.tesp = E.Tespitci(self.kal)
            print(f"Komut: {k}")

    # ------------------------------------------------------------ mesaj
    def mesaj(self, tur, metin):
        self.mesaj_no += 1
        v = {"id": self.mesaj_no, "tur": tur, "metin": metin}
        self.bekleyen[self.mesaj_no] = (v, time.time(), 1)
        self.yayinla("mesaj", v)
        print(f"MESAJ [{tur}] {metin}")
        if self.hedef:
            self.hedef, self.sonraki_hedef = None, time.time() + random.uniform(30, 60)

    def _mesaj_tekrar(self):
        for no, (v, t, adet) in list(self.bekleyen.items()):
            if time.time() - t > 3:
                if adet >= 4:
                    del self.bekleyen[no]
                    print(f"  mesaj #{no} iletilemedi")
                else:
                    self.bekleyen[no] = (v, time.time(), adet + 1)
                    self.yayinla("mesaj", v)

    # ------------------------------------------------------------ oturum (kalibrasyon / veri)
    def oturum_baslat(self, tur, tekrar):
        plan = S.plan_olustur(tur, tekrar, self.rng)
        eog, gyro, et = S.oturum_uret(self.kisi, plan, self.rng, tur=tur, bas_hareketi=self.mpu)
        oid = random.randint(100000, 999999)
        self.oturum = dict(id=oid, tur=tur, eog=eog, gyro=gyro, et=et, i=0, plan=plan)
        self.yayinla("oturum", {"durum": "basladi", "id": oid, "tur": tur, "deneme": len(plan)})
        print(f"Oturum başladı: {tur}, {len(plan)} deneme, {len(eog) / 100:.0f} sn")

    def _oturum_adim(self):
        o = self.oturum
        i = o["i"]
        e, g, et = o["eog"][i:i + 20], o["gyro"][i:i + 20], o["et"][i:i + 20]
        self.yayinla("ham", {"o": o["id"], "n": self.n, "e": [int(x) for x in e], "g": [int(x) for x in g],
                             "y": "".join(S.ETIKET_KARAKTERI.get(x, "-") for x in et), "l": 0})
        self.n += len(e)
        o["i"] += 20
        sira = sum(1 for b in V.eylem_bloklari(o["et"][:o["i"]]))
        yonerge = et[-1] if et else "-"
        self.yayinla("ekran", dict(ekran="oturum", baslik="KALİBRASYON" if o["tur"] == "kalibrasyon" else "VERİ TOPLAMA",
                                   secili={"sol": "SOLA BAK", "sag": "SAĞA BAK", "cift": "2 KEZ KIRP", "tek": "1 KEZ KIRP",
                                           "dinlen": "DİNLEN"}.get(yonerge, "ORTAYA BAK"),
                                   oturum=dict(tur=o["tur"], sira=sira, toplam=len(o["plan"]))), True)
        if o["i"] >= len(o["eog"]):
            kayit = dict(eog=o["eog"].astype(float), gyro=o["gyro"].astype(float), etiket=o["et"],
                         lo=np.zeros(len(o["eog"]), int))
            kal, hata = V.kalibrasyon_kayittan(kayit, self.kal)
            if kal:
                self.kal = kal
                self.tesp = E.Tespitci(kal)
            k = kal or self.kal
            self.yayinla("oturum", {"durum": "bitti", "id": o["id"], "tur": o["tur"], "basari": kal is not None,
                                    "hata": hata, "kal": {"sakkad": round(k.sakkad, 1), "kirpma": round(k.kirpma, 1),
                                                          "gurultu": round(k.gurultu, 2), "isaret": k.isaret,
                                                          "yon": k.kirpma_yonu}})
            print(f"Oturum bitti: {'tamam' if kal else hata}")
            self.oturum = None

    # ------------------------------------------------------------ sinyal + tanıma
    def _sinyal_adim(self):
        e, g = self.akis.uret(20)
        for x, gy in zip(e, g):
            if self.tesp.ornek(self.kal, float(x), float(gy)):
                self._sinifla()
        if time.time() < self.akis_bitis:
            self.yayinla("ham", {"o": 0, "n": self.n, "e": [int(x) for x in e], "g": [int(x) for x in g],
                                 "y": "-" * len(e), "l": 0})
        self.n += len(e)

    def _sinifla(self):
        w, gw = self.tesp.normalize(self.kal)
        if self.model is not None:
            from yz import model_c as M
            s, olas = M.cnn_tahmin(self.model, w, gw)
        else:
            s, olas = E.kural_sinifla(w, self.kal)
        guven = float(olas[s])
        red = ""
        if s != E.DINLENME:                    # cihazdaki pencereSinifla ile aynı kurallar
            if guven < E.MIN_GUVEN:
                red = "dusuk_guven"
            elif self.mpu and max(abs(np.asarray(gw))) * E.GYRO_OLCEK > E.GYRO_ESIK:
                red = "bas_hareketi"
            elif s in (E.SOL, E.SAG) and self.son_bakis and s != self.son_bakis and \
                    self.tesp.tetik_n - self.son_bakis_bitis < E.DONUS_ORNEK:
                red = "geri_donus"
        karar = E.DINLENME if red else s
        if karar in (E.SOL, E.SAG):
            self.son_bakis, self.son_bakis_bitis = karar, self.tesp.tetik_n + 120
        self.yayinla("olay", {"s": E.SINIF_ADI[s], "g": round(guven, 2), "k": self.sinif_adi, "r": red,
                             "n": self.tesp.tetik_n})
        print(f"  olay: {E.SINIF_ADI[s]:8s} {guven:.2f}{'  red: ' + red if red else ''}")
        if karar != E.DINLENME:
            self.arayuz.hareket(karar)

    def _hasta(self):
        """Sanal hasta: bir hedef seçer, ekrana bakarak gereken hareketleri yapar."""
        simdi = time.time()
        if self.a.senaryo == "sessiz" or self.oturum:
            return
        if self.hedef is None and simdi > self.sonraki_hedef:
            if self.a.senaryo == "acil":
                self.hedef = "ACİL ÇAĞRI"
                self.a.senaryo = "hasta"
            else:
                self.hedef = random.choice([c[0] for c in self.arayuz.cumleler[2:]] + ["EVET", "HAYIR"])
            print(f"Sanal hasta hedefi: {self.hedef}")
            self.sonraki_hareket = simdi + 1
        if self.hedef and simdi > self.sonraki_hareket and self.arayuz.ekran in ("menu", "cumle", "acil_onay"):
            h = self.arayuz.hedefe_hareket(self.hedef)
            if h == E.SOL:
                self.akis.bakis(-1, 0, tutma=random.uniform(0.3, 0.6))
            elif h == E.SAG:
                self.akis.bakis(+1, 0, tutma=random.uniform(0.3, 0.6))
            elif h == E.CIFT:
                self.akis.cift_kirp(0)
            if self.hedef == "ACİL ÇAĞRI" and self.arayuz.ekran == "acil":
                self.hedef = None
            self.sonraki_hareket = simdi + random.uniform(2.2, 3.2)
        if self.hedef and simdi - self.sonraki_hedef > 120:      # çok uzun sürdü: vazgeç
            self.hedef, self.sonraki_hedef = None, simdi + 30

    def durum(self):
        d = {"mod": "oturum" if self.oturum else self.arayuz.ekran, "elektrot": True, "lo": 0,
             "sinyal": int(self.kisi.taban), "rssi": -50 - random.randint(0, 10), "sessiz": False,
             "sinif": "model" if self.model is not None else "kural", "model": self.sinif_adi,
             "model_bilgi": "simülatör", "kal": {"gecerli": self.kal.gecerli, "sakkad": round(self.kal.sakkad),
                                                "kirpma": round(self.kal.kirpma), "gurultu": round(self.kal.gurultu, 1),
                                                "isaret": int(self.kal.isaret), "yon": int(self.kal.kirpma_yonu)},
             "esik": round(self.tesp.esik(self.kal)), "calisma": int(time.time() - self.baslangic), "kayip": 0,
             "ses": True, "akis": time.time() < self.akis_bitis, "simulator": True}
        if self.dht:                       # cihaz da bu alanları yalnızca parça açıkken gönderir
            d.update(sic=round(23.5 + 0.3 * np.sin(time.time() / 600), 1), nem=45)
        if self.mpu:
            d["mpu"] = True
        return d

    def calis(self):
        if self.a.sunucu:
            host, port = self.a.sunucu, ayarlar.MQTT_PORTU
        else:
            print("Sunucu aranıyor (UDP keşif)...")
            bulunan = sunucu_bul()
            if not bulunan:
                sys.exit("Sunucu bulunamadı: önce baslat.bat ile sunucuyu çalıştır.")
            host, port = bulunan
        print(f"Sunucu: {host}:{port}")
        print(f"Donanım (ayarlar.h): MPU6050 {'var' if self.mpu else 'yok'}, DHT11 {'var' if self.dht else 'yok'}")
        self.istemci.connect(host, port, keepalive=15)
        self.istemci.loop_start()
        self.baslangic = time.time()
        son_durum, son_ekran = 0, None
        sonraki = time.time()
        while True:
            with self.kilit:
                oturumda = self.oturum is not None
                if oturumda:
                    self._oturum_adim()
                else:
                    self._sinyal_adim()
                    self._hasta()
                self.arayuz.dongu()
                self._mesaj_tekrar()
                if not self.oturum:
                    oz = self.arayuz.ozet()
                    if oz != son_ekran or time.time() - son_durum > 5:
                        self.yayinla("ekran", oz, True)
                        son_ekran = oz
                if time.time() - son_durum > 5:
                    son_durum = time.time()
                    self.yayinla("durum", self.durum(), True)
            sonraki += 0.2 / self.a.hiz if oturumda else 0.2     # 20 örnek = 0.2 sn (oturum hızlandırılabilir)
            time.sleep(max(0.0, sonraki - time.time()))


def main():
    p = argparse.ArgumentParser(description="Sanal ALS cihazı")
    p.add_argument("--sunucu", help="sunucu IP'si (verilmezse UDP ile aranır)")
    p.add_argument("--senaryo", choices=["hasta", "sessiz", "acil"], default="hasta")
    p.add_argument("--model", choices=["kural", "cnn"], default="kural")
    p.add_argument("--hiz", type=float, default=1.0, help="oturum hızı çarpanı")
    p.add_argument("--tohum", type=int, default=None)
    a = p.parse_args()
    try:
        SanalCihaz(a).calis()
    except KeyboardInterrupt:
        print("\nKapatıldı.")


if __name__ == "__main__":
    main()
