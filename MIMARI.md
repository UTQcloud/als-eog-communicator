# Sistem mimarisi

ALS hastası için göz hareketiyle (EOG) iletişim. Sola/sağa bakış menüde gezer, çift kırpma seçer; seçilen cümle hoparlörden
okunur ve bakıcının telefonuna gider. Tanıma ESP32'nin üzerinde yapılır (TinyML).

Kalan işler: [KALAN_ISLER.md](KALAN_ISLER.md) · Kurulum ve bağlantı şeması: [KURULUM.html](KURULUM.html) ·
Kararların gerekçeleri: [NOTLAR.md](NOTLAR.md)

## 1. Genel şema

```mermaid
flowchart LR
  subgraph A[1. Algılama]
    E[3 elektrot<br>göz çevresi] --> AD[AD8232<br>EOG yükselteci]
    IMU[MPU6050<br>baş hareketi, isteğe bağlı]
  end
  subgraph B[2. Uç cihaz: ESP32]
    AD -->|ADC 100 Hz| ISL[Sinyal işleme<br>süzgeç, olay tetikleme,<br>1,5 sn pencere, kalibrasyon]
    IMU --> ISL
    ISL --> ML[TinyML sınıflandırıcı<br>1D-CNN int8 ya da<br>Edge Impulse modeli]
    ML --> UI[Menü<br>OLED, DFPlayer ses, butonlar]
  end
  subgraph C[3. Ağ]
    UI -->|Wi-Fi, MQTT| SV
    UI -->|Wi-Fi, Blynk SSL| BL
  end
  subgraph D[4. Yerel sunucu: bilgisayar]
    SV[MQTT broker + Flask panel<br>+ SQLite] --> EG[egit.py<br>kendi eğitim hattı]
    SV --> EI1[ei_aktar.py]
  end
  subgraph F[5. Bulut]
    BL[Blynk Cloud<br>olaylar + pano]
    EI[Edge Impulse Studio<br>eğitim, test, derleme]
  end
  subgraph G[6. Uygulama]
    BL --> TEL[Bakıcının telefonu<br>bildirim, Geliyorum]
    SV --> WEB[Web panel<br>canlı sinyal, kayıt, rapor]
  end
  EG -->|model.h| ML
  EI1 -->|CSV pencereler| EI
  EI -->|Arduino kütüphanesi| ML
```

| Katman | Bileşen | Görev |
|---|---|---|
| 1. Algılama | AD8232 + 3 jel elektrot; MPU6050 (kodu hazır, kapalı) | Gözün yarattığı potansiyel farkı (EOG) ölçer; baş dönüşünü ayırt eder |
| 2. Uç cihaz | ESP32-WROOM-32, FreeRTOS | Örnekleme, sinyal işleme, **cihaz üzerinde sınıflandırma**, menü, ses. İnternet olmasa da iletişim çalışır |
| 3. Ağ | Wi-Fi 2,4 GHz; MQTT (yerel), Blynk protokolü (SSL, bulut), UDP keşif | Ağa göz hareketi değil yalnız sonuç (mesaj) ve durum gider |
| 4. Yerel sunucu | Python: MQTT broker, Flask, SQLite, Keras, scikit-learn | Canlı sinyal, yönergeli kayıt, eğitim, mesaj geçmişi |
| 5. Bulut | Blynk Cloud; Edge Impulse Studio | Bakıcı bildirimi ve pano; modelin eğitilip ESP32'ye derlenmesi |
| 6. Uygulama | Blynk IoT telefon uygulaması, web panel (`localhost:5050`) | Bakıcı bildirim alır, "Geliyorum" der; araştırmacı veriyi ve modeli izler |

## 2. Donanım

| Parça | ESP32 pini | Not |
|---|---|---|
| AD8232 OUTPUT | GPIO36 (VP) | ADC, 100 Hz |
| AD8232 LO+ / LO− | GPIO34 / GPIO35 | Elektrot kopunca HIGH |
| OLED 0,96" (SSD1306, I2C) | SDA 21, SCL 22 | Menü ve durum |
| DFPlayer Mini + hoparlör | RX2 16 ← TX, TX2 17 → (1 kΩ) → RX, BUSY 4 | Cümleleri okur; MP3'ler SD kartta (`sd_kart\mp3`) |
| Buton 1 | GPIO13 → GND | Kısa: kalibrasyon, uzun: veri toplama |
| Buton 2 | GPIO14 → GND | Kısa: duraklat / alarmı sustur, uzun: ana menü |
| Sessiz anahtarı | GPIO26 → GND | Hoparlörü susturur |
| MPU6050 (kapalı, `MPU_VAR 0`) | SDA 32, SCL 33 (ayrı I2C) | Baş dönüşünü bakış sanmasın |
| Buzzer (kapalı), DHT11 (kapalı) | 25, 27 | Kodları hazır |
| Güç | USB 5 V, **powerbank** | Pil ölçümü yok (`PIL_PIN -1`) |

Pin ve özellik ayarları: `cihaz\include\ayarlar.h`. Ayrıntılı bağlantı resmi: KURULUM.html, bölüm 3.

**Elektriksel güvenlik:** elektrotlar yüzdeyken kart prize bağlı hiçbir şeye (şarjdaki dizüstü, harici monitör, şarjdaki
powerbank) bağlı olmamalı.

## 3. Cihaz yazılımı (ESP32)

| Görev (FreeRTOS) | Çekirdek / öncelik | İş |
|---|---|---|
| `ornekleyici` | 1 / 10 | 100 Hz ADC okuma, elektrot kontrolü, örnekleri kuyruğa yazar |
| `loop` | 1 / 1 | Sinyal işleme, sınıflandırma, menü, ekran, ses |
| `ag` | 0 / 2 | Wi-Fi, sunucu keşfi, MQTT, **Blynk** (`bulutDongu`) |
| `dht` | 0 / 1 | Sıcaklık/nem (DHT kapalıyken çalışmaz) |

Görevler kuyruklarla konuşur: `gidenKuyruk` (cihaz → ağ), `gelenKuyruk` (ağ → cihaz komutları).

| Dosya | İçerik |
|---|---|
| `src/main.cpp` | Görevler, kalibrasyon ve veri toplama oturumları, MQTT, mesaj gönderme, seri komutlar (`i` durum) |
| `src/arayuz.cpp` | OLED menüsü (cümleler, evet/hayır, gözle yazı, acil), durum çubuğu: S sunucu, B Blynk, W Wi-Fi |
| `src/bulut.cpp` | Blynk: olaylar, V0-V3, günlük olay sayacı, acil hatırlatma, "Geliyorum" |
| `include/eog_isleme.h` | Süzgeç, olay tetikleme, pencere, normalize, öznitelikler, kural tabanlı sınıflandırıcı |
| `include/siniflandirici.h` | TinyML: `MODEL_TURU` 1 Random Forest, 2 1D-CNN, 3 Edge Impulse |
| `include/model.h` | `egit.py`'nin ürettiği model (şu an 1D-CNN int8, %96,1 iyimser) |
| `include/ayarlar.h` | Pinler, eşikler, özellik anahtarları |
| `include/gizli.h` | Wi-Fi ve Blynk token'ı. **Git'e girmez**; örneği `gizli.ornek.h` |
| `include/kelimeler.h`, `sesler.h` | Cümleler, gözle yazı kelime önerileri, ses dosya numaraları |

Kalıcı bellek: model ve ağırlıklar flash'ta (yazılımla gelir). Kalibrasyon, seçili sınıflandırıcı ve öğrenilen kelimeler NVS'te;
karta yeniden yükleme bunları **silmez**, yalnız "Erase Flash" siler.

## 4. Tanıma hattı (cihazda)

1. **Örnekleme:** 100 Hz, mV. Elektrot kopuksa (LO+/LO−) örnek işaretlenir.
2. **Süzgeç ve taban:** kayan taban çıkarılır, gürültü kestirilir.
3. **Olay tetikleme:** sinyal eşiği (`esik`, kalibrasyondan) geçince 1,5 sn'lik pencere kesilir (150 örnek × eog, gyro).
4. **Normalize:** o günün kalibrasyonundaki bakış genliğine bölünür (kişiden ve elektrot yerinden bağımsız olsun diye).
5. **Sınıflandırma:** 4 sınıf: dinlenme / sol / sağ / çift kırpma. Seçenekler: kural tabanlı, model (`model.h`), Edge Impulse.
   Güveni düşük tahmin "emin değil" diye reddedilir.
6. **Menü:** sol/sağ imleci oynatır, çift kırpma seçer. Göz hareketleri cihazdan çıkmaz; ağa yalnız seçilen mesaj gider.

Python karşılıkları birebir aynı hesabı yapar ve testte karşılaştırılır: `eog_isleme.h` ↔ `sunucu/yz/eog_isleme.py`,
`siniflandirici.h` ↔ `sunucu/yz/model_c.py`.

## 5. İletişim

### MQTT (yerel, cihaz ↔ bilgisayar)
Broker bilgisayardadır (`sunucu/mqtt_broker.py`, port 1883). Cihaz sunucuyu UDP yayınıyla (`ALS_KIM` → port 5002) kendisi bulur.

| Konu | Yön | İçerik |
|---|---|---|
| `als/als1/baglanti` | cihaz → | 1/0 (cihaz koparsa broker 0 yayınlar) |
| `als/als1/durum` | cihaz → | 5 sn'de bir: elektrot, Wi-Fi, kalibrasyon, model |
| `als/als1/ekran` | cihaz → | Hasta ekranının özeti (panelde ayna) |
| `als/als1/olay` | cihaz → | Tanınan her göz hareketi (sınıf, güven, reddedildiyse sebebi) |
| `als/als1/mesaj` | cihaz → | Seçilen / yazılan mesaj → kaydedilir, cihaza onay döner |
| `als/als1/ham` | cihaz → | 0,2 sn'lik ham sinyal paketleri (canlı grafik, eğitim verisi) |
| `als/als1/oturum` | cihaz → | Kalibrasyon / veri toplama başladı-bitti |
| `als/als1/komut` | → cihaz | `{"k": ...}`: oturum başlat, ayar, onay, geliyorum |

### Blynk (bulut, cihaz ↔ telefon)
Cihaz Blynk'e doğrudan bağlanır; bilgisayar kapalıyken de bildirim gider. Şablon "ALS Goz Iletisim", cihaz "ALS Cihaz 1"
(Numan'ın hesabı).

| Kanal | Ad | Tür | Yazan |
|---|---|---|---|
| V0 | Son mesaj | String | Cihaz |
| V1 | Acil | Integer 0-1 | Cihaz |
| V2 | Geliyorum | Integer 0-1 | Telefon (düğme) → cihaz "Bakıcınız geliyor" der, acili kapatır |
| V3 | Elektrot | Integer 0-1 | Cihaz (en sık 5 sn'de bir) |

| Olay | Seviye | Ne zaman |
|---|---|---|
| `mesaj` | Info | Evet/hayır/cümle seçildi ya da gözle yazılan mesaj gönderildi |
| `acil` | Critical | Acil çağrı; yanıtlanmazsa 3 dk'da bir, en çok 3 kez hatırlatılır |
| `acil_iptal` | Info | Acil iptal edildi |
| `elektrot` | Warning | Elektrot 2 dk'dan uzun kopuk (oturum dışında) |

Ücretsiz plan sınırları: günde 100 olay (sıradan mesajlar 90'da kesilir, kalanı acile kalır), ayda 100.000 mesaj (durum yalnız
değişince yazılır), 1 kullanıcı. Bildirim sıklığı Blynk Console'da "1 saniye" yapıldı (varsayılan saatte 1).

### Neden Blynk
Derste işlendi (5. ve 7. hafta), hocanın örnek projesi de bildirimi Blynk ile yapıyor; cihaz doğrudan bağlandığı için bilgisayar
gerekmez. Arduino Cloud'un ücretsiz planında telefona bildirim (Trigger) yok. Telegram kodu sunucuda duruyor, isteğe bağlı.

## 6. Yerel sunucu (bilgisayar)

| Dosya | Görev |
|---|---|
| `app.py` | Flask panel (`localhost:5050`): canlı sinyal, Veri & Model, Mesajlar, Ayarlar |
| `mqtt_broker.py`, `kesif.py` | MQTT 3.1.1 broker; UDP ile sunucu keşfi |
| `cihaz.py` | MQTT konularını işler, kayıtları `veri\kayitlar\*.csv` + `.json` olarak yazar |
| `veritabani.py` | SQLite: mesajlar, hareketler, uyarılar, kayıt listesi |
| `egit.py` | Kural, Random Forest, 1D-CNN eğitir; oturum, gün ve kişi bazlı test; `model.h` ve `veri\model\rapor.md` üretir |
| `ei_aktar.py` | Kayıtları Edge Impulse CSV'sine çevirir (`veri\edge_impulse\training`, `testing`) |
| `yz/` | Sinyal işleme, veri okuma, sentetik veri, C modelin Python eşi |
| `telegram_bot.py` | Eski bildirim yolu (token girilmezse kapalı) |
| `cihaz_simulatoru.py` | Kart olmadan paneli denemek için sahte cihaz (`simulator.bat`) |
| `testler/` | 28 otomatik test (C ↔ Python eşitliği dahil) |

Kayıt dosyası: `n, eog (mV), gyro (°/s), etiket (sol/sag/cift/tek/dinlen/-), lo`. Etiket, cihazın o anda ekranda gösterdiği
yönergeden gelir. Kayıt türleri: kalibrasyon, veri toplama, serbest (etiketsiz, eğitimde kullanılmaz).

## 7. Model eğitimi

### Kendi hattımız (`egit.py`)
- Pencereler cihazdakiyle aynı koddan çıkar. Eğitim penceresi oturumun kendi kalibrasyonuyla, test penceresi **aynı günün
  kalibrasyon kaydıyla** normalize edilir (gerçek kullanım böyle).
- Üç test: oturum bazlı, **gün bazlı** (bir kişinin bir günü dışarıda), kişi bazlı. Otomatik seçim gün bazlıya göre.
- 1D-CNN int8'e indirilir, `model.h` olarak cihaza gider.

### Edge Impulse (hocanın örnek projesindeki gibi)
Edge Impulse'a cihazın sınıflandırdığı pencerenin aynısı verilir; böylece tetikleme, kalibrasyon ve "emin değil" reddi aynı kalır,
yalnız sınıflandırıcı değişir. İki sonuç rapora yan yana girer.

| Adım | Nerede | Ne yapılır |
|---|---|---|
| 1. Veri | `sunucu\ei_aktar.py` | Pencere başına bir CSV: `timestamp,eog,gyro`, 150 satır, ad `sinif.oturum_no.csv`. Son gün `testing` |
| 2. Yükleme | Studio → Data acquisition → Upload data | `training` ve `testing` klasörleri ayrı ayrı, kategori elle. Etiket dosya adından |
| 3. Impulse | Create impulse | Time series, **window 1500 ms, stride 1500 ms, 100 Hz**. İşleme: Raw data (Spectral analysis da denenebilir). Öğrenme: Classification |
| 4. Eğitim | Classifier | Sınıflar dinlenme, sol, sag, cift. 1D-CNN önerilir. Model testing = gün bazlı test |
| 5. Derleme | Deployment | **Arduino library**, Quantized (int8), EON Compiler → zip |
| 6. Cihaz | `cihaz\lib\` | Zip'i aç; `yerel.ini`'ye `build_flags = -DEI_KUTUPHANE=\"<proje>_inferencing.h\"` → Upload |
| 7. Kontrol | Seri monitör `i` | `model:edge-impulse (Edge Impulse: <proje>)` |

`siniflandirici.h`'taki `MODEL_TURU 3` dalı pencereyi Edge Impulse'un sırasıyla (zaman sırasında eog, gyro yan yana) verir,
sonuçları etiket adıyla eşler. Girdi boyu 300 değilse derleme hata verir. `EI_KUTUPHANE` tanımlı değilken `model.h` kullanılır.
Ücretsiz Developer planı yeterli. Edge Impulse'un ESP32 kütüphanesi arduino-esp32 2.0.x ile denenmiş; bizim ortam 2.0.17.

## 8. Güvenlik ve gizlilik
- `gizli.h` (Wi-Fi, Blynk token) ve `yerel.ini` git'e girmez. Başka bilgisayara özel mesajla taşınır.
- Hasta mesajları Blynk sunucularından geçer (raporda belirtilecek). Ham sinyal ve göz hareketleri yalnız yerel ağda kalır.
- Panelde giriş şifresi yok; yalnız güvendiğin ağda çalıştır. Bu bir ders projesidir, tıbbi cihaz değildir.

## 9. Proje önerisinden sapmalar
| Öneride | Yapılan | Neden |
|---|---|---|
| ESP32-S3 | ESP32-WROOM-32 | Elde olan kart; model int8 ile sığıyor (flash %34, RAM %27) |
| 2,8" TFT | 0,96" OLED | Elde olan ekran, düşük güç |
| 18650 + TP4056 | Powerbank | Hazır korumalı Li-ion paket, lehim yok |
| Telegram | Blynk | Ders içeriği, bilgisayarsız bildirim, pano |
