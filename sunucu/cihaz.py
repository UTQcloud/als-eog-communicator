"""Cihazla MQTT üzerinden konuşan kısım.

Cihazdan gelenler (als/als1/...):
    baglanti  "1"/"0" (saklanan; cihaz habersiz koparsa aracı "0" yayınlar)
    durum     5 sn'de bir: elektrot, Wi-Fi, kalibrasyon, model ... (sıcaklık/nem DHT11 takılıysa)
    ekran     hasta ekranının özeti (panelde ayna)
    olay      tanınan her göz hareketi (sınıf, güven, yok sayıldıysa sebebi)
    mesaj     hastanın seçtiği / yazdığı mesaj → kaydedilir, cihaza "onay" döner (telefona Blynk ile cihaz kendisi gönderir)
    ham       0.2 sn'lik ham sinyal paketleri (canlı grafik ve eğitim verisi)
    oturum    kalibrasyon / veri toplama başladı-bitti
Cihaza giden: als/als1/komut  {"k": "...", ...}
"""
import collections
import csv
import datetime
import json
import logging
import os
import re
import threading
import time

import paho.mqtt.client as mqtt

import ayarlar
from yz.sentetik import KARAKTER_ETIKET

log = logging.getLogger("als.cihaz")

# Cihazın bildirdiği son açılış sebebi → günlükte görünen açıklama ve renk
ACILIS = {
    # ESP32'de EN düğmesi ve yazılım yükleme de "güç açılışı" sayılır; kendiliğinden olduysa besleme çökmüştür
    "guc": ("orta", "güç açılışı: fiş takıldı / reset düğmesi / yazılım yüklendi — kendiliğinden olduysa besleme çöktü"),
    "gerilim_dustu": ("kotu", "gerilim düştü: besleme yetmedi (hoparlör / Wi-Fi akım çekti)"),
    "cokme": ("kotu", "yazılım çöktü"),
    "bekci": ("kotu", "bir görev takıldı (bekçi zamanlayıcısı)"),
    "yazilim": ("bilgi", "yazılım kendini yeniden başlattı"),
    "harici": ("bilgi", "reset düğmesi ya da yazılım yükleme"),
    "uyku": ("bilgi", "uykudan uyandı"),
}


def dosya_adi(metin):
    tablo = str.maketrans("çğıöşüÇĞİÖŞÜ ", "cgiosuCGIOSU_")
    return re.sub(r"[^A-Za-z0-9_-]", "", metin.translate(tablo)) or "kisi"


def sure_metni(sn):
    sn = int(sn)
    return f"{sn} sn" if sn < 60 else f"{sn // 60} dk" if sn < 3600 else f"{sn / 3600:.1f} sa"


class _KayitYazici:
    """Ham akışı CSV'ye yazar (eğitim verisi). Kayıp paketler 'lo=1' (kullanılmaz) satırlarıyla doldurulur."""

    def __init__(self, kisi, tur, oturum_id):
        os.makedirs(ayarlar.KAYIT_KLASORU, exist_ok=True)
        zaman = datetime.datetime.now()
        self.ad = f"{dosya_adi(kisi)}_{zaman:%Y%m%d_%H%M%S}_{tur}"
        self.yol = os.path.join(ayarlar.KAYIT_KLASORU, self.ad + ".csv")
        self.kisi, self.tur, self.oturum_id = kisi, tur, oturum_id
        self.baslangic = zaman.isoformat(timespec="seconds")
        self.f = open(self.yol, "w", newline="", encoding="utf-8")
        self.y = csv.writer(self.f)
        self.y.writerow(["n", "eog", "gyro", "etiket", "lo"])
        self.ornek = 0
        self.son_n = None
        self.son_e = 0
        self.sinif = collections.Counter()

    def ekle(self, n0, e, g, y, lo):
        if self.son_n is not None and 0 < n0 - self.son_n - 1 < 300:
            for k in range(self.son_n + 1, n0):          # kayıp paket: yeri dolu dursun, kullanılmasın
                self.y.writerow([k, self.son_e, 0, "-", 1])
                self.ornek += 1
        for i in range(len(e)):
            et = KARAKTER_ETIKET.get(y[i] if i < len(y) else "-", "-")
            self.y.writerow([n0 + i, e[i], g[i] if i < len(g) else 0, et, lo])
            if et != "-":
                self.sinif[et] += 1
        self.ornek += len(e)
        self.son_n = n0 + len(e) - 1
        self.son_e = e[-1] if e else self.son_e

    def kapat(self, meta):
        self.f.close()
        meta = dict(meta, kisi=self.kisi, tur=self.tur, baslangic=self.baslangic,
                    bitis=datetime.datetime.now().isoformat(timespec="seconds"), ornek=self.ornek, fs=100,
                    cihaz=ayarlar.CIHAZ_ADI, etiketli_ornek=dict(self.sinif))
        with open(os.path.join(ayarlar.KAYIT_KLASORU, self.ad + ".json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return meta


class CihazYoneticisi:
    def __init__(self, db, panel_ayar):
        self.db, self.panel_ayar = db, panel_ayar
        self.kilit = threading.RLock()
        self.baglanti = None                  # cihazın son "baglanti" yayını
        self.son_gorulme = 0.0
        self.durum, self.durum_zaman = {}, 0.0
        self.ekran = {}
        self.olaylar = collections.deque(maxlen=30)
        self.sinyal = collections.deque(maxlen=ayarlar.CANLI_SINYAL_SN * 100)
        self.sinyal_izlendi = 0.0
        self.son_akis_istegi = 0.0
        self.oturum = None                    # aktif yönergeli oturumun kaydı
        self.oturum_bilgi = None              # panelde gösterilen ilerleme
        self.serbest = None                   # yönergesiz (serbest) kayıt
        self.son_oturum = None                # son biten oturumun sonucu
        self.uyari_bayrak = {}
        self.son_uyarilar = collections.deque(maxlen=10)
        self.acil_bildirim = {}               # mesaj_id → (son bildirim zamanı, adet)
        self.son_gunluk = collections.deque(maxlen=40)
        self.haber_yok = False                # 15 sn'dir cihazdan mesaj gelmedi (günlüğe bir kez yazılır)
        self.son_kayip_yazim = 0.0
        self.mqtt_bagli = False
        self.gunluk("bilgi", "Sunucu başladı")
        self.istemci = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="als-panel")
        self.istemci.username_pw_set(ayarlar.PANEL_MQTT_KULLANICI, ayarlar.PANEL_MQTT_SIFRESI)
        self.istemci.on_connect = self._baglandi
        self.istemci.on_disconnect = self._koptu
        self.istemci.on_message = self._geldi
        self.istemci.reconnect_delay_set(1, 5)
        self.istemci.connect_async(ayarlar.MQTT_SUNUCU, ayarlar.MQTT_PORTU, keepalive=30)
        self.istemci.loop_start()
        threading.Thread(target=self._bekci, name="bekci", daemon=True).start()

    # ------------------------------------------------------------ MQTT
    def konu(self, alt):
        return f"als/{ayarlar.CIHAZ_ADI}/{alt}"

    def komut(self, **k):
        self.istemci.publish(self.konu("komut"), json.dumps(k, ensure_ascii=False), qos=1)

    def _baglandi(self, istemci, _u, _b, kod, _o):
        if kod.is_failure:
            log.error("Panel MQTT'ye baglanamadi: %s", kod)
            return
        self.mqtt_bagli = True
        istemci.subscribe(self.konu("#"), qos=1)

    def _koptu(self, *_):
        self.mqtt_bagli = False

    def _geldi(self, _i, _u, msg):
        alt = msg.topic.rsplit("/", 1)[-1]
        if alt == "komut":
            return
        try:
            metin = msg.payload.decode("utf-8", errors="replace")
            if alt == "baglanti":
                yeni, eski = metin.strip(), self.baglanti
                self.baglanti = yeni
                if yeni == "1":
                    self.son_gorulme = time.time()
                    if eski != "1":
                        self.gunluk("iyi", "Cihaz bağlandı (Wi-Fi + MQTT)")
                elif yeni == "0" and eski != "0":
                    self.gunluk("kotu", "Cihazın bağlantısı koptu: Wi-Fi gitti ya da kart kapandı/yeniden başladı")
                return
            veri = json.loads(metin) if metin else {}
            self.son_gorulme = time.time()
            if self.haber_yok:
                self.haber_yok = False
                self.gunluk("iyi", "Cihazdan yeniden haber geliyor")
            isleyici = getattr(self, "_" + alt, None)
            if isleyici:
                isleyici(veri)
        except Exception:
            log.exception("Cihaz mesaji islenemedi (%s)", msg.topic)

    def _durum(self, v):
        eski = self.durum
        self.durum, self.durum_zaman = v, time.time()
        self._durum_gunlugu(eski, v)

    def _durum_gunlugu(self, e, v):
        """Durumdaki değişiklikleri (yeniden başlama, Wi-Fi, Blynk, elektrot, hoparlör) günlüğe yazar."""
        sebep = v.get("acilis")
        seviye, aciklama = ACILIS.get(sebep, ("orta", sebep or "bilinmiyor"))
        cal = v.get("calisma")
        if not e:
            if cal is not None:                # sunucu yeni açıldı: cihaz yakın zamanda açıldıysa sebebi önemli
                self.gunluk(seviye if cal < 600 else "bilgi", f"Cihaz {sure_metni(cal)} önce açılmış — son açılış: {aciklama}")
        elif cal is not None and e.get("calisma") is not None and cal < e["calisma"]:
            self.gunluk(seviye, f"Cihaz YENİDEN BAŞLADI — sebep: {aciklama}")
            return                             # açılışta diğer alanlar sıfırdan gelir, ayrıca yazma
        if not e:
            return
        r, er = v.get("rssi"), e.get("rssi")
        if r and er:
            if r < -78 <= er:
                self.gunluk("orta", f"Wi-Fi zayıfladı ({r} dBm): kayıtta boşluk olabilir")
            elif er < -78 <= r - 3:
                self.gunluk("iyi", f"Wi-Fi düzeldi ({r} dBm)")
        if v.get("blynk") != e.get("blynk") and v.get("blynk") is not None and e.get("blynk") is not None:
            self.gunluk("iyi" if v["blynk"] > 0 else "kotu",
                        "Blynk bağlandı: telefon bildirimleri çalışıyor" if v["blynk"] > 0 else
                        "Blynk bağlantısı koptu: telefona bildirim gitmiyor")
        if v.get("elektrot") is not None and e.get("elektrot") is not None and v["elektrot"] != e["elektrot"]:
            if v["elektrot"]:
                self.gunluk("iyi", "Elektrot teması geldi")
            else:
                lo = v.get("lo") or 0
                uc = ("LO+ " if lo & 1 else "") + ("LO− " if lo & 2 else "")
                self.gunluk("orta", f"Elektrot teması kesildi {('(' + uc.strip() + ')') if uc else ''}".strip())
        if v.get("ses") is False and e.get("ses") is True:
            self.gunluk("orta", "Hoparlör (DFPlayer) yanıt vermiyor")
        k, ek = v.get("kayip") or 0, e.get("kayip") or 0
        if k > ek and time.time() - self.son_kayip_yazim > 60:
            self.son_kayip_yazim = time.time()
            self.gunluk("orta", f"Wi-Fi: {k - ek} örnek gönderilemedi (toplam {k})")

    def _ekran(self, v):
        self.ekran = v

    def _olay(self, v):
        v["zaman"] = time.strftime("%H:%M:%S")
        self.olaylar.appendleft(v)
        self.db.olay_ekle(v.get("s"), v.get("g"), v.get("k"), v.get("r"))

    def _mesaj(self, v):
        cihaz_no = v.get("id")
        mid = self.db.mesaj_var_mi(cihaz_no)
        yeni = mid is None
        if yeni:
            mid = self.db.mesaj_ekle(cihaz_no, v.get("tur", "cumle"), v.get("metin", ""), v.get("sure"), v.get("harf"))
        self.komut(k="onay", id=cihaz_no)              # cihaz "bakıcıya iletildi" yazsın
        if not yeni:
            return
        tur = v.get("tur", "cumle")
        log.info("HASTA MESAJI [%s] %s", tur, v.get("metin"))
        if tur == "acil":
            self.uyari("acil", "🚨 ACİL ÇAĞRI! Hasta acil yardım istiyor.")
            self.acil_bildirim[mid] = (time.time(), 1)
        elif tur == "acil_iptal":
            for m in self.db.onaysiz_mesajlar():
                if m["tur"] == "acil":
                    self.db.mesaj_onayla(m["id"], "iptal (hasta)")

    def _ham(self, v):
        n0, e, g, y, lo = v.get("n", 0), v.get("e", []), v.get("g", []), v.get("y", ""), v.get("l", 0)
        with self.kilit:
            for i in range(len(e)):
                self.sinyal.append((n0 + i, e[i], g[i] if i < len(g) else 0, y[i] if i < len(y) else "-"))
            if self.oturum and v.get("o") == self.oturum.oturum_id:
                self.oturum.ekle(n0, e, g, y, 1 if lo else 0)
                self.oturum_bilgi["ornek"] = self.oturum.ornek
            if self.serbest:
                self.serbest.ekle(n0, e, g, y, 1 if lo else 0)

    def _oturum(self, v):
        durum = v.get("durum")
        with self.kilit:
            if durum == "basladi":
                if self.oturum:
                    self._oturum_kapat("iptal", {"hata": "yeni oturum başladı"})
                kisi = self.panel_ayar().get("aktif_kisi") or "denek"
                self.oturum = _KayitYazici(kisi, v.get("tur", "veri"), v.get("id"))
                self.oturum_bilgi = dict(ad=self.oturum.ad, tur=v.get("tur"), deneme=v.get("deneme"), ornek=0,
                                         kisi=kisi, baslangic=time.time())
                self.db.kayit_baslat(self.oturum.ad, kisi, v.get("tur"))
                self.gunluk("bilgi", f"{'Kalibrasyon' if v.get('tur') == 'kalibrasyon' else 'Veri toplama'} başladı ({kisi})")
                log.info("Oturum basladi: %s", self.oturum.ad)
            elif durum in ("bitti", "iptal") and self.oturum and v.get("id") == self.oturum.oturum_id:
                self._oturum_kapat("tamam" if durum == "bitti" and v.get("basari") else
                                   ("iptal" if durum == "iptal" else "kalibrasyon_hatasi"), v)

    def _oturum_kapat(self, sonuc, v):
        meta = self.oturum.kapat({"cihaz_kalibrasyonu": v.get("kal"), "basari": v.get("basari"), "hata": v.get("hata"),
                                  "sonuc": sonuc})
        self.db.kayit_bitir(self.oturum.ad, self.oturum.ornek, sonuc, meta)
        self.son_oturum = dict(ad=self.oturum.ad, sonuc=sonuc, hata=v.get("hata"), kal=v.get("kal"),
                               ornek=self.oturum.ornek, etiketli=dict(self.oturum.sinif))
        ne = "Kalibrasyon" if self.oturum.tur == "kalibrasyon" else "Veri toplama"
        if sonuc == "tamam":
            self.gunluk("iyi", f"{ne} tamamlandı ({self.oturum.ornek // 100} sn kayıt)")
        elif sonuc == "iptal":
            self.gunluk("orta", f"{ne} iptal edildi")
        else:
            self.gunluk("kotu", f"{ne}: kalibrasyon tutmadı — {v.get('hata') or 'sebep yok'}")
        log.info("Oturum bitti: %s (%s, %d ornek)", self.oturum.ad, sonuc, self.oturum.ornek)
        self.oturum, self.oturum_bilgi = None, None

    # ------------------------------------------------------------ panel işlemleri
    def geliyorum(self, mesaj_id, kim):
        """Bakıcı panelden 'geliyorum' dedi (Blynk'teki düğme doğrudan cihaza gider)."""
        m = self.db.mesaj(mesaj_id)
        if not m or m["onay_zaman"]:
            return False
        for o in self.db.onaysiz_mesajlar():               # bu ve önceki yanıtsız mesajların hepsi
            if o["id"] <= mesaj_id:
                self.db.mesaj_onayla(o["id"], kim)
                self.acil_bildirim.pop(o["id"], None)
        self.komut(k="geliyor", kim=kim[:16])
        log.info("Bakici geliyor: %s (mesaj %d)", kim, mesaj_id)
        return True

    def serbest_kayit(self, acik):
        with self.kilit:
            if acik and not self.serbest:
                self.serbest = _KayitYazici(self.panel_ayar().get("aktif_kisi") or "denek", "serbest", 0)
                self.db.kayit_baslat(self.serbest.ad, self.serbest.kisi, "serbest")
                self.komut(k="akis", sure=20)
            elif not acik and self.serbest:
                meta = self.serbest.kapat({"sonuc": "tamam"})
                self.db.kayit_bitir(self.serbest.ad, self.serbest.ornek, "tamam", meta)
                self.serbest = None

    def sinyal_al(self, son_n):
        self.sinyal_izlendi = time.time()
        with self.kilit:
            veri = list(self.sinyal)
        if son_n >= 0 and veri and son_n > veri[-1][0]:
            # Cihaz yeniden başlamış (ör. yazılım yüklendi): örnek sayacı sıfırdan başladı, panelin bildiği numaradan
            # büyüğü hiç gelmeyecek. Yeniden başladıktan sonraki örnekler gönderilir; panel küçük numarayı görünce
            # grafiği sıfırlar. (Eskiden grafik sayfa yenilenene kadar donuk kalıyordu.)
            i = len(veri) - 1
            while i > 0 and veri[i - 1][0] < veri[i][0]:
                i -= 1
            veri = veri[i:]
        elif son_n >= 0:
            veri = [s for s in veri if s[0] > son_n]
        return veri[-1500:]

    def bagli_mi(self):
        return self.baglanti != "0" and time.time() - self.son_gorulme < 15

    def ozet(self):
        with self.kilit:
            ob = dict(self.oturum_bilgi) if self.oturum_bilgi else None
            if ob:
                ob["sure"] = round(time.time() - ob.pop("baslangic"))
            serbest = dict(ad=self.serbest.ad, ornek=self.serbest.ornek) if self.serbest else None
        return dict(bagli=self.bagli_mi(), son_gorulme=round(time.time() - self.son_gorulme) if self.son_gorulme else None,
                    mqtt=self.mqtt_bagli, durum=self.durum, ekran=self.ekran, olaylar=list(self.olaylar)[:15],
                    oturum=ob, serbest=serbest, son_oturum=self.son_oturum, uyarilar=list(self.son_uyarilar),
                    gunluk=list(self.son_gunluk)[:25])

    # ------------------------------------------------------------ cihaz günlüğü
    def gunluk(self, seviye, metin):
        """Bağlantı / yeniden başlama / sensör değişikliklerinin kaydı (panelde "Cihaz günlüğü")."""
        self.db.gunluk_ekle(seviye, metin)
        self.son_gunluk.appendleft(dict(zaman=time.strftime("%H:%M:%S"), seviye=seviye, metin=metin))
        log.info("GUNLUK [%s] %s", seviye, metin)

    # ------------------------------------------------------------ uyarılar
    def uyari(self, tur, metin):
        self.db.uyari_ekle(tur, metin)
        self.son_uyarilar.appendleft(dict(zaman=time.strftime("%H:%M:%S"), tur=tur, metin=metin))
        log.warning("UYARI: %s", metin)

    def _bayrak(self, ad, durum, acik_metin, kapali_metin=None):
        """Bir koşul ilk kez oluşunca (ve isteğe bağlı düzelince) bir kez uyar."""
        if durum and not self.uyari_bayrak.get(ad):
            self.uyari_bayrak[ad] = True
            self.uyari(ad, acik_metin)
        elif not durum and self.uyari_bayrak.get(ad):
            self.uyari_bayrak[ad] = False
            if kapali_metin:
                self.uyari(ad + "_duzeldi", kapali_metin)

    def _bekci(self):
        baslangic = time.time()
        while True:
            time.sleep(2)
            try:
                simdi = time.time()
                a = self.panel_ayar()
                # Canlı grafik açıksa ya da serbest kayıt sürüyorsa cihazdan ham akış iste
                if (simdi - self.sinyal_izlendi < 15 or self.serbest) and simdi - self.son_akis_istegi > 10:
                    self.son_akis_istegi = simdi
                    self.komut(k="akis", sure=20)
                bagli = self.bagli_mi()
                if (not bagli and self.son_gorulme and self.baglanti != "0" and not self.haber_yok
                        and simdi - self.son_gorulme > 15):
                    self.haber_yok = True
                    self.gunluk("kotu", "Cihazdan 15 sn'dir haber yok (Wi-Fi koptu ya da kart takıldı)")
                if simdi - baslangic > 30:         # sunucu yeni açıldıysa cihaza bağlanma fırsatı ver
                    kopuk = (not bagli) and (simdi - (self.son_gorulme or baslangic) > a["cevrimdisi_uyari_sn"])
                    self._bayrak("cevrimdisi", kopuk and self.son_gorulme > 0,
                                 "⚠️ Hasta cihazının bağlantısı koptu (pil / Wi-Fi?)", "✅ Hasta cihazı tekrar bağlandı")
                d = self.durum if bagli else {}
                elektrot_yok = bagli and d.get("elektrot") is False and d.get("mod") != "oturum"
                if elektrot_yok:
                    self.uyari_bayrak.setdefault("_elektrot_bas", simdi)
                else:
                    self.uyari_bayrak.pop("_elektrot_bas", None)
                uzun = elektrot_yok and simdi - self.uyari_bayrak.get("_elektrot_bas", simdi) > a["elektrot_uyari_sn"]
                self._bayrak("elektrot", uzun, "⚠️ Elektrot teması yok: hasta cihazı kullanamıyor",
                             "✅ Elektrot teması düzeldi")
                sic = d.get("sic")
                disarda = sic is not None and not (a["sicaklik_alt"] <= sic <= a["sicaklik_ust"])
                self._bayrak("sicaklik", disarda, f"🌡 Oda sıcaklığı {sic}°C (uygun aralık "
                             f"{a['sicaklik_alt']:.0f}-{a['sicaklik_ust']:.0f}°C)")
                for mid, (son, adet) in list(self.acil_bildirim.items()):   # yanıtlanmayan acil çağrı
                    m = self.db.mesaj(mid)
                    if not m or m["onay_zaman"] or adet >= 10:
                        self.acil_bildirim.pop(mid, None)
                    elif simdi - son > a["acil_tekrar_sn"]:
                        self.acil_bildirim[mid] = (simdi, adet + 1)
                        self.uyari("acil", f"🚨 ACİL ÇAĞRI hâlâ yanıtlanmadı ({adet + 1}. hatırlatma)")
            except Exception:
                log.exception("Bekci hatasi")
