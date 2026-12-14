// ALS göz iletişim cihazı (ESP32 WROOM)
// Göz çevresindeki elektrotlardan EOG sinyali (AD8232) okunur, göz hareketi tanınır
// (sola bak / sağa bak / çift kırp), ekrandaki menüde gezinilir; seçilen cümle hoparlörden okunur,
// Blynk ile bakıcının telefonuna (bulut.cpp) ve MQTT ile bilgisayardaki panele gider. Cihaz sunucusuz da çalışır.
//
// Görevler (FreeRTOS):
//   ornekleyici (çekirdek 1, yüksek öncelik): 1 kHz ADC → 20 ms ortalama (50 Hz şebeke paraziti silinir)
//                                              → 100 Hz örnek kuyruğa
//   ag          (çekirdek 0): Wi-Fi, Blynk, sunucu keşfi, MQTT. Ekran ve tanıma ağ yüzünden hiç beklemez.
//   dht         (çekirdek 0, DHT_VAR 1 ise): 10 sn'de bir oda sıcaklığı / nem
//   loop        (çekirdek 1): örnekleri işler → olay tespiti → sınıflandırma → menü, ekran, ses, butonlar
//
// Seri monitörden test (elektrotsuz): a = sola bak, d = sağa bak, s = çift kırp, h = yardım
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <DFRobotDFPlayerMini.h>
#include "esp_adc_cal.h"
#include "esp_system.h"
#include "sistem.h"
#include "siniflandirici.h"
#include "sesler.h"
#if DHT_VAR                              // ayarlar.h (sistem.h içinde) okunduktan sonra bakılmalı
#include <DHT.h>
#endif

// ================================================================ ortak durum
Kalibrasyon kal;
static Tespitci tesp;
static Preferences tercihler;
static int siniflandirici = 0;        // 0: kural tabanlı, 1: eğitilmiş model

static esp_adc_cal_characteristics_t adcKarakter;
struct HamOrnek {
  float eog;      // mV
  uint8_t lo;     // bit0: LO+, bit1: LO- (elektrot kopuk)
};
static QueueHandle_t ornekKuyrugu;
static volatile uint32_t kayipOrnek = 0;
static long ornekSayac = 0;

static bool elektrotIyi = false;
static int sorunSay = 0, iyiSay = 0;
static uint8_t sonLo = 0;
static float sonEog = 0;
static unsigned long sonElektrotUyari = 0;

static bool mpuVar = false;           // MPU6050 takılı ve çalışıyor (MPU_VAR 0 iken hep false)
static float gyroDeger = 0;           // baş dönüş hızı büyüklüğü (°/s)

static volatile float sicaklik = NAN, nem = NAN;   // DHT_VAR 0 iken NAN kalır, panele gönderilmez
static float pilV = NAN;

static int sonBakis = 0;              // son kabul edilen sola/sağa bakış
static long sonBakisBitis = -100000;  // o olayın penceresinin bittiği örnek no
static unsigned long sesSonAktif = 0;
static bool sinyalYaz = false;        // seri porta sinyal yazdır ('g')

// ================================================================ ağ (ag görevi ile kuyruklarla konuşur)
struct Giden {
  char konu[16];
  char veri[440];
  uint8_t sakla;
};
struct Gelen {
  char veri[300];
};
static QueueHandle_t gidenKuyruk, gelenKuyruk;
static volatile bool wifiOk = false, mqttOk = false;
static volatile int wifiRssi = 0;
static char sunucuAdresi[24] = "";

bool wifiBagli() { return wifiOk; }
bool sunucuBagli() { return mqttOk; }
bool elektrotTamam() { return elektrotIyi; }

void yayinla(const char* konu, const char* veri, bool sakla) {
  // Bağlantı yokken yalnızca yönergeli oturumun verisi (ham akış, oturum başı/sonu) kuyrukta bekler ve bağlantı
  // gelince sırayla gider: 2026-12-02'de bir veri oturumunda Wi-Fi 7 kez koptu, 42 sn veri kayboldu. Diğerleri
  // (durum, ekran, olay) periyodik ya da kendi tekrarı olan mesajlardır; eskisini sonradan göndermenin anlamı yok.
  if (!mqttOk && strcmp(konu, "ham") != 0 && strcmp(konu, "oturum") != 0) return;
  Giden g;
  strlcpy(g.konu, konu, sizeof g.konu);
  strlcpy(g.veri, veri, sizeof g.veri);
  g.sakla = sakla;
  xQueueSend(gidenKuyruk, &g, 0);     // kuyruk doluysa (bağlantı yavaş) atlanır
}

static void mqttGeldi(char* konu, byte* veri, unsigned int uz) {
  (void)konu;                          // sadece als/<cihaz>/komut'a abone olunur
  Gelen g;
  if (uz >= sizeof g.veri) uz = sizeof g.veri - 1;
  memcpy(g.veri, veri, uz);
  g.veri[uz] = '\0';
  xQueueSend(gelenKuyruk, &g, 0);
}

void komutEkle(const char* json) {      // Blynk'ten gelenler de sunucudan gelmiş gibi loop'ta işlenir
  Gelen g;
  strlcpy(g.veri, json, sizeof g.veri);
  xQueueSend(gelenKuyruk, &g, 0);
}

static void agGorevi(void*) {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);    // uyku açıkken radyo periyodik uyanır → EOG'ye düzenli parazit bindirir
  WiFi.begin(WIFI_SSID, WIFI_SIFRE);
  WiFiUDP udp;
  bool udpAcik = false, sunucuVar = false;
  WiFiClient tcp;
  PubSubClient mqtt(tcp);
  mqtt.setBufferSize(1024);
  mqtt.setKeepAlive(15);
  mqtt.setSocketTimeout(3);
  mqtt.setCallback(mqttGeldi);
  IPAddress sunucu;
  uint16_t port = 1883;
  unsigned long sonWifi = millis(), sonKesif = 0, sonMqtt = 0;
  int mqttHata = 0;
  char konu[48];

  for (;;) {
    // 1) Wi-Fi
    if (WiFi.status() != WL_CONNECTED) {
      if (wifiOk) Serial.println("Wi-Fi koptu");
      wifiOk = false;
      mqttOk = false;
      if (millis() - sonWifi > 15000) {
        sonWifi = millis();
        WiFi.disconnect();
        WiFi.begin(WIFI_SSID, WIFI_SIFRE);
      }
      vTaskDelay(pdMS_TO_TICKS(200));
      continue;
    }
    if (!wifiOk) {
      wifiOk = true;
      WiFi.setTxPower(WIFI_GUC);
      Serial.printf("Wi-Fi baglandi, IP: %s\n", WiFi.localIP().toString().c_str());
    }
    wifiRssi = WiFi.RSSI();
    bulutDongu();            // Blynk: bilgisayardaki sunucudan bağımsız, sunucu bulunmasa da çalışır

    // 2) Sunucu keşfi: ağa "ALS_KIM" yayını at, "ALS_SUNUCU <port>" cevabının geldiği IP sunucudur
    if (!sunucuVar) {
      if (!udpAcik) {
        udp.begin(KESIF_PORTU);
        udpAcik = true;
      }
      if (millis() - sonKesif > 3000) {
        sonKesif = millis();
        udp.beginPacket(WiFi.broadcastIP(), KESIF_PORTU);
        udp.print("ALS_KIM");
        udp.endPacket();
      }
      int n = udp.parsePacket();
      if (n > 0) {
        char buf[64];
        n = udp.read(buf, sizeof(buf) - 1);
        buf[n > 0 ? n : 0] = '\0';
        int p;
        if (sscanf(buf, "ALS_SUNUCU %d", &p) == 1) {
          sunucu = udp.remoteIP();
          port = p;
          sunucuVar = true;
          udp.stop();
          udpAcik = false;
          mqttHata = 0;
          sonMqtt = 0;
          strlcpy(sunucuAdresi, sunucu.toString().c_str(), sizeof sunucuAdresi);
          Serial.printf("Sunucu bulundu: %s (MQTT %d)\n", sunucuAdresi, port);
        }
      }
      vTaskDelay(pdMS_TO_TICKS(20));
      continue;
    }

    // 3) MQTT bağlantısı (son arzu = "0": cihaz beklenmedik koparsa sunucu bunu yayınlar)
    if (!mqtt.connected()) {
      if (mqttOk) Serial.println("MQTT baglantisi koptu");
      mqttOk = false;
      if (millis() - sonMqtt > 3000) {
        sonMqtt = millis();
        mqtt.setServer(sunucu, port);
        snprintf(konu, sizeof konu, "als/%s/baglanti", CIHAZ_ADI);
        if (mqtt.connect(CIHAZ_ADI, CIHAZ_ADI, CIHAZ_ANAHTARI, konu, 1, true, "0")) {
          mqtt.publish(konu, "1", true);
          snprintf(konu, sizeof konu, "als/%s/komut", CIHAZ_ADI);
          mqtt.subscribe(konu, 1);
          mqttOk = true;
          mqttHata = 0;
          Serial.println("MQTT baglandi");
        } else {
          Serial.printf("MQTT baglanamadi (durum %d)\n", mqtt.state());
          if (++mqttHata >= 3) {       // sunucunun IP'si değişmiş olabilir: yeniden ara
            sunucuVar = false;
            sunucuAdresi[0] = '\0';
          }
        }
      }
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }

    // 4) Gelenleri al, gidenleri gönder
    mqtt.loop();
    Giden g;
    int adet = 0;
    while (adet < 8 && xQueueReceive(gidenKuyruk, &g, 0) == pdTRUE) {
      snprintf(konu, sizeof konu, "als/%s/%s", CIHAZ_ADI, g.konu);
      mqtt.publish(konu, g.veri, g.sakla);
      adet++;
    }
    vTaskDelay(pdMS_TO_TICKS(5));
  }
}

// ================================================================ bakıcıya mesaj (onaylı)
// PubSubClient QoS 0 gönderir; mesajın ulaştığından emin olmak için sunucu {"k":"onay","id":..}
// döner. Onay gelmezse 3 sn'de bir tekrar gönderilir. Acil çağrı 10 dk boyunca denenir.
// Blynk açıksa mesaj Blynk'e de verilir; Blynk'e iletilince de onay sayılır (sunucu kapalıyken tek yol budur).
struct Bekleyen {
  int id;
  bool aktif;
  int deneme, sinir;
  unsigned long son;
  char json[380];
};
static Bekleyen bekleyen[4];
static int gecmisId[8];
static int8_t gecmisDurum[8];
static int gecmisYaz = 0;
static int mesajSayac = 0;

static void mesajSonucu(int id, int8_t d) {
  for (int i = 0; i < 8; i++)
    if (gecmisId[i] == id) {
      gecmisDurum[i] = d;
      return;
    }
  gecmisId[gecmisYaz] = id;
  gecmisDurum[gecmisYaz] = d;
  gecmisYaz = (gecmisYaz + 1) % 8;
}

int mesajDurumu(int id) {
  for (int i = 0; i < 8; i++)
    if (gecmisId[i] == id) return gecmisDurum[i];
  return 0;
}

int mesajGonder(const char* tur, const String& metin, uint32_t sureMs, int harf) {
  int id = ++mesajSayac;
  int yer = 0;
  for (int i = 0; i < 4; i++)
    if (!bekleyen[i].aktif) {
      yer = i;
      break;
    }
  Bekleyen& b = bekleyen[yer];
  JsonDocument d;
  d["id"] = id;
  d["tur"] = tur;
  d["metin"] = metin;
  if (sureMs) d["sure"] = sureMs;
  if (harf) d["harf"] = harf;
  serializeJson(d, b.json, sizeof b.json);
  b.id = id;
  b.aktif = true;
  b.deneme = 0;
  // Blynk açıksa sıradan mesaja 1 dk tanınır (sunucu yoksa onay Blynk'ten gelir; bulut.cpp MESAJ_OMRU_MS ile aynı)
  b.sinir = strcmp(tur, "acil") == 0 ? 200 : (BULUT_VAR ? 20 : 4);
  b.son = 0;
  mesajSonucu(id, 0);
  Serial.printf("MESAJ #%d [%s] %s\n", id, tur, metin.c_str());
  bulutMesaj(id, tur, metin.c_str());
  return id;
}

static void mesajOnay(int id) {
  for (auto& b : bekleyen)
    if (b.aktif && b.id == id) {
      b.aktif = false;
      Serial.printf("Mesaj #%d bakiciya iletildi\n", id);
    }
  if (id > 0) mesajSonucu(id, 1);       // onay hem sunucudan hem Blynk'ten gelebilir; geç gelen de sayılır
}

static void mesajDongu() {
  for (auto& b : bekleyen) {
    if (!b.aktif || (b.deneme > 0 && millis() - b.son < MESAJ_TEKRAR_MS)) continue;
    if (b.deneme >= b.sinir) {
      b.aktif = false;
      mesajSonucu(b.id, -1);
      Serial.printf("Mesaj #%d iletilemedi\n", b.id);
      continue;
    }
    yayinla("mesaj", b.json);           // bağlı değilse gönderilmez, deneme yine sayılır
    b.deneme++;
    b.son = millis();
  }
}

// ================================================================ DFPlayer (hoparlör)
static HardwareSerial dfSeri(2);
static DFRobotDFPlayerMini df;
static bool dfVar = false;
static unsigned long sesBaslangic = 0;

bool sessizMi() { return SESSIZ_PIN >= 0 && digitalRead(SESSIZ_PIN) == LOW; }

static void dfCal(uint8_t no) {          // sessiz anahtarına bakmadan çalar (acil anonsu bunu kullanır)
  if (!dfVar) return;
  df.playMp3Folder(no);
  sesBaslangic = millis();
  Serial.printf("Ses: %04u.mp3\n", no);
}

void sesCal(uint8_t no) {
  if (!sessizMi()) dfCal(no);
}

bool sesCaliyor() {
  if (!dfVar || sesBaslangic == 0) return false;
  if (millis() - sesBaslangic < 400) return true;        // BUSY komuttan biraz sonra düşer
  if (DF_BUSY_PIN >= 0) return digitalRead(DF_BUSY_PIN) == LOW;
  return millis() - sesBaslangic < 2500;                 // BUSY bağlı değil: tahmini süre
}

// ================================================================ buzzer ve acil alarmı
// Buzzer (BUZZER_VAR 1) kısa sesli geri bildirim verir; desenler beklemeden, loop içinde çalar.
// Buzzer yokken bip() sessizdir: geri bildirim ekrandadır (ok yanar, seçimde öğe ters renkte yanıp söner).
// Acil alarmı o zaman hoparlörden anons olarak tekrarlanır.
static bool alarmAktif = false;
static unsigned long alarmSesi = 0;      // alarmın ya da son acil anonsunun başladığı an

#if BUZZER_VAR
struct Nota {
  uint16_t frekans;   // 0 = sessizlik
  uint16_t sure;
};
static const Nota D_TIK[] = {{2600, 25}};
static const Nota D_SECIM[] = {{2000, 60}, {0, 50}, {2700, 90}};
static const Nota D_HATA[] = {{600, 120}, {0, 60}, {600, 120}, {0, 60}, {600, 120}};
static const Nota D_BASLA[] = {{3000, 120}};
static const Nota D_BITTI[] = {{1800, 90}, {2300, 90}, {2900, 160}};
static const Nota D_ALARM[] = {{2800, 300}, {1800, 300}};
static const Nota D_GELIYOR[] = {{1500, 90}, {2000, 90}, {2500, 90}, {3000, 200}};
static const Nota* desen = nullptr;
static int desenUz = 0, desenAdim = 0;
static unsigned long adimBitis = 0;

static void tonCal(uint16_t f) {
#if BUZZER_PASIF
  if (f) {
    ledcAttachPin(BUZZER_PIN, 0);
    ledcWriteTone(0, f);
  } else {
    // ton kesilince pin LOW'da kalırdı; LOW ile tetiklenen kartta buzzer'dan boşuna akım geçer
    ledcWriteTone(0, 0);
    ledcDetachPin(BUZZER_PIN);
    pinMode(BUZZER_PIN, OUTPUT);
    digitalWrite(BUZZER_PIN, !BUZZER_ACIK);
  }
#else
  digitalWrite(BUZZER_PIN, f ? BUZZER_ACIK : !BUZZER_ACIK);
#endif
}
#endif

void bip(BipDesen d) {
  if (alarmAktif && d != BIP_ALARM) return;    // alarm sürerken diğer sesler araya girmez
  if (d == BIP_ALARM) {
    alarmAktif = true;
    alarmSesi = millis();
  }
#if BUZZER_VAR
  switch (d) {
    case BIP_TIK: desen = D_TIK; desenUz = 1; break;
    case BIP_SECIM: desen = D_SECIM; desenUz = 3; break;
    case BIP_HATA: desen = D_HATA; desenUz = 5; break;
    case BIP_BASLA: desen = D_BASLA; desenUz = 1; break;
    case BIP_BITTI: desen = D_BITTI; desenUz = 3; break;
    case BIP_ALARM: desen = D_ALARM; desenUz = 2; break;
    case BIP_GELIYOR: desen = D_GELIYOR; desenUz = 4; break;
  }
  desenAdim = 0;
  tonCal(desen[0].frekans);
  adimBitis = millis() + desen[0].sure;
#else
  // Sessiz anahtarı açık olsa da acil anonsu duyulsun (buzzer'lı düzende alarmı buzzer çalardı).
  // Anons az önce sesCal ile başladıysa ikinci kez başlatılmaz.
  if (d == BIP_ALARM && !sesCaliyor()) dfCal(SES_ACIL);
#endif
}

void alarmSustur() {
  if (!alarmAktif) return;
  alarmAktif = false;
#if BUZZER_VAR
  desen = nullptr;
  tonCal(0);
#else
  if (sesCaliyor()) df.stop();             // okunmakta olan acil anonsu da kesilir
#endif
}

bool alarmCaliyor() { return alarmAktif; }

static void buzzerDongu() {
#if BUZZER_VAR
  if (!desen || (long)(millis() - adimBitis) < 0) return;
  desenAdim++;
  if (desenAdim >= desenUz) {
    if (alarmAktif) desenAdim = 0;           // alarm susturulana kadar tekrar eder
    else {
      desen = nullptr;
      tonCal(0);
      return;
    }
  }
  tonCal(desen[desenAdim].frekans);
  adimBitis = millis() + desen[desenAdim].sure;
#else
  // Hoparlör çalarken ve bittikten sonraki 1,7 sn göz hareketleri yok sayılır; bu yüzden anonslar arasında
  // hastanın iptal (çift kırpma) için birkaç saniyelik sessiz aralığı kalır.
  if (alarmAktif && millis() - alarmSesi >= ALARM_TEKRAR_MS && !sesCaliyor()) {
    alarmSesi = millis();
    dfCal(SES_ACIL);
  }
#endif
}

// ================================================================ MPU6050 (baş hareketi, MPU_VAR 1 ise)
#if MPU_VAR
static float gyroOfset[3] = {0, 0, 0};
static int mpuAdres = 0x68, mpuHata = 0;

static bool mpuYaz(uint8_t reg, uint8_t deger) {
  Wire1.beginTransmission(mpuAdres);
  Wire1.write(reg);
  Wire1.write(deger);
  return Wire1.endTransmission() == 0;
}

static bool mpuGyroOku(float g[3]) {
  Wire1.beginTransmission(mpuAdres);
  Wire1.write(0x43);                     // GYRO_XOUT_H
  if (Wire1.endTransmission(false) != 0) return false;
  if (Wire1.requestFrom(mpuAdres, 6) != 6) return false;
  for (int i = 0; i < 3; i++) {
    int16_t ham = (Wire1.read() << 8) | Wire1.read();
    g[i] = ham / 65.5f;                  // ±500 °/s ölçeği
  }
  return true;
}
#endif

static void mpuBaslat() {
#if MPU_VAR
  Wire1.begin(MPU_SDA_PIN, MPU_SCL_PIN, 100000);
  Wire1.setTimeOut(10);
  for (int adres : {0x68, 0x69}) {
    Wire1.beginTransmission(adres);
    if (Wire1.endTransmission() == 0) {
      mpuAdres = adres;
      mpuVar = true;
    }
  }
  if (!mpuVar) {
    Serial.println("UYARI: MPU6050 bulunamadi (SDA=32, SCL=33, 3.3V) - bas hareketi kontrolu kapali");
    return;
  }
  mpuYaz(0x6B, 0x00);    // uyandır
  mpuYaz(0x1A, 0x03);    // dijital alçak geçiren ~44 Hz
  mpuYaz(0x1B, 0x08);    // jiroskop ±500 °/s
  delay(50);
  // Durağanken sıfır kayması (ofset) ölçülür
  float top[3] = {0, 0, 0}, g[3];
  int n = 0;
  for (int i = 0; i < 50; i++) {
    if (mpuGyroOku(g)) {
      for (int j = 0; j < 3; j++) top[j] += g[j];
      n++;
    }
    delay(4);
  }
  for (int j = 0; j < 3 && n; j++) gyroOfset[j] = top[j] / n;
  Serial.printf("MPU6050 hazir (0x%02X)\n", mpuAdres);
#endif
}

static void mpuOku() {
#if MPU_VAR
  if (!mpuVar) return;
  float g[3];
  if (!mpuGyroOku(g)) {
    if (++mpuHata > 50) {
      mpuVar = false;
      gyroDeger = 0;
      Serial.println("UYARI: MPU6050 cevap vermiyor, bas hareketi kontrolu kapatildi");
    }
    return;
  }
  mpuHata = 0;
  float t = 0;
  for (int j = 0; j < 3; j++) {
    float v = g[j] - gyroOfset[j];
    t += v * v;
  }
  gyroDeger = sqrtf(t);
  if (gyroDeger < 5.0f)                      // baş durgunken ofseti yavaşça güncelle (sıcaklık kayması)
    for (int j = 0; j < 3; j++) gyroOfset[j] += 0.002f * (g[j] - gyroOfset[j]);
#endif
}

// ================================================================ DHT11 (oda sıcaklığı/nem, DHT_VAR 1 ise)
#if DHT_VAR
static void dhtGorevi(void*) {
  DHT dht(DHT_PIN, DHT_TIPI);
  dht.begin();
  int hata = 0;
  vTaskDelay(pdMS_TO_TICKS(2000));
  for (;;) {
    float t = dht.readTemperature(), h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) {
      sicaklik = t;
      nem = h;
      hata = 0;
    } else if (++hata == 3) {
      Serial.println("UYARI: DHT11 okunamiyor (veri pini 27, 3.3V)");
    }
    vTaskDelay(pdMS_TO_TICKS(10000));
  }
}
#endif

// ================================================================ örnekleyici (1 kHz)
static void ornekleyiciGorevi(void*) {
  uint16_t son[20] = {0};
  int yaz = 0, say = 0, dolu = 0;
  TickType_t uyanma = xTaskGetTickCount();
  for (;;) {
    vTaskDelayUntil(&uyanma, 1);        // her 1 ms (FreeRTOS tiki = 1 ms)
    son[yaz] = esp_adc_cal_raw_to_voltage(analogRead(EOG_PIN), &adcKarakter);
    yaz = (yaz + 1) % 20;
    if (dolu < 20) dolu++;
    if (++say < 10) continue;           // 10 ms'de bir çıkış → 100 Hz
    say = 0;
    if (dolu < 20) continue;
    // Son 20 ms'nin ortalaması: 50 Hz şebeke paraziti (ve katları) tam bir periyotta sıfırlanır
    uint32_t top = 0;
    for (int i = 0; i < 20; i++) top += son[i];
    HamOrnek o;
    o.eog = top / 20.0f;
    o.lo = 0;
#if LO_KULLAN
    o.lo = (digitalRead(LO_ARTI_PIN) ? 1 : 0) | (digitalRead(LO_EKSI_PIN) ? 2 : 0);
#endif
    if (xQueueSend(ornekKuyrugu, &o, 0) != pdTRUE) kayipOrnek++;
  }
}

// ================================================================ ham veri akışı (eğitim verisi / canlı grafik)
static bool akisZorla = false;
static unsigned long akisBitis = 0;
static int16_t akisE[20], akisG[20];
static char akisY[21];
static int akisSay = 0;
static long akisN0 = 0;
static uint8_t akisLo = 0;

void hamAkisZorla(bool acik) { akisZorla = acik; }
// Oturumda akış bağlantı kopsa da sürer (paketler kuyrukta bekler); panel için açılan akış bağlantı ister.
static bool akisAktif() { return akisZorla || (mqttOk && (long)(millis() - akisBitis) < 0); }

static void akisGonder() {
  if (akisSay == 0) return;
  char buf[440];
  int p = snprintf(buf, sizeof buf, "{\"o\":%d,\"n\":%ld,\"e\":[", oturumNo(), akisN0);
  for (int i = 0; i < akisSay; i++) p += snprintf(buf + p, sizeof buf - p, i ? ",%d" : "%d", akisE[i]);
  p += snprintf(buf + p, sizeof buf - p, "],\"g\":[");
  for (int i = 0; i < akisSay; i++) p += snprintf(buf + p, sizeof buf - p, i ? ",%d" : "%d", akisG[i]);
  akisY[akisSay] = '\0';
  snprintf(buf + p, sizeof buf - p, "],\"y\":\"%s\",\"l\":%d}", akisY, akisLo);
  yayinla("ham", buf);
  akisSay = 0;
  akisLo = 0;
}

static void akisEkle(long n, float x, float g, char y, uint8_t lo) {
  if (akisSay == 0) akisN0 = n;
  akisE[akisSay] = (int16_t)lroundf(x);
  akisG[akisSay] = (int16_t)lroundf(g);
  akisY[akisSay] = y;
  akisLo |= lo;
  if (++akisSay >= 20) akisGonder();    // 0.2 sn'lik paketler
}

// Son açılışın sebebi. "gerilim_dustu" = besleme yetmedi (hoparlör/Wi-Fi akım çekince), "cokme" = yazılım hatası,
// "bekci" = bir görev takıldı, "guc" = fişe takıldı/EN düğmesi/USB reset.
static const char* acilisSebebi() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "guc";
    case ESP_RST_EXT: return "harici";
    case ESP_RST_SW: return "yazilim";
    case ESP_RST_PANIC: return "cokme";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "bekci";
    case ESP_RST_BROWNOUT: return "gerilim_dustu";
    case ESP_RST_DEEPSLEEP: return "uyku";
    default: return "bilinmiyor";
  }
}

// ================================================================ sinyal işleme ve tanıma
void kalibrasyonUygula(const Kalibrasyon& yeni) {
  kal = yeni;
  tercihler.putBytes("kal", &kal, sizeof kal);
  tespitciSifirla(&tesp, &kal);
  Serial.printf("Kalibrasyon: bakis %.0f mV, kirpma %.0f mV, gurultu %.1f mV, isaret %+.0f, kirpma yonu %+.0f\n",
                kal.sakkad, kal.kirpma, kal.gurultu, kal.isaret, kal.kirpmaYonu);
}

static void elektrotGuncelle(uint8_t lo, float x) {
  // Kopuk elektrot: LO pinleri; gevşek elektrot: AD8232 çıkışı uca yapışır (doyum)
  bool sorun = lo != 0 || x < 170.0f || x > 3050.0f;
  if (sorun) {
    sorunSay++;
    iyiSay = 0;
  } else {
    iyiSay++;
    sorunSay = 0;
  }
  if (elektrotIyi && sorunSay >= 30) {
    elektrotIyi = false;
    Serial.printf("UYARI: elektrot temasi yok (LO+=%d LO-=%d, sinyal %.0f mV)\n", lo & 1, (lo >> 1) & 1, x);
    if (!oturumAktif() && millis() - sonElektrotUyari > 120000) {
      sonElektrotUyari = millis();
      bip(BIP_HATA);
      sesCal(SES_ELEKTROT);
    }
  } else if (!elektrotIyi && iyiSay >= 100) {
    elektrotIyi = true;
    tespitciSifirla(&tesp, &kal);        // taban yeniden otursun
    Serial.println("Elektrot temasi tamam");
  }
  sonLo = lo;
}

static void pencereSinifla() {
  float w[PENCERE], gw[PENCERE], oz[OZ_SAYISI], olas[SINIF_SAYISI];
  pencereNormalize(&tesp, &kal, w, gw);
  ozellikCikar(w, gw, oz);
  int s;
  const char* kaynak;
  if (siniflandirici == 1 && MODEL_TURU != 0) {
    s = modelSinifla(w, gw, oz, olas);
    kaynak = MODEL_ADI;
  } else {
    s = kuralSinifla(w, &kal, olas);
    kaynak = "kural";
  }
  float guven = olas[s];
  const char* red = "";
  if (s != SINIF_DINLENME) {
    if (guven < MIN_GUVEN) red = "dusuk_guven";
    else if (mpuVar && oz[16] * GYRO_OLCEK > GYRO_ESIK) red = "bas_hareketi";
    else if (millis() - sesSonAktif < 1700) red = "ses_caliyor";     // hoparlör parazit bindirmiş olabilir
    else if ((s == SINIF_SOL || s == SINIF_SAG) && sonBakis && s != sonBakis &&
             tesp.tetikN - sonBakisBitis < DONUS_ORNEK)
      red = "geri_donus";               // gözün ortaya geri dönmesi ters yöne bakış gibi görünür
  }
  int karar = red[0] ? SINIF_DINLENME : s;
  if (karar == SINIF_SOL || karar == SINIF_SAG) {
    sonBakis = karar;
    sonBakisBitis = tesp.tetikN + (PENCERE - ON_ORNEK);
  }
  Serial.printf("OLAY %-8s %.2f (%s)%s%s\n", SINIF_ADI[s], guven, kaynak, red[0] ? "  red: " : "", red);
  char buf[160];
  snprintf(buf, sizeof buf, "{\"s\":\"%s\",\"g\":%.2f,\"k\":\"%s\",\"r\":\"%s\",\"n\":%ld}", SINIF_ADI[s], guven,
           kaynak, red, tesp.tetikN);
  yayinla("olay", buf);
  if (karar != SINIF_DINLENME) arayuzHareket(karar, guven);
}

static void ornekIsle(const HamOrnek& o) {
  ornekSayac++;
  float x = o.eog, g = mpuVar ? gyroDeger : 0.0f;
  sonEog = x;
  elektrotGuncelle(o.lo, x);
  char y = oturumAktif() ? oturumEtiket() : '-';
  if (oturumAktif()) oturumOrnek(x);
  if (akisAktif()) akisEkle(ornekSayac, x, g, y, o.lo);
  else if (akisSay) akisGonder();
  if (sinyalYaz && ornekSayac % 10 == 0)
    Serial.printf("eog:%.0f taban:%.0f esik:%.0f lo:%d gyro:%.0f\n", x, tesp.taban, tespitEsigi(&tesp, &kal), o.lo, g);
  if (!elektrotIyi) return;
  if (tespitciOrnek(&tesp, &kal, x, g) && !oturumAktif()) pencereSinifla();
}

// ================================================================ komutlar (sunucudan / seri porttan)
static void siniflandiriciSec(int s) {
  siniflandirici = (s && MODEL_TURU != 0) ? 1 : 0;
  tercihler.putUChar("sinif", siniflandirici);
  Serial.printf("Siniflandirici: %s\n", siniflandirici ? MODEL_ADI : "kural");
}

static int sinifAdindan(const char* s) {
  for (int i = 0; i < SINIF_SAYISI; i++)
    if (!strcmp(s, SINIF_ADI[i])) return i;
  return -1;
}

static void komutIsle(const char* json) {
  JsonDocument d;
  if (deserializeJson(d, json)) return;
  const char* k = d["k"] | "";
  if (strcmp(k, "onay") != 0) Serial.printf("Komut: %s\n", k);
  if (!strcmp(k, "onay")) mesajOnay(d["id"] | -1);
  else if (!strcmp(k, "geliyor")) {             // panelden ya da Blynk'ten
    alarmSustur();
    arayuzBakiciGeliyor(d["kim"] | "");
    bulutGeliyor();
  } else if (!strcmp(k, "kalibrasyon")) oturumBaslat(0, 4);
  else if (!strcmp(k, "veri")) oturumBaslat(1, d["tekrar"] | 10);
  else if (!strcmp(k, "iptal")) oturumIptal();
  else if (!strcmp(k, "akis")) akisBitis = millis() + 1000UL * (unsigned long)(d["sure"] | 30);
  else if (!strcmp(k, "duraklat")) arayuzDuraklat(true);
  else if (!strcmp(k, "devam")) arayuzDuraklat(false);
  else if (!strcmp(k, "menu")) arayuzAnaMenu();
  else if (!strcmp(k, "siniflandirici")) siniflandiriciSec(!strcmp(d["tur"] | "", "model"));
  else if (!strcmp(k, "ses")) sesCal(d["no"] | 1);
  else if (!strcmp(k, "hareket")) {                // panelden test: göz hareketi taklidi
    int s = sinifAdindan(d["s"] | "");
    if (s > 0) arayuzHareket(s, 1.0f);
  } else if (!strcmp(k, "kalibrasyon_sifirla")) {
    Kalibrasyon v;
    kalibrasyonVarsayilan(&v);
    kalibrasyonUygula(v);
  }
}

static void yardimYaz() {
  Serial.println(F("--- Seri komutlar ---\n a: sola bak   d: saga bak   s: cift kirp\n k: kalibrasyon  v: veri toplama  x: oturumu iptal\n"
                   " p: duraklat/devam  m: ana menu  t: siniflandirici degistir\n g: sinyali yazdir (ac/kapa)  i: durum"));
}

static void durumYaz() {
  Serial.printf("Wi-Fi:%s sunucu:%s(%s) elektrot:%s sinyal:%.0f mV taban:%.0f esik:%.0f\n", wifiOk ? "var" : "yok",
                mqttOk ? "bagli" : "yok", sunucuAdresi, elektrotIyi ? "tamam" : "YOK", sonEog, tesp.taban,
                tespitEsigi(&tesp, &kal));
  Serial.printf("siniflandirici:%s model:%s (%s) kalibrasyon:%s kayip ornek:%lu\n", siniflandirici ? "model" : "kural",
                MODEL_ADI, MODEL_BILGI, kal.gecerli ? "var" : "YOK (varsayilan)", (unsigned long)kayipOrnek);
  Serial.printf("ses:%s sessiz:%d blynk:%s", dfVar ? "var" : "yok", sessizMi(),
                BULUT_VAR ? (bulutBagli() ? "bagli" : "yok") : "kapali (gizli.h'ta token yok)");
#if MPU_VAR
  Serial.printf(" mpu:%s", mpuVar ? "var" : "yok");
#endif
#if DHT_VAR
  Serial.printf(" sicaklik:%.1f nem:%.0f", (float)sicaklik, (float)nem);
#endif
  Serial.println();
}

static void seriKomutlar() {
  while (Serial.available()) {
    char c = Serial.read();
    switch (c) {
      case 'a': arayuzHareket(SINIF_SOL, 1.0f); break;
      case 'd': arayuzHareket(SINIF_SAG, 1.0f); break;
      case 's': arayuzHareket(SINIF_CIFT, 1.0f); break;
      case 'k': oturumBaslat(0, 4); break;
      case 'v': oturumBaslat(1, 10); break;
      case 'x': oturumIptal(); break;
      case 'p': arayuzDuraklat(!arayuzDuraklatildi()); break;
      case 'm': arayuzAnaMenu(); break;
      case 't': siniflandiriciSec(!siniflandirici); break;
      case 'g': sinyalYaz = !sinyalYaz; break;
      case 'i': durumYaz(); break;
      case 'h': case '?': yardimYaz(); break;
      default: break;
    }
  }
}

// ================================================================ butonlar
struct Buton {
  int pin;
  bool basili;
  bool uzunYapildi;
  unsigned long bas;
};
static Buton btnKal = {BUTON_KAL_PIN, false, false, 0};
static Buton btnDur = {BUTON_DUR_PIN, false, false, 0};

static void butonKontrol(Buton& b, void (*kisa)(), void (*uzun)()) {
  if (b.pin < 0) return;
  bool simdi = digitalRead(b.pin) == LOW;
  if (simdi && !b.basili) {
    b.basili = true;
    b.uzunYapildi = false;
    b.bas = millis();
  } else if (simdi && !b.uzunYapildi && millis() - b.bas > 2000) {
    b.uzunYapildi = true;
    uzun();
  } else if (!simdi && b.basili) {
    b.basili = false;
    if (!b.uzunYapildi && millis() - b.bas > 40) kisa();    // 40 ms'den kısa: kontak sıçraması
  }
}

static void kalKisa() {
  if (oturumAktif()) oturumIptal();
  else oturumBaslat(0, 4);
}
static void kalUzun() { oturumBaslat(1, 10); }
static void durKisa() {
  if (alarmCaliyor() || !strcmp(arayuzModu(), "acil")) {   // bakıcı yanında: alarmı sustur, menüye dön
    alarmSustur();
    arayuzAnaMenu();
  } else {
    arayuzDuraklat(!arayuzDuraklatildi());
  }
}
static void durUzun() { arayuzAnaMenu(); }

// ================================================================ periyodik işler
static void durumYayinla() {
  JsonDocument d;
  d["mod"] = arayuzModu();
  d["elektrot"] = elektrotIyi;
  d["lo"] = sonLo;
  d["sinyal"] = (int)sonEog;
  d["rssi"] = (int)wifiRssi;
  if (!isnan(sicaklik)) d["sic"] = roundf(sicaklik * 10) / 10;
  if (!isnan(nem)) d["nem"] = roundf(nem);
  if (!isnan(pilV)) d["pil"] = roundf(pilV * 100) / 100;
  d["sessiz"] = sessizMi();
  d["sinif"] = siniflandirici ? "model" : "kural";
  d["model"] = MODEL_ADI;
  d["model_bilgi"] = MODEL_BILGI;
  JsonObject k = d["kal"].to<JsonObject>();
  k["gecerli"] = kal.gecerli;
  k["sakkad"] = roundf(kal.sakkad);
  k["kirpma"] = roundf(kal.kirpma);
  k["gurultu"] = roundf(kal.gurultu * 10) / 10;
  k["isaret"] = (int)kal.isaret;
  k["yon"] = (int)kal.kirpmaYonu;
  d["esik"] = roundf(tespitEsigi(&tesp, &kal));
  d["calisma"] = millis() / 1000;
  d["acilis"] = acilisSebebi();         // cihaz kendi kendine kapanıp açılıyorsa sebebi (güç / gerilim düşmesi / çökme)
  d["kayip"] = (uint32_t)kayipOrnek;
  d["ses"] = dfVar;
  d["blynk"] = BULUT_VAR ? (bulutBagli() ? 1 : 0) : -1;   // -1: gizli.h'ta token yok (panel "kapalı" yazar)
#if MPU_VAR
  d["mpu"] = mpuVar;                     // panel "Baş sensörü" satırını ve grafikteki şeridi buna göre gösterir
#endif
  d["akis"] = akisAktif();
  char buf[440];
  serializeJson(d, buf, sizeof buf);
  yayinla("durum", buf, true);
}

static void periyodik() {
  static unsigned long sonMpu = 0, sonDurum = 0, sonOzet = 0, sonOzetGonderim = 0, sonSessiz = 0, sonPil = 0;
  static bool eskiSessiz = false;
  static char eskiOzet[440] = "";
  unsigned long simdi = millis();
  if (simdi - sonMpu >= 20) {            // 50 Hz
    sonMpu = simdi;
    mpuOku();
  }
  if (sesCaliyor()) sesSonAktif = simdi;
  if (simdi - sonSessiz >= 100) {
    sonSessiz = simdi;
    bool s = sessizMi();
    if (s != eskiSessiz) {
      eskiSessiz = s;
      if (s && dfVar) df.stop();
      Serial.printf("Hoparlor %s\n", s ? "sessiz" : "acik");
    }
  }
  if (PIL_PIN >= 0 && simdi - sonPil >= 5000) {
    sonPil = simdi;
    pilV = analogReadMilliVolts(PIL_PIN) * 2 / 1000.0f;   // 100k/100k bölücü
  }
  if (simdi - sonOzet >= 150) {          // ekran değiştiyse panele ayna olarak gönder
    sonOzet = simdi;
    char ozet[440];
    arayuzOzet(ozet, sizeof ozet);
    // Değişmese de 5 sn'de bir tekrar gönderilir: sunucu yeniden başlarsa panel aynası boş kalmasın.
    // (Eskiden sonDurum'a bakılıyordu; o sayaç hemen aşağıda sıfırlandığı için tekrar neredeyse hiç gitmiyordu.)
    if (strcmp(ozet, eskiOzet) != 0 || simdi - sonOzetGonderim >= DURUM_ARALIGI_MS) {
      sonOzetGonderim = simdi;
      strlcpy(eskiOzet, ozet, sizeof eskiOzet);
      yayinla("ekran", ozet, true);
    }
  }
  if (simdi - sonDurum >= DURUM_ARALIGI_MS) {
    sonDurum = simdi;
    durumYayinla();
  }
}

// ================================================================ ana akış
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\n=== ALS goz iletisim cihazi ===");
  Serial.printf("Acilis sebebi: %s\n", acilisSebebi());

  tercihler.begin("als", false);
  kalibrasyonVarsayilan(&kal);
  if (tercihler.getBytesLength("kal") == sizeof(Kalibrasyon)) tercihler.getBytes("kal", &kal, sizeof kal);
  siniflandirici = tercihler.getUChar("sinif", (MODEL_TURU != 0 && VARSAYILAN_MODEL) ? 1 : 0);
  if (MODEL_TURU == 0) siniflandirici = 0;
  mesajSayac = esp_random() % 1000000;  // yeniden başlayınca numaralar eskileriyle karışmasın
  modelHazirla();
  tespitciBaslat(&tesp, &kal);

  pinMode(LO_ARTI_PIN, INPUT);
  pinMode(LO_EKSI_PIN, INPUT);
  if (BUTON_KAL_PIN >= 0) pinMode(BUTON_KAL_PIN, INPUT_PULLUP);
  if (BUTON_DUR_PIN >= 0) pinMode(BUTON_DUR_PIN, INPUT_PULLUP);
  if (SESSIZ_PIN >= 0) pinMode(SESSIZ_PIN, INPUT_PULLUP);
  if (DF_BUSY_PIN >= 0) pinMode(DF_BUSY_PIN, INPUT_PULLUP);
#if BUZZER_VAR
#if BUZZER_PASIF
  ledcSetup(0, 2000, 8);
#else
  pinMode(BUZZER_PIN, OUTPUT);
#endif
  tonCal(0);
#endif

  analogReadResolution(12);
  analogSetPinAttenuation(EOG_PIN, ADC_11db);
  if (PIL_PIN >= 0) analogSetPinAttenuation(PIL_PIN, ADC_11db);
  esp_adc_cal_characterize(ADC_UNIT_1, ADC_ATTEN_DB_12, ADC_WIDTH_BIT_12, 1100, &adcKarakter);

  arayuzBaslat();                        // ekran: açılış yazısı
  mpuBaslat();

#if SES_VAR
  dfSeri.begin(9600, SERIAL_8N1, DF_RX_PIN, DF_TX_PIN);
  df.setTimeOut(500);
  if (df.begin(dfSeri, true, true)) {
    dfVar = true;
    delay(100);
    df.volume(SES_SEVIYESI);
    Serial.println("DFPlayer hazir");
  } else {
    Serial.println("UYARI: DFPlayer bulunamadi (TX/RX capraz mi? SD kart takili mi?) - sesler kapali");
  }
#endif

  ornekKuyrugu = xQueueCreate(512, sizeof(HamOrnek));     // 5 sn'lik tampon
  gidenKuyruk = xQueueCreate(100, sizeof(Giden));         // ~20 sn'lik ham akış (~46 KB): Wi-Fi takılırsa kayıt kopmasın
  if (!gidenKuyruk) gidenKuyruk = xQueueCreate(24, sizeof(Giden));   // bellek yetmezse eski boy
  gelenKuyruk = xQueueCreate(8, sizeof(Gelen));
  bulutHazirla();
  xTaskCreatePinnedToCore(ornekleyiciGorevi, "ornekleyici", 4096, nullptr, 10, nullptr, 1);
  // Blynk SSL el sıkışması (mbedTLS) yığında birkaç KB ister
  xTaskCreatePinnedToCore(agGorevi, "ag", BULUT_VAR ? 16384 : 8192, nullptr, 2, nullptr, 0);
#if DHT_VAR
  xTaskCreatePinnedToCore(dhtGorevi, "dht", 3072, nullptr, 1, nullptr, 0);
#endif

  Serial.printf("Model: %s (%s), siniflandirici: %s, kalibrasyon: %s\n", MODEL_ADI, MODEL_BILGI,
                siniflandirici ? "model" : "kural", kal.gecerli ? "var" : "yok");
  yardimYaz();
  bip(BIP_BITTI);
  enableLoopWDT();   // loop 5 sn takılırsa cihaz donup kalmasın, yeniden başlasın (açılış sebebi "bekci" olur)
}

void loop() {
  HamOrnek o;
  int islenen = 0;
  while (islenen < 50 && xQueueReceive(ornekKuyrugu, &o, 0) == pdTRUE) {
    ornekIsle(o);
    islenen++;
  }
  Gelen g;
  while (xQueueReceive(gelenKuyruk, &g, 0) == pdTRUE) komutIsle(g.veri);
  mesajDongu();
  buzzerDongu();
  butonKontrol(btnKal, kalKisa, kalUzun);
  butonKontrol(btnDur, durKisa, durUzun);
  seriKomutlar();
  periyodik();
  arayuzDongu();
  if (islenen == 0) vTaskDelay(1);
}
