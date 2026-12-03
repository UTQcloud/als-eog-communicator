// Bakıcının telefonuna bildirim: Blynk IoT (derste işlenen bulut platformu, 5. ve 7. hafta).
// Cihaz Blynk'e doğrudan bağlanır: bilgisayardaki sunucu (MQTT) kapalıyken de bakıcıya bildirim gider.
// gizli.h'ta BLYNK_AUTH_TOKEN yoksa (BULUT_VAR 0) aşağıdaki işlevler boştur.
//
// Blynk şablonundaki adlar bunlarla AYNI olmalı (adım adım kurulum: KURULUM.html):
//   Olaylar (ücretsiz planda en çok 5): mesaj, acil, acil_iptal, elektrot → hepsinde telefona bildirim açık
//   V0 son mesaj (String) · V1 acil (0/1) · V2 "Geliyorum" düğmesi (0/1, telefondan) · V3 elektrot teması (0/1)
// Blynk'e yalnızca sonuçlar gider: seçilen cümle, yazılan mesaj, acil çağrı ve durum değişiklikleri. Göz hareketleri,
// ham sinyal ve 5 sn'lik durum yalnızca yerel MQTT'ye gider (ücretsiz plan: günde 100 olay, ayda 100.000 mesaj).
//
// bulutMesaj / bulutGeliyor loop'tan (çekirdek 1) çağrılır ve yalnızca kuyruğa / bayrağa yazar; Blynk'in kendisi
// yalnızca ağ görevinde (çekirdek 0, bulutDongu) çalışır. İletilen mesaj için loop'a {"k":"onay"} gider.
#include "sistem.h"

#if BULUT_VAR
#define BLYNK_PRINT Serial
#define BLYNK_NO_FANCY_LOGO
#include <BlynkSimpleEsp32_SSL.h>

#define V_MESAJ    V0
#define V_ACIL     V1
#define V_GELIYOR  V2
#define V_ELEKTROT V3

// Ekran 1 dk boyunca iletilemeyen mesaja "İletilemedi" yazar (main.cpp, mesajGonder); Blynk sonradan bağlanırsa o
// mesaj gönderilmez, hasta zaten yeniden gönderebilir. Acil çağrı 30 dk'ya kadar bekler.
#define MESAJ_OMRU_MS  60000UL
#define ACIL_OMRU_MS   1800000UL

struct BulutIs {
  int id;                // cihazdaki mesaj numarası (iletilince "onay" için)
  unsigned long zaman;
  char olay[12];         // mesaj / acil / acil_iptal
  char metin[160];
};
static QueueHandle_t isKuyrugu = nullptr;
static volatile bool bagli = false;
static volatile bool geliyorIstek = false;

// ---- aşağıdakiler yalnızca ağ görevinde kullanılır
static bool ayarlandi = false, denendi = false;
static unsigned long sonDeneme = 0;
static bool acilAktif = false;
static int hatirlatma = 0;
static unsigned long acilSon = 0;
static unsigned long gunBas = 0;
static int gunOlay = 0;
static int elektrotOnceki = -1, elektrotYazilan = -1;
static bool elektrotGoruldu = false, elektrotBildirildi = false;
static unsigned long elektrotKopma = 0, elektrotSonYazma = 0;

// Bildirim (Blynk "event"). Sıradan olaylar 24 saatte BULUT_GUNLUK_OLAY'ı geçmez, kalanı acile ayrılır.
static void olayGonder(const char* olay, const char* metin, bool oncelikli) {
  unsigned long simdi = millis();
  if (simdi - gunBas >= 86400000UL) {
    gunBas = simdi;
    gunOlay = 0;
  }
  if (!oncelikli && gunOlay >= BULUT_GUNLUK_OLAY) {
    Serial.printf("Blynk: 24 saatte %d bildirim oldu, '%s' yalniz panoya yazildi\n", gunOlay, olay);
    return;
  }
  Blynk.logEvent(olay, metin);
  gunOlay++;
  Serial.printf("Blynk bildirim: %s (24 saatte %d.)\n", olay, gunOlay);
}

static void acilBitir() {
  if (!acilAktif) return;
  acilAktif = false;
  Blynk.virtualWrite(V_ACIL, 0);
}

static void isle(const BulutIs& is) {
  bool acil = !strcmp(is.olay, "acil") || !strcmp(is.olay, "acil_iptal");
  if (millis() - is.zaman > (acil ? ACIL_OMRU_MS : MESAJ_OMRU_MS)) {
    Serial.printf("Blynk: mesaj #%d cok bekledi, gonderilmedi\n", is.id);
    return;
  }
  if (!strcmp(is.olay, "acil")) {
    acilAktif = true;
    hatirlatma = 0;
    acilSon = millis();
    Blynk.virtualWrite(V_ACIL, 1);
  } else if (!strcmp(is.olay, "acil_iptal")) {
    acilBitir();
  }
  olayGonder(is.olay, is.metin, acil);
  Blynk.virtualWrite(V_MESAJ, is.metin);
  if (is.id > 0) {
    char k[40];
    snprintf(k, sizeof k, "{\"k\":\"onay\",\"id\":%d}", is.id);
    komutEkle(k);                         // ekranda "Bakıcıya iletildi"
  }
}

BLYNK_CONNECTED() {
  // syncAll yapılmaz (her senkron mesaj sayar); panodaki durum cihazınkiyle eşitlenir.
  Blynk.virtualWrite(V_ACIL, acilAktif ? 1 : 0);
  elektrotYazilan = -1;
}

BLYNK_WRITE(V_GELIYOR) {                  // telefondaki "Geliyorum" düğmesi
  if (param.asInt() == 0) return;
  Serial.println("Blynk: bakici 'Geliyorum' dedi");
  acilBitir();
  Blynk.virtualWrite(V_GELIYOR, 0);       // düğme anahtar kipindeyse geri kalksın
  komutEkle("{\"k\":\"geliyor\",\"kim\":\"\"}");
}

static void elektrotIzle(unsigned long simdi) {
  int e = elektrotTamam() ? 1 : 0;
  if (e != elektrotOnceki) {
    elektrotOnceki = e;
    if (e) {
      elektrotGoruldu = true;
      elektrotBildirildi = false;
    } else {
      elektrotKopma = simdi;
    }
  }
  // Panodaki elektrot durumu: değişince, en sık 5 sn'de bir (gevşek elektrot sık gidip gelebilir)
  if (e != elektrotYazilan && simdi - elektrotSonYazma >= 5000) {
    elektrotYazilan = e;
    elektrotSonYazma = simdi;
    Blynk.virtualWrite(V_ELEKTROT, e);
  }
  // Elektrot hiç takılmadıysa (cihaz masada) bildirim gitmez; takılıyken temas 2 dk yoksa bir kez gider
  if (!e && elektrotGoruldu && !elektrotBildirildi && !oturumAktif() && simdi - elektrotKopma >= ELEKTROT_UYARI_MS) {
    elektrotBildirildi = true;
    olayGonder("elektrot", "Elektrot teması yok: hasta cihazı kullanamıyor", false);
  }
}

void bulutHazirla() { isKuyrugu = xQueueCreate(8, sizeof(BulutIs)); }

void bulutDongu() {
  unsigned long simdi = millis();
  if (!ayarlandi) {
    ayarlandi = true;
    Blynk.config(BLYNK_AUTH_TOKEN);
  }
  if (!Blynk.connected()) {
    if (bagli) {
      bagli = false;
      Serial.println("Blynk baglantisi koptu");
    }
    // Yönergeli oturumda bağlanmaya çalışılmaz: SSL el sıkışması ağ görevini birkaç saniye tutar, ham veri gecikir.
    if ((!denendi || simdi - sonDeneme >= 20000) && !oturumAktif()) {
      denendi = true;
      sonDeneme = simdi;
      Blynk.connect(8000);
    }
    if (!Blynk.connected()) return;       // mesajlar kuyrukta bekler
  }
  if (!bagli) {
    bagli = true;
    Serial.println("Blynk baglandi");
  }
  Blynk.run();
  if (geliyorIstek) {
    geliyorIstek = false;
    acilBitir();
  }
  BulutIs is;
  while (xQueueReceive(isKuyrugu, &is, 0) == pdTRUE) isle(is);
  if (acilAktif && hatirlatma < ACIL_HATIRLATMA_SAYI && simdi - acilSon >= ACIL_HATIRLATMA_MS) {
    hatirlatma++;
    acilSon = simdi;
    char m[80];
    snprintf(m, sizeof m, "ACİL ÇAĞRI hâlâ yanıtlanmadı (%d. hatırlatma)", hatirlatma);
    olayGonder("acil", m, true);
  }
  elektrotIzle(simdi);
}

bool bulutBagli() { return bagli; }

void bulutMesaj(int id, const char* tur, const char* metin) {
  if (!isKuyrugu) return;
  BulutIs is = {};
  is.id = id;
  is.zaman = millis();
  bool acil = !strcmp(tur, "acil") || !strcmp(tur, "acil_iptal");
  strlcpy(is.olay, acil ? tur : "mesaj", sizeof is.olay);
  if (!strcmp(tur, "yazi")) snprintf(is.metin, sizeof is.metin, "Yazı: %s", metin);
  else strlcpy(is.metin, metin, sizeof is.metin);
  if (xQueueSend(isKuyrugu, &is, 0) != pdTRUE) Serial.println("UYARI: Blynk kuyrugu dolu, mesaj bildirilemedi");
}

void bulutGeliyor() { geliyorIstek = true; }

#else
void bulutHazirla() {}
void bulutDongu() {}
bool bulutBagli() { return false; }
void bulutMesaj(int, const char*, const char*) {}
void bulutGeliyor() {}
#endif
