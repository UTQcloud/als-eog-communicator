// ALS bakıcı paneli: sunucudan durumu sorgular (1 sn), hasta ekranını ve sinyali gösterir.
"use strict";

const $ = (s) => document.querySelector(s);
const SINIF = { sol: ["◀", "Sola bakış"], sag: ["▶", "Sağa bakış"], cift: ["●●", "Çift kırpma"], dinlenme: ["·", "Dinlenme"] };
const RED = { dusuk_guven: "emin değil", bas_hareketi: "baş hareketi", geri_donus: "gözün geri dönüşü", ses_caliyor: "hoparlör çalıyordu" };
const TUR = { evet: "Evet", hayir: "Hayır", cumle: "Cümle", yazi: "Yazı", acil: "ACİL", acil_iptal: "Acil iptal" };
const SESLER = ["Evet", "Hayır", "Su istiyorum", "Ağrım var", "Beni çevirin", "Tuvalet", "Üşüyorum", "Sıcakladım",
  "Nefes darlığı", "Yanıma gel", "Uyumak istiyorum", "Teşekkür ederim", "Acil durum", "Bakıcınız geliyor",
  "Kalibrasyon başlıyor", "Sola bak", "Sağa bak", "İki kez kırp", "Bir kez kırp", "Dinlen", "Kalibrasyon tamamlandı",
  "Kalibrasyon başarısız", "Sistem duraklatıldı", "Devam", "Elektrot teması yok", "Veri toplama başlıyor", "Veri toplama tamamlandı"];

let aktifSekme = "canli";
let son = null;               // son /api/durum cevabı
let sinyal = [];              // [n, eog, gyro, etiket]
let sonN = -1;
let sesAcik = false, alarmSustu = new Set(), ses = null;

// ------------------------------------------------------------ yardımcılar
function el(etiket, ozellik = {}, ...cocuk) {
  const e = document.createElement(etiket);
  for (const [k, v] of Object.entries(ozellik)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const c of cocuk.flat()) if (c != null) e.append(c instanceof Node ? c : document.createTextNode(c));
  return e;
}
async function api(yol, govde, yontem) {
  const s = await fetch(yol, govde === undefined && !yontem ? {} : {
    method: yontem || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(govde || {}),
  });
  let j = null;
  try { j = await s.json(); } catch (_) { /* boş cevap */ }
  if (!s.ok) throw new Error((j && j.hata) || `HTTP ${s.status}`);
  return j;
}
function bildir(metin) {
  const b = $("#bildirim");
  b.textContent = metin;
  b.classList.remove("gizli");
  clearTimeout(bildir.z);
  bildir.z = setTimeout(() => b.classList.add("gizli"), 3500);
}
const saat = (iso) => (iso || "").slice(11, 16);
const sure = (sn) => sn == null ? "—" : sn < 60 ? `${sn} sn` : sn < 3600 ? `${Math.floor(sn / 60)} dk` : `${(sn / 3600).toFixed(1)} sa`;
function bakiciAdi() { return localStorage.getItem("bakici") || "Bakıcı"; }

async function komut(k) {
  try { await api("/api/komut", k); bildir("Cihaza gönderildi"); }
  catch (e) { bildir("Gönderilemedi: " + e.message); }
}
async function geliyorum(id) {
  try {
    await api(`/api/mesajlar/${id}/onay`, { kim: bakiciAdi() });
    bildir("Hastaya \"geliyor\" bildirildi");
    durumYenile();
  } catch (e) { bildir("Hata: " + e.message); }
}

// ------------------------------------------------------------ sekmeler
// Açık sekme adres çubuğunda (#veri gibi) tutulur: sayfa yenilenince aynı sekmede kalır.
function sekmeAc(ad) {
  if (!$("#sekme-" + ad)) ad = "canli";
  document.querySelectorAll(".sekme-btn").forEach((x) => x.classList.toggle("aktif", x.dataset.sekme === ad));
  document.querySelectorAll(".sekme").forEach((x) => x.classList.toggle("aktif", x.id === "sekme-" + ad));
  aktifSekme = ad;
  history.replaceState(null, "", "#" + ad);
  if (ad === "mesajlar") mesajlarYenile();
  if (ad === "veri") { kayitlarYenile(); modelYenile(); ayarlarYukle(); }
  if (ad === "ayarlar") ayarlarYukle();
  requestAnimationFrame(grafikleriCiz);
}
document.querySelectorAll(".sekme-btn").forEach((b) => b.addEventListener("click", () => sekmeAc(b.dataset.sekme)));
// "Adım adım anlatım →" gibi bağlantılar Rehber'deki ilgili bölümü açıp oraya kaydırır
function rehberAc(id) {
  sekmeAc("rehber");
  const bolum = document.getElementById(id);
  bolum.open = true;
  bolum.scrollIntoView({ behavior: "smooth", block: "start" });
}
document.querySelectorAll("[data-git]").forEach((a) => a.addEventListener("click", (ev) => {
  ev.preventDefault();
  rehberAc(a.dataset.git);
}));
// Rehberdeki kod kutularının "Kopyala" düğmesi
document.querySelectorAll(".kopyala").forEach((b) => b.addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(b.nextElementSibling.textContent); bildir("Kopyalandı"); }
  catch (_) { bildir("Kopyalanamadı: metni elle seçin"); }
}));
document.querySelectorAll("[data-komut]").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.onay && !confirm(b.dataset.onay)) return;
  komut(JSON.parse(b.dataset.komut));
}));

// ------------------------------------------------------------ alarm sesi
function bip() {
  if (!ses) return;
  const o = ses.createOscillator(), g = ses.createGain();
  o.frequency.value = 880;
  g.gain.setValueAtTime(0.25, ses.currentTime);
  g.gain.exponentialRampToValueAtTime(0.001, ses.currentTime + 0.4);
  o.connect(g).connect(ses.destination);
  o.start();
  o.stop(ses.currentTime + 0.45);
}
$("#ses-ac").addEventListener("click", () => {
  ses = new (window.AudioContext || window.webkitAudioContext)();
  sesAcik = true;
  $("#ses-izni").classList.add("gizli");
  localStorage.setItem("ses", "1");
});
if (localStorage.getItem("ses") !== "1") $("#ses-izni").classList.remove("gizli");
else document.addEventListener("click", () => { if (!ses) { ses = new AudioContext(); sesAcik = true; } }, { once: true });
setInterval(() => {
  const acil = (son?.onaysiz || []).find((m) => m.tur === "acil" && !alarmSustu.has(m.id));
  if (acil && sesAcik) bip();
}, 1000);

// ------------------------------------------------------------ canlı durum
function durumCiz(o) {
  const d = o.durum || {};
  const rozet = $("#baglanti");
  if (!o.mqtt) { rozet.textContent = "Sunucu MQTT'ye bağlanamadı"; rozet.className = "rozet kirmizi"; }
  else if (o.bagli) {
    const sorun = d.elektrot === false ? " · elektrot yok" : "";
    rozet.textContent = (d.simulator ? "Sanal cihaz bağlı" : "Cihaz bağlı") + sorun;
    rozet.className = "rozet " + (sorun ? "sari" : "yesil");
  } else {
    rozet.textContent = o.son_gorulme != null ? `Cihaz bağlı değil (${sure(o.son_gorulme)} önce)` : "Cihaz bekleniyor";
    rozet.className = "rozet kirmizi";
  }

  // Acil çağrı bandı
  const acil = (o.onaysiz || []).find((m) => m.tur === "acil");
  $("#alarm").classList.toggle("gizli", !acil);
  if (acil) {
    $("#alarm-metin").textContent = `${saat(acil.zaman)} — hasta acil yardım istiyor`;
    $("#alarm-geliyorum").onclick = () => geliyorum(acil.id);
    $("#alarm-sustur").onclick = () => { alarmSustu.add(acil.id); bildir("Alarm sesi kapatıldı"); };
  }

  // Hasta ekranının aynası
  const e = o.ekran || {};
  $("#ayna-baslik").textContent = o.bagli ? (e.baslik || "—") : "BAĞLANTI YOK";
  $("#ayna-secili").textContent = o.bagli ? (e.secili || "") : "—";
  $("#ayna-sol").textContent = e.sol ? "◀ " + e.sol : "";
  $("#ayna-sag").textContent = e.sag ? e.sag + " ▶" : "";
  const yaziVar = e.ekran === "yazi";
  $("#ayna-yazi").classList.toggle("gizli", !yaziVar);
  if (yaziVar) $("#ayna-yazi").textContent = (e.yazi || "") + "_" + (e.oneri ? `   (öneri: ${e.oneri})` : "");
  $("#ayna-hareket").textContent = { 1: "◀", 2: "▶", 3: "●●" }[e.hareket] || "";
  $("#ayna").classList.toggle("yanip", e.ekran === "acil");
  $("#ayna-not").textContent = e.ekran === "duraklat" ? "Hasta sistemi duraklattı (televizyon izlerken vb.)." :
    e.ekran === "oturum" ? "Yönergeli oturum sürüyor." : "";

  // Bekleyen mesajlar
  const bek = $("#bekleyen");
  bek.replaceChildren(...(o.onaysiz || []).map((m) => el("li", { class: m.tur === "acil" ? "acil" : "" },
    el("span", { class: "zaman" }, saat(m.zaman)),
    el("span", { class: "metin" }, ["evet", "hayir"].includes(m.tur) ? m.metin : `${TUR[m.tur] || m.tur}: ${m.metin}`),
    el("button", { class: "btn kucuk", onclick: () => geliyorum(m.id) }, "Geliyorum"))));
  $("#bekleyen-bos").classList.toggle("gizli", (o.onaysiz || []).length > 0);

  // Cihaz durumu: renkli kutucuklar (yeşil iyi, sarı dikkat, kırmızı sorun)
  const kutular = [];
  const kutu = (ad, deger, sinif = "", alt = "") => kutular.push(el("div", { class: "kutucuk " + sinif },
    el("span", { class: "k-etiket" }, ad), el("span", { class: "k-deger", title: deger }, deger),
    alt ? el("span", { class: "k-alt", title: alt }, alt) : null));
  if (o.bagli) {
    const lo = d.lo ? `LO${d.lo & 1 ? "+" : ""}${d.lo & 2 ? "−" : ""}: kablo takılı değil ya da elektrot kalktı` : "";
    kutu("Elektrot", d.elektrot ? "Temas var" : "Temas yok", d.elektrot ? "iyi" : "kotu", d.elektrot ? `sinyal ${d.sinyal} mV` : lo);
    kutu("Tanıma", d.sinif === "model" ? "Yapay zekâ" : "Kural tabanlı", "bilgi",
      d.sinif === "model" ? (d.model_bilgi || d.model || "") : "model kapalı");
    kutu("Kalibrasyon", d.kal?.gecerli ? "Yapıldı" : "Yapılmadı", d.kal?.gecerli ? "iyi" : "orta",
      d.kal?.gecerli ? `bakış ${d.kal.sakkad} · kırpma ${d.kal.kirpma} mV` : "Veri & Model → Kalibrasyon");
    if (d.sic != null) kutu("Oda", `${d.sic} °C`, "", `nem %${d.nem}`);
    kutu("Wi-Fi", d.rssi ? `${d.rssi} dBm` : "—", !d.rssi ? "" : d.rssi >= -67 ? "iyi" : d.rssi >= -78 ? "orta" : "kotu",
      !d.rssi ? "" : d.rssi >= -67 ? "güçlü" : d.rssi >= -78 ? "orta: kayıtta boşluk olabilir" : "zayıf: modeme yaklaştır");
    if (d.blynk != null) kutu("Telefon (Blynk)", d.blynk > 0 ? "Bağlı" : d.blynk === 0 ? "Bağlanamadı" : "Kapalı",
      d.blynk > 0 ? "iyi" : "orta", d.blynk > 0 ? "bildirimler telefona gidiyor" : d.blynk === 0 ? "internet bağlantısı?" : "gizli.h'ta token yok");
    kutu("Hoparlör", d.ses ? (d.sessiz ? "Sessiz" : "Açık") : "Bulunamadı", d.ses ? (d.sessiz ? "orta" : "iyi") : "orta",
      d.ses ? (d.sessiz ? "sessiz anahtarı açık" : "DFPlayer hazır") : "SD kart / kablo?");
    if (d.mpu != null) kutu("Baş sensörü", d.mpu ? "Var" : "Bulunamadı", d.mpu ? "iyi" : "orta");
    if (d.pil != null) kutu("Pil", `${d.pil} V`, d.pil < 3.5 ? "kotu" : "iyi");
    kutu("Çalışma", sure(d.calisma), ["gerilim_dustu", "cokme", "bekci"].includes(d.acilis) ? "kotu" : "",
      `açılış: ${ACILIS_KISA[d.acilis] || d.acilis || "?"}` + (d.kayip ? ` · ${d.kayip} örnek kayboldu` : ""));
  } else {
    kutu("Cihaz", "Bağlı değil", "kotu", o.son_gorulme != null ? `${sure(o.son_gorulme)} önce görüldü` : "kart açık mı, aynı ağda mı?");
  }
  $("#cihaz-durum").replaceChildren(...kutular);
  // Takılı olmayan sensörlerin (MPU6050, DHT11) panel öğeleri gizlenir (cihaz bu alanları hiç göndermez)
  $("#lejant-gyro").classList.toggle("gizli", !d.mpu);
  document.querySelectorAll(".sicaklik-ayar").forEach((l) => l.classList.toggle("gizli", d.sic == null));

  // Göz hareketleri
  $("#olaylar").replaceChildren(...(o.olaylar || []).map((v) => {
    const [ikon, ad] = SINIF[v.s] || ["?", v.s];
    return el("li", {},
      el("span", { class: "zaman" }, v.zaman),
      el("span", { class: "hareket-ikon" }, ikon),
      el("span", { class: "metin" + (v.r ? " red" : "") }, `${ad} %${Math.round((v.g || 0) * 100)}`),
      el("span", { class: "not" }, v.r ? RED[v.r] || v.r : v.k));
  }));
  if (!(o.olaylar || []).length) $("#olaylar").replaceChildren(el("li", { class: "bos-durum" },
    !o.bagli ? "Cihaz bağlı değil." : d.elektrot === false ? "Elektrot teması yok: göz hareketleri dinlenmiyor." : "Henüz göz hareketi yok."));
  $("#uyarilar").replaceChildren(...(o.uyarilar || []).map((u) => el("li", {},
    el("span", { class: "zaman" }, u.zaman.slice(0, 5)), el("span", { class: "metin" }, u.metin))));
  if (!(o.uyarilar || []).length) $("#uyarilar").replaceChildren(el("li", { class: "bos-durum" }, "Uyarı yok."));
  // Telefona bildirim yolu yoksa hatırlat
  if (o.bagli && d.blynk != null && d.blynk <= 0) $("#uyarilar").append(el("li", {}, el("span", { class: "not" },
    d.blynk === 0 ? "Blynk bağlanamadı: bildirimler telefona gitmiyor (internet?)." :
      "Blynk kapalı (gizli.h'ta token yok): bildirimler telefona gitmiyor (Rehber → 6).")));
  // Ayarlar sekmesindeki Blynk kutusu
  const bd = $("#blynk-durum");
  const bdurum = !o.bagli ? ["", "Cihaz bağlı değil: Blynk durumu bilinmiyor."] : d.blynk > 0 ? ["iyi", "✓ Blynk bağlı: bildirimler telefona gidiyor."]
    : d.blynk === 0 ? ["kotu", "✗ Blynk bağlanamadı: cihazın internet bağlantısını kontrol et."]
    : ["kotu", "✗ Blynk kapalı: gizli.h'a token yazılıp kart yeniden yüklenmeli."];
  bd.className = "sonuc-serit " + bdurum[0];
  bd.textContent = bdurum[1];

  if (!gunlukTumu) gunlukCiz(o.gunluk || [], false);
  oturumCiz(o);
}

// ------------------------------------------------------------ cihaz günlüğü
const ACILIS_KISA = { guc: "güç / reset / yükleme", gerilim_dustu: "gerilim düştü", cokme: "yazılım çöktü",
  bekci: "görev takıldı", yazilim: "yazılım", harici: "reset / yükleme", uyku: "uyku" };
let gunlukTumu = null;         // "Tüm geçmiş" açıksa veritabanındaki liste
function gunlukCiz(liste, tarihli) {
  const ul = $("#gunluk");
  ul.replaceChildren(...liste.map((g) => el("li", { class: g.seviye === "kotu" ? "kotu" : "" },
    el("span", { class: "nokta " + g.seviye }),
    el("span", { class: "zaman" }, tarihli ? g.zaman.replace("T", " ").slice(5, 16) : g.zaman),
    el("span", { class: "metin" }, g.metin))));
  if (!liste.length) ul.replaceChildren(el("li", { class: "bos-durum" }, "Henüz kayıt yok."));
}
$("#gunluk-tumu").addEventListener("click", async () => {
  if (gunlukTumu) {
    gunlukTumu = null;
    $("#gunluk-tumu").textContent = "Tüm geçmiş";
    gunlukCiz(son?.gunluk || [], false);
    return;
  }
  gunlukTumu = await api("/api/gunluk?limit=300");
  $("#gunluk-tumu").textContent = "Son olaylar";
  gunlukCiz(gunlukTumu, true);
});

async function durumYenile() {
  try {
    son = await api("/api/durum");
    durumCiz(son);
  } catch (_) {
    $("#baglanti").textContent = "Sunucuya ulaşılamıyor";
    $("#baglanti").className = "rozet kirmizi";
  }
}

// ------------------------------------------------------------ canlı sinyal grafiği
// Sinyal hem Canlı sekmesinde hem Veri & Model'de (kalibrasyon sırasında) çizilir
async function sinyalYenile() {
  if (!["canli", "veri"].includes(aktifSekme) || document.hidden) return;
  try {
    const yeni = await api(`/api/sinyal?son=${sonN}`);
    if (yeni.length) {
      if (yeni[0][0] < sonN - 50) sinyal = [];     // cihaz yeniden başladı
      sinyal.push(...yeni);
      sonN = yeni[yeni.length - 1][0];
      if (sinyal.length > 1000) sinyal = sinyal.slice(-1000);
    }
    grafikleriCiz();
  } catch (_) { /* sonraki turda */ }
}

const ETIKET = { L: ["sola bak", "#60a5fa"], R: ["sağa bak", "#f472b6"], C: ["çift kırp", "#a78bfa"],
  T: ["tek kırp", "#fbbf24"], D: ["dinlen", "#4ade80"] };
function grafikleriCiz() {
  document.querySelectorAll("canvas.grafik").forEach((c) => { if (c.offsetParent) grafikCiz(c); });
}
function grafikCiz(c) {
  const oran = window.devicePixelRatio || 1;
  const G = c.clientWidth, Y = +c.dataset.yukseklik || 240;
  c.style.height = Y + "px";
  if (c.width !== G * oran || c.height !== Y * oran) { c.width = G * oran; c.height = Y * oran; }
  const x = c.getContext("2d");
  x.setTransform(oran, 0, 0, oran, 0, 0);
  x.clearRect(0, 0, G, Y);
  const renk = getComputedStyle(document.documentElement).getPropertyValue("--grafik-cizgi").trim() || "#5b9cff";
  const soluk = "#8b9ab0";
  x.font = "600 12px 'Segoe UI', system-ui";
  if (sinyal.length < 2) {
    x.fillStyle = soluk;
    x.textAlign = "center";
    x.font = "600 14px 'Segoe UI', system-ui";
    x.fillText(son?.bagli ? "Sinyal bekleniyor…" : "Cihaz bağlı değil", G / 2, Y / 2);
    x.textAlign = "left";
    return;
  }
  const jiro = !!son?.durum?.mpu;          // baş hareketi şeridi sadece MPU6050 takılıyken çizilir
  const N = 1000, ust = jiro ? Y * 0.78 : Y;
  const e = sinyal.map((s) => s[1]);
  const sirali = [...e].sort((a, b) => a - b);
  const orta = sirali[Math.floor(sirali.length / 2)];
  const yay = Math.max(150, ...e.map((v) => Math.abs(v - orta))) * 1.15;
  const px = (i) => G - (sinyal.length - 1 - i) * (G / N);
  const py = (v) => ust / 2 - (v - orta) / yay * (ust / 2 - 10);
  // yönerge bantları (kalibrasyon / veri toplama sırasında cihazın etiketi)
  let i = 0;
  while (i < sinyal.length) {
    if (sinyal[i][3] === "-") { i++; continue; }
    let j = i;
    while (j < sinyal.length && sinyal[j][3] === sinyal[i][3]) j++;
    const [ad, r] = ETIKET[sinyal[i][3]] || ["", "#4ade80"];
    x.fillStyle = r + "22";
    x.fillRect(px(i), 0, px(j - 1) - px(i), Y);
    x.fillStyle = r;
    x.fillRect(px(i), 0, px(j - 1) - px(i), 3);
    x.fillText(ad, px(i) + 5, 18);
    i = j;
  }
  // ızgara: 1 sn aralık + orta çizgi
  x.strokeStyle = "rgba(255,255,255,.06)";
  x.lineWidth = 1;
  for (let k = sinyal.length - 1; k >= 0; k--) {
    if (sinyal[k][0] % 100 === 0) { x.beginPath(); x.moveTo(px(k), 0); x.lineTo(px(k), Y); x.stroke(); }
  }
  x.strokeStyle = "rgba(255,255,255,.12)";
  x.setLineDash([4, 4]);
  x.beginPath(); x.moveTo(0, ust / 2); x.lineTo(G, ust / 2); x.stroke();
  x.setLineDash([]);
  // EOG: parlak çizgi + altında hafif dolgu
  const yol = new Path2D();
  sinyal.forEach((s, k) => (k ? yol.lineTo(px(k), py(s[1])) : yol.moveTo(px(k), py(s[1]))));
  x.save();
  x.shadowColor = renk;
  x.shadowBlur = 8;
  x.strokeStyle = renk;
  x.lineWidth = 1.8;
  x.lineJoin = "round";
  x.stroke(yol);
  x.restore();
  // jiroskop (alt şerit)
  if (jiro) {
    x.strokeStyle = "#e08a00";
    x.lineWidth = 1.2;
    x.beginPath();
    sinyal.forEach((s, k) => {
      const yy = Y - 4 - Math.min(s[2], 200) / 200 * (Y - ust - 10);
      k ? x.lineTo(px(k), yy) : x.moveTo(px(k), yy);
    });
    x.stroke();
    x.fillStyle = soluk;
    x.fillText("baş hareketi", 8, Y - 6);
  }
  // ölçek ve son değer
  x.fillStyle = soluk;
  x.fillText(`+${Math.round(yay)} mV`, 8, 34);
  x.fillText(`−${Math.round(yay)} mV`, 8, ust - 8);
  x.textAlign = "right";
  x.fillText(`${Math.round(e[e.length - 1])} mV`, G - 8, ust - 8);
  x.textAlign = "left";
}

// ------------------------------------------------------------ mesajlar
async function mesajlarYenile() {
  try {
    const m = await api("/api/mesajlar");
    const bugun = new Date().toISOString().slice(0, 10);
    $("#ist-mesaj").textContent = m.mesajlar.filter((x) => (x.zaman || "").startsWith(bugun)).length;
    $("#ist-hiz").textContent = m.yazma.dakikada_harf != null ? `${m.yazma.dakikada_harf} harf/dk` : "—";
    const kabul = m.olaylar.filter((o) => !o.reddedildi && o.sinif !== "dinlenme").reduce((a, o) => a + o.n, 0);
    $("#ist-hareket").textContent = kabul;
    $("#mesaj-tablo").replaceChildren(...m.mesajlar.map((x) => el("tr", {},
      el("td", {}, x.zaman.replace("T", " ").slice(5, 16)),
      el("td", { class: x.tur === "acil" ? "kotu" : "" }, TUR[x.tur] || x.tur),
      el("td", {}, x.metin + (x.harf && x.sure_ms ? `  (${(x.harf / (x.sure_ms / 60000)).toFixed(1)} harf/dk)` : "")),
      el("td", {}, x.onay_zaman ? `${x.onaylayan} · ${saat(x.onay_zaman)}` :
        x.tur === "acil_iptal" ? "—" : el("button", { class: "btn kucuk", onclick: () => geliyorum(x.id).then(mesajlarYenile) }, "Geliyorum")))));
    $("#uyari-gecmis").replaceChildren(...m.uyarilar.map((u) => el("li", {},
      el("span", { class: "zaman" }, u.zaman.replace("T", " ").slice(5, 16)), el("span", { class: "metin" }, u.metin))));
  } catch (_) { /* sonra */ }
}

// ------------------------------------------------------------ veri & model
// Cihazın ekranındaki yönerge → büyük simge ve kısa açıklama
const YONERGE = {
  "SOLA BAK": ["◀", "Gözünü sola götür, hemen ortaya dön"],
  "SAĞA BAK": ["▶", "Gözünü sağa götür, hemen ortaya dön"],
  "2 KEZ KIRP": ["●●", "Hızlı kırp-kırp: arası 0,7 sn'den kısa"],
  "1 KEZ KIRP": ["●", "Tek, normal bir kırpma"],
  "DİNLEN": ["☺", "Gözler açık, ekrana normal bak"],
  "ORTAYA BAK": ["◎", "Ortadaki noktaya bak"],
  "HAZIR OL": ["◎", "Ortaya bak, yön birazdan çıkacak"],
  "Hazırlanın": ["…", "Ekrana bak, birazdan başlıyor"],
};
function oturumCiz(o) {
  const e = o.ekran || {}, d = o.durum || {};
  $("#oturum-kutu").classList.toggle("gizli", !o.oturum);
  if (o.oturum) {
    const ot = e.oturum || {};
    const yon = e.secili || "—";
    const [ikon, ipucu] = YONERGE[yon] || ["·", ""];
    $("#oturum-ikon").textContent = ikon;
    $("#oturum-ikon").classList.toggle("aktif", ot.faz === 2);       // 2 = yönerge anı (ölçülen kısım)
    $("#oturum-tur").textContent = `${o.oturum.tur === "kalibrasyon" ? "Kalibrasyon" : "Veri toplama"} · ${o.oturum.kisi}`;
    $("#oturum-yonerge").textContent = yon;
    $("#oturum-ipucu").textContent = ipucu;
    $("#oturum-adim").textContent = ot.toplam ? `${ot.sira}/${ot.toplam}` : "—";
    $("#oturum-sure").textContent = sure(o.oturum.sure);
    $("#oturum-ornek").textContent = o.oturum.ornek;
    $("#oturum-cubuk").style.width = ot.toplam ? `${Math.min(100, 100 * ot.sira / ot.toplam)}%` : "0";
  }
  // Son oturumun sonucu (oturum sürerken gizli)
  const s = o.son_oturum, ss = $("#son-oturum");
  ss.classList.toggle("gizli", !s || !!o.oturum);
  if (s && !o.oturum) {
    const tamam = s.sonuc === "tamam", iptal = s.sonuc === "iptal";
    ss.className = "sonuc-serit " + (tamam ? "iyi" : iptal ? "" : "kotu");
    ss.replaceChildren(...[
      el("b", {}, tamam ? "✓ Son oturum tamamlandı" : iptal ? "Son oturum iptal edildi" : "✗ Kalibrasyon tutmadı"),
      el("span", { class: "not", style: "margin:0" }, s.ad),
      s.kal ? el("span", {}, `bakış ${Math.round(s.kal.sakkad)} mV · kırpma ${Math.round(s.kal.kirpma)} mV`) : null,
      s.hata ? el("span", {}, s.hata) : null,
      !tamam && !iptal ? el("a", { href: "#rehber-sorun", class: "not", style: "margin:0",
        onclick: (ev) => { ev.preventDefault(); rehberAc("rehber-sorun"); } }, "Neden olur? →") : null].filter(Boolean));
  }
  // Cihazdaki geçerli kalibrasyon
  const k = d.kal, kutular = [];
  const kutu = (ad, deger, sinif = "", alt = "") => kutular.push(el("div", { class: "kutucuk " + sinif },
    el("span", { class: "k-etiket" }, ad), el("span", { class: "k-deger" }, deger), alt ? el("span", { class: "k-alt" }, alt) : ""));
  if (!o.bagli || !k) kutu("Durum", "Cihaz bağlı değil", "kotu");
  else {
    kutu("Durum", k.gecerli ? "Kişiye uyarlandı" : "Varsayılan", k.gecerli ? "iyi" : "orta", k.gecerli ? "" : "kalibrasyon yap");
    kutu("Bakış genliği", `${k.sakkad} mV`, "bilgi", "sağa/sola bakışın büyüklüğü");
    kutu("Kırpma genliği", `${k.kirpma} mV`, "bilgi");
    const sg = k.gurultu ? k.sakkad / k.gurultu : 0;
    kutu("Sinyal / gürültü", sg ? `${sg.toFixed(0)}×` : "—", sg >= 15 ? "iyi" : sg >= 6 ? "orta" : "kotu",
      `gürültü ${k.gurultu} mV` + (sg && sg < 6 ? " · elektrot temasını kontrol et" : ""));
    const asagi = k.yon * k.isaret < 0;       // ham sinyalde kırpmanın yönü
    kutu("Kırpma yönü", asagi ? "Aşağı" : "Yukarı", asagi ? "iyi" : "orta", asagi ? "elektrotlar doğru" : "elektrotlar aynalanmış olabilir");
    if (d.esik) kutu("Tespit eşiği", `${d.esik} mV`, "", "bunun altındaki hareketler yok sayılır");
  }
  $("#kal-izgara").replaceChildren(...kutular);
  $("#serbest").textContent = o.serbest ? `Serbest kaydı durdur (${o.serbest.ornek} örnek)` : "Serbest kayıt başlat";
  $("#serbest").onclick = async () => { await api("/api/serbest", { acik: !o.serbest }); durumYenile(); kayitlarYenile(); };
}

$("#veri-baslat").addEventListener("click", () => komut({ k: "veri", tekrar: +$("#tekrar").value }));
$("#kisi-kaydet").addEventListener("click", async () => {
  await api("/api/ayarlar", { aktif_kisi: $("#kisi").value.trim() || "denek1" });
  bildir("Denek adı kaydedildi: yeni kayıtlar bu adla saklanır");
});

async function kayitlarYenile() {
  try {
    const k = await api("/api/kayitlar");
    let toplam = 0;
    $("#kayit-tablo").replaceChildren(...k.map((r) => {
      const et = r.bilgi?.etiketli_ornek || {};
      toplam += r.ornek || 0;
      const etMetin = Object.entries(et).map(([a, n]) => `${a} ${Math.round(n / 100)}s`).join(", ");
      return el("tr", { class: kg?.v.ad === r.ad ? "secili" : "" },
        el("td", {}, r.ad), el("td", {}, r.kisi || ""), el("td", {}, r.tur || ""),
        el("td", {}, (r.baslangic || "").replace("T", " ").slice(5, 16)),
        el("td", { class: "sayi" }, sure(Math.round((r.ornek || 0) / 100))),
        el("td", {}, etMetin || "—"),
        el("td", { class: r.durum === "tamam" ? "iyi" : r.durum === "kayitta" ? "orta" : "" }, r.durum || ""),
        el("td", {}, el("button", { class: "btn kucuk", onclick: () => kayitGoster(r.ad) }, "Göster"),
          el("button", { class: "btn kucuk hayalet tehlike", onclick: async () => {
            if (!confirm(`${r.ad} silinsin mi? (dosyası da silinir, geri alınamaz)`)) return;
            await api(`/api/kayitlar/${encodeURIComponent(r.ad)}`, undefined, "DELETE");
            if (kg?.v.ad === r.ad) $("#kg-kapat").click();
            kayitlarYenile();
          } }, "Sil")));
    }));
    $("#kayit-ozet").textContent = k.length ? ` — ${k.length} kayıt, toplam ${sure(Math.round(toplam / 100))}` : " — henüz kayıt yok";
  } catch (_) { /* sonra */ }
}

// ------------------------------------------------------------ kayıt görüntüleyici
// Bir kaydın tamamı (üstte), seçili bölümü (ortada, yakınlaştırılabilir) ve deneme deneme kalibrasyon ölçümleri
const ET = { sol: ["Sola bak", "#60a5fa"], sag: ["Sağa bak", "#f472b6"], cift: ["Çift kırp", "#a78bfa"],
  tek: ["Tek kırp", "#fbbf24"], dinlen: ["Dinlen", "#4ade80"] };
const ET_SIRA = ["sol", "sag", "cift", "tek", "dinlen"];
const SOLUK = "#8b9ab0", KIRMIZI = "#f87171", YESIL = "#4ade80";
let kg = null;                 // { v: sunucu cevabı, bas, gen (penceredeki örnek), secili, tuvaller }

function tuvalHazirla(c) {
  const oran = window.devicePixelRatio || 1;
  const G = c.clientWidth, Y = +c.dataset.yukseklik || 200;
  c.style.height = Y + "px";
  if (c.width !== G * oran || c.height !== Y * oran) { c.width = G * oran; c.height = Y * oran; }
  const x = c.getContext("2d");
  x.setTransform(oran, 0, 0, oran, 0, 0);
  x.clearRect(0, 0, G, Y);
  x.font = "600 11.5px 'Segoe UI', system-ui";
  return [x, G, Y];
}
const ortanca = (a) => { if (!a.length) return 0; const s = [...a].sort((p, q) => p - q); return s[Math.floor(s.length / 2)]; };
function beklenenIsaret(et) {
  const k = kg.v.kal || kg.v.meta?.cihaz_kalibrasyonu;
  if (!k) return 0;
  const i = k.isaret || 1;
  return et === "sol" ? -i : et === "sag" ? i : (et === "cift" || et === "tek") ? (k.yon || 1) * i : 0;
}
const tersMi = (d) => d.tepe != null && beklenenIsaret(d.et) !== 0 && Math.sign(d.tepe) !== beklenenIsaret(d.et);

async function kayitGoster(ad) {
  $("#kg-kart").classList.remove("gizli");
  $("#kg-baslik").textContent = ad;
  $("#kg-alt").textContent = "yükleniyor…";
  try {
    const v = await api(`/api/kayitlar/${encodeURIComponent(ad)}/gorunum`);
    kg = { v, bas: 0, gen: Math.min(v.eog.length, 2000), secili: -1, tuvaller: [] };
    kgOzet();
    kgDenemeler();
    kgCiz();
    kayitlarYenile();
    $("#kg-kart").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    $("#kg-alt").textContent = "Açılamadı: " + e.message;
  }
}
$("#kg-kapat").addEventListener("click", () => { kg = null; $("#kg-kart").classList.add("gizli"); kayitlarYenile(); });

function kgOzet() {
  const { v } = kg, m = v.meta || {};
  $("#kg-alt").textContent = ` ${m.kisi || ""} · ${m.tur || ""} · ${(m.baslangic || "").replace("T", " ").slice(0, 16)}`;
  const cihaz = m.sonuc === "tamam" ? "✓ Oturum başarılı" : m.sonuc === "kalibrasyon_hatasi" ? `✗ Cihaz: ${m.hata || "kalibrasyon tutmadı"}`
    : m.sonuc === "iptal" ? "Oturum iptal edildi" : m.sonuc ? m.sonuc : "Kayıt sürüyor / sonuç yok";
  const yeni = v.kal ? `bugünkü yöntemle yeniden hesap: ✓ bakış ${Math.round(v.kal.sakkad)} mV, kırpma ${Math.round(v.kal.kirpma)} mV`
    : `bugünkü yöntemle yeniden hesap: ✗ ${v.kal_hata}`;
  const s = $("#kg-sonuc");
  s.className = "sonuc-serit " + (v.kal ? "iyi" : "kotu");
  s.replaceChildren(el("b", {}, cihaz), document.createTextNode(" — " + yeni));

  const kutular = [];
  const kutu = (ad, deger, sinif = "", alt = "") => kutular.push(el("div", { class: "kutucuk " + sinif },
    el("span", { class: "k-etiket" }, ad), el("span", { class: "k-deger" }, deger), alt ? el("span", { class: "k-alt" }, alt) : null));
  const deneme = v.denemeler.filter((d) => d.et !== "dinlen");
  const ters = deneme.filter(tersMi).length;
  kutu("Süre", sure(Math.round(v.eog.length / 100)), "bilgi", `${deneme.length} deneme`);
  const ko = v.kopuk_orani * 100;
  kutu("Elektrot kopuk", `%${ko.toFixed(1)}`, ko < 2 ? "iyi" : ko < 10 ? "orta" : "kotu", v.bosluk ? `${v.bosluk} Wi-Fi boşluğu` : "Wi-Fi boşluğu yok");
  const gur = v.kal?.gurultu ?? ortanca(v.denemeler.filter((d) => d.et === "dinlen").map((d) => d.gurultu));
  kutu("Gürültü (dinlenme)", `${gur.toFixed(1)} mV`, gur < 15 ? "iyi" : gur < 30 ? "orta" : "kotu", "düşük olmalı");
  if (v.kal) {
    const so = v.kal.sakkad / Math.max(v.kal.gurultu, 1);
    kutu("Bakış genliği", `${Math.round(v.kal.sakkad)} mV`, so >= 6 ? "iyi" : so >= 4 ? "orta" : "kotu", `sinyal/gürültü ${so.toFixed(1)} (≥4 gerekli)`);
    kutu("Kırpma", `${Math.round(v.kal.kirpma)} mV`, "bilgi", v.kal.yon * v.kal.isaret > 0 ? "yukarı sapıyor" : "aşağı sapıyor");
  }
  kutu("Ters yönde ölçülen", `${ters} / ${deneme.length}`, ters === 0 ? "iyi" : ters <= 2 ? "orta" : "kotu", "kırmızı noktalar");
  const c = m.cihaz_kalibrasyonu;
  if (c) kutu("Cihazın kalibrasyonu", `${c.sakkad} / ${c.kirpma}`, "", `bakış / kırpma mV · gürültü ${c.gurultu}`);
  $("#kg-ozet").replaceChildren(...kutular);
  $("#kg-lejant").replaceChildren(...ET_SIRA.filter((e) => v.bloklar.some((b) => b[2] === e)).map((e) =>
    el("span", {}, el("i", { style: `background:${ET[e][1]}` }), ET[e][0])),
    el("span", {}, el("i", { style: `background:${KIRMIZI}` }), "elektrot kopuk"));
}

function kgCiz() {
  if (!kg) return;
  const { v } = kg, N = v.eog.length;
  if (!N) return;
  const orta = ortanca(v.eog.filter((_, i) => i % 7 === 0));
  // ---- genel bakış: her piksel sütununda min-max
  {
    const [x, G, Y] = tuvalHazirla($("#kg-genel"));
    const sapma = v.eog.filter((_, i) => i % 5 === 0).map((e) => Math.abs(e - orta)).sort((a, b) => a - b);
    const yay = Math.max(100, sapma[Math.floor(sapma.length * 0.995)] || 100) * 1.1;
    const px = (i) => i / N * G, py = (e) => Y / 2 - (e - orta) / yay * (Y / 2 - 4);
    for (const [a, b, et] of v.bloklar) { x.fillStyle = (ET[et]?.[1] || "#888") + "40"; x.fillRect(px(a), 0, Math.max(1, px(b) - px(a)), Y); }
    for (const [a, b] of v.kopuk) { x.fillStyle = KIRMIZI + "66"; x.fillRect(px(a), Y - 6, Math.max(1, px(b) - px(a)), 6); }
    x.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--grafik-cizgi").trim() || "#5b9cff";
    x.lineWidth = 1;
    x.beginPath();
    for (let s = 0; s < G; s++) {
      const a = Math.floor(s / G * N), b = Math.max(a + 1, Math.floor((s + 1) / G * N));
      let mn = Infinity, mx = -Infinity;
      for (let i = a; i < b && i < N; i++) { const e = v.eog[i]; if (e < mn) mn = e; if (e > mx) mx = e; }
      x.moveTo(s + 0.5, py(mx)); x.lineTo(s + 0.5, py(mn) + 0.5);
    }
    x.stroke();
    x.fillStyle = "rgba(255,255,255,.10)"; x.strokeStyle = "rgba(255,255,255,.85)"; x.lineWidth = 1.5;
    x.fillRect(px(kg.bas), 0, px(kg.gen), Y); x.strokeRect(px(kg.bas) + 0.75, 0.75, Math.max(3, px(kg.gen) - 1.5), Y - 1.5);
  }
  // ---- seçili bölüm
  {
    const [x, G, Y] = tuvalHazirla($("#kg-detay"));
    const b0 = kg.bas, b1 = Math.min(N, kg.bas + kg.gen), n = b1 - b0;
    const parca = v.eog.slice(b0, b1);
    const ort = ortanca(parca);
    const yay = Math.max(150, ...parca.map((e) => Math.abs(e - ort))) * 1.12;
    const ust = 22, alt = Y - 18, h = alt - ust;
    const px = (i) => (i - b0) / n * G, py = (e) => ust + h / 2 - (e - ort) / yay * (h / 2);
    for (const [a, b, et] of v.bloklar) {
      if (b < b0 || a > b1) continue;
      const r = ET[et]?.[1] || "#888";
      x.fillStyle = r + "22"; x.fillRect(px(a), 0, px(b) - px(a), Y);
      x.fillStyle = r; x.fillRect(px(a), 0, px(b) - px(a), 3);
      if (px(b) - px(a) > 40) x.fillText(ET[et]?.[0] || et, Math.max(px(a), 0) + 5, 16);
    }
    for (const [a, b] of v.kopuk) {
      if (b < b0 || a > b1) continue;
      x.fillStyle = KIRMIZI + "33"; x.fillRect(px(a), ust, Math.max(2, px(b) - px(a)), h);
      x.fillStyle = KIRMIZI; x.fillRect(px(a), alt - 3, Math.max(2, px(b) - px(a)), 3);
    }
    // ızgara: saniye çizgileri + zaman etiketleri
    const adim = n > 6000 ? 1000 : n > 2500 ? 500 : n > 1000 ? 200 : 100;
    x.strokeStyle = "rgba(255,255,255,.07)"; x.lineWidth = 1; x.fillStyle = SOLUK;
    for (let t = Math.ceil(b0 / adim) * adim; t < b1; t += adim) {
      x.beginPath(); x.moveTo(px(t), ust); x.lineTo(px(t), alt); x.stroke();
      x.fillText(`${(t / 100).toFixed(adim < 100 ? 1 : 0)} s`, px(t) + 3, Y - 5);
    }
    x.strokeStyle = "rgba(255,255,255,.14)"; x.setLineDash([4, 4]);
    x.beginPath(); x.moveTo(0, py(ort)); x.lineTo(G, py(ort)); x.stroke(); x.setLineDash([]);
    // denemelerin ölçüm penceresi, tabanı ve tepesi
    v.denemeler.forEach((d, k) => {
      if (d.tepe == null || d.son < b0 || d.bas > b1) return;
      const sec = k === kg.secili;
      x.fillStyle = sec ? "rgba(255,255,255,.10)" : "rgba(255,255,255,.04)";
      x.fillRect(px(d.bas), ust, px(d.bas + d.olcum) - px(d.bas), h);
      x.strokeStyle = sec ? "#fff" : "rgba(255,255,255,.35)"; x.setLineDash([3, 3]);
      x.beginPath(); x.moveTo(px(d.bas - v.once), py(d.taban)); x.lineTo(px(d.bas + d.olcum), py(d.taban)); x.stroke();
      x.setLineDash([]);
    });
    // sinyal
    const renk = getComputedStyle(document.documentElement).getPropertyValue("--grafik-cizgi").trim() || "#5b9cff";
    x.save(); x.shadowColor = renk; x.shadowBlur = 6; x.strokeStyle = renk; x.lineWidth = 1.6; x.lineJoin = "round";
    x.beginPath();
    if (n > G * 2) {
      for (let s = 0; s < G; s++) {
        const a = b0 + Math.floor(s / G * n), b = Math.max(a + 1, b0 + Math.floor((s + 1) / G * n));
        let mn = Infinity, mx = -Infinity;
        for (let i = a; i < b && i < b1; i++) { const e = v.eog[i]; if (e < mn) mn = e; if (e > mx) mx = e; }
        x.moveTo(s + 0.5, py(mx)); x.lineTo(s + 0.5, py(mn) + 0.5);
      }
    } else {
      parca.forEach((e, i) => (i ? x.lineTo(px(b0 + i), py(e)) : x.moveTo(px(b0 + i), py(e))));
    }
    x.stroke(); x.restore();
    v.denemeler.forEach((d, k) => {
      if (d.tepe == null || d.son < b0 || d.bas > b1) return;
      const xx = px(d.bas + d.yer), yy = py(d.taban + d.tepe), ters = tersMi(d);
      x.fillStyle = ters ? KIRMIZI : YESIL;
      x.beginPath(); x.arc(xx, yy, k === kg.secili ? 6 : 4.5, 0, 7); x.fill();
      x.strokeStyle = "#0008"; x.lineWidth = 1.5; x.stroke();
      if (n < 4000) { x.fillStyle = ters ? KIRMIZI : "#d7e3f2"; x.fillText(`${d.tepe > 0 ? "+" : ""}${Math.round(d.tepe)}`, xx + 7, yy + (d.tepe > 0 ? -4 : 12)); }
    });
    x.fillStyle = SOLUK;
    x.fillText(`±${Math.round(yay)} mV`, 8, ust + 12);
    x.textAlign = "right";
    x.fillText(`${(b0 / 100).toFixed(1)}–${(b1 / 100).toFixed(1)} s / ${(N / 100).toFixed(0)} s`, G - 8, ust + 12);
    x.textAlign = "left";
  }
}

function kgDenemeler() {
  const { v } = kg;
  kg.tuvaller = [];
  const kartlar = ET_SIRA.map((et) => {
    const grup = v.denemeler.map((d, k) => [d, k]).filter(([d]) => d.et === et);
    if (!grup.length) return null;
    const c = el("canvas", { class: "kg-canvas", "data-yukseklik": "170" });
    kg.tuvaller.push([c, et, grup]);
    const degerler = grup.map(([d]) => d.tepe ?? d.gurultu);
    const ters = grup.filter(([d]) => tersMi(d)).length;
    const baslik = et === "dinlen" ? `${grup.length} deneme · gürültü ortanca ${ortanca(degerler).toFixed(1)} mV`
      : `${grup.length} deneme · ortanca ${Math.round(ortanca(degerler))} mV` + (ters ? ` · ${ters} ters` : "");
    return el("div", { class: "kg-deneme" },
      el("h3", {}, el("span", { style: `color:${ET[et][1]}` }, ET[et][0]), el("span", { class: "not" }, baslik)),
      el("div", { class: "grafik-kap" }, c),
      el("div", { class: "cipler" }, ...grup.map(([d, k]) => el("span", {
        class: "cip " + (d.tepe == null ? "" : tersMi(d) ? "kotu" : beklenenIsaret(d.et) ? "iyi" : "") + (k === kg.secili ? " secili" : ""),
        title: `${(d.bas / 100).toFixed(1)}. sn` + (d.kopuk ? ` · elektrot %${Math.round(d.kopuk * 100)} kopuk` : "") + " — tıkla: grafikte göster",
        onclick: () => kgSec(k) }, d.tepe != null ? `${d.tepe > 0 ? "+" : ""}${Math.round(d.tepe)}` : `${d.gurultu}`))));
  }).filter(Boolean);
  $("#kg-denemeler").replaceChildren(...kartlar);
  if (!kartlar.length) $("#kg-denemeler").replaceChildren(el("p", { class: "not" }, "Bu kayıtta yönergeli deneme yok (serbest kayıt)."));
  requestAnimationFrame(kgDenemeleriCiz);
}

function kgDenemeleriCiz() {
  if (!kg) return;
  const { v } = kg;
  for (const [c, et, grup] of kg.tuvaller) {
    const [x, G, Y] = tuvalHazirla(c);
    const once = v.once, uz = Math.min(400, Math.max(...grup.map(([d]) => d.son - d.bas)));
    const egriler = grup.map(([d, k]) => [d, k, v.eog.slice(d.bas - once, d.bas + uz).map((e) => e - d.taban)]);
    const yay = Math.max(80, ...egriler.flatMap(([, , e]) => e.map(Math.abs))) * 1.1;
    const px = (i) => (i + once) / (uz + once) * G, py = (e) => Y / 2 - e / yay * (Y / 2 - 8);
    const olcum = grup[0][0].olcum;
    if (olcum) { x.fillStyle = "rgba(255,255,255,.06)"; x.fillRect(px(0), 0, px(olcum) - px(0), Y); }
    x.strokeStyle = "rgba(255,255,255,.25)"; x.setLineDash([4, 4]);
    x.beginPath(); x.moveTo(0, py(0)); x.lineTo(G, py(0)); x.moveTo(px(0), 0); x.lineTo(px(0), Y); x.stroke(); x.setLineDash([]);
    x.fillStyle = SOLUK;
    x.fillText("yönerge", px(0) + 4, Y - 6);
    for (let t = 100; t < uz; t += 100) x.fillText(`${t / 100} s`, px(t) - 8, Y - 6);
    const renk = ET[et][1];
    for (const [d, k, e] of egriler) {
      const sec = k === kg.secili;
      x.strokeStyle = sec ? "#fff" : renk + (kg.secili >= 0 ? "55" : "aa");
      x.lineWidth = sec ? 2.4 : 1.4;
      x.beginPath();
      e.forEach((val, i) => (i ? x.lineTo(px(i - once), py(val)) : x.moveTo(px(-once), py(val))));
      x.stroke();
    }
    const tepeler = egriler.filter(([d]) => d.tepe != null);
    if (tepeler.length) {
      const o = ortanca(tepeler.map(([d]) => d.tepe));
      x.strokeStyle = "#fff8"; x.setLineDash([2, 3]);
      x.beginPath(); x.moveTo(px(0), py(o)); x.lineTo(G, py(o)); x.stroke(); x.setLineDash([]);
      x.fillStyle = "#fffc"; x.textAlign = "right"; x.fillText(`ortanca ${o > 0 ? "+" : ""}${Math.round(o)}`, G - 6, py(o) + (o > 0 ? -5 : 13));
      x.textAlign = "left";
    }
    for (const [d, k] of tepeler) {
      x.fillStyle = tersMi(d) ? KIRMIZI : YESIL;
      x.beginPath(); x.arc(px(d.yer), py(d.tepe), k === kg.secili ? 5.5 : 3.8, 0, 7); x.fill();
      x.strokeStyle = "#0009"; x.lineWidth = 1.2; x.stroke();
    }
    x.fillStyle = SOLUK; x.fillText(`±${Math.round(yay)} mV`, 6, 14);
  }
}

function kgSec(k) {
  const d = kg.v.denemeler[k];
  kg.secili = k;
  kg.gen = Math.max(800, d.son - d.bas + 400);
  kg.bas = Math.max(0, Math.min(kg.v.eog.length - kg.gen, d.bas - 200));
  kgDenemeler();
  kgCiz();
  $("#kg-detay").scrollIntoView({ behavior: "smooth", block: "center" });
}

// fareyle gezinme: üstteki genel bakışta tıkla/sürükle, ortadakinde sürükle, ikisinde de tekerlekle yakınlaştır
(function () {
  const genel = $("#kg-genel"), detay = $("#kg-detay");
  const sinirla = () => {
    const N = kg.v.eog.length;
    kg.gen = Math.max(200, Math.min(N, Math.round(kg.gen)));
    kg.bas = Math.max(0, Math.min(N - kg.gen, Math.round(kg.bas)));
  };
  const genelden = (ev) => {
    const r = genel.getBoundingClientRect();
    kg.bas = (ev.clientX - r.left) / r.width * kg.v.eog.length - kg.gen / 2;
    sinirla(); kgCiz();
  };
  let surukle = null;
  genel.addEventListener("pointerdown", (ev) => { if (!kg) return; genel.setPointerCapture(ev.pointerId); surukle = "genel"; genelden(ev); });
  detay.addEventListener("pointerdown", (ev) => { if (!kg) return; detay.setPointerCapture(ev.pointerId); surukle = { x: ev.clientX, bas: kg.bas }; });
  window.addEventListener("pointermove", (ev) => {
    if (!kg || !surukle) return;
    if (surukle === "genel") return genelden(ev);
    kg.bas = surukle.bas - (ev.clientX - surukle.x) / detay.clientWidth * kg.gen;
    sinirla(); kgCiz();
  });
  window.addEventListener("pointerup", () => { surukle = null; });
  const yakinlastir = (kat) => {
    if (!kg) return;
    const merkez = kg.bas + kg.gen / 2;
    kg.gen *= kat;
    sinirla();
    kg.bas = merkez - kg.gen / 2;
    sinirla(); kgCiz();
  };
  $("#kg-yakin").addEventListener("click", () => yakinlastir(1 / 1.6));
  $("#kg-uzak").addEventListener("click", () => yakinlastir(1.6));
  $("#kg-tumu").addEventListener("click", () => yakinlastir(1e9));
  // Tekerlek sayfayı kaydırsın; yakınlaştırma Ctrl + tekerlek ile (grafiğin üstünden geçerken sayfa takılmasın)
  for (const c of [genel, detay]) c.addEventListener("wheel", (ev) => {
    if (!kg || !ev.ctrlKey) return;
    ev.preventDefault();
    const r = c.getBoundingClientRect(), oran = (ev.clientX - r.left) / r.width;
    const merkez = c === genel ? oran * kg.v.eog.length : kg.bas + oran * kg.gen;
    const eski = kg.gen;
    kg.gen *= ev.deltaY > 0 ? 1.3 : 1 / 1.3;
    sinirla();
    kg.bas = c === genel ? merkez - kg.gen / 2 : merkez - (merkez - kg.bas) * kg.gen / eski;
    sinirla(); kgCiz();
  }, { passive: false });
})();

const YONTEM = { kural: "Kural tabanlı", rf: "Random Forest (cihazdaki)", cnn: "1D-CNN (float32)", cnn_int8: "1D-CNN (int8, cihazdaki)" };
// Sunucu JSON anahtarlarını alfabetik sıralıyor; tablolar rapor.md'deki sırayla görünsün (bilinmeyen anahtarlar sona)
const SIRA = (sira, nesne) => Object.entries(nesne).sort(([a], [b]) =>
  (sira.indexOf(a) + 1 || sira.length + 1) - (sira.indexOf(b) + 1 || sira.length + 1));
async function modelYenile() {
  try {
    const m = await api("/api/model");
    const g = m.egitim;
    $("#egit").disabled = g.calisiyor;
    $("#egit").textContent = g.calisiyor ? "Eğitiliyor…" : "Eğitimi başlat";
    $("#egit-log").classList.toggle("gizli", !g.log.length);
    $("#egit-log").textContent = g.log.join("\n");
    $("#egit-log").scrollTop = 1e6;
    const r = m.rapor;
    if (!r) return;
    const secilen = r.secilen === "cnn" ? "cnn_int8" : "rf";
    const tablo = (sonuc) => el("div", { class: "tablo-kap" }, el("table", {},
      el("thead", {}, el("tr", {}, ...["Yöntem", "Doğruluk", "Makro F1", "Dinlenme", "Sol", "Sağ", "Çift"].map((h, i) => el("th", { class: i ? "sayi" : "" }, h)))),
      el("tbody", {}, ...SIRA(Object.keys(YONTEM), sonuc).map(([k, v]) => el("tr", { class: k === secilen ? "secilen" : "" },
        el("td", {}, YONTEM[k] || k), el("td", { class: "sayi" }, `%${(100 * v.dogruluk).toFixed(1)}`),
        el("td", { class: "sayi" }, v.makro_f1.toFixed(3)),
        ...v.duyarlilik.map((d) => el("td", { class: "sayi" }, `%${Math.round(100 * d)}`)))))));
    // Oturum, gün ve kişi bazlı sonuçlar (eski raporlarda yalnızca "sonuc" var)
    const bolumler = r.sonuclar ? SIRA(["oturum", "gun", "kisi"], r.sonuclar).map(([, v]) => v)
      : [{ baslik: "", aciklama: r.degerlendirme, sonuc: r.sonuc }];
    const b = r.boyut || {};
    $("#rapor").replaceChildren(
      el("p", { class: "not" }, `${r.tarih} · ${r.veri.oturum} oturum, ${r.veri.kisi} kişi` +
        (r.veri.gun ? `, ${r.veri.gun} kişi-gün` : "") + `, ${r.veri.pencere} pencere` +
        (r.veri.sentetik ? " · SENTETİK VERİ İÇERİR" : "")),
      ...bolumler.flatMap((x) => [
        x.baslik ? el("h3", {}, x.baslik) : null,
        el("p", { class: "not" }, x.sonuc ? x.aciklama : `Yapılamadı: ${x.aciklama}`),
        x.sonuc ? tablo(x.sonuc) : null].filter(Boolean)),
      el("p", { class: "not" }, `Cihaza aktarılan: ${r.model_bilgi}` + (b.cnn_parametre ? ` · CNN ${b.cnn_parametre} parametre, ` +
        `${(b.cnn_float_bayt / 1024).toFixed(1)} KB → int8 ${(b.cnn_int8_bayt / 1024).toFixed(1)} KB` : "") +
        (b.rf_bayt ? ` · RF ${(b.rf_bayt / 1024).toFixed(1)} KB` : "") + (r.aktarildi ? "" : " (aktarılmadı)")),
      el("div", { class: "rapor-resimler" }, ...(r.resimler || []).map((f) => el("img", { src: `/api/model/resim/${f}?t=${Date.now()}`, alt: f }))));
  } catch (_) { /* sonra */ }
}
$("#egit").addEventListener("click", async () => {
  try { await api("/api/egit", { model: $("#egit-model").value }); bildir("Eğitim başladı (birkaç dakika sürer)"); modelYenile(); }
  catch (e) { bildir("Başlatılamadı: " + e.message); }
});

$("#ei-hazirla").addEventListener("click", async () => {
  const b = $("#ei-hazirla"), kutu = $("#ei-sonuc");
  b.disabled = true;
  b.textContent = "Hazırlanıyor…";
  try {
    const r = await api("/api/edge_impulse", {});
    kutu.textContent = r.cikti + (r.ok ? "\n\nŞimdi Studio'da Data acquisition → Upload data: önce training, sonra testing klasörü." : "");
    bildir(r.ok ? "Dosyalar hazır" : "Hazırlanamadı");
  } catch (e) { kutu.textContent = "Hata: " + e.message; }
  kutu.classList.remove("gizli");
  b.disabled = false;
  b.textContent = "Edge Impulse dosyalarını hazırla";
});

// ------------------------------------------------------------ ayarlar
async function ayarlarYukle() {
  const a = await api("/api/ayarlar");
  $("#kisi").value = a.aktif_kisi || "";
  $("#a-sic-alt").value = a.sicaklik_alt;
  $("#a-sic-ust").value = a.sicaklik_ust;
  $("#a-cevrim").value = a.cevrimdisi_uyari_sn;
  $("#a-elektrot").value = a.elektrot_uyari_sn;
  $("#a-acil").value = a.acil_tekrar_sn;
  $("#sistem-bilgi").replaceChildren(
    el("dt", {}, "Cihaz adı"), el("dd", {}, a.cihaz.ad),
    el("dt", {}, "MQTT / keşif"), el("dd", {}, `${a.cihaz.mqtt_portu} / UDP ${a.cihaz.kesif_portu}`),
    el("dt", {}, "Bu panel"), el("dd", {}, location.host),
    el("dt", {}, "Bakıcı adı"), el("dd", {}, el("input", { id: "bakici", value: bakiciAdi(), maxlength: 16,
      onchange: (ev) => { localStorage.setItem("bakici", ev.target.value || "Bakıcı"); bildir("Kaydedildi"); } })));
}
$("#esik-kaydet").addEventListener("click", async () => {
  try {
    await api("/api/ayarlar", { sicaklik_alt: +$("#a-sic-alt").value, sicaklik_ust: +$("#a-sic-ust").value,
      cevrimdisi_uyari_sn: +$("#a-cevrim").value, elektrot_uyari_sn: +$("#a-elektrot").value, acil_tekrar_sn: +$("#a-acil").value });
    $("#esik-sonuc").textContent = "Kaydedildi";
  } catch (e) { $("#esik-sonuc").textContent = e.message; }
});
$("#ses-no").replaceChildren(...SESLER.map((s, i) => el("option", { value: i + 1 }, `${String(i + 1).padStart(4, "0")} · ${s}`)));
$("#ses-cal").addEventListener("click", () => komut({ k: "ses", no: +$("#ses-no").value }));

// ------------------------------------------------------------ zamanlayıcılar
sekmeAc(location.hash.slice(1) || "canli");
durumYenile();
setInterval(durumYenile, 1000);
setInterval(sinyalYenile, 250);
setInterval(() => { if (aktifSekme === "mesajlar") mesajlarYenile(); }, 5000);
setInterval(() => { if (aktifSekme === "veri") { kayitlarYenile(); modelYenile(); } }, 3000);
window.addEventListener("resize", () => { grafikleriCiz(); kgCiz(); kgDenemeleriCiz(); });
