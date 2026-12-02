"""Sunucu ayarları. Cihaz tarafındaki karşılıkları als/cihaz/include/ayarlar.h içindedir."""
import os

KLASOR = os.path.dirname(os.path.abspath(__file__))

# --- Ağ ---
# 0.0.0.0 = bütün ağ arayüzleri (cihaz Wi-Fi'den bağlanabilsin). Sadece bu bilgisayarda denemek için
# ALS_DINLEME=127.0.0.1 ortam değişkeni verilebilir.
DINLEME_ADRESI = os.environ.get("ALS_DINLEME", "0.0.0.0")
HTTP_PORTU = 5050          # web paneli: http://localhost:5050 (otopark paneli 5000'de)
MQTT_PORTU = 1883          # dahili MQTT aracısı (broker)
KESIF_PORTU = 5002         # cihaz "ALS_KIM" yayınını buraya atar (ayarlar.h: KESIF_PORTU)
DAHILI_BROKER = True       # False: bilgisayarda kurulu ayrı bir broker (ör. Mosquitto) kullanılır
MQTT_SUNUCU = "127.0.0.1"  # panelin bağlandığı broker (dahili broker için 127.0.0.1)

# --- Cihaz ---
CIHAZ_ADI = "als1"             # ayarlar.h: CIHAZ_ADI
CIHAZ_ANAHTARI = "als-1234"    # ayarlar.h: CIHAZ_ANAHTARI (MQTT şifresi)
PANEL_MQTT_KULLANICI = "panel"
PANEL_MQTT_SIFRESI = "als-panel-" + CIHAZ_ANAHTARI

# --- Klasörler ---
VERI_KLASORU = os.environ.get("ALS_VERI", os.path.join(KLASOR, "veri"))
KAYIT_KLASORU = os.path.join(VERI_KLASORU, "kayitlar")
MODEL_KLASORU = os.path.join(VERI_KLASORU, "model")
VERITABANI = os.path.join(VERI_KLASORU, "als.db")
AYAR_DOSYASI = os.path.join(VERI_KLASORU, "ayarlar.json")      # Telegram, uyarı eşikleri (panelden)
MODEL_H = os.environ.get("ALS_MODEL_H") or os.path.normpath(os.path.join(KLASOR, "..", "cihaz", "include", "model.h"))

# --- Uyarılar (panelden de değiştirilebilir) ---
VARSAYILAN_PANEL_AYARLARI = {
    "telegram_token": "",
    "telegram_sohbetler": [],        # bildirim gidecek sohbet kimlikleri
    "sicaklik_alt": 18.0,            # oda bu aralığın dışına çıkarsa bakıcı uyarılır
    "sicaklik_ust": 28.0,
    "cevrimdisi_uyari_sn": 60,       # cihaz bu kadar süre bağlanmazsa uyarı
    "elektrot_uyari_sn": 120,        # elektrot bu kadar süre temassızsa uyarı
    "acil_tekrar_sn": 60,            # onaylanmayan acil çağrı bu aralıkla tekrar bildirilir
    "aktif_kisi": "denek1",          # veri toplamada kayıtlara yazılan kişi adı
}

CANLI_SINYAL_SN = 12               # panel grafiği için bellekte tutulan son sinyal (sn)
