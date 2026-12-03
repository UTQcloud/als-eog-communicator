# Teknik notlar

Mimari, dosyalar ve kararların nedenleri. Yapılacak işler README.md'de.

## Mimari
```
Elektrotlar → AD8232 → ESP32 (1 kHz ADC → 20 ms ort. → 100 Hz) → olay tespiti → sınıflandırıcı (kural / RF / 1D-CNN)
   → OLED döner menü (sola/sağa bakış = gez, çift kırpma = seç) + DFPlayer ses
   → Blynk (cihazdan doğrudan, SSL) → bakıcının telefonu: bildirim, pano, "Geliyorum" → cihaza geri döner
   → MQTT (dahili broker, sunucu) → bakıcı paneli (Flask) + SQLite (+ isteğe bağlı Telegram)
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
  `bulut.cpp`: Blynk (ağ görevinde; loop'tan kuyrukla beslenir, onay ve "Geliyorum" loop'a `komutEkle` ile döner).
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
  `egit.py` (oturum bazlı GroupKFold + gün ve kişi bazlı "birini dışarıda bırak"; eğitim penceresi oturumun kendi
  kalibrasyonuyla, test penceresi aynı gün kalibrasyon kaydıyla; kural vs RF vs CNN float vs CNN int8; gün bazlı makro F1
  ile seçim, gün bazlı yoksa oturum bazlı; rapor.json/md/png, `--rapor` ile başka klasöre),
  `cihaz_simulatoru.py` (sentetik EOG + aynı algoritma + sanal hasta), `araclar/sesleri_olustur.py` (Windows OneCore "Tolga" SAPI
  → lameenc MP3 → `sd_kart/mp3/`; numaralar sesler.h'tan).
- Ortam değişkenleri: `ALS_VERI` (veri klasörü), `ALS_DINLEME` (127.0.0.1 = güvenlik duvarı uyarısı olmadan yerel test),
  `ALS_MODEL_H`.
- Python sanal ortamı OneDrive DIŞINDA: `%USERPROFILE%\als_venv` (Python 3.11, TensorFlow 2.21/Keras 3 — ders notları Keras kullanıyor).
  Numan'ın bilgisayarında 3.11 yok: Python 3.13 + TensorFlow 2.22 / Keras 3.15 ile kuruldu, bütün testler geçiyor.
  `kurulum.bat`, `baslat.bat`, `egit.bat`, `simulator.bat`.
- Testler: `als\sunucu` içinde `%USERPROFILE%\als_venv\Scripts\python.exe -m unittest discover -s testler` (27 test;
  `test_egit.py` yalnız kural ve RF çalıştırır, TensorFlow'suz ~10 sn).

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
- 2026-12-02 (Numan): bakıcı bildirimleri **Telegram yerine Blynk**. Neden: derste işlendi (5. ve 7. hafta, olay + bildirim),
  hocanın örnek projesi (düşme algılama) bildirimi Blynk olaylarıyla yapıyor; cihaz Blynk'e doğrudan bağlanır, powerbank'le
  bilgisayarsız çalışır; Blynk cihaz kapanınca çevrimdışı gösterir. Arduino Cloud elendi: ücretsiz planda Trigger (bildirim)
  yok, Thing başına 5 değişken; kütüphanesi Wi-Fi'yi kendi yönetmek istiyor. Ücretsiz Blynk (Aralık 2026): 5 cihaz,
  1 kullanıcı, ayda 100.000 mesaj, cihaz başına günde 100 olay, şablonda 5 olay türü, bildirimler arası en az 5 sn.
  Tasarım: Blynk'e yalnız sonuçlar gider (mesaj, acil, acil_iptal, elektrot olayları; V0-V3 değişince). Göz hareketi, ham
  sinyal, 5 sn'lik durum yalnız MQTT'ye. Sıradan bildirim 24 saatte en çok 90 (`BULUT_GUNLUK_OLAY`), kalanı acile;
  acil hatırlatması 3 dk'da bir en çok 3 kez (sunucudaki Telegram'da 60 sn'de bir 10 kezdi, Blynk sınırını yerdi).
  `BLYNK_CONNECTED`'ta syncAll yok (her senkron mesaj sayar). Blynk'e iletilen mesaj onay sayılır (ekranda "iletildi");
  Blynk açıkken sıradan mesaja 1 dk tanınır (`b.sinir` 20), bulut.cpp 1 dk'dan eski mesajı göndermez. Yönergeli oturumda
  Blynk'e bağlanma denenmez (SSL el sıkışması ağ görevini tutar). Ağ görevi yığını Blynk açıkken 16 KB.
  gizli.h'ta `BLYNK_AUTH_TOKEN` yoksa `BULUT_VAR` 0: kod Blynk'siz derlenir (eski gizli.h'lar bozulmaz). Bayrak adı
  `BLYNK_` önekli değil, kütüphanenin adlarıyla çakışmasın. Telegram kodu sunucuda duruyor, token girilmezse kapalı.
- MQTT için ayrı Mosquitto kurulmasın diye sunucuyla gelen küçük broker; `DAHILI_BROKER=False` ile harici kullanılabilir.
- Veri Wi-Fi ile toplanır: elektrot takılıyken prize bağlı bilgisayara USB bağlantısı güvenlik riski.
- Doğal kırpmadan hemen sonra yapılan hareket kırpmanın penceresinde kayboluyordu (~%30 deneme kaybı) → `tespitciIkinciOlay`.
- Sentetik veride: kural ~%82-88, RF ~%95, CNN ~%96; int8 küçültme kayıpsız. Gerçek veriyle henüz denenmedi.
- 2026-12-02 (Numan'ın bilgisayarında) gün ve kişi bazlı test eklendi. Test oturumu artık kendi etiketlerinden değil, aynı
  kişinin aynı gün yaptığı kalibrasyon kaydından (oturumdan önceki en sonuncusu, yoksa o günün ilki) hesaplanan değerlerle
  normalleştiriliyor; gerçek kullanımda cihaz da öyle çalışır. Kalibrasyon kaydının kendisi kendi değerleriyle, o gün
  kalibrasyonu olmayan oturum kendi etiketleriyle sınanır (raporda listelenir, iyimser). Eğitim pencereleri değişmedi.
  Gün = kişi + tarih (`baslangic`, yoksa dosya adı); iki kişinin aynı tarihteki kayıtları ayrı gün sayılır.
  Otomatik seçim gün bazlıya göre: model yeni bir günde (yeni elektrot takışında) tanıdığı kişiyle çalışacak.
  `--sentetik` artık her sentetik kişiye 2 gün × (kalibrasyon + veri) üretir; günler arasında genlik ve gürültü değişir.
  Cihaz her yönergeli oturumun (veri toplama dahil) sonunda kalibrasyonu yeniden hesaplayıp uyguluyor (`oturumBitir`);
  testte bilerek yalnız kalibrasyon kaydı kullanıldı (gerçek kullanım: sabah kalibrasyon, sonra serbest kullanım).
- 2026-11-19: ana firmware karta (COM3, CP210x) yüklendi ve açıldı: OLED 0x3C'de bulundu, AD8232 bağlı (elektrotsuz ~1650 mV,
  LO+/LO− HIGH), Wi-Fi bağlandı, panel cihazı gördü. DFPlayer henüz bağlanmadı (kullanıcı). Elektrotla denenmedi
  (kullanıcı "sonra" dedi).
  İlk açılıştaki `Preferences ... NOT_FOUND` [E] satırları normal (kalibrasyon/öğrenilen kelime henüz kaydedilmemiş).
  Kullanıcı powerbank kullanmayacağını söyledi: elektrotlu denemede dizüstünün şarj kablosunu çıkarmasını (pilden çalışsın,
  harici monitör takılı olmasın) ya da USB izolatörü (ADuM3160) öner. Masaüstü PC'ye doğrudan USB ile elektrot takma.
  2026-12-02 karar değişti (Numan): cihaz **powerbank'le** çalışacak; 18650/TP4056/MT3608 kullanılmayacak. Öneri belgesindeki
  "yalnızca pille çalışma" böyle de sağlanıyor (powerbank korumalı Li-ion paket, şebekeden yalıtık). `PIL_PIN` -1 kalır
  (powerbank gerilimi ölçülemez, 5 V sabit). Elektrot takılıyken powerbank şarjda olmasın.
- `ad8232_test/`: başka bir oturumda yazılmış kütüphanesiz AD8232 testi (aynı pinler 36/34/35, seri porta çubuk grafik).
  Ana kodla ilgisi yok; karta yüklenirse ana kodun yerini alır.
- Seri port: ESP32 COM3'te (CP210x). Bilgisayarda Bluetooth sanal portları (COM5-COM8) var; PlatformIO otomatik aramada COM5'i
  seçip "Failed to connect" verdi → `cihaz/yerel.ini`'de port sabit. Port listesinde ilk satıra
  bakma; "CP210x" açıklamalı olanı al. Modelli yazılım 2026-12-02'de yüklendi: açılışta "Model: cnn ... siniflandirici: model".
  Açılıştan sonra tespit eşiği ~25 sn'de 260 → ~57 mV'a iner (gürültü tahmini oturuyor); o arada hareketler kaçabilir.
- Numan'ın bilgisayarı (dizüstü): ESP32 COM5'te (CP210x), COM3 orada Bluetooth portu; `cihaz/yerel.ini` COM5'e ayarlı.
  2026-12-02'de cihaz o bilgisayarın Wi-Fi ağına kendiliğinden bağlandı (gizli.h'taki ağ), yeniden yükleme gerekmedi. Windows o
  Wi-Fi'yi "Ortak" ağ sayıyor: sunucu orada açılacaksa ağ "Özel" yapılmalı, yoksa güvenlik duvarı cihazı keser.
