#pragma once
// main.cpp (donanım, ağ, sinyal) ile arayuz.cpp (ekran, menüler, yönergeli oturum) arasındaki ortak tanımlar.
#include <Arduino.h>
#include "ayarlar.h"
#include "eog_isleme.h"

// ================================================================ main.cpp sağlar
extern Kalibrasyon kal;
void kalibrasyonUygula(const Kalibrasyon& yeni);   // hafızaya kaydet + tespitçiyi sıfırla

void sesCal(uint8_t no);                            // DFPlayer: /mp3/000n.mp3 (sessizde çalmaz)
bool sesCaliyor();

enum BipDesen { BIP_TIK, BIP_SECIM, BIP_HATA, BIP_BASLA, BIP_BITTI, BIP_ALARM, BIP_GELIYOR };
void bip(BipDesen d);
void alarmSustur();
bool alarmCaliyor();

// Bakıcıya mesaj (MQTT). Sunucu onay verene kadar tekrar gönderilir. Mesaj numarasını döndürür.
int mesajGonder(const char* tur, const String& metin, uint32_t sureMs = 0, int harf = 0);
int mesajDurumu(int id);                            // 0: bekliyor, 1: iletildi, -1: iletilemedi
void yayinla(const char* konu, const char* veri, bool sakla = false);   // als/<cihaz>/<konu>

bool sunucuBagli();
bool wifiBagli();
bool elektrotTamam();
bool sessizMi();
void hamAkisZorla(bool acik);                       // yönergeli oturumda ham veri akışı hep açık
void komutEkle(const char* json);                   // loop'un işleyeceği komut ({"k":...}), sunucudan gelmiş gibi

// ================================================================ bulut.cpp sağlar (Blynk; BULUT_VAR 0 iken boş)
void bulutHazirla();                                // setup'ta, görevler başlamadan
void bulutDongu();                                  // ağ görevinde, Wi-Fi bağlıyken her turda
bool bulutBagli();
void bulutMesaj(int id, const char* tur, const char* metin);   // loop'tan: bakıcıya bildirim (iletilince "onay")
void bulutGeliyor();                                // bakıcı geliyor: Blynk'teki acil durumu kapanır

// ================================================================ arayuz.cpp sağlar
void arayuzBaslat();
void arayuzDongu();                                 // her döngüde: zamanlayıcılar + gerekirse çizim
void arayuzHareket(int sinif, float guven);         // tanınan göz hareketi (sol/sağ/çift)
void arayuzBakiciGeliyor(const char* kim);
void arayuzDuraklat(bool duraklat);
bool arayuzDuraklatildi();
void arayuzAnaMenu();
void arayuzBilgi(const char* baslik, const String& satir1, const String& satir2 = "");
void arayuzOzet(char* buf, size_t boy);             // ekranın JSON özeti (paneldeki ayna)
const char* arayuzModu();

// Yönergeli oturum: 0 = kalibrasyon (~1 dk), 1 = veri toplama (eğitim verisi, ~3 dk)
void oturumBaslat(int tur, int tekrar);
void oturumIptal();
bool oturumAktif();
void oturumOrnek(float x);                          // her örnekte (ham mV)
char oturumEtiket();                                // akıştaki etiket: L R C T D ya da -
int oturumNo();
