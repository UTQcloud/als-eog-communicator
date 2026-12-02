// Cihazdaki C kodunu (eog_isleme.h + siniflandirici.h) BİLGİSAYARDA çalıştırır; test_c_python.py kullanır.
// Girdi (stdin): ilk satır "sakkad kirpma gurultu isaret kirpmaYonu", sonra her satırda "eog gyro".
// Çıktı: her olay için "tetik_indeksi kural_sinifi oz0..oz17 | model_sinifi p0 p1 p2 p3"
#include <stdio.h>
#include "eog_isleme.h"
#include "siniflandirici.h"

int main() {
  Kalibrasyon k;
  kalibrasyonVarsayilan(&k);
  if (scanf("%f %f %f %f %f", &k.sakkad, &k.kirpma, &k.gurultu, &k.isaret, &k.kirpmaYonu) != 5) return 1;
  k.gecerli = 1;
  modelHazirla();
  static Tespitci t;
  tespitciBaslat(&t, &k);
  float x, g, w[PENCERE], gw[PENCERE], oz[OZ_SAYISI], olas[SINIF_SAYISI], molas[SINIF_SAYISI] = {0, 0, 0, 0};
  long i = 0;
  while (scanf("%f %f", &x, &g) == 2) {
    if (tespitciOrnek(&t, &k, x, g)) {
      pencereNormalize(&t, &k, w, gw);
      ozellikCikar(w, gw, oz);
      int s = kuralSinifla(w, &k, olas);
      int m = modelSinifla(w, gw, oz, molas);
      printf("%ld %d", i - (PENCERE - ON_ORNEK), s);
      for (int j = 0; j < OZ_SAYISI; j++) printf(" %.9g", oz[j]);
      printf(" | %d", m);
      for (int c = 0; c < SINIF_SAYISI; c++) printf(" %.9g", molas[c]);
      printf("\n");
    }
    i++;
  }
  return 0;
}
