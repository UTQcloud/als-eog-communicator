# Teknik notlar

Mimari, dosyalar ve kararların nedenleri. Yapılacak işler README.md'de.

## Mimari
```
Elektrotlar → AD8232 → ESP32 (1 kHz ADC → 20 ms ort. → 100 Hz) → olay tespiti → sınıflandırıcı (kural / RF / 1D-CNN)
   → OLED döner menü (sola/sağa bakış = gez, çift kırpma = seç) + DFPlayer ses
   → MQTT (dahili broker, sunucu) → bakıcı paneli (Flask) + Telegram ("Geliyorum" → cihaza geri döner) + SQLite
```
- 4 sınıf: dinlenme (doğal tek kırpma dahil), sol, sağ, çift kırpma. Yukarı/aşağı bakış yok. Tek AD8232 (kullanıcı 2 tanesini pahalı buldu).
- Elektrot: 1 LA(IN+) sağ göz dış köşesi, 2 RA(IN−) sol kaş üstü (çapraz), 3 RL alın ortası. Ters takma sorun değil
  (kalibrasyon `isaret`'i bulur), aynalamak sorun (kırpma yönü değişir).
- AD8232'nin ~0.5 Hz yüksek geçiren filtresi bakışı darbeye çevirir: bakış = iki zıt darbe (gidiş + dönüş), kırpma = darbe + yarım
  boy geri salınım. Sola bakış ve kırpma aynı yönde (negatif); ayıran şekil.

## Klasörler
- `cihaz/` PlatformIO (env `esp32dev`, huge_app). `main.cpp`: görevler (örnekleyici çekirdek 1 öncelik 10; ağ çekirdek 0, kuyruklarla),
  tanıma kuralları (MIN_GUVEN, baş hareketi, geri dönüş 80 örnek, ses çalıyor), MQTT mesaj onayı/tekrarı, buzzer/acil anonsu, butonlar,
  seri komutlar (a/d/s/k/v/p/m/t/g/i/h). `arayuz.cpp`: OLED (U8g2 `_te` fontlar = Türkçe), menüler, 2 seviyeli harf yazma + öneri
  (sözlük `kelimeler.h` + NVS'te öğrenilen kelimeler), acil, duraklat, yönergeli oturum (plan, fazlar, kalibrasyon hesabı).
- `cihaz/include/eog_isleme.h` ↔ `sunucu/yz/eog_isleme.py` BİREBİR AYNI olmalı (tespit, ikinci olay yeniden tetikleme, öznitelikler,
  kural sınıflandırıcı, kalibrasyon). `siniflandirici.h` ↔ `yz/model_c.py` (RF ağaç dizileri, CNN int8). Değişiklikten sonra
  `testler/test_c_python.py` (g++ ile C'yi derleyip karşılaştırır; MSYS2 g++ `C:\msys64\mingw64\bin`). Öznitelikler
  toleransla, RF ağaç geçişi C'nin kendi öznitelikleriyle birebir karşılaştırılır (eşiğe 1e-8 yakın değer yuvarlamayla öbür
  dala gidebiliyor). model.h'taki float'lar `%.9g` (float32 birebir).
- `cihaz/include/model.h` egit.py üretir. 2026-12-02'den beri içinde GERÇEK veriyle eğitilmiş CNN var (1 kişi, 3 oturum,
  %96,1; kullanıcı "cihaza koy" dedi). Sentetik veriyle eğitilmiş modeli BIRAKMA (gerçek donanımda yanıltır); denemede
  `--aktarma` kullan ya da `ALS_MODEL_H` ile başka dosyaya yazdır. Modelli derleme: RAM %26,3, Flash %28,6.
- `sunucu/`: `app.py` (Flask+waitress 5050, PanelAyarlari, Egitici alt süreci), `mqtt_broker.py` (kendi MQTT 3.1.1 aracısı, 1883,
  kullanıcı/şifre, retained, will), `cihaz.py` (paho istemcisi: durum/olay/mesaj/ham/oturum, CSV kayıt, uyarı bekçisi),
  `telegram_bot.py` (urllib, long polling, inline "Geliyorum"), `kesif.py` (UDP 5002 "ALS_KIM"/"ALS_SUNUCU 1883"),
  `egit.py` (oturum bazlı GroupKFold; kural vs RF vs CNN float vs CNN int8; makro F1 ile seçim; rapor.json/md/png),
  `cihaz_simulatoru.py` (sentetik EOG + aynı algoritma + sanal hasta), `araclar/sesleri_olustur.py` (Windows OneCore "Tolga" SAPI
  → lameenc MP3 → `sd_kart/mp3/`; numaralar sesler.h'tan).
- Ortam değişkenleri: `ALS_VERI` (veri klasörü), `ALS_DINLEME` (127.0.0.1 = güvenlik duvarı uyarısı olmadan yerel test),
  `ALS_MODEL_H`.
- Python sanal ortamı OneDrive DIŞINDA: `%USERPROFILE%\als_venv` (Python 3.11, TensorFlow 2.21/Keras 3 — ders notları Keras kullanıyor).
  `kurulum.bat`, `baslat.bat`, `egit.bat`, `simulator.bat`.
- Testler: `als\sunucu` içinde `%USERPROFILE%\als_venv\Scripts\python.exe -m unittest discover -s testler` (21 test).

## Kararlar (neden)
- Öneri belgesinde ESP32-S3 + 2.8" TFT yazıyordu; sepet ESP32 WROOM (elde) + 0.96" OLED oldu → kod WROOM + OLED için.
- 2026-11-18: kullanıcı MPU6050, buzzer ve DHT11'i "şimdilik gerek yok" diye çıkardı. Kodları duruyor, `ayarlar.h`'ta
  `MPU_VAR`/`BUZZER_VAR`/`DHT_VAR` = 0 (kapalıyken derleme dışı; 1 yapılınca da derlendiği denendi). Kılavuzda "Şimdilik takılmayanlar".
  - Buzzer yokken: acil alarmı = DFPlayer'dan `SES_ACIL` anonsu, `ALARM_TEKRAR_MS` (10 sn) arayla 2 dk; sessiz anahtarını yok sayar
    (eskiden alarmı buzzer çalıyordu, o da anahtardan etkilenmiyordu). Anons sırasında hareketler red → hasta iptali aradaki sessizlikte.
    Diğer bip'ler sessiz; geri bildirim ekranda.
- 2026-12-02 ilk gerçek kalibrasyon "Sol ve sag ayirt edilemedi" verdi. Kayıt incelendi: sinyal temiz, yönler doğru (sağ +, sol
  ve kırpma −, bakış ~150-300 mV, kırpma 130-440 mV); ama yön "hazırlan" sırasında ekranda olduğu için sağa bakışlar ŞİMDİ'den
  ~0,5 sn önce yapılmış, eylem penceresine gözün dönüşü (−) düşmüş. Çözüm (arayuz.cpp): HAZIR'da yalnızca "HAZIR OL" + nokta,
  yön eylem anında ters renkte belirir; denemede hoparlör konuşmaz (oturum başı/sonu anonsu var). Aynı kayıtta çift kırpmalar
  hep tek dip görünüyordu (çok hızlı yapılıp birleşmiş) → ekranda "bir... iki" ipucu.
  İkinci deneme de tutmadı: yönerge paneldeki aynadan izlendi (panel ~1 sn geç), hareketler 1,3-3,7 sn geç geldi; çift
  kırpma arası ~0,9 sn (kural 0,2-0,7 sn ister). DFPlayer bağlanınca kullanıcı isteğiyle yön eylem anında hoparlörden de
  söyleniyor (`D_SES`), `EYLEM_ORNEK` 240→300 (sentetik.py `EYLEM` de). "Ortaya bak" sesi yok (gerekmedi).
  Hoparlör eylem penceresinde çaldığı için kayıtlarda pencere başında parazit sıçraması olup olmadığına bak.
- 2026-12-02 18:55 ilk BAŞARILI kalibrasyon (sesli yönerge + 3 sn): bakış 138 mV, kırpma 72 mV, gürültü 8 mV. 4 sol hep −130..−177,
  4 sağ hep +115..+123, tepki yön çıktıktan ~1,1 sn sonra, dönüş ~1 sn sonra; hoparlör paraziti ≤60 mV (çoğu <20). Çift kırpmalar
  0,8-1,2 sn arayla (kural 0,2-0,7 ister) → ipucu "hızlıca: kırp-kırp" yapıldı; kullanıcıya hızlı kırpması söylendi.
  Kırpmalar 60-100 mV, tespit eşiği ~50 mV: belirgin kırpmak gerekiyor.
  - MPU yokken jiroskop 0 gönderilir: CNN'in 2. giriş kanalı ve RF'nin 16-17. öznitelikleri hep 0, model bunları kullanmaz. Giriş biçimi
    bilerek değiştirilmedi (MPU geri takılınca sadece yeniden veri toplayıp eğitmek yeter).
  - Cihaz `sic`/`nem`/`mpu` alanlarını yalnız parça açıkken gönderir; panel bunlar yokken Oda/Baş sensörü satırlarını, sıcaklık
    eşiklerini ve grafikteki baş hareketi şeridini gizler. Simülatör `ayarlar.h`'tan okur (MPU kapalı → baş hareketi üretmez).
- MQTT için ayrı Mosquitto kurulmasın diye sunucuyla gelen küçük broker; `DAHILI_BROKER=False` ile harici kullanılabilir.
- Veri Wi-Fi ile toplanır: elektrot takılıyken prize bağlı bilgisayara USB bağlantısı güvenlik riski.
- Doğal kırpmadan hemen sonra yapılan hareket kırpmanın penceresinde kayboluyordu (~%30 deneme kaybı) → `tespitciIkinciOlay`.
- Sentetik veride: kural ~%82-88, RF ~%95, CNN ~%96; int8 küçültme kayıpsız. Gerçek veriyle henüz denenmedi.
- 2026-11-19: ana firmware karta (COM3, CP210x) yüklendi ve açıldı: OLED 0x3C'de bulundu, AD8232 bağlı (elektrotsuz ~1650 mV,
  LO+/LO− HIGH), Wi-Fi bağlandı, panel cihazı gördü. DFPlayer henüz bağlanmadı (kullanıcı). Elektrotla denenmedi
  (kullanıcı "sonra" dedi).
  İlk açılıştaki `Preferences ... NOT_FOUND` [E] satırları normal (kalibrasyon/öğrenilen kelime henüz kaydedilmemiş).
  Kullanıcı powerbank kullanmayacağını söyledi: elektrotlu denemede dizüstünün şarj kablosunu çıkarmasını (pilden çalışsın,
  harici monitör takılı olmasın) ya da USB izolatörü (ADuM3160) öner. Masaüstü PC'ye doğrudan USB ile elektrot takma.
- `ad8232_test/`: başka bir oturumda yazılmış kütüphanesiz AD8232 testi (aynı pinler 36/34/35, seri porta çubuk grafik).
  Ana kodla ilgisi yok; karta yüklenirse ana kodun yerini alır.
- Seri port: ESP32 COM3'te (CP210x). Bilgisayarda Bluetooth sanal portları (COM5-COM8) var; PlatformIO otomatik aramada COM5'i
  seçip "Failed to connect" verdi → `cihaz/yerel.ini`'de port sabit. Port listesinde ilk satıra
  bakma; "CP210x" açıklamalı olanı al. Modelli yazılım 2026-12-02'de yüklendi: açılışta "Model: cnn ... siniflandirici: model".
  Açılıştan sonra tespit eşiği ~25 sn'de 260 → ~57 mV'a iner (gürültü tahmini oturuyor); o arada hareketler kaçabilir.
