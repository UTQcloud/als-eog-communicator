"""ALS göz iletişim sistemi — sunucu ve bakıcı paneli.

Çalıştır: baslat.bat (ya da: python app.py) → tarayıcıda http://localhost:5050
Aynı anda çalışanlar:
    MQTT aracısı (1883)  ← cihaz ve panel buradan haberleşir (mqtt_broker.py)
    UDP keşif (5002)     ← cihaz sunucuyu kendisi bulur (kesif.py)
    Telegram dinleyici   ← bakıcının "Geliyorum" düğmesi (telegram_bot.py)
    Web paneli (5050)    ← bu dosya
"""
import json
import logging
import os
import socket
import subprocess
import sys
import threading

from flask import Flask, abort, jsonify, render_template, request, send_from_directory

import ayarlar
import kesif
from cihaz import CihazYoneticisi
from mqtt_broker import MiniBroker
from telegram_bot import TelegramBot
from veritabani import Veritabani

log = logging.getLogger("als")
KOMUTLAR = {"kalibrasyon", "veri", "iptal", "duraklat", "devam", "menu", "siniflandirici", "ses", "hareket",
            "kalibrasyon_sifirla", "akis"}


class PanelAyarlari:
    """veri/ayarlar.json: Telegram ve uyarı eşikleri (panelden değiştirilir)."""

    def __init__(self, yol):
        self.yol = yol
        self.kilit = threading.Lock()
        self.veri = dict(ayarlar.VARSAYILAN_PANEL_AYARLARI)
        if os.path.exists(yol):
            with open(yol, encoding="utf-8") as f:
                self.veri.update(json.load(f))

    def __call__(self):
        with self.kilit:
            return dict(self.veri)

    def guncelle(self, yeni):
        with self.kilit:
            for k, v in yeni.items():
                if k in ayarlar.VARSAYILAN_PANEL_AYARLARI:
                    tip = type(ayarlar.VARSAYILAN_PANEL_AYARLARI[k])
                    self.veri[k] = [str(x).strip() for x in v if str(x).strip()] if tip is list else tip(v)
            with open(self.yol, "w", encoding="utf-8") as f:
                json.dump(self.veri, f, ensure_ascii=False, indent=2)


class Egitici:
    """Panelden 'Modeli eğit' düğmesi: egit.py ayrı süreçte çalışır, çıktısı panelde görünür."""

    def __init__(self):
        self.surec = None
        self.log_yolu = os.path.join(ayarlar.MODEL_KLASORU, "egitim.log")

    def baslat(self, model):
        if self.calisiyor():
            return False
        os.makedirs(ayarlar.MODEL_KLASORU, exist_ok=True)
        ortam = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        cikti = open(self.log_yolu, "w", encoding="utf-8")
        self.surec = subprocess.Popen([sys.executable, "egit.py", "--model", model], cwd=ayarlar.KLASOR,
                                      stdout=cikti, stderr=subprocess.STDOUT, env=ortam)
        return True

    def calisiyor(self):
        return self.surec is not None and self.surec.poll() is None

    def durum(self):
        satirlar = []
        if os.path.exists(self.log_yolu):
            with open(self.log_yolu, encoding="utf-8", errors="replace") as f:
                satirlar = [s.rstrip() for s in f if s.strip() and "tensorflow" not in s.lower()
                            and not s.startswith(("WARNING", "I0000", "W0000"))]
        return dict(calisiyor=self.calisiyor(), kod=None if self.surec is None else self.surec.poll(),
                    log=satirlar[-40:])


def model_raporu():
    yol = os.path.join(ayarlar.MODEL_KLASORU, "rapor.json")
    if not os.path.exists(yol):
        return None
    with open(yol, encoding="utf-8") as f:
        r = json.load(f)
    r["resimler"] = sorted(x for x in os.listdir(ayarlar.MODEL_KLASORU) if x.endswith(".png"))
    return r


def uygulama_olustur(cihaz, db, tg, panel_ayar, egitici):
    app = Flask(__name__)
    app.json.ensure_ascii = False

    @app.get("/")
    def panel():
        return render_template("index.html")

    @app.get("/api/durum")
    def durum():
        o = cihaz.ozet()
        o["onaysiz"] = db.onaysiz_mesajlar()[:10]
        o["telegram"] = dict(ayarli=tg.ayarli(), hata=tg.son_hata)
        return jsonify(o)

    @app.get("/api/sinyal")
    def sinyal():
        return jsonify(cihaz.sinyal_al(int(request.args.get("son", -1))))

    @app.get("/api/mesajlar")
    def mesajlar():
        return jsonify(dict(mesajlar=db.mesajlar(int(request.args.get("limit", 200))), yazma=db.yazma_istatistigi(),
                            olaylar=db.olay_istatistigi(), uyarilar=db.uyarilar(30)))

    @app.post("/api/mesajlar/<int:mid>/onay")
    def onay(mid):
        kim = (request.get_json(silent=True) or {}).get("kim") or "Bakıcı"
        return jsonify(ok=cihaz.geliyorum(mid, kim))

    @app.post("/api/komut")
    def komut():
        k = request.get_json(silent=True) or {}
        if k.get("k") not in KOMUTLAR:
            abort(400)
        if not cihaz.bagli_mi():
            return jsonify(ok=False, hata="Cihaz bağlı değil"), 409
        cihaz.komut(**k)
        return jsonify(ok=True)

    @app.get("/api/kayitlar")
    def kayitlar():
        return jsonify(db.kayitlar())

    @app.delete("/api/kayitlar/<ad>")
    def kayit_sil(ad):
        if "/" in ad or "\\" in ad or ".." in ad:
            abort(400)
        for uzanti in (".csv", ".json"):
            yol = os.path.join(ayarlar.KAYIT_KLASORU, ad + uzanti)
            if os.path.exists(yol):
                os.remove(yol)
        db.kayit_sil(ad)
        return jsonify(ok=True)

    @app.post("/api/serbest")
    def serbest():
        cihaz.serbest_kayit(bool((request.get_json(silent=True) or {}).get("acik")))
        return jsonify(ok=True)

    @app.get("/api/ayarlar")
    def ayar_oku():
        a = panel_ayar()
        t = a.get("telegram_token", "")
        a["telegram_token"] = (t[:6] + "…" + t[-4:]) if len(t) > 12 else ("" if not t else "…")
        a["telegram_bulunan"] = tg.bulunan
        a["telegram_bot"], a["telegram_hata"] = tg.bot_adi, tg.son_hata
        a["cihaz"] = dict(ad=ayarlar.CIHAZ_ADI, mqtt_portu=ayarlar.MQTT_PORTU, kesif_portu=ayarlar.KESIF_PORTU)
        return jsonify(a)

    @app.post("/api/ayarlar")
    def ayar_yaz():
        yeni = request.get_json(silent=True) or {}
        if "…" in str(yeni.get("telegram_token", "")):
            yeni.pop("telegram_token")              # maskeli hali geri geldi: değiştirilmedi
        try:
            panel_ayar.guncelle(yeni)
        except (TypeError, ValueError) as e:
            return jsonify(ok=False, hata=str(e)), 400
        return jsonify(ok=True)

    @app.post("/api/telegram/test")
    def telegram_test():
        adet = tg.test_gonder("✅ ALS paneli test mesajı: bildirimler bu sohbete gelecek.")
        return jsonify(ok=adet > 0, adet=adet, hata=tg.son_hata)

    @app.get("/api/model")
    def model():
        return jsonify(dict(rapor=model_raporu(), egitim=egitici.durum()))

    @app.get("/api/model/resim/<ad>")
    def model_resim(ad):
        if not ad.endswith(".png"):
            abort(404)
        return send_from_directory(ayarlar.MODEL_KLASORU, ad)

    @app.post("/api/egit")
    def egit():
        m = (request.get_json(silent=True) or {}).get("model", "otomatik")
        if m not in ("otomatik", "rf", "cnn"):
            abort(400)
        return jsonify(ok=egitici.baslat(m))

    @app.post("/api/edge_impulse")
    def edge_impulse():
        """Kayıtları Edge Impulse'a yüklenecek CSV'lere çevirir (ei_aktar.py, ayrı süreçte; TensorFlow yüklemesin diye)."""
        cikti = os.path.join(ayarlar.VERI_KLASORU, "edge_impulse")
        ortam = dict(os.environ, PYTHONIOENCODING="utf-8", TF_CPP_MIN_LOG_LEVEL="2")
        try:
            r = subprocess.run([sys.executable, "ei_aktar.py", "--kayitlar", ayarlar.KAYIT_KLASORU, "--cikti", cikti],
                               cwd=ayarlar.KLASOR, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=ortam, timeout=300)
        except subprocess.TimeoutExpired:
            return jsonify(ok=False, cikti="5 dakikada bitmedi"), 500
        satirlar = [s for s in (r.stdout + r.stderr).splitlines()
                    if s.strip() and not s.startswith(("WARNING", "I0000", "W0000")) and "tensorflow" not in s.lower()]
        return jsonify(ok=r.returncode == 0, klasor=cikti, cikti="\n".join(satirlar[-15:]))

    return app


def yerel_ipler():
    ipler = set()
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                ipler.add(ip)
    except OSError:
        pass
    return sorted(ipler)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for ad in ("werkzeug", "waitress"):
        logging.getLogger(ad).setLevel(logging.WARNING)
    os.makedirs(ayarlar.KAYIT_KLASORU, exist_ok=True)
    os.makedirs(ayarlar.MODEL_KLASORU, exist_ok=True)

    if ayarlar.DAHILI_BROKER:
        try:
            MiniBroker(ayarlar.MQTT_PORTU, {ayarlar.CIHAZ_ADI: ayarlar.CIHAZ_ANAHTARI,
                                            ayarlar.PANEL_MQTT_KULLANICI: ayarlar.PANEL_MQTT_SIFRESI},
                       adres=ayarlar.DINLEME_ADRESI).baslat()
        except OSError:
            log.error("MQTT portu %d kullanimda: sunucu zaten acik olabilir (ya da Mosquitto calisiyor).",
                      ayarlar.MQTT_PORTU)
            sys.exit(1)
    kesif.baslat()
    panel_ayar = PanelAyarlari(ayarlar.AYAR_DOSYASI)
    db = Veritabani(ayarlar.VERITABANI)
    cihaz = None
    tg = TelegramBot(panel_ayar, lambda mid, kim: cihaz.geliyorum(mid, kim) if cihaz else False,
                     lambda: bool(cihaz) and cihaz.bagli_mi())
    cihaz = CihazYoneticisi(db, tg, panel_ayar)
    app = uygulama_olustur(cihaz, db, tg, panel_ayar, Egitici())

    print("\n=== ALS göz iletişim sunucusu ===")
    print(f"Panel: http://localhost:{ayarlar.HTTP_PORTU}")
    for ip in yerel_ipler():
        print(f"       http://{ip}:{ayarlar.HTTP_PORTU}   (aynı ağdaki telefondan)")
    print(f"MQTT {ayarlar.MQTT_PORTU}, keşif UDP {ayarlar.KESIF_PORTU}. Cihazın açılmasını bekliyorum...\n")
    from waitress import serve
    serve(app, host=ayarlar.DINLEME_ADRESI, port=ayarlar.HTTP_PORTU, threads=8)


if __name__ == "__main__":
    main()
