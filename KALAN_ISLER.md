# Kalan işler (11 Aralık 2026)

Utku'nun bilgisayarında devam etmek için. Mimari: [MIMARI.md](MIMARI.md). Ayrıntılı adımlar: [README.md](README.md) → "Kalan işler".

## Başlamadan (Utku'nun bilgisayarında, bir kez)
- [ ] `git pull` (bu dosya, Blynk kodu, Edge Impulse betiği gelir).
- [ ] `cihaz\include\gizli.h`'a Blynk'in üç satırını ekle (`BLYNK_TEMPLATE_ID`, `BLYNK_TEMPLATE_NAME`, `BLYNK_AUTH_TOKEN`).
      Numan özel mesajla gönderir; git'e girmez. Wi-Fi satırları o ağın adı ve şifresi olmalı (ad büyük-küçük harfe duyarlı).
- [ ] PlatformIO → Upload. Seri monitörde `i` yaz: `Wi-Fi:var ... blynk:bagli` görünmeli. Yükleme kalibrasyonu ve ayarları silmez.
- [ ] `sunucu\kurulum.bat` güncel kütüphaneleri kurar (yeni bir bağımlılık yok); testler: `sunucu` klasöründe
      `python -m unittest discover -s testler` → 28 test.

## Durum
| Konu | Durum |
|---|---|
| Cihaz, gözle menü, kalibrasyon | Çalışıyor (Utku'da denendi) |
| Kendi eğitim hattı, gün ve kişi bazlı test | Hazır; 1 kişi 1 gün veri var |
| Blynk | Console kurulu; karta yüklendi, 11 Aralık'ta `blynk:bagli` görüldü. **Telefona bildirim henüz denenmedi** |
| Edge Impulse | `ei_aktar.py` ve cihazdaki `MODEL_TURU 3` hazır. Studio'da proje yok, gerçek kütüphaneyle derlenmedi |
| Güç | Powerbank (karar verildi) |

## Sırayla yapılacaklar

### 1. Blynk'i uçtan uca dene (elektrotsuz, 10 dk)
- [ ] Telefona **Blynk IoT** uygulamasını kur, Numan'ın hesabıyla gir.
- [ ] Cihazda bir cümle ya da EVET seç (butonlarla ya da panelden) → telefona bildirim, cihaz ekranında "Bakıcıya iletildi".
- [ ] Telefonda "Geliyorum" → cihaz ekranında ve sesle "Bakıcınız geliyor".
- [ ] Acil çağrı → "Critical" bildirim; iptal → `acil_iptal`.
- [ ] İsterseniz uygulamada da pano kurun (V0 etiket, V1/V3 LED, V2 düğme).

### 2. Veri topla (iki kişi × 3 gün)
- [ ] Her gün: elektrotları tak → **kalibrasyon** → 2 veri toplama oturumu. Panelde denek adı doğru olsun (Utku eskiden `denek1`).
- [ ] Günler arasında elektrotları çıkar, ertesi gün yeniden kalibre et.
- [ ] Elektrot takılıyken cihaz **powerbank'tan** beslensin; bilgisayar şarja takılıysa USB'den besleme.

### 3. Kendi modelimizi yeniden eğit
- [ ] Panel → Eğitimi başlat (ya da `egit.bat`). `sunucu\veri\model\rapor.md`'de oturum, gün ve kişi bazlı sonuçlar.
- [ ] `model.h` yenilenir → Upload → seri monitörde `Model:` satırı.

### 4. Edge Impulse
- [ ] `sunucu` klasöründe `python ei_aktar.py` → `sunucu\veri\edge_impulse\training` ve `testing`.
- [ ] edgeimpulse.com'da proje aç (ücretsiz), iki klasörü Data acquisition → Upload data ile kendi kategorisine yükle.
- [ ] Create impulse: 100 Hz, window 1500 ms, stride 1500 ms; Raw data + Classification. Eğit, Model testing sonucunu kaydet.
- [ ] Deployment → Arduino library (int8, EON) → zip'i `cihaz\lib\` altına aç.
- [ ] `cihaz\yerel.ini`'ye `build_flags = -DEI_KUTUPHANE=\"<proje>_inferencing.h\"` → Upload → `i` → `model:edge-impulse`.
- [ ] Derleme hatası olursa ilk bakılacak yer: impulse girdi boyu 300 mü (150 × 2 eksen), kütüphane klasör adı doğru mu.
- [ ] Rapor için ekran görüntüleri: Data acquisition, Impulse, Confusion matrix, Model testing, Deployment.

### 5. Gözle yazı ve hız
- [ ] YAZI YAZ ile kısa mesajı birkaç kez yaz; panel → Mesajlar'daki harf/dk değerini not al.

### 6. Yanlış acil çağrı kontrolü
- [ ] 2 Aralık'taki 4 acil çağrı bilerek mi yapıldı? (Utku)
- [ ] Yeni modelle 10 dk serbest kullanım: kaç yanlış seçim, kaç yanlış acil.

### 7. Donanım (isteğe bağlı)
- [ ] DFPlayer VCC-GND arasına 470-1000 µF kondansatör; RX hattında 1 kΩ olduğunu kontrol et.
- [ ] Buton 1-2 ve sessiz anahtarını dene (pinler MIMARI.md, bölüm 2).

### 8. Rapor ve sunum
- [ ] Mimari şeması: MIMARI.md, bölüm 1 (GitHub'da resim olarak görünür).
- [ ] Sonuçlar: kendi CNN'imiz ve Edge Impulse, gün bazlı test yan yana; karışıklık matrisleri `sunucu\veri\model`.
- [ ] Sapmalar ve gerekçeleri: MIMARI.md, bölüm 9; Telegram / Blynk / Arduino Cloud karşılaştırması: NOTLAR.md.
- [ ] Gizlilik notu: mesajlar Blynk bulutundan geçer.
- [ ] Prova: gözle cümle seç (hoparlör okusun) → telefona bildirim → "Geliyorum". Yedek: `simulator.bat`.
