#pragma once
// ALS göz iletişim cihazı — kullanıcı ayarları. Bağlantı şeması: als/KURULUM.html

// ================================================================ Wi-Fi
// Wi-Fi adı ve şifresi gizli.h içindedir (GitHub'a gitmez).
#if __has_include("gizli.h")
#include "gizli.h"
#else
#error "include/gizli.ornek.h dosyasini gizli.h adiyla kopyala ve Wi-Fi bilgilerini yaz"
#endif
// Düşük verici gücü: Wi-Fi'nin akım darbeleri AD8232'nin beslemesine daha az parazit bindirir.
#define WIFI_GUC       WIFI_POWER_11dBm

// ================================================================ Blynk (bakıcının telefonuna bildirim)
// gizli.h'ta BLYNK_AUTH_TOKEN varsa açılır. Şablondaki olay kodları ve sanal pinler: src/bulut.cpp başı.
#ifdef BLYNK_AUTH_TOKEN
#define BULUT_VAR      1
#else
#define BULUT_VAR      0
#endif
// Blynk ücretsiz planı cihaz başına günde 100 olay (bildirim) izin verir. Sıradan mesajlar 24 saatte en çok bu kadar
// bildirim olarak gider, sonrası yalnız panoya yazılır; kalan olaylar acil çağrılara kalır.
#define BULUT_GUNLUK_OLAY     90
#define ACIL_HATIRLATMA_MS    180000   // yanıtlanmayan acil çağrı 3 dk'da bir yeniden bildirilir...
#define ACIL_HATIRLATMA_SAYI  3        // ...en çok bu kadar kez
#define ELEKTROT_UYARI_MS     120000   // elektrot bu kadar süre temassızsa bakıcıya bildirilir (oturum dışında)

// ================================================================ Sunucu (MQTT)
// IP yazılmaz: cihaz UDP yayınıyla sunucuyu kendisi bulur (als/sunucu/kesif.py).
#define KESIF_PORTU    5002          // otopark projesi 5001'i kullanıyor, karışmasın
#define CIHAZ_ADI      "als1"        // MQTT istemci adı ve konu öneki: als/als1/...
#define CIHAZ_ANAHTARI "als-1234"    // MQTT şifresi; als/sunucu/ayarlar.py ile AYNI olmalı

// ================================================================ Pinler (ESP32 WROOM geliştirme kartı)
// AD8232 (EOG yükselteci). 3.3V ile beslenir. ADC2 pinleri Wi-Fi açıkken çalışmaz → ADC1 kullanılır.
#define EOG_PIN        36    // AD8232 OUTPUT → GPIO36 (kartta "VP" ya da "SVP")
#define LO_ARTI_PIN    34    // AD8232 LO+  (elektrot çıkınca HIGH olur)
#define LO_EKSI_PIN    35    // AD8232 LO-
// OLED 0.96" (SSD1306, I2C)
#define OLED_SDA_PIN   21
#define OLED_SCL_PIN   22
// DFPlayer Mini (UART2)
#define DF_RX_PIN      16    // ESP32 RX2  ← DFPlayer TX
#define DF_TX_PIN      17    // ESP32 TX2  → (1k direnç) → DFPlayer RX
#define DF_BUSY_PIN    4     // DFPlayer BUSY (çalarken LOW). Bağlamadıysan -1 yap
// Diğerleri
#define BUTON_KAL_PIN  13    // Buton 1 → GND. Kısa: kalibrasyon, uzun (2 sn): veri toplama
#define BUTON_DUR_PIN  14    // Buton 2 → GND. Kısa: duraklat/devam, alarmı sustur. Uzun: ana menü
#define SESSIZ_PIN     26    // Sürgülü anahtar → GND'ye bağlıyken hoparlör susar
#define PIL_PIN        -1    // Pil ölçümü: pil+ → 100k → GPIO39 → 100k → GND. Bağlamadıysan -1

// ================================================================ Donanım seçenekleri
#define LO_KULLAN      1     // AD8232 LO+/LO- bağlı değilse 0 (bağlı değilken pinler boşta kalır, rastgele okur)
#define OLED_VAR       1     // ekran yoksa 0 (her şey seri porta da yazılır)
#define OLED_SH1106    0     // görüntü kaymış / kenarda karlı çizgi varsa ekran SH1106'dır: 1 yap
#define SES_VAR        1     // DFPlayer Mini
#define SES_SEVIYESI   20    // 0-30 (30 en yüksek). Ses çalarken kart kendini resetlerse besleme yetmiyordur: düşür

// ================================================================ Şimdilik takılmayan parçalar
// Kodları hazır, şu an kapalı. Parçayı takınca ilgili _VAR'ı 1 yap (bağlantılar: KURULUM.html, bölüm 3).
// MPU6050: baş dönerken gelen sinyalleri yok sayar (baş dönünce gözler ters yöne döner, bakış gibi görünür).
#define MPU_VAR        0     // 1 yapılınca takılı olup olmadığı açılışta ayrıca otomatik anlaşılır
#define MPU_SDA_PIN    32    // ayrı I2C hattı: kafa bandına giden uzun kablo ekranı bozmasın
#define MPU_SCL_PIN    33
// Buzzer kartı: her harekete kısa "tık". Yokken geri bildirim ekrandadır, acil alarmı hoparlörden anons edilir.
#define BUZZER_VAR     0
#define BUZZER_PIN     25
#define BUZZER_PASIF   1     // 1 = pasif (ton üretilir), 0 = aktif. Otopark projesindeki kart pasifti.
#define BUZZER_ACIK    HIGH  // "low level trigger" kartlarda LOW
// DHT11: oda sıcaklığı/nem → panelde görünür, aralık dışına çıkınca bakıcı uyarılır
#define DHT_VAR        0
#define DHT_PIN        27
#define DHT_TIPI       DHT11

// ================================================================ Tanıma
#define MIN_GUVEN        0.93f  // modelin bundan düşük güvenli kararları "dinlenme" sayılır (yanlış tanıma az olsun diye yüksek)
#define GYRO_ESIK        60.0f  // °/s (MPU_VAR 1 ise): pencere içinde baş bundan hızlı döndüyse hareket yok sayılır
// Göz ortaya dönerken ters yöne bakış gibi sinyal üretir. Bakış penceresi bittikten (bakıştan ~1.2 sn sonra)
// 0.8 sn içinde gelen ters yönlü "bakış" bu geri dönüştür, yok sayılır.
#define DONUS_ORNEK      80
#define CIFT_UYANMA_MS   5000   // duraklatılmışken bu süre içinde 2 kez çift kırpma = devam
#define VARSAYILAN_MODEL 1      // açılışta: 1 = eğitilmiş model (varsa), 0 = kural tabanlı

// ================================================================ Zamanlama
#define DURUM_ARALIGI_MS   5000
#define BILGI_SURESI_MS    3000   // "gönderildi" gibi bilgi ekranlarının süresi
#define MESAJ_TEKRAR_MS    3000   // sunucu onay vermezse mesaj bu aralıkla tekrar gönderilir
// Buzzer yokken acil anonsu ("Acil durum! Lütfen hemen gelin!", ~4 sn) 2 dk boyunca bu aralıkla tekrarlanır.
// Anonslar arasındaki sessizlikte hasta çift kırparak iptal edebilir.
#define ALARM_TEKRAR_MS    10000
