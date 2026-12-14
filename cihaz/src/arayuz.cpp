// Hasta arayüzü (OLED 128x64): ana menü, hazır cümleler, harfle yazma (kelime tamamlamalı), acil çağrı,
// duraklatma ve yönergeli oturum (kalibrasyon / eğitim verisi toplama).
//
// Hasta yalnızca üç hareket kullanır:
//   SOLA BAK  → imleç bir önceki öğeye     SAĞA BAK → imleç bir sonraki öğeye     ÇİFT KIRP → seç
// Tek göz kırpma (doğal kırpma) hiçbir şey yapmaz; onu ayırt etmek yapay zekânın işidir.
#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <Preferences.h>
#include "sistem.h"
#include "sesler.h"
#include "kelimeler.h"

#if OLED_VAR
#if OLED_SH1106
static U8G2_SH1106_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE, OLED_SCL_PIN, OLED_SDA_PIN);
#else
static U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE, OLED_SCL_PIN, OLED_SDA_PIN);
#endif
// "_te" yazı tipleri Türkçe harfleri (ç ğ ı İ ö ş ü) içerir
#define F_KUCUK u8g2_font_6x12_te
#define F_ORTA u8g2_font_helvB12_te
#define F_BUYUK u8g2_font_helvB18_te
#endif

// ================================================================ durum
enum Ekran : uint8_t { E_MENU, E_CUMLE, E_YAZI, E_HARF, E_ACIL_ONAY, E_ACIL, E_DURAKLAT, E_BILGI, E_OTURUM };
static Ekran ekran = E_MENU;
static Ekran bilgiDonus = E_MENU;
static bool cizimGerekli = true;
static unsigned long sonCizim = 0;
static uint8_t sonBitler = 0xFF;

// Ana menü
enum MenuTur : uint8_t { M_CUMLE, M_ALT, M_YAZI, M_ACIL, M_DURAKLAT };
struct MenuOge {
  const char* ad;
  MenuTur tur;
  uint8_t deger;
};
static const MenuOge MENU[] = {
    {"EVET", M_CUMLE, 0},   {"HAYIR", M_CUMLE, 1},     {"CÜMLELER", M_ALT, 0},
    {"YAZI YAZ", M_YAZI, 0}, {"ACİL ÇAĞRI", M_ACIL, 0}, {"DURAKLAT", M_DURAKLAT, 0},
};
#define MENU_SAYISI ((int)(sizeof(MENU) / sizeof(MENU[0])))
static int menuImlec = 0;

// Cümleler alt menüsü: 0 = GERİ, 1.. = CUMLELER[ALT_CUMLE_BASI + i - 1]
#define ALT_SAYISI ((int)(CUMLE_SAYISI - ALT_CUMLE_BASI) + 1)
static int cumleImlec = 1;

// Harfle yazma: önce harf grubu seçilir (1. seviye), sonra gruptaki harf (2. seviye).
// 29 harfi tek tek gezmek yerine grup kullanmak gereken bakış sayısını yaklaşık yarıya indirir.
enum { Y_ONERI, Y_G1, Y_G2, Y_G3, Y_G4, Y_G5, Y_G6, Y_BOSLUK, Y_SIL, Y_GONDER, Y_CIK, Y_SAYISI };
static const char* const HARFLER[6][5] = {{"A", "B", "C", "Ç", "D"}, {"E", "F", "G", "Ğ", "H"},
                                          {"I", "İ", "J", "K", "L"}, {"M", "N", "O", "Ö", "P"},
                                          {"R", "S", "Ş", "T", "U"}, {"Ü", "V", "Y", "Z", ""}};
static const uint8_t GRUP_BOY[6] = {5, 5, 5, 5, 5, 4};
static const char* const GRUP_AD[6] = {"A B C Ç D", "E F G Ğ H", "I İ J K L", "M N O Ö P", "R S Ş T U", "Ü V Y Z"};
static int yaziImlec = Y_G1, harfImlec = 2, seciliGrup = 0;
static String yazi, oneri;
static unsigned long yaziBas = 0;
static String ogrenilen;              // hastanın kullandığı kelimeler (en yeni başta)
static Preferences kelimeHafiza;

// Bilgi ekranı ("gönderildi", "bakıcı geliyor" ...)
static String bilgiBaslik, bilgi1, bilgi2;
static int bilgiMesaj = -1;           // iletim durumu gösterilecek mesaj
static unsigned long bilgiBitis = 0;

// Hareket geri bildirimi (ok / seçim kısa süre ters renkte yanar)
static int gbSinif = 0;
static unsigned long gbBitis = 0;

static int acilMesaj = -1;
static unsigned long acilBas = 0;
static unsigned long ilkCift = 0;     // duraklatılmışken ilk çift kırpmanın zamanı

// ================================================================ yönergeli oturum
enum Deneme : uint8_t { D_SOL, D_SAG, D_CIFT, D_TEK, D_DINLEN };
static const char D_ETIKET[] = {'L', 'R', 'C', 'T', 'D'};
static const char* const D_YAZI[] = {"SOLA BAK", "SAĞA BAK", "2 KEZ KIRP", "1 KEZ KIRP", "DİNLEN"};
static const uint8_t D_SES[] = {SES_SOLA_BAK, SES_SAGA_BAK, SES_IKI_KIRP, SES_BIR_KIRP, SES_DINLEN};
// Deneme akışı: ARA ("ORTAYA BAK") → HAZIR ("HAZIR OL", yön gizli) → EYLEM (yön ekranda belirir ve hoparlörden
// söylenir; ölçülen kısım). Yön hazırlıkta gösterilmez/söylenmez: 2026-12-02 kalibrasyonunda yazıyı görür görmez
// bakıldı, cihaz eylem süresinde yalnızca gözün geri dönüşünü gördü ve sağa bakışları sola bakış sandı.
// Eylem süresi 3 sn: konuşma (~0,9 sn) + tepki + geri dönüş sığsın. Hoparlör beslemeye parazit bindirebilir;
// kalibrasyon en büyük sapmanın yarısını aşan ilk sapmayı aldığı için küçük parazitten etkilenmez.
enum Faz : uint8_t { F_GIRIS, F_HAZIR, F_EYLEM, F_ARA };
// Süreler örnek sayısıdır (100 örnek = 1 sn). sunucu/yz/sentetik.py'deki karşılıkları da aynı olmalı.
#define GIRIS_ORNEK 400
#define HAZIR_ORNEK 120
#define EYLEM_ORNEK 300
#define ARA_ORNEK 80
#define DINLEN_KAL 600
#define DINLEN_VERI 800
#define EYLEM_EN_COK 800

struct Oturum {
  bool aktif;
  uint8_t tur;          // 0 kalibrasyon, 1 veri
  int id;
  uint8_t plan[64];
  int planSay, sira;
  uint8_t faz;
  int kalan;            // fazın kalan örnek sayısı
  float onceki[50];     // hazırlık fazının son 0.5 sn'si (taban için)
  int oncekiYaz, oncekiSay;
  float taban;
  int eylemSay;
  float solT[16], sagT[16], kirpT[32], gurT[8];
  int nSol, nSag, nKirp, nGur;
};
static Oturum ot;
static float otEylem[EYLEM_EN_COK], otTmp[EYLEM_EN_COK];

// ================================================================ UTF-8 yardımcıları
static void sonKarakteriSil(String& s) {
  int i = (int)s.length() - 1;
  while (i > 0 && ((uint8_t)s[i] & 0xC0) == 0x80) i--;   // devam baytlarını atla
  if (i >= 0) s.remove(i);
}

static void ilkKarakteriSil(String& s) {
  unsigned i = 1;
  while (i < s.length() && ((uint8_t)s[i] & 0xC0) == 0x80) i++;
  s.remove(0, i);
}

static int karakterSay(const String& s) {
  int n = 0;
  for (unsigned i = 0; i < s.length(); i++)
    if (((uint8_t)s[i] & 0xC0) != 0x80) n++;
  return n;
}

// ================================================================ kelime tamamlama
static void oneriGuncelle() {
  oneri = "";
  String k = yazi.substring(yazi.lastIndexOf(' ') + 1);    // yazılmakta olan kelime
  if (k.isEmpty()) return;
  // 1) Önce hastanın daha önce kullandığı kelimeler (kişiye uyarlama)
  int bas = 0;
  while (bas < (int)ogrenilen.length()) {
    int son = ogrenilen.indexOf(' ', bas);
    if (son < 0) son = ogrenilen.length();
    if (son - bas > (int)k.length() && ogrenilen.substring(bas, son).startsWith(k)) {
      oneri = ogrenilen.substring(bas, son);
      return;
    }
    bas = son + 1;
  }
  // 2) Sonra sözlük (sık kullanılandan seyreğe)
  for (size_t i = 0; i < KELIME_SAYISI; i++)
    if (strlen(KELIMELER[i]) > k.length() && strncmp(KELIMELER[i], k.c_str(), k.length()) == 0) {
      oneri = KELIMELER[i];
      return;
    }
}

static void kelimeOgren(const String& k) {
  if (karakterSay(k) < 2) return;
  String s = " " + ogrenilen + " ";
  s.replace(" " + k + " ", " ");         // varsa eski yerinden çıkar
  s.trim();
  ogrenilen = s.length() ? k + " " + s : k;
  while (ogrenilen.length() > 600) {      // en eskileri unut
    int i = ogrenilen.lastIndexOf(' ');
    if (i < 0) break;
    ogrenilen.remove(i);
  }
}

static void kelimeleriOgren(const String& m) {
  int bas = 0;
  while (bas < (int)m.length()) {
    int son = m.indexOf(' ', bas);
    if (son < 0) son = m.length();
    kelimeOgren(m.substring(bas, son));
    bas = son + 1;
  }
  kelimeHafiza.putString("ogren", ogrenilen);
}

// ================================================================ çizim
#if OLED_VAR
static void ortala(const char* s, int y) { oled.drawUTF8((128 - oled.getUTF8Width(s)) / 2, y, s); }

static void baslikCiz(const char* s) {
  oled.setFont(F_KUCUK);
  oled.drawUTF8(0, 9, s);
  // sağ üstte durum: E! elektrot yok, M sessiz, S sunucu (panel), B Blynk (telefon), W sadece Wi-Fi
  char d[16] = "";
  if (!elektrotTamam()) strcat(d, "E! ");
  if (sessizMi()) strcat(d, "M ");
  if (sunucuBagli()) strcat(d, "S");
  if (bulutBagli()) strcat(d, "B");
  if (!sunucuBagli() && !bulutBagli()) strcat(d, wifiBagli() ? "W" : "-");
  int w = oled.getUTF8Width(d);
  oled.setDrawColor(0);
  oled.drawBox(125 - w, 0, w + 3, 11);
  oled.setDrawColor(1);
  oled.drawUTF8(128 - w, 9, d);
  oled.drawHLine(0, 11, 128);
}

// Metni [y0, y1] aralığına sığan en büyük yazı tipiyle ortala; sığmazsa iki satıra böl
static void sigdir(const char* s, int y0, int y1, int genislik) {
  const uint8_t* fontlar[3] = {F_BUYUK, F_ORTA, F_KUCUK};
  for (int f = 0; f < 3; f++) {
    oled.setFont(fontlar[f]);
    int a = oled.getAscent();
    if (oled.getUTF8Width(s) <= genislik && a <= y1 - y0) {
      ortala(s, (y0 + y1 + a) / 2);
      return;
    }
  }
  int n = strlen(s), orta = n / 2, bol = -1;
  for (int d = 0; d < n && bol < 0; d++) {
    if (orta - d > 0 && s[orta - d] == ' ') bol = orta - d;
    else if (orta + d < n && s[orta + d] == ' ') bol = orta + d;
  }
  if (bol > 0) {
    String a1 = String(s).substring(0, bol), a2 = String(s).substring(bol + 1);
    for (int f = 1; f < 3; f++) {
      oled.setFont(fontlar[f]);
      int a = oled.getAscent();
      if (oled.getUTF8Width(a1.c_str()) <= genislik && oled.getUTF8Width(a2.c_str()) <= genislik &&
          2 * a + 4 <= y1 - y0 + 2) {
        int y = (y0 + y1) / 2;
        ortala(a1.c_str(), y - 2);
        ortala(a2.c_str(), y + a + 2);
        return;
      }
    }
  }
  oled.setFont(F_KUCUK);
  ortala(s, (y0 + y1 + oled.getAscent()) / 2);
}

static void kisalt(char* hedef, const char* s, int enFazla) {
  strlcpy(hedef, s, 48);
  String t = hedef;
  while (t.length() && oled.getUTF8Width(t.c_str()) > enFazla) sonKarakteriSil(t);
  strlcpy(hedef, t.c_str(), 48);
}

static void okCiz(bool sag, int y, bool dolu) {
  int x = sag ? 127 : 0, d = sag ? -1 : 1;
  if (dolu) {
    oled.drawTriangle(x, y, x + d * 8, y - 8, x + d * 8, y + 8);
  } else {
    oled.drawLine(x, y, x + d * 7, y - 7);
    oled.drawLine(x, y, x + d * 7, y + 7);
    oled.drawLine(x + d * 7, y - 7, x + d * 7, y + 7);
  }
}

static const char* altUyari() {
  if (!elektrotTamam()) return "Elektrot teması yok!";
  if (!kal.gecerli) return "Kalibrasyon: Buton 1";
  return nullptr;
}

// Döner menü: ortada seçili öğe büyük, altta komşular
static void carousel(const char* baslik, const char* secili, const char* sol, const char* sag, int y0, int y1) {
  baslikCiz(baslik);
  int oy = (y0 + y1) / 2;
  okCiz(false, oy, gbSinif == SINIF_SOL);
  okCiz(true, oy, gbSinif == SINIF_SAG);
  sigdir(secili, y0, y1, 104);
  if (gbSinif == SINIF_CIFT) {            // seçildi: ters renkte yanar
    oled.setDrawColor(2);
    oled.drawBox(10, y0, 108, y1 - y0 + 1);
    oled.setDrawColor(1);
  }
  oled.setFont(F_KUCUK);
  const char* u = altUyari();
  if (u) {
    ortala(u, 63);
    return;
  }
  char a[48], b[48];
  kisalt(a, sol, 58);
  kisalt(b, sag, 58);
  oled.drawUTF8(0, 63, a);
  oled.drawUTF8(128 - oled.getUTF8Width(b), 63, b);
}

static void yaziSatiri() {
  oled.setFont(F_KUCUK);
  String g = yazi + "_";
  while (g.length() > 1 && oled.getUTF8Width(g.c_str()) > 127) ilkKarakteriSil(g);
  oled.drawUTF8(0, 23, g.c_str());
  oled.drawHLine(0, 26, 128);
}

static const char* cumleAd(int i) { return i == 0 ? "GERİ" : CUMLELER[ALT_CUMLE_BASI + i - 1].ekran; }
#endif

static const char* yaziAd(int i) {
  switch (i) {
    case Y_ONERI: return oneri.c_str();
    case Y_BOSLUK: return "BOŞLUK";
    case Y_SIL: return "SİL";
    case Y_GONDER: return "GÖNDER";
    case Y_CIK: return "ÇIK";
    default: return GRUP_AD[i - Y_G1];
  }
}

static int yaziKomsu(int i, int yon) {   // öneri yoksa öneri öğesi atlanır
  do {
    i = (i + yon + Y_SAYISI) % Y_SAYISI;
  } while (i == Y_ONERI && oneri.isEmpty());
  return i;
}

#if OLED_VAR
static void oturumCiz() {
  char b[32];
  snprintf(b, sizeof b, "%s %d/%d", ot.tur == 0 ? "KALİBRASYON" : "VERİ", ot.sira < 0 ? 0 : ot.sira + 1, ot.planSay);
  baslikCiz(b);
  oled.setFont(F_KUCUK);
  if (ot.faz == F_GIRIS) {
    oled.setFont(F_ORTA);
    ortala("Hazırlanın", 32);
    oled.setFont(F_KUCUK);
    ortala("Ekrana bak,", 48);
    ortala("yazı çıkınca yap", 61);
    return;
  }
  if (ot.faz == F_ARA || ot.faz == F_HAZIR) {   // yön henüz yok: göz ortada, taban ölçülüyor
    oled.setFont(F_ORTA);
    ortala(ot.faz == F_ARA ? "ORTAYA BAK" : "HAZIR OL", 34);
    oled.drawDisc(64, 48, 3);
    oled.setFont(F_KUCUK);
    if (!elektrotTamam()) ortala("ELEKTROT TEMASI YOK!", 63);
    return;
  }
  // Eylem: yön şimdi belirir, ekran ters döner (göz ucuyla da fark edilsin)
  uint8_t d = ot.plan[ot.sira];
  oled.drawBox(0, 13, 128, 40);
  oled.setDrawColor(0);
  if (d == D_SOL) oled.drawTriangle(3, 33, 17, 22, 17, 44);
  if (d == D_SAG) oled.drawTriangle(124, 33, 110, 22, 110, 44);
  sigdir(D_YAZI[d], 14, 52, d <= D_SAG ? 88 : 120);
  oled.setDrawColor(1);
  oled.setFont(F_KUCUK);
  const char* alt;
  if (!elektrotTamam()) alt = "ELEKTROT TEMASI YOK!";
  else if (d <= D_SAG) alt = "bak ve hemen dön";
  else if (d == D_CIFT) alt = "hızlıca: kırp-kırp";   // "bir... iki" yazınca 0,8-1,2 sn arayla yapıldı (en çok 0,7)
  else if (d == D_DINLEN) alt = "göz açık, ekrana bak";
  else alt = "bir kez";
  ortala(alt, 63);
}

static void ciz() {
  oled.clearBuffer();
  switch (ekran) {
    case E_MENU:
      carousel("ANA MENÜ", MENU[menuImlec].ad, MENU[(menuImlec + MENU_SAYISI - 1) % MENU_SAYISI].ad,
               MENU[(menuImlec + 1) % MENU_SAYISI].ad, 14, 50);
      break;
    case E_CUMLE:
      carousel("CÜMLELER", cumleAd(cumleImlec), cumleAd((cumleImlec + ALT_SAYISI - 1) % ALT_SAYISI),
               cumleAd((cumleImlec + 1) % ALT_SAYISI), 14, 50);
      break;
    case E_YAZI: {
      yaziSatiri();
      String s = yaziImlec == Y_ONERI ? String("» ") + oneri : String(yaziAd(yaziImlec));
      carousel(yaziImlec == Y_ONERI ? "YAZI: öneri" : "YAZI", s.c_str(), yaziAd(yaziKomsu(yaziImlec, -1)),
               yaziAd(yaziKomsu(yaziImlec, 1)), 28, 51);
      break;
    }
    case E_HARF: {
      baslikCiz("HARF SEÇ");
      yaziSatiri();
      int boy = GRUP_BOY[seciliGrup], gen[6], top = 0;
      // Harfler büyük yazı tipiyle sığmazsa (ör. "M N O Ö P") orta boy kullanılır
      const uint8_t* hf = F_BUYUK;
      for (int deneme = 0; deneme < 2; deneme++) {
        top = 0;
        for (int i = 0; i <= boy; i++) {
          oled.setFont(i < boy ? hf : F_KUCUK);
          gen[i] = oled.getUTF8Width(i < boy ? HARFLER[seciliGrup][i] : "GERİ") + 6;
          top += gen[i];
        }
        if (top <= 126) break;
        hf = F_ORTA;
      }
      int x = (128 - top) / 2;
      for (int i = 0; i <= boy; i++) {
        bool sec = i == harfImlec;
        if (sec) {
          oled.drawBox(x, 29, gen[i], 23);
          oled.setDrawColor(0);
        }
        oled.setFont(i < boy ? hf : F_KUCUK);
        oled.drawUTF8(x + 3, i < boy ? 48 : 44, i < boy ? HARFLER[seciliGrup][i] : "GERİ");
        oled.setDrawColor(1);
        if (sec && gbSinif == SINIF_CIFT) oled.drawFrame(x - 1, 27, gen[i] + 2, 27);
        x += gen[i];
      }
      oled.setFont(F_KUCUK);
      ortala("< > gez   2 kırp: seç", 63);
      break;
    }
    case E_ACIL_ONAY:
      baslikCiz("ACİL ÇAĞRI");
      oled.setFont(F_ORTA);
      ortala("Gönderilsin mi?", 32);
      oled.setFont(F_KUCUK);
      ortala("Çift kırp: EVET", 48);
      ortala("Sağa/sola bak: HAYIR", 61);
      break;
    case E_ACIL: {
      bool yan = (millis() / 500) % 2;
      if (yan) {
        oled.drawBox(0, 0, 128, 38);
        oled.setDrawColor(0);
      }
      sigdir("ACİL ÇAĞRI", 2, 34, 124);
      oled.setDrawColor(1);
      oled.setFont(F_KUCUK);
      int d = mesajDurumu(acilMesaj);
      ortala(d == 1 ? "İletildi, bekleniyor" : d < 0 ? "İLETİLEMEDİ!" : "Gönderiliyor...", 50);
      ortala("Çift kırp: iptal", 62);
      break;
    }
    case E_DURAKLAT:
      baslikCiz("DURAKLATILDI");
      oled.setFont(F_ORTA);
      ortala("Duraklatıldı", 34);
      oled.setFont(F_KUCUK);
      ortala(ilkCift ? "Bir daha çift kırp" : "Devam: 2x çift kırp", 50);
      ortala("ya da Buton 2", 62);
      break;
    case E_BILGI: {
      baslikCiz(bilgiBaslik.c_str());
      sigdir(bilgi1.c_str(), 14, 46, 124);
      oled.setFont(F_KUCUK);
      String s2 = bilgi2;
      if (bilgiMesaj >= 0) {
        int d = mesajDurumu(bilgiMesaj);
        s2 = d == 1 ? "Bakıcıya iletildi" : d < 0 ? "İletilemedi!"
           : (sunucuBagli() || bulutBagli()) ? "Gönderiliyor..." : "Bağlantı bekleniyor";
        if (d == 1) {                     // tik işareti
          int x = (128 - oled.getUTF8Width(s2.c_str())) / 2 - 10;
          oled.drawLine(x, 57, x + 3, 60);
          oled.drawLine(x + 3, 60, x + 8, 53);
        }
      }
      ortala(s2.c_str(), 61);
      break;
    }
    case E_OTURUM:
      oturumCiz();
      break;
  }
  oled.sendBuffer();
}
#endif

// ================================================================ ekran geçişleri
static void bilgiGoster(const char* baslik, const String& s1, const String& s2, int mesajId, Ekran donus,
                        unsigned long sure = BILGI_SURESI_MS) {
  bilgiBaslik = baslik;
  bilgi1 = s1;
  bilgi2 = s2;
  bilgiMesaj = mesajId;
  bilgiDonus = donus;
  bilgiBitis = millis() + sure;
  ekran = E_BILGI;
  cizimGerekli = true;
  Serial.printf("[%s] %s %s\n", baslik, s1.c_str(), s2.c_str());
}

void arayuzBilgi(const char* baslik, const String& satir1, const String& satir2) {
  bilgiGoster(baslik, satir1, satir2, -1, E_MENU, 4000);
}

static void cumleSec(int i) {
  const Cumle& c = CUMLELER[i];
  sesCal(c.ses);
  int id = mesajGonder(i == 0 ? "evet" : i == 1 ? "hayir" : "cumle", c.metin);
  bilgiGoster(c.ekran, c.metin, "", id, ekran);
}

static void yaziGonder() {
  String m = yazi;
  m.trim();
  if (m.isEmpty()) {
    bip(BIP_HATA);
    return;
  }
  int id = mesajGonder("yazi", m, millis() - yaziBas, karakterSay(m));
  kelimeleriOgren(m);
  yazi = "";
  oneri = "";
  yaziImlec = Y_G1;
  bilgiGoster("GÖNDERİLDİ", m, "", id, E_MENU);
}

static void yaziSec() {
  switch (yaziImlec) {
    case Y_ONERI: {                       // yazılan kelimeyi öneriyle tamamla
      int sp = yazi.lastIndexOf(' ');
      yazi = yazi.substring(0, sp + 1) + oneri + " ";
      break;
    }
    case Y_BOSLUK:
      if (yazi.length() && !yazi.endsWith(" ")) yazi += ' ';
      break;
    case Y_SIL:
      sonKarakteriSil(yazi);
      break;
    case Y_GONDER:
      yaziGonder();
      return;
    case Y_CIK:
      ekran = E_MENU;
      return;
    default:
      seciliGrup = yaziImlec - Y_G1;
      harfImlec = GRUP_BOY[seciliGrup] / 2;  // ortadaki harften başla: her harf en çok 2-3 bakış uzakta
      ekran = E_HARF;
      return;
  }
  oneriGuncelle();
  if (yaziImlec == Y_ONERI && oneri.isEmpty()) yaziImlec = Y_G1;
}

static void harfSec() {
  int boy = GRUP_BOY[seciliGrup];
  if (harfImlec < boy) {
    if (yazi.isEmpty()) yaziBas = millis();  // yazma hızı ölçümü (karakter/dk) için
    if (yazi.length() < 120) yazi += HARFLER[seciliGrup][harfImlec];
    oneriGuncelle();
  }
  ekran = E_YAZI;                            // imleç aynı grupta kalır
}

static void menuSec() {
  const MenuOge& m = MENU[menuImlec];
  switch (m.tur) {
    case M_CUMLE: cumleSec(m.deger); break;
    case M_ALT: ekran = E_CUMLE; cumleImlec = 1; break;
    case M_YAZI:
      ekran = E_YAZI;
      oneriGuncelle();
      if (yaziImlec == Y_ONERI && oneri.isEmpty()) yaziImlec = Y_G1;
      break;
    case M_ACIL: ekran = E_ACIL_ONAY; break;
    case M_DURAKLAT: arayuzDuraklat(true); break;
  }
}

static void acilGonder() {
  acilMesaj = mesajGonder("acil", "ACİL ÇAĞRI: Hasta acil yardım istiyor");
  acilBas = millis();
  sesCal(SES_ACIL);
  bip(BIP_ALARM);
  ekran = E_ACIL;
}

// ================================================================ dışarıya açık işlevler
void arayuzBaslat() {
  kelimeHafiza.begin("alskel", false);
  ogrenilen = kelimeHafiza.getString("ogren", "");
#if OLED_VAR
  Wire.begin(OLED_SDA_PIN, OLED_SCL_PIN);
  bool bulundu = false;
  for (uint8_t adres : {0x3C, 0x3D}) {
    Wire.beginTransmission(adres);
    if (Wire.endTransmission() == 0) {
      bulundu = true;
      if (adres == 0x3D) oled.setI2CAddress(0x3D * 2);   // U8g2 adresi 8 bit ister
      Serial.printf("OLED bulundu, I2C adresi 0x%02X\n", adres);
      break;
    }
  }
  if (!bulundu) Serial.println("UYARI: OLED bulunamadi (SDA=21, SCL=22, 3.3V kontrol et)");
  oled.begin();
  oled.setBusClock(400000);
  oled.clearBuffer();
  oled.setFont(F_ORTA);
  ortala("ALS İLETİŞİM", 28);
  oled.setFont(F_KUCUK);
  ortala("Açılıyor...", 48);
  oled.sendBuffer();
#endif
  ekran = E_MENU;
  cizimGerekli = true;
}

void arayuzHareket(int s, float guven) {
  (void)guven;
  if (ot.aktif || ekran == E_BILGI) return;  // oturumda ve bilgi ekranında hareketler yok sayılır
  bool duraklatildi = ekran == E_DURAKLAT;
  if (!duraklatildi) {
    gbSinif = s;
    gbBitis = millis() + 300;
    bip(s == SINIF_CIFT ? BIP_SECIM : BIP_TIK);
  }
  switch (ekran) {
    case E_MENU:
      if (s == SINIF_SOL) menuImlec = (menuImlec + MENU_SAYISI - 1) % MENU_SAYISI;
      else if (s == SINIF_SAG) menuImlec = (menuImlec + 1) % MENU_SAYISI;
      else menuSec();
      break;
    case E_CUMLE:
      if (s == SINIF_SOL) cumleImlec = (cumleImlec + ALT_SAYISI - 1) % ALT_SAYISI;
      else if (s == SINIF_SAG) cumleImlec = (cumleImlec + 1) % ALT_SAYISI;
      else if (cumleImlec == 0) ekran = E_MENU;
      else cumleSec(ALT_CUMLE_BASI + cumleImlec - 1);
      break;
    case E_YAZI:
      if (s == SINIF_SOL) yaziImlec = yaziKomsu(yaziImlec, -1);
      else if (s == SINIF_SAG) yaziImlec = yaziKomsu(yaziImlec, 1);
      else yaziSec();
      break;
    case E_HARF: {
      int n = GRUP_BOY[seciliGrup] + 1;      // harfler + GERİ
      if (s == SINIF_SOL) harfImlec = (harfImlec + n - 1) % n;
      else if (s == SINIF_SAG) harfImlec = (harfImlec + 1) % n;
      else harfSec();
      break;
    }
    case E_ACIL_ONAY:
      if (s == SINIF_CIFT) acilGonder();
      else bilgiGoster("ACİL ÇAĞRI", "Vazgeçildi", "", -1, E_MENU, 1500);
      break;
    case E_ACIL:
      if (s == SINIF_CIFT) {               // yanlışlıkla gönderildiyse hasta iptal edebilir
        alarmSustur();
        mesajGonder("acil_iptal", "Acil çağrı hasta tarafından iptal edildi");
        bilgiGoster("ACİL ÇAĞRI", "İptal edildi", "", -1, E_MENU, 2000);
      }
      break;
    case E_DURAKLAT:
      if (s == SINIF_CIFT) {               // 5 sn içinde iki kez çift kırpma = devam
        if (ilkCift && millis() - ilkCift < CIFT_UYANMA_MS) {
          ilkCift = 0;
          arayuzDuraklat(false);
        } else {
          ilkCift = millis();
          bip(BIP_TIK);
        }
      }
      break;
    default:
      break;
  }
  cizimGerekli = true;
}

void arayuzBakiciGeliyor(const char* kim) {
  if (ot.aktif) {
    bip(BIP_GELIYOR);
    return;
  }
  sesCal(SES_GELIYOR);
  bip(BIP_GELIYOR);
  String s = (kim && kim[0]) ? String(kim) + " geliyor" : String("Bakıcınız geliyor");
  Ekran donus = (ekran == E_ACIL || ekran == E_ACIL_ONAY || ekran == E_BILGI) ? E_MENU : ekran;
  if (ekran == E_BILGI && bilgiDonus == E_DURAKLAT) donus = E_DURAKLAT;
  bilgiGoster("BAKICI GELİYOR", s, "", -1, donus, 6000);
}

void arayuzDuraklat(bool d) {
  if (ot.aktif) return;
  if (d && ekran != E_DURAKLAT) {
    ekran = E_DURAKLAT;
    ilkCift = 0;
    sesCal(SES_DURAKLAT);
    Serial.println("Duraklatildi (devam: 2 kez cift kirp ya da Buton 2)");
  } else if (!d && arayuzDuraklatildi()) {
    ekran = E_MENU;
    sesCal(SES_DEVAM);
    bip(BIP_BITTI);
    Serial.println("Devam ediliyor");
  }
  cizimGerekli = true;
}

bool arayuzDuraklatildi() { return ekran == E_DURAKLAT || (ekran == E_BILGI && bilgiDonus == E_DURAKLAT); }

void arayuzAnaMenu() {
  alarmSustur();                             // bakıcı (buton/panel) ana menüye aldıysa yanındadır
  if (ot.aktif) oturumIptal();
  ekran = E_MENU;
  cizimGerekli = true;
}

const char* arayuzModu() {
  switch (ekran) {
    case E_MENU: return "menu";
    case E_CUMLE: return "cumle";
    case E_YAZI:
    case E_HARF: return "yazi";
    case E_ACIL_ONAY:
    case E_ACIL: return "acil";
    case E_DURAKLAT: return "duraklat";
    case E_OTURUM: return "oturum";
    default: return bilgiDonus == E_DURAKLAT ? "duraklat" : "bilgi";
  }
}

static void jsonTemiz(char* h, const char* s, size_t boy) {   // tırnak / ters bölü JSON'u bozmasın
  size_t j = 0;
  for (size_t i = 0; s[i] && j + 1 < boy; i++) h[j++] = (s[i] == '"' || s[i] == '\\') ? '\'' : s[i];
  h[j] = '\0';
}

void arayuzOzet(char* buf, size_t boy) {
  const char *baslik = "", *secili = "", *sol = "", *sag = "";
  String tmp;
  switch (ekran) {
    case E_MENU:
      baslik = "ANA MENÜ";
      secili = MENU[menuImlec].ad;
      sol = MENU[(menuImlec + MENU_SAYISI - 1) % MENU_SAYISI].ad;
      sag = MENU[(menuImlec + 1) % MENU_SAYISI].ad;
      break;
    case E_CUMLE:
      baslik = "CÜMLELER";
      secili = cumleImlec == 0 ? "GERİ" : CUMLELER[ALT_CUMLE_BASI + cumleImlec - 1].ekran;
      break;
    case E_YAZI:
      baslik = "YAZI";
      secili = yaziAd(yaziImlec);
      sol = yaziAd(yaziKomsu(yaziImlec, -1));
      sag = yaziAd(yaziKomsu(yaziImlec, 1));
      break;
    case E_HARF:
      baslik = "HARF SEÇ";
      secili = harfImlec < GRUP_BOY[seciliGrup] ? HARFLER[seciliGrup][harfImlec] : "GERİ";
      sol = GRUP_AD[seciliGrup];
      break;
    case E_ACIL_ONAY: baslik = "ACİL ÇAĞRI"; secili = "Gönderilsin mi?"; break;
    case E_ACIL: baslik = "ACİL ÇAĞRI"; secili = "Bakıcı bekleniyor"; break;
    case E_DURAKLAT: baslik = "DURAKLATILDI"; secili = "Devam: 2x çift kırp"; break;
    case E_BILGI: baslik = bilgiBaslik.c_str(); secili = bilgi1.c_str(); break;
    case E_OTURUM:
      baslik = ot.tur == 0 ? "KALİBRASYON" : "VERİ TOPLAMA";
      secili = ot.faz == F_GIRIS ? "Hazırlanın" : ot.faz == F_ARA ? "ORTAYA BAK" : ot.faz == F_HAZIR ? "HAZIR OL"
                                                                                                     : D_YAZI[ot.plan[ot.sira]];
      break;
  }
  String y = yazi.length() > 60 ? yazi.substring(yazi.length() - 60) : yazi;
  while (y.length() && ((uint8_t)y[0] & 0xC0) == 0x80) y.remove(0, 1);
  char a[48], b[96], c[48], d[48], e[72], f[48];
  jsonTemiz(a, baslik, sizeof a);
  jsonTemiz(b, secili, sizeof b);
  jsonTemiz(c, sol, sizeof c);
  jsonTemiz(d, sag, sizeof d);
  jsonTemiz(e, y.c_str(), sizeof e);
  jsonTemiz(f, oneri.c_str(), sizeof f);
  char o[96] = "null";
  if (ot.aktif)
    snprintf(o, sizeof o, "{\"tur\":\"%s\",\"sira\":%d,\"toplam\":%d,\"faz\":%d}", ot.tur == 0 ? "kalibrasyon" : "veri",
             ot.sira + 1, ot.planSay, ot.faz);
  snprintf(buf, boy,
           "{\"ekran\":\"%s\",\"baslik\":\"%s\",\"secili\":\"%s\",\"sol\":\"%s\",\"sag\":\"%s\",\"yazi\":\"%s\","
           "\"oneri\":\"%s\",\"hareket\":%d,\"oturum\":%s}",
           arayuzModu(), a, b, c, d, e, f, gbSinif, o);
}

void arayuzDongu() {
  unsigned long t = millis();
  if (ekran == E_BILGI && (long)(t - bilgiBitis) >= 0) {
    ekran = bilgiDonus;
    bilgiMesaj = -1;
    cizimGerekli = true;
  }
  if (gbSinif && (long)(t - gbBitis) >= 0) {
    gbSinif = 0;
    cizimGerekli = true;
  }
  if (ekran == E_DURAKLAT && ilkCift && t - ilkCift > CIFT_UYANMA_MS) {
    ilkCift = 0;
    cizimGerekli = true;
  }
  if (alarmCaliyor() && t - acilBas > 120000) alarmSustur();   // alarm 2 dk sonra susar (ekran değişmiş olsa da)
  uint8_t bit = (wifiBagli() ? 1 : 0) | (sunucuBagli() ? 2 : 0) | (elektrotTamam() ? 4 : 0) | (sessizMi() ? 8 : 0) |
                (kal.gecerli ? 16 : 0) | (bulutBagli() ? 32 : 0);
  if (bit != sonBitler) {
    sonBitler = bit;
    cizimGerekli = true;
  }
  if ((ekran == E_ACIL || ekran == E_BILGI) && t - sonCizim > 500) cizimGerekli = true;
#if OLED_VAR
  if (cizimGerekli && t - sonCizim >= 40) {
    ciz();
    cizimGerekli = false;
    sonCizim = t;
  }
#else
  cizimGerekli = false;
#endif
}

// ================================================================ yönergeli oturum
int oturumNo() { return ot.aktif ? ot.id : 0; }
bool oturumAktif() { return ot.aktif; }
char oturumEtiket() { return (ot.aktif && ot.faz == F_EYLEM) ? D_ETIKET[ot.plan[ot.sira]] : '-'; }

static void planOlustur(int tur, int tekrar) {
  uint8_t g[64];
  int m = 0;
  if (tur == 0) tekrar = 4;
  if (tekrar < 2) tekrar = 2;
  if (tekrar > 15) tekrar = 15;
  for (int i = 0; i < tekrar; i++) {
    g[m++] = D_SOL;
    g[m++] = D_SAG;
    g[m++] = D_CIFT;
  }
  if (tur == 1) {
    for (int i = 0; i < tekrar / 2; i++) g[m++] = D_TEK;      // tek kırpma: "dinlenme" sınıfının zor örneği
    for (int i = 0; i < (tekrar >= 5 ? tekrar / 5 : 1); i++) g[m++] = D_DINLEN;
  }
  for (int i = m - 1; i > 0; i--) {     // karıştır (Fisher-Yates)
    int j = esp_random() % (i + 1);
    uint8_t t = g[i];
    g[i] = g[j];
    g[j] = t;
  }
  ot.planSay = 0;
  ot.plan[ot.planSay++] = D_DINLEN;     // önce dinlenme: gürültü ölçülür
  for (int i = 0; i < m && ot.planSay < 64; i++) ot.plan[ot.planSay++] = g[i];
}

void oturumBaslat(int tur, int tekrar) {
  if (ot.aktif) oturumIptal();
  memset(&ot, 0, sizeof ot);
  ot.aktif = true;
  ot.tur = tur;
  ot.id = 100000 + esp_random() % 900000;
  planOlustur(tur, tekrar);
  ot.sira = -1;
  ot.faz = F_GIRIS;
  ot.kalan = GIRIS_ORNEK;
  alarmSustur();
  hamAkisZorla(true);
  char buf[128];
  snprintf(buf, sizeof buf, "{\"durum\":\"basladi\",\"id\":%d,\"tur\":\"%s\",\"deneme\":%d}", ot.id,
           tur == 0 ? "kalibrasyon" : "veri", ot.planSay);
  yayinla("oturum", buf);
  sesCal(tur == 0 ? SES_KAL_BASLA : SES_VERI_BASLA);
  ekran = E_OTURUM;
  cizimGerekli = true;
  Serial.printf("%s basladi (%d deneme)\n", tur == 0 ? "Kalibrasyon" : "Veri toplama", ot.planSay);
}

void oturumIptal() {
  if (!ot.aktif) return;
  ot.aktif = false;
  hamAkisZorla(false);
  char buf[64];
  snprintf(buf, sizeof buf, "{\"durum\":\"iptal\",\"id\":%d}", ot.id);
  yayinla("oturum", buf);
  bilgiGoster("OTURUM", "İptal edildi", "", -1, E_MENU, 2000);
}

static int eylemUzunlugu() {
  if (ot.plan[ot.sira] == D_DINLEN) return ot.tur == 0 ? DINLEN_KAL : DINLEN_VERI;
  return EYLEM_ORNEK;
}

static void oturumBitir() {
  float gur = ot.nGur ? eogOrtanca(ot.gurT, ot.nGur) : kal.gurultu;
  Kalibrasyon yeni = kal;
  char hata[48] = "";
  int ok = kalibrasyonHesapla(ot.solT, ot.nSol, ot.sagT, ot.nSag, ot.kirpT, ot.nKirp, gur, &yeni, hata, sizeof hata);
  ot.aktif = false;
  hamAkisZorla(false);
  if (ok) kalibrasyonUygula(yeni);
  char buf[320];
  snprintf(buf, sizeof buf,
           "{\"durum\":\"bitti\",\"id\":%d,\"tur\":\"%s\",\"basari\":%s,\"hata\":\"%s\",\"kal\":{\"sakkad\":%.1f,"
           "\"kirpma\":%.1f,\"gurultu\":%.2f,\"isaret\":%.0f,\"yon\":%.0f}}",
           ot.id, ot.tur == 0 ? "kalibrasyon" : "veri", ok ? "true" : "false", hata, yeni.sakkad, yeni.kirpma,
           yeni.gurultu, yeni.isaret, yeni.kirpmaYonu);
  yayinla("oturum", buf);
  char s[40];
  snprintf(s, sizeof s, "Bakış %.0f Kırp %.0f", yeni.sakkad, yeni.kirpma);
  if (ok) {
    bip(BIP_BITTI);
    sesCal(ot.tur == 0 ? SES_KAL_TAMAM : SES_VERI_TAMAM);
    bilgiGoster(ot.tur == 0 ? "KALİBRASYON" : "VERİ TOPLANDI", "Tamamlandı", s, -1, E_MENU, 5000);
  } else {
    bip(BIP_HATA);
    sesCal(SES_KAL_HATA);
    bilgiGoster(ot.tur == 0 ? "KALİBRASYON OLMADI" : "VERİ TOPLANDI", hata, "Elektrotları kontrol et", -1, E_MENU, 6000);
  }
}

// Bir deneme bitince: o denemenin "ilk sapma" tepesi (bakış/kırpma) ya da gürültüsü kaydedilir
static void denemeBitti() {
  uint8_t d = ot.plan[ot.sira];
  int yer;
  if (d == D_DINLEN) {
    if (ot.nGur < 8) ot.gurT[ot.nGur++] = eogGurbuzStd(otEylem, ot.eylemSay, otTmp);
    return;
  }
  // Bakışta sadece ilk 1.5 sn: sonrasında göz merkeze dönerken ters yönde (bazen daha büyük) bir sapma olur
  int son = (d == D_SOL || d == D_SAG) && ot.eylemSay > BAKIS_OLCUM ? BAKIS_OLCUM : ot.eylemSay;
  float p = eogIlkSapma(otEylem, 0, son, 0.5f, &yer);
  if (d == D_SOL && ot.nSol < 16) ot.solT[ot.nSol++] = p;
  if (d == D_SAG && ot.nSag < 16) ot.sagT[ot.nSag++] = p;
  if ((d == D_CIFT || d == D_TEK) && ot.nKirp < 32) ot.kirpT[ot.nKirp++] = p;
}

void oturumOrnek(float x) {
  if (!ot.aktif) return;
  switch (ot.faz) {
    case F_GIRIS:
    case F_ARA:
      if (--ot.kalan > 0) break;
      if (++ot.sira >= ot.planSay) {
        oturumBitir();
        return;
      }
      ot.faz = F_HAZIR;
      ot.kalan = HAZIR_ORNEK;
      ot.oncekiSay = 0;
      ot.oncekiYaz = 0;
      cizimGerekli = true;
      break;
    case F_HAZIR:
      ot.onceki[ot.oncekiYaz] = x;
      ot.oncekiYaz = (ot.oncekiYaz + 1) % 50;
      if (ot.oncekiSay < 50) ot.oncekiSay++;
      if (--ot.kalan > 0) break;
      {
        float t = 0;
        for (int i = 0; i < ot.oncekiSay; i++) t += ot.onceki[i];
        ot.taban = ot.oncekiSay ? t / ot.oncekiSay : x;   // göz ortadayken sinyal seviyesi
      }
      ot.faz = F_EYLEM;
      ot.kalan = eylemUzunlugu();
      ot.eylemSay = 0;
      sesCal(D_SES[ot.plan[ot.sira]]);       // "Sağa bak" vb.: yön ekranda ve hoparlörde aynı anda belirir
      bip(BIP_BASLA);                        // "şimdi" işareti (buzzer varsa)
      cizimGerekli = true;
      break;
    case F_EYLEM:
      if (ot.eylemSay < EYLEM_EN_COK) otEylem[ot.eylemSay++] = x - ot.taban;
      if (--ot.kalan > 0) break;
      denemeBitti();
      ot.faz = F_ARA;
      ot.kalan = ARA_ORNEK;
      cizimGerekli = true;
      break;
  }
}
