#pragma once
// EOG sinyal işleme: olay tespiti, pencere, öznitelikler, kural tabanlı sınıflandırıcı, kalibrasyon.
//
// Bu dosya Arduino'ya bağlı DEĞİL. Aynı kod bilgisayarda gcc ile de derlenir ve Python karşılığıyla
// (als/sunucu/yz/eog_isleme.py) örnek örnek karşılaştırılır (als/sunucu/testler/test_c_python.py).
// Bir sabiti ya da kuralı değiştirirsen Python dosyasında da AYNISINI değiştir.
//
// Sinyal akışı (100 Hz, birim mV):
//   x ──► taban çizgisi (yavaş ortalama) ──► sapma d = x - taban
//         |d| eşiği aşarsa olay başlar → 1.5 sn'lik pencere (0.3 sn öncesi + 1.2 sn sonrası) toplanır
//         pencere kalibrasyonla normalize edilir (sola bakış negatif, bakış genliği ≈ 1)
//         → sınıflandırıcı: dinlenme / sol / sağ / çift kırpma
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <stdlib.h>

// ---------------------------------------------------------------- sabitler
#define EOG_FS        100    // örnek/sn (cihazda 1 kHz ADC, 10'lu gruplar halinde 20 ms ortalama)
#define PENCERE       150    // sınıflandırılan pencere: 1.5 sn
#define ON_ORNEK      30     // pencerenin tetiklemeden önceki kısmı: 0.3 sn
#define BAKIS_OLCUM   150    // kalibrasyonda sol/sağ genliği denemenin ilk 1.5 sn'sinden ölçülür (sonra göz merkeze döner, ters sinyal karışmasın)
#define HALKA         64     // tetiklemeden önceki örnekleri tutan halka tampon (ON_ORNEK'ten büyük)
#define OZ_SAYISI     18     // Random Forest için öznitelik sayısı
#define SINIF_SAYISI  4

#define TABAN_ALFA    0.005f  // taban çizgisi ortalaması (~2 sn)
#define GURULTU_ALFA  0.01f   // gürültü ortalaması (~1 sn)
#define ISINMA_ORNEK  200     // açılışta / elektrot takılınca 2 sn: taban oturur, olay aranmaz
#define K_GURULTU     6.0f    // eşik en az 6 x gürültü
#define ESIK_ORAN     0.40f   // eşik en az 0.4 x min(bakış, kırpma genliği)
#define SAKIN_ORNEK   20      // olaydan sonra sinyal 0.2 sn sakin kalınca yeni olay aranır
#define ARA_SAKIN     8       // pencere içinde ikinci olay: önce 80 ms sakinlik, sonra yeni eşik aşımı
#define GYRO_OLCEK    100.0f  // jiroskop (°/s) bu sayıya bölünerek modele girer

enum { SINIF_DINLENME = 0, SINIF_SOL = 1, SINIF_SAG = 2, SINIF_CIFT = 3 };
static const char* const SINIF_ADI[SINIF_SAYISI] = {"dinlenme", "sol", "sag", "cift"};

// ---------------------------------------------------------------- kalibrasyon
// Kişiye uyarlama: 1 dakikalık yönergeli oturumdan çıkarılır, cihazın hafızasında (NVS) saklanır.
struct Kalibrasyon {
  float sakkad;      // tipik sola/sağa bakış genliği (mV)
  float kirpma;      // tipik göz kırpma genliği (mV)
  float gurultu;     // dinlenmede gürültü (mV, standart sapma)
  float isaret;      // +1 / -1: ham sinyal bununla çarpılınca SOLA bakış NEGATİF olur
  float kirpmaYonu;  // normalize sinyalde kırpma tepesinin yönü (+1 / -1)
  int32_t gecerli;   // 1: kalibrasyon yapıldı
};

static inline void kalibrasyonVarsayilan(Kalibrasyon* k) {
  // Elektrot yerleşimi (IN+ sağ göz dış köşesi, IN- sol kaşın üstü) ve AD8232 kazancı (x1100) için
  // kabaca beklenen değerler. Gerçek değerler kalibrasyonla bulunur.
  k->sakkad = 300.0f;
  k->kirpma = 250.0f;
  k->gurultu = 10.0f;
  k->isaret = 1.0f;
  k->kirpmaYonu = -1.0f;
  k->gecerli = 0;
}

// ---------------------------------------------------------------- yardımcılar
static inline float eogMutlak(float a) { return a < 0 ? -a : a; }

// Küçük dizinin ortancası (dizi kopyalanır, sıralama: araya sokma; n <= 64 için)
static inline float eogOrtanca(const float* v, int n) {
  if (n <= 0) return 0.0f;
  float t[64];
  if (n > 64) n = 64;
  for (int i = 0; i < n; i++) {
    float x = v[i];
    int j = i - 1;
    while (j >= 0 && t[j] > x) { t[j + 1] = t[j]; j--; }
    t[j + 1] = x;
  }
  return (n % 2) ? t[n / 2] : 0.5f * (t[n / 2 - 1] + t[n / 2]);
}

static inline int eogKarsilastir(const void* a, const void* b) {
  float x = *(const float*)a, y = *(const float*)b;
  return (x > y) - (x < y);
}

// Gürbüz gürültü tahmini: ortanca mutlak sapma x 1.4826 (kırpmalar sonucu bozmaz).
// 'tmp' en az n elemanlı çalışma alanıdır.
static inline float eogGurbuzStd(const float* v, int n, float* tmp) {
  if (n < 3) return 0.0f;
  memcpy(tmp, v, n * sizeof(float));
  qsort(tmp, n, sizeof(float), eogKarsilastir);
  float med = (n % 2) ? tmp[n / 2] : 0.5f * (tmp[n / 2 - 1] + tmp[n / 2]);
  for (int i = 0; i < n; i++) tmp[i] = eogMutlak(v[i] - med);
  qsort(tmp, n, sizeof(float), eogKarsilastir);
  float mad = (n % 2) ? tmp[n / 2] : 0.5f * (tmp[n / 2 - 1] + tmp[n / 2]);
  return 1.4826f * mad;
}

// i. örneği içeren ve v > h olan kesintisiz bölgenin uzunluğu (örnek sayısı)
static inline int eogBolgeGenisligi(const float* v, int n, int i, float h) {
  int a = i, b = i;
  while (a > 0 && v[a - 1] > h) a--;
  while (b < n - 1 && v[b + 1] > h) b++;
  return b - a + 1;
}

// [bas, son) aralığında, değeri 'esik'ten büyük ve birbirinden en az 'ayrim' örnek uzak yerel tepeler.
// Bulunan tepe sayısını döndürür; ilk 'maks' tanesinin yeri 'konum'a yazılır.
static inline int eogTepeler(const float* v, int n, int bas, int son, float esik, int ayrim, int* konum,
                             int maks) {
  int say = 0, sonTepe = -100000;
  if (bas < 1) bas = 1;
  if (son > n - 1) son = n - 1;
  for (int i = bas; i < son; i++) {
    if (v[i] > esik && v[i] > v[i - 1] && v[i] >= v[i + 1] && i - sonTepe >= ayrim) {
      if (konum && say < maks) konum[say] = i;
      say++;
      sonTepe = i;
    }
  }
  return say;
}

// [bas, son) aralığında en büyük |v|'nin 'oran' katını İLK aşan sapmanın tepesi (işaretli değer).
// Bakışta önce bakılan yöne, sonra (geri dönüşte) ters yöne sapma olur; ilk sapma yönü verir.
static inline float eogIlkSapma(const float* v, int bas, int son, float oran, int* yer) {
  float m = 0.0f;
  for (int i = bas; i < son; i++)
    if (eogMutlak(v[i]) > m) m = eogMutlak(v[i]);
  *yer = bas;
  if (m <= 0.0f) return 0.0f;
  int i = bas;
  while (i < son && eogMutlak(v[i]) < oran * m) i++;
  if (i >= son) return 0.0f;
  float s = v[i] > 0 ? 1.0f : -1.0f;
  int eniyi = i;
  while (i < son && v[i] * s > 0) {
    if (v[i] * s > v[eniyi] * s) eniyi = i;
    i++;
  }
  *yer = eniyi;
  return v[eniyi];
}

// ---------------------------------------------------------------- olay tespiti
struct Tespitci {
  float taban;            // yavaş taban çizgisi
  float gurultuOrt;       // olay dışında |sapma| ortalaması
  float halka[HALKA];     // son örnekler (tetiklemeden önceki kısım için)
  float halkaG[HALKA];
  int halkaYaz;
  long n;                 // işlenen örnek sayısı
  int isinma;             // kalan ısınma örneği
  int olayda;             // pencere dolduruluyor mu
  int dolu;               // penceredeki örnek sayısı
  int refrakter;          // olay sonrası sakinleşme bekleniyor mu
  int sakinSay;
  int tara;               // pencere az önce bitti: içinde ikinci olay var mı bakılacak
  long tetikN;            // son olayın tetiklendiği örnek numarası
  float olayTaban;        // tetikleme anındaki taban
  float ham[PENCERE];     // pencere (ham mV)
  float gyro[PENCERE];    // pencere (jiroskop °/s)
};

static inline void tespitciBaslat(Tespitci* t, const Kalibrasyon* k) {
  memset(t, 0, sizeof(*t));
  t->gurultuOrt = k->gurultu / 1.25f;
  t->isinma = ISINMA_ORNEK;
}

// Elektrot çıkıp takılınca vb.: yeniden ısın (örnek sayacı korunur)
static inline void tespitciSifirla(Tespitci* t, const Kalibrasyon* k) {
  long n = t->n;
  tespitciBaslat(t, k);
  t->n = n;
}

static inline float tespitEsigi(const Tespitci* t, const Kalibrasyon* k) {
  float sigma = 1.25f * t->gurultuOrt;   // normal dağılımda ortalama |x| ≈ 0.8 sigma
  float a = k->sakkad < k->kirpma ? k->sakkad : k->kirpma;
  float e1 = K_GURULTU * sigma, e2 = ESIK_ORAN * a;
  return e1 > e2 ? e1 : e2;
}

// Biten pencerenin içinde, ilk olay sakinleştikten SONRA başlayan ikinci bir olay var mı?
// Örnek: doğal bir göz kırpmasından 0.5 sn sonra hasta sağa bakarsa, bakış kırpmanın penceresinin içinde
// kalır. Bu kontrol olmasa bakış hiç sınıflandırılmazdı. Varsa yeni pencere o olaydan başlatılır.
static inline void tespitciIkinciOlay(Tespitci* t, const Kalibrasyon* k) {
  float esik = tespitEsigi(t, k);
  int j, sakin = 0;
  for (j = ON_ORNEK; j < PENCERE; j++) {
    if (eogMutlak(t->ham[j] - t->olayTaban) < 0.35f * esik) {
      if (++sakin >= ARA_SAKIN) break;
    } else {
      sakin = 0;
    }
  }
  for (j = j + 1; j < PENCERE; j++) {
    if (eogMutlak(t->ham[j] - t->olayTaban) > esik) {
      int bas = j - (ON_ORNEK - 1);          // yeni pencerede tetikleme yine ON_ORNEK-1. sırada olsun
      int m = PENCERE - bas;
      memmove(t->ham, t->ham + bas, m * sizeof(float));
      memmove(t->gyro, t->gyro + bas, m * sizeof(float));
      t->dolu = m;
      t->olayda = 1;
      t->refrakter = 0;
      t->tetikN += bas;
      return;
    }
  }
}

// Her yeni örnekte çağrılır. Bir pencere tamamlanınca 1 döner (pencere t->ham / t->gyro içinde;
// bir sonraki çağrıya kadar değişmez).
static inline int tespitciOrnek(Tespitci* t, const Kalibrasyon* k, float x, float g) {
  if (t->tara) {
    t->tara = 0;
    tespitciIkinciOlay(t, k);
  }
  t->halka[t->halkaYaz] = x;
  t->halkaG[t->halkaYaz] = g;
  t->halkaYaz = (t->halkaYaz + 1) % HALKA;
  t->n++;

  if (t->isinma > 0) {
    if (t->isinma == ISINMA_ORNEK) t->taban = x;
    else t->taban += (x - t->taban) * 0.05f;
    t->isinma--;
    return 0;
  }

  if (t->olayda) {
    t->ham[t->dolu] = x;
    t->gyro[t->dolu] = g;
    t->dolu++;
    if (t->dolu >= PENCERE) {
      t->olayda = 0;
      t->refrakter = 1;
      t->sakinSay = 0;
      t->tara = 1;
      return 1;
    }
    return 0;
  }

  float esik = tespitEsigi(t, k);
  float d = x - t->taban;
  float ad = eogMutlak(d);

  if (t->refrakter) {
    t->sakinSay = (ad < 0.5f * esik) ? t->sakinSay + 1 : 0;
    if (t->sakinSay >= SAKIN_ORNEK) t->refrakter = 0;
    t->taban += d * TABAN_ALFA;
    return 0;
  }

  if (ad > esik) {                      // olay başladı: son ON_ORNEK örneği pencereye al
    t->olayda = 1;
    t->olayTaban = t->taban;
    t->tetikN = t->n;
    for (int i = 0; i < ON_ORNEK; i++) {
      int j = (t->halkaYaz - ON_ORNEK + i + 2 * HALKA) % HALKA;
      t->ham[i] = t->halka[j];
      t->gyro[i] = t->halkaG[j];
    }
    t->dolu = ON_ORNEK;
    return 0;
  }

  t->taban += d * TABAN_ALFA;
  t->gurultuOrt += (ad - t->gurultuOrt) * GURULTU_ALFA;
  return 0;
}

// Pencereyi kişiye göre normalize et: taban çıkar, sola bakış negatif olacak şekilde çevir,
// bakış genliğine böl. Böylece model farklı kişilerde/günlerde aynı ölçeği görür.
static inline void pencereNormalize(const Tespitci* t, const Kalibrasyon* k, float* w, float* gw) {
  float olcek = k->isaret / k->sakkad;
  for (int i = 0; i < PENCERE; i++) {
    w[i] = (t->ham[i] - t->olayTaban) * olcek;
    gw[i] = t->gyro[i] / GYRO_OLCEK;
  }
}

// ---------------------------------------------------------------- öznitelikler (Random Forest)
static inline void ozellikCikar(const float* w, const float* gw, float* oz) {
  const int N = PENCERE;
  float mx = w[0], mn = w[0], top = 0.0f;
  int imx = 0, imn = 0;
  for (int i = 0; i < N; i++) {
    if (w[i] > mx) { mx = w[i]; imx = i; }
    if (w[i] < mn) { mn = w[i]; imn = i; }
    top += w[i];
  }
  float ort = top / N;
  float var = 0.0f, enerji = 0.0f, ilk = 0.0f, son = 0.0f;
  for (int i = 0; i < N; i++) {
    float d = w[i] - ort;
    var += d * d;
    enerji += w[i] * w[i];
    if (i < N / 2) ilk += w[i];
    else son += w[i];
  }
  float dmx = w[1] - w[0], dmn = w[1] - w[0];
  for (int i = 0; i < N - 1; i++) {
    float d = w[i + 1] - w[i];
    if (d > dmx) dmx = d;
    if (d < dmn) dmn = d;
  }
  float ters[PENCERE];
  for (int i = 0; i < N; i++) ters[i] = -w[i];
  int tPoz = mx > 0.15f ? eogTepeler(w, N, 1, N - 1, 0.5f * mx, 10, 0, 0) : 0;
  int tNeg = mn < -0.15f ? eogTepeler(ters, N, 1, N - 1, -0.5f * mn, 10, 0, 0) : 0;
  int gen = (mx >= -mn) ? eogBolgeGenisligi(w, N, imx, 0.5f * mx) : eogBolgeGenisligi(ters, N, imn, -0.5f * mn);
  int sifir = 0;
  for (int i = 0; i < N - 1; i++)
    if (w[i] * w[i + 1] < 0) sifir++;
  float gmx = 0.0f, gtop = 0.0f;
  for (int i = 0; i < N; i++) {
    float a = eogMutlak(gw[i]);
    if (a > gmx) gmx = a;
    gtop += a;
  }
  oz[0] = mx;                       // en büyük değer
  oz[1] = mn;                       // en küçük değer
  oz[2] = (float)imx / N;           // en büyüğün zamanı
  oz[3] = (float)imn / N;           // en küçüğün zamanı
  oz[4] = mx - mn;                  // tepeden tepeye
  oz[5] = ort;                      // ortalama
  oz[6] = sqrtf(var / N);           // standart sapma
  oz[7] = ilk / (N / 2);            // ilk yarının ortalaması
  oz[8] = son / (N - N / 2);        // ikinci yarının ortalaması
  oz[9] = dmx;                      // en hızlı yükseliş
  oz[10] = dmn;                     // en hızlı düşüş
  oz[11] = (float)tPoz;             // pozitif tepe sayısı
  oz[12] = (float)tNeg;             // negatif tepe sayısı
  oz[13] = (float)gen / N;          // baskın sapmanın yarı yükseklik genişliği
  oz[14] = enerji / N;              // enerji
  oz[15] = (float)sifir / N;        // sıfır geçiş oranı
  oz[16] = gmx;                     // en büyük baş dönüş hızı
  oz[17] = gtop / N;                // ortalama baş dönüş hızı
}

// ---------------------------------------------------------------- kural tabanlı sınıflandırıcı
// Yapay zekâ modeliyle karşılaştırmak için basit kurallar (kalibrasyondan gelen genliklerle).
static inline int kuralSinifla(const float* w, const Kalibrasyon* k, float* olas) {
  const int N = PENCERE;
  for (int c = 0; c < SINIF_SAYISI; c++) olas[c] = 0.0f;
  float rb = k->kirpma / k->sakkad;     // kırpmanın normalize genliği
  float sb = k->kirpmaYonu;
  float v[PENCERE];
  for (int i = 0; i < N; i++) v[i] = sb * w[i];
  int bas = ON_ORNEK - 5;

  // 1) Çift kırpma: kırpma yönünde, dar (<= 0.3 sn), 0.2-0.7 sn arayla iki tepe ve aralarında derin vadi
  //    (göz kapağı arada açılır). Vadi şartı, gürültünün tek bir geniş tepeyi ikiye bölmesini eler.
  int poz[6];
  int nt = eogTepeler(v, N, bas, N - 1, 0.5f * rb, 12, poz, 6);
  if (nt > 6) nt = 6;
  for (int j = 0; j + 1 < nt; j++) {
    int a = poz[j], b = poz[j + 1], ayrim = b - a;
    if (ayrim < 20 || ayrim > 70) continue;
    if (eogBolgeGenisligi(v, N, a, 0.5f * v[a]) > 30 || eogBolgeGenisligi(v, N, b, 0.5f * v[b]) > 30) continue;
    float vadi = v[a];
    for (int i = a; i <= b; i++)
      if (v[i] < vadi) vadi = v[i];
    float kucuk = v[a] < v[b] ? v[a] : v[b];
    if (vadi < 0.5f * kucuk) {
      olas[SINIF_CIFT] = 0.9f;
      olas[SINIF_DINLENME] = 0.1f;
      return SINIF_CIFT;
    }
  }

  // 2) İlk belirgin sapmanın yönü bakış yönüdür
  int yer;
  float e = eogIlkSapma(w, bas, N, 0.5f, &yer);
  float ae = eogMutlak(e);
  if (ae < 0.5f) {                      // bakış için çok küçük
    olas[SINIF_DINLENME] = 0.85f;
    olas[SINIF_SOL] = olas[SINIF_SAG] = 0.075f;
    return SINIF_DINLENME;
  }
  float yon = e > 0 ? 1.0f : -1.0f;
  int bakis = 1;
  if (yon == sb) {
    // Kırpma ile aynı yönde: tek kırpma mı, o yöne bakış mı? Bakışta gözün ortaya geri dönüşü ters yönde
    // ilk sapma kadar (genelde daha büyük) bir sapma yapar; kırpmadan sonra ise AD8232'nin filtresinden
    // gelen yarım boyda bir geri salınım olur.
    float ters = 0.0f;
    for (int i = yer + 5; i < N; i++)
      if (-yon * w[i] > ters) ters = -yon * w[i];
    bakis = ters >= 0.8f * ae;
  }
  if (!bakis) {
    olas[SINIF_DINLENME] = 0.75f;
    olas[SINIF_CIFT] = 0.25f;
    return SINIF_DINLENME;
  }
  int s = e < 0 ? SINIF_SOL : SINIF_SAG;
  float g = 0.55f + 0.25f * ae;
  if (g > 0.95f) g = 0.95f;
  olas[s] = g;
  olas[SINIF_DINLENME] = 1.0f - g;
  return s;
}

// ---------------------------------------------------------------- kalibrasyon hesabı
// Yönergeli oturumdaki her denemenin "ilk sapma" tepelerinden kişinin genliklerini bulur.
// sol/sag: sola/sağa bakış denemeleri, kirp: kırpma denemeleri (çift ve tek), gurultu: dinlenme.
// Başarılıysa 1 döner ve k'yı günceller; değilse 0 döner, hata metnini yazar, k'ya dokunmaz.
static inline int kalibrasyonHesapla(const float* sol, int nSol, const float* sag, int nSag,
                                     const float* kirp, int nKirp, float gurultu, Kalibrasyon* k,
                                     char* hata, int hataBoyu) {
  if (nSol < 2 || nSag < 2) {
    snprintf(hata, hataBoyu, "Yeterli bakis yok");
    return 0;
  }
  float ms = eogOrtanca(sol, nSol), mr = eogOrtanca(sag, nSag);
  if (ms * mr >= 0) {
    snprintf(hata, hataBoyu, "Sol ve sag ayirt edilemedi");
    return 0;
  }
  if (gurultu < 1.0f) gurultu = 1.0f;
  float sakkad = 0.5f * (eogMutlak(ms) + eogMutlak(mr));
  if (sakkad < 4.0f * gurultu) {
    snprintf(hata, hataBoyu, "Sinyal zayif (gurultu yuksek)");
    return 0;
  }
  float isaret = ms < 0 ? 1.0f : -1.0f;
  k->sakkad = sakkad;
  k->isaret = isaret;
  k->gurultu = gurultu;
  if (nKirp >= 2) {
    float mb = eogOrtanca(kirp, nKirp);
    if (eogMutlak(mb) > 2.0f * gurultu) {
      k->kirpma = eogMutlak(mb);
      k->kirpmaYonu = (mb * isaret) > 0 ? 1.0f : -1.0f;
    }
  }
  k->gecerli = 1;
  hata[0] = '\0';
  return 1;
}
