# Sistem mimarisi

Ayrıntılı dosya listesi ve kararların gerekçeleri: [NOTLAR.md](NOTLAR.md). Kurulum: [KURULUM.html](KURULUM.html).

## Katmanlar

```mermaid
flowchart LR
  subgraph A[1. Algılama]
    E[3 elektrot<br>göz çevresi] --> AD[AD8232<br>EOG yükselteci]
    IMU[MPU6050<br>baş hareketi]
  end
  subgraph B[2. Uç cihaz: ESP32]
    AD -->|ADC 100 Hz| ISL[eog_isleme.h<br>süzgeç, olay tetikleme,<br>1,5 sn pencere, kalibrasyon]
    IMU --> ISL
    ISL --> ML[siniflandirici.h<br>TinyML: 1D-CNN int8<br>ya da Edge Impulse modeli]
    ML --> UI[arayuz.cpp<br>OLED menü, DFPlayer ses]
  end
  subgraph C[3. Ağ]
    UI -->|Wi-Fi, MQTT| SV
    UI -->|Wi-Fi, Blynk SSL| BL
  end
  subgraph D[4. Yerel sunucu: bilgisayar]
    SV[Python MQTT broker<br>Flask panel, SQLite] --> EG[egit.py<br>kendi eğitim hattı]
    SV --> EI1[ei_aktar.py]
  end
  subgraph F[5. Bulut]
    BL[Blynk Cloud<br>olaylar + pano]
    EI[Edge Impulse Studio<br>eğitim, test, derleme]
  end
  subgraph G[6. Uygulama]
    BL --> TEL[Bakıcının telefonu<br>bildirim, Geliyorum düğmesi]
    SV --> WEB[Web panel<br>canlı sinyal, kayıt, rapor]
  end
  EG -->|model.h| ML
  EI1 -->|CSV pencereler| EI
  EI -->|Arduino kütüphanesi| ML
```

| Katman | Bileşen | Görev |
|---|---|---|
| Algılama | AD8232 + 3 elektrot, MPU6050 | Göz hareketinin oluşturduğu potansiyel farkı (EOG) ve baş hareketini ölçer |
| Uç (edge) | ESP32, FreeRTOS | Örnekleme (çekirdek 1), sinyal işleme, **cihaz üzerinde sınıflandırma** (TinyML), menü, ses |
| Ağ | Wi-Fi; MQTT (yerel), Blynk protokolü (SSL, bulut) | Göz hareketleri cihazda kalır; ağa yalnız sonuçlar ve durum gider |
| Yerel sunucu | Python: MQTT broker, Flask, SQLite | Canlı sinyal, kayıt toplama, eğitim, mesaj geçmişi |
| Bulut | Blynk Cloud, Edge Impulse Studio | Bakıcı bildirimi ve pano; modelin eğitilip ESP32'ye derlenmesi |
| Uygulama | Blynk IoT telefon uygulaması, web panel | Bakıcı bildirim alır ve "Geliyorum" der; araştırmacı veriyi ve modeli izler |

## Veri akışı

1. **Sinyal → hareket (cihazda).** 100 Hz örnek; eşiği geçen olayda 1,5 sn'lik pencere (150 örnek × eog, gyro) kesilir,
   o günün kalibrasyonuyla normalize edilir, model 4 sınıftan birini verir: dinlenme / sol / sağ / çift kırpma.
   Emin olunmayan tahmin reddedilir.
2. **Hareket → mesaj (cihazda).** Sol/sağ menüde gezer, çift kırpma seçer. Seçilen cümle hoparlörden okunur.
3. **Mesaj → bakıcı.** Cihaz mesajı iki yoldan gönderir:
   - Blynk: olay (`mesaj`, `acil`, `acil_iptal`, `elektrot`) → telefona bildirim; V0-V3 panoyu günceller.
     Bilgisayar kapalıyken de çalışır.
   - MQTT: yerel panele ve veritabanına (bilgisayar açıksa).
4. **Bakıcı → cihaz.** Telefonda "Geliyorum" (V2) → cihaz ekranda ve sesle "Bakıcınız geliyor" der, acil durumu kapanır.
5. **Model döngüsü.** Yönergeli oturumlar (kalibrasyon + veri toplama) sunucuya kaydedilir → model eğitilir → ESP32'ye
   yüklenir. Bunun iki yolu var: kendi hattımız (`egit.py` → `model.h`) ve Edge Impulse (aşağıda).

## Edge Impulse ile model

Hocanın örnek projesi (düşme algılama) TinyML'i Edge Impulse ile yaptığı için modeli Edge Impulse'ta da eğitiyoruz.
Kendi hattımız karşılaştırma ve yedek olarak kalır; rapora iki sonuç birlikte girer.

**Neden aynı pencere:** Edge Impulse'a ham kaydı değil, cihazın sınıflandırdığı pencerenin aynısını (tetiklenmiş, kalibrasyonla
normalize) veriyoruz. Böylece cihazdaki olay tetikleme, kalibrasyon ve "emin değil" reddi değişmeden kalır; yalnız
sınıflandırıcı değişir.

| Adım | Nerede | Ne yapılır |
|---|---|---|
| 1. Veri | `sunucu\ei_aktar.py` | Kayıtları pencere başına bir CSV'ye çevirir: `timestamp,eog,gyro`, 150 satır, ad `sinif.oturum_no.csv`. En son gün `testing`, diğerleri `training` |
| 2. Yükleme | Studio → Data acquisition → Upload data | `veri\edge_impulse\training` ve `testing` klasörleri ayrı ayrı, kategori elle seçilir. Etiket dosya adından gelir |
| 3. Impulse | Studio → Create impulse | Time series, **window 1500 ms, stride 1500 ms, 100 Hz**, zero-pad kapalı. İşleme: **Raw data** (ya da Spectral analysis denenir). Öğrenme: **Classification** |
| 4. Eğitim | Studio → Classifier | Sınıflar: dinlenme, sol, sag, cift. 1D-CNN (Conv1D) önerilir; "Model testing" sekmesi ayrılan günün sonucunu verir |
| 5. Derleme | Studio → Deployment | **Arduino library**, **Quantized (int8)**, EON Compiler açık → zip iner |
| 6. Cihaz | `cihaz\lib\` | Zip'i buraya aç. `yerel.ini`'ye: `build_flags = -DEI_KUTUPHANE=\"<proje>_inferencing.h\"` → Upload |
| 7. Kontrol | Seri monitör `i` | `model:edge-impulse (Edge Impulse: <proje>)` görünür. Panel → Ayarlar'dan "Model" seçili olmalı |

Cihaz tarafı hazır: `siniflandirici.h`'ta `MODEL_TURU 3` dalı pencereyi Edge Impulse'un istediği sırada (zaman sırasında
eog, gyro yan yana) verir, `run_classifier` sonucunu etiket adıyla bizim sınıflara eşler. Impulse'un girdi boyu 300 (150 × 2)
değilse derleme hata verir. `EI_KUTUPHANE` tanımlı değilken her şey eskisi gibi `model.h` ile çalışır.
**Henüz gerçek bir Edge Impulse kütüphanesiyle derlenmedi.**

Notlar:
- Ücretsiz Developer planı yeterli (özel proje sınırı var, herkese açık proje sınırsız).
- Edge Impulse'un ESP32 Arduino kütüphanesi arduino-esp32 2.0.x ile denenmiş; bizim PlatformIO ortamı (espressif32 6.9.0)
  2.0.17 kullanıyor.
- Canlı veri için `edge-impulse-data-forwarder` da var, ama o ham akışı alır; pencereyi bizim tetikleyicimiz kestiği için
  CSV yolu daha doğru.
- Edge Impulse'un "Model testing" sonucu gün bazlı testimize karşılık gelir; rapora `rapor.md`'deki gün bazlı sonuçla yan yana konur.

## Blynk

| Kanal | Ad | Tür | Ne yazar |
|---|---|---|---|
| V0 | Son mesaj | String | Cihaz: gönderilen son mesaj |
| V1 | Acil | Integer 0-1 | Cihaz: acil çağrı açık mı |
| V2 | Geliyorum | Integer 0-1 | Telefon: bakıcı düğmeye bastı |
| V3 | Elektrot | Integer 0-1 | Cihaz: elektrot teması (en sık 5 sn'de bir) |

Olaylar: `mesaj` (Info), `acil` (Critical), `acil_iptal` (Info), `elektrot` (Warning). Sınırlar: günde 100 olay (cihaz sıradan
mesajları 90'da keser, kalanı acile bırakır), ayda 100.000 mesaj (yalnız durum değişince yazılır), 1 kullanıcı.
Acil hatırlatması 3 dk'da bir, en çok 3 kez.

## Güç

Cihaz **powerbank**'la çalışır (USB 5 V). Elektrotlar yüzdeyken kart prize bağlı hiçbir şeye bağlı olmamalı; powerbank de
şarjdayken kullanılmaz. Pil ölçümü yok (`PIL_PIN -1`).
