#pragma once
// Eğitilmiş modelin cihazda çalıştırılması (TinyML). Model ağırlıkları model.h'tadır (egit.py üretir).
//   MODEL_TURU 1: Random Forest  → öznitelikler (ozellikCikar) üzerinde ağaç oylaması
//   MODEL_TURU 2: 1D-CNN         → normalize pencere üzerinde evrişim katmanları
//   MODEL_TURU 3: Edge Impulse   → Studio'da eğitilip "Arduino library" olarak indirilen model (EI_KUTUPHANE)
// CNN ağırlıkları flaşta int8 (4 kat küçük) durur, açılışta float'a çevrilir.
// Python karşılığı: als/sunucu/yz/model_c.py (aynı hesap, testte karşılaştırılır).
#include "eog_isleme.h"
#ifdef MODEL_DOSYASI
#include MODEL_DOSYASI      // bilgisayardaki testte başka bir model dosyası denemek için
#else
#include "model.h"
#endif

#ifdef EI_KUTUPHANE
// Edge Impulse modeli: Studio → Deployment → "Arduino library" zip'i cihaz/lib/ altına açılır ve yerel.ini'ye
//   build_flags = -DEI_KUTUPHANE=\"<proje_adi>_inferencing.h\"
// yazılır. Bu durumda model.h'taki model kullanılmaz. Girdi bizim pencerenin aynısı: 150 örnek x (eog, gyro),
// aynı kalibrasyonla normalize (ei_aktar.py bu pencereleri Edge Impulse'a yükler).
#include <string.h>
#include EI_KUTUPHANE
#undef MODEL_TURU
#define MODEL_TURU 3
#undef MODEL_ADI
#define MODEL_ADI "edge-impulse"
#undef MODEL_BILGI
#define MODEL_BILGI "Edge Impulse: " EI_CLASSIFIER_PROJECT_NAME
#endif

static inline int eogEnBuyuk(const float* v, int n) {
  int e = 0;
  for (int i = 1; i < n; i++)
    if (v[i] > v[e]) e = i;
  return e;
}

#if MODEL_TURU == 1
// ================================================================ Random Forest
// Her ağaç: düğümde "öznitelik <= eşik ise sola, değilse sağa" → yaprakta sınıf olasılıkları (x255).
// Ağaçların olasılıkları toplanır, en yüksek sınıf seçilir (scikit-learn ile aynı "yumuşak oylama").
static inline void modelHazirla() {}

static inline int modelSinifla(const float* w, const float* gw, const float* oz, float* olas) {
  (void)w;
  (void)gw;
  float top[SINIF_SAYISI] = {0};
  for (int a = 0; a < RF_AGAC_SAYISI; a++) {
    int d = rfKok[a];
    while (rfOz[d] >= 0) d = (oz[rfOz[d]] <= rfEsik[d]) ? rfSol[d] : rfSag[d];
    const uint8_t* y = rfYaprak[rfSol[d]];
    float s = 0.0f;
    for (int c = 0; c < SINIF_SAYISI; c++) s += y[c];
    if (s <= 0.0f) s = 1.0f;
    for (int c = 0; c < SINIF_SAYISI; c++) top[c] += y[c] / s;
  }
  for (int c = 0; c < SINIF_SAYISI; c++) olas[c] = top[c] / RF_AGAC_SAYISI;
  return eogEnBuyuk(olas, SINIF_SAYISI);
}

#elif MODEL_TURU == 2
// ================================================================ 1D-CNN
// Giriş: 150 örnek x 2 kanal (normalize EOG, jiroskop). Keras'taki katmanların aynısı:
// Conv1D(same)+ReLU → MaxPool → Conv1D+ReLU → MaxPool → Conv1D+ReLU → MaxPool → Flatten
// → Dense+ReLU → Dense+Softmax
#define CNN_KANAL 2
#define CNN_L1 (PENCERE / CNN_H1)
#define CNN_L2 (CNN_L1 / CNN_H2)
#define CNN_L3 (CNN_L2 / CNN_H3)
#define CNN_DUZ (CNN_L3 * CNN_F3)

static float cW1[CNN_K1 * CNN_KANAL * CNN_F1], cW2[CNN_K2 * CNN_F1 * CNN_F2], cW3[CNN_K3 * CNN_F2 * CNN_F3];
static float cWd1[CNN_DUZ * CNN_D1], cWd2[CNN_D1 * SINIF_SAYISI];
static float cA0[PENCERE * CNN_KANAL], cA1[PENCERE * CNN_F1], cP1[CNN_L1 * CNN_F1];
static float cA2[CNN_L1 * CNN_F2], cP2[CNN_L2 * CNN_F2], cA3[CNN_L2 * CNN_F3], cP3[CNN_L3 * CNN_F3];
static float cD1[CNN_D1];

static inline void cnnCoz(const int8_t* q, float s, float* w, int n) {
  for (int i = 0; i < n; i++) w[i] = q[i] * s;
}

// int8 ağırlıkları float'a çevir (açılışta bir kez)
static inline void modelHazirla() {
  cnnCoz(cnnW1q, cnnW1s, cW1, CNN_K1 * CNN_KANAL * CNN_F1);
  cnnCoz(cnnW2q, cnnW2s, cW2, CNN_K2 * CNN_F1 * CNN_F2);
  cnnCoz(cnnW3q, cnnW3s, cW3, CNN_K3 * CNN_F2 * CNN_F3);
  cnnCoz(cnnWd1q, cnnWd1s, cWd1, CNN_DUZ * CNN_D1);
  cnnCoz(cnnWd2q, cnnWd2s, cWd2, CNN_D1 * SINIF_SAYISI);
}

// Keras Conv1D, padding="same" (tek çekirdek boyunda iki yana eşit sıfır), ardından ReLU.
// Ağırlık sırası Keras'taki gibi [k][giriş kanalı][çıkış kanalı].
static inline void cnnEvrisim(const float* x, int L, int Cg, const float* W, const float* b, int K, int Cc,
                              float* y) {
  int pad = (K - 1) / 2;
  for (int t = 0; t < L; t++) {
    for (int o = 0; o < Cc; o++) {
      float s = b[o];
      for (int k = 0; k < K; k++) {
        int tt = t + k - pad;
        if (tt < 0 || tt >= L) continue;
        const float* xr = x + tt * Cg;
        const float* wr = W + (k * Cg) * Cc + o;
        for (int i = 0; i < Cg; i++) s += xr[i] * wr[i * Cc];
      }
      y[t * Cc + o] = s > 0.0f ? s : 0.0f;
    }
  }
}

// Keras MaxPooling1D(P): adım = P, artan örnekler atılır
static inline void cnnHavuz(const float* x, int L, int C, int P, float* y) {
  int Lo = L / P;
  for (int t = 0; t < Lo; t++)
    for (int c = 0; c < C; c++) {
      float m = x[(t * P) * C + c];
      for (int p = 1; p < P; p++) {
        float v = x[(t * P + p) * C + c];
        if (v > m) m = v;
      }
      y[t * C + c] = m;
    }
}

static inline int modelSinifla(const float* w, const float* gw, const float* oz, float* olas) {
  (void)oz;
  for (int t = 0; t < PENCERE; t++) {
    cA0[t * CNN_KANAL] = w[t];
    cA0[t * CNN_KANAL + 1] = gw[t];
  }
  cnnEvrisim(cA0, PENCERE, CNN_KANAL, cW1, cnnB1, CNN_K1, CNN_F1, cA1);
  cnnHavuz(cA1, PENCERE, CNN_F1, CNN_H1, cP1);
  cnnEvrisim(cP1, CNN_L1, CNN_F1, cW2, cnnB2, CNN_K2, CNN_F2, cA2);
  cnnHavuz(cA2, CNN_L1, CNN_F2, CNN_H2, cP2);
  cnnEvrisim(cP2, CNN_L2, CNN_F2, cW3, cnnB3, CNN_K3, CNN_F3, cA3);
  cnnHavuz(cA3, CNN_L2, CNN_F3, CNN_H3, cP3);
  // Flatten (zaman x kanal sırası, Keras ile aynı) → Dense + ReLU
  for (int o = 0; o < CNN_D1; o++) {
    float s = cnnBd1[o];
    for (int i = 0; i < CNN_DUZ; i++) s += cP3[i] * cWd1[i * CNN_D1 + o];
    cD1[o] = s > 0.0f ? s : 0.0f;
  }
  // Çıkış katmanı + softmax
  float z[SINIF_SAYISI], m = -1e30f, top = 0.0f;
  for (int o = 0; o < SINIF_SAYISI; o++) {
    float s = cnnBd2[o];
    for (int i = 0; i < CNN_D1; i++) s += cD1[i] * cWd2[i * SINIF_SAYISI + o];
    z[o] = s;
    if (s > m) m = s;
  }
  for (int o = 0; o < SINIF_SAYISI; o++) {
    olas[o] = expf(z[o] - m);
    top += olas[o];
  }
  for (int o = 0; o < SINIF_SAYISI; o++) olas[o] /= top;
  return eogEnBuyuk(olas, SINIF_SAYISI);
}

#elif MODEL_TURU == 3
// ================================================================ Edge Impulse
static_assert(EI_CLASSIFIER_DSP_INPUT_FRAME_SIZE == PENCERE * 2,
              "Edge Impulse impulse'u 100 Hz, 1500 ms pencere ve 2 eksen (eog, gyro) ile kurulmali");
static float eiGirdi[PENCERE * 2];

static inline void modelHazirla() {}

static inline int modelSinifla(const float* w, const float* gw, const float* oz, float* olas) {
  (void)oz;
  for (int t = 0; t < PENCERE; t++) {   // Edge Impulse ham veriyi zaman sırasında, eksenler yan yana ister
    eiGirdi[2 * t] = w[t];
    eiGirdi[2 * t + 1] = gw[t];
  }
  signal_t sinyal;
  if (numpy::signal_from_buffer(eiGirdi, PENCERE * 2, &sinyal) != 0) return -1;
  ei_impulse_result_t sonuc = {};
  if (run_classifier(&sinyal, &sonuc, false) != EI_IMPULSE_OK) return -1;
  for (int o = 0; o < SINIF_SAYISI; o++) olas[o] = 0;
  for (size_t i = 0; i < EI_CLASSIFIER_LABEL_COUNT; i++)   // etiket adlarıyla eşle (sıra farklı olabilir)
    for (int o = 0; o < SINIF_SAYISI; o++)
      if (strcmp(sonuc.classification[i].label, SINIF_ADI[o]) == 0) olas[o] = sonuc.classification[i].value;
  return eogEnBuyuk(olas, SINIF_SAYISI);
}

#else
// ================================================================ model yok
static inline void modelHazirla() {}
static inline int modelSinifla(const float* w, const float* gw, const float* oz, float* olas) {
  (void)w;
  (void)gw;
  (void)oz;
  (void)olas;
  return -1;
}
#endif
