// AD8232 hızlı test (ana cihaz kodundan bağımsız): sensörü okur, seri porta yazar.
// Bağlantı als/cihaz/include/ayarlar.h ile aynı:
//   AD8232 3.3V → 3V3 (5V DEĞİL), GND → GND, OUTPUT → GPIO36 (VP), LO+ → GPIO34, LO- → GPIO35, SDN boş.
// Seri monitör 115200. Her satır 40 ms'nin ortalaması; * sinyalin yeri (sol 0 V, sağ 3.3 V, ':' orta).
#include <Arduino.h>

const int EOG_PIN = 36, LO_ARTI = 34, LO_EKSI = 35;

void setup() {
  Serial.begin(115200);
  pinMode(LO_ARTI, INPUT);   // LO+/LO- bağlı değilse boşta kalır, rastgele 0/1 okur
  pinMode(LO_EKSI, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(EOG_PIN, ADC_11db);  // 0–3.3 V aralığı ölçülsün
  Serial.println("\nAD8232 test. Elektrotlar takiliyken goz kirp / saga-sola bak: * oynamali.");
}

void loop() {
  // 1 kHz'de 40 örnek ortala: 50 Hz şebeke paraziti tam 2 periyotta sıfırlanır
  uint32_t top = 0;
  for (int i = 0; i < 40; i++) {
    top += analogReadMilliVolts(EOG_PIN);
    delay(1);
  }
  int mv = top / 40;
  int loA = digitalRead(LO_ARTI), loE = digitalRead(LO_EKSI);

  char cizgi[52];
  memset(cizgi, ' ', 51);
  cizgi[25] = ':';                                // 1.65 V: AD8232'nin dinlenme seviyesi
  cizgi[constrain(mv * 50 / 3300, 0, 50)] = '*';
  cizgi[51] = 0;

  const char* durum = (loA || loE)              ? "ELEKTROT TEMASI YOK"
                      : (mv < 250 || mv > 3100) ? "DOYMUS (0 V/3.3 V'a dayali: bekle ya da OUTPUT kablosu)"
                                                : "OK";
  Serial.printf("%4d mV  LO+%d LO-%d |%s| %s\n", mv, loA, loE, cizgi, durum);
}
