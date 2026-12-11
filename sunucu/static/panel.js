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
  if (ad === "canli") requestAnimationFrame(grafikCiz);
}
document.querySelectorAll(".sekme-btn").forEach((b) => b.addEventListener("click", () => sekmeAc(b.dataset.sekme)));
// "Adım adım anlatım →" gibi bağlantılar Rehber'deki ilgili bölümü açıp oraya kaydırır
document.querySelectorAll("[data-git]").forEach((a) => a.addEventListener("click", (ev) => {
  ev.preventDefault();
  sekmeAc("rehber");
  const bolum = document.getElementById(a.dataset.git);
  bolum.open = true;
  bolum.scrollIntoView({ behavior: "smooth", block: "start" });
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

  // Cihaz durumu
  const satirlar = [];
  const ekle = (ad, deger, sinif = "") => satirlar.push(el("dt", {}, ad), el("dd", { class: sinif }, deger));
  if (o.bagli) {
    ekle("Elektrot", d.elektrot ? "Temas var" : `TEMAS YOK${d.lo ? ` (LO${d.lo & 1 ? "+" : ""}${d.lo & 2 ? "−" : ""})` : ""}`, d.elektrot ? "iyi" : "kotu");
    ekle("Tanıma", d.sinif === "model" ? `Yapay zekâ (${(d.model || "").toUpperCase()})` : "Kural tabanlı");
    ekle("Kalibrasyon", d.kal?.gecerli ? `bakış ${d.kal.sakkad} mV, kırpma ${d.kal.kirpma} mV` : "yapılmadı", d.kal?.gecerli ? "" : "orta");
    if (d.sic != null) ekle("Oda", `${d.sic} °C, nem %${d.nem}`);
    ekle("Wi-Fi", d.rssi ? `${d.rssi} dBm` : "—", d.rssi < -80 ? "orta" : "");
    ekle("Hoparlör", d.ses ? (d.sessiz ? "sessiz (anahtar)" : "açık") : "bulunamadı", d.ses ? "" : "orta");
    if (d.mpu != null) ekle("Baş sensörü", d.mpu ? "var" : "bulunamadı", d.mpu ? "" : "orta");
    if (d.blynk != null) ekle("Telefon (Blynk)", d.blynk > 0 ? "bağlı" : d.blynk === 0 ? "bağlanamadı" : "kapalı (token yok)",
      d.blynk > 0 ? "iyi" : "orta");
    if (d.pil != null) ekle("Pil", `${d.pil} V`, d.pil < 3.5 ? "kotu" : "");
    ekle("Çalışma", sure(d.calisma));
  } else {
    ekle("Durum", "Cihaz bağlı değil", "kotu");
  }
  $("#cihaz-durum").replaceChildren(...satirlar);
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
  $("#uyarilar").replaceChildren(...(o.uyarilar || []).map((u) => el("li", {},
    el("span", { class: "zaman" }, u.zaman.slice(0, 5)), el("span", { class: "metin" }, u.metin))));
  if (!(o.uyarilar || []).length) $("#uyarilar").replaceChildren(el("li", {}, el("span", { class: "not" }, "Uyarı yok.")));
  // Telefona bildirim yolu yoksa hatırlat (Blynk cihazda, Telegram sunucuda; biri yeterli)
  if (o.bagli && !(d.blynk > 0) && !o.telegram?.ayarli) $("#uyarilar").append(el("li", {}, el("span", { class: "not" },
    "Telefona bildirim gitmiyor: Blynk bağlı değil, Telegram ayarlı değil (Rehber → 6).")));

  oturumCiz(o);
}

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
async function sinyalYenile() {
  if (aktifSekme !== "canli" || document.hidden) return;
  try {
    const yeni = await api(`/api/sinyal?son=${sonN}`);
    if (yeni.length) {
      if (yeni[0][0] < sonN - 50) sinyal = [];     // cihaz yeniden başladı
      sinyal.push(...yeni);
      sonN = yeni[yeni.length - 1][0];
      if (sinyal.length > 1000) sinyal = sinyal.slice(-1000);
    }
    grafikCiz();
  } catch (_) { /* sonraki turda */ }
}

function grafikCiz() {
  const c = $("#grafik");
  const oran = window.devicePixelRatio || 1;
  const G = c.clientWidth, Y = 220;
  if (c.width !== G * oran) { c.width = G * oran; c.height = Y * oran; }
  const x = c.getContext("2d");
  x.setTransform(oran, 0, 0, oran, 0, 0);
  x.clearRect(0, 0, G, Y);
  const stil = getComputedStyle(document.documentElement);
  const renk = stil.getPropertyValue("--vurgu").trim(), soluk = stil.getPropertyValue("--soluk").trim();
  x.font = "12px system-ui";
  if (sinyal.length < 2) {
    x.fillStyle = soluk;
    x.fillText(son?.bagli ? "Sinyal bekleniyor…" : "Cihaz bağlı değil", 12, 24);
    return;
  }
  const jiro = !!son?.durum?.mpu;          // baş hareketi şeridi sadece MPU6050 takılıyken çizilir
  const N = 1000, ust = jiro ? Y * 0.78 : Y - 8;
  const e = sinyal.map((s) => s[1]);
  const sirali = [...e].sort((a, b) => a - b);
  const orta = sirali[Math.floor(sirali.length / 2)];
  let yay = Math.max(150, ...e.map((v) => Math.abs(v - orta))) * 1.15;
  const px = (i) => G - (sinyal.length - 1 - i) * (G / N);
  const py = (v) => ust / 2 - (v - orta) / yay * (ust / 2 - 6);
  // yönerge etiketleri (veri toplama sırasında)
  let i = 0;
  while (i < sinyal.length) {
    if (sinyal[i][3] === "-") { i++; continue; }
    let j = i;
    while (j < sinyal.length && sinyal[j][3] === sinyal[i][3]) j++;
    x.fillStyle = "rgba(21,128,61,.15)";
    x.fillRect(px(i), 0, px(j - 1) - px(i), Y);
    x.fillStyle = "#15803d";
    x.fillText({ L: "sola bak", R: "sağa bak", C: "çift kırp", T: "tek kırp", D: "dinlen" }[sinyal[i][3]] || "", px(i) + 4, 14);
    i = j;
  }
  // ızgara: 1 sn aralık
  x.strokeStyle = "rgba(127,127,127,.18)";
  x.lineWidth = 1;
  for (let k = sinyal.length - 1; k >= 0; k--) {
    if (sinyal[k][0] % 100 === 0) { x.beginPath(); x.moveTo(px(k), 0); x.lineTo(px(k), Y); x.stroke(); }
  }
  x.beginPath(); x.moveTo(0, ust / 2); x.lineTo(G, ust / 2); x.stroke();
  // EOG
  x.strokeStyle = renk;
  x.lineWidth = 1.6;
  x.beginPath();
  sinyal.forEach((s, k) => (k ? x.lineTo(px(k), py(s[1])) : x.moveTo(px(k), py(s[1]))));
  x.stroke();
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
  }
  x.fillStyle = soluk;
  x.fillText(`${Math.round(orta)} mV ± ${Math.round(yay)}`, 8, ust - 6);
  if (jiro) x.fillText("baş hareketi", 8, Y - 6);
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
function oturumCiz(o) {
  const kutu = $("#oturum-kutu");
  const e = o.ekran || {};
  kutu.classList.toggle("gizli", !o.oturum);
  if (o.oturum) {
    const ot = e.oturum || {};
    $("#oturum-yonerge").textContent = e.secili || "—";
    $("#oturum-cubuk").style.width = ot.toplam ? `${Math.min(100, 100 * ot.sira / ot.toplam)}%` : "0";
    $("#oturum-bilgi").textContent = `${o.oturum.tur === "kalibrasyon" ? "Kalibrasyon" : "Veri toplama"} · ${o.oturum.kisi} · ` +
      `deneme ${ot.sira || 0}/${ot.toplam || o.oturum.deneme} · ${sure(o.oturum.sure)} · ${o.oturum.ornek} örnek kaydedildi`;
  }
  const s = o.son_oturum;
  $("#son-oturum").textContent = s ? `Son oturum: ${s.ad} — ${s.sonuc === "tamam" ? "tamamlandı" : s.sonuc}` +
    (s.kal ? ` (bakış ${Math.round(s.kal.sakkad)} mV, kırpma ${Math.round(s.kal.kirpma)} mV)` : "") + (s.hata ? ` · ${s.hata}` : "") : "";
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
      return el("tr", {},
        el("td", {}, r.ad), el("td", {}, r.kisi || ""), el("td", {}, r.tur || ""),
        el("td", {}, (r.baslangic || "").replace("T", " ").slice(5, 16)),
        el("td", { class: "sayi" }, sure(Math.round((r.ornek || 0) / 100))),
        el("td", {}, etMetin || "—"),
        el("td", { class: r.durum === "tamam" ? "iyi" : r.durum === "kayitta" ? "orta" : "" }, r.durum || ""),
        el("td", {}, el("button", { class: "btn kucuk hayalet tehlike", onclick: async () => {
          if (!confirm(`${r.ad} silinsin mi?`)) return;
          await api(`/api/kayitlar/${encodeURIComponent(r.ad)}`, undefined, "DELETE");
          kayitlarYenile();
        } }, "Sil")));
    }));
    $("#kayit-ozet").textContent = k.length ? ` — ${k.length} kayıt, toplam ${sure(Math.round(toplam / 100))}` : " — henüz kayıt yok";
  } catch (_) { /* sonra */ }
}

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
// Botun durumu ve bota yazanlar. Ayarlar açıkken kendiliğinden yenilenir; kullanıcının yazdığı kutulara dokunmaz,
// düğmeler tam basılırken değişmesin diye yalnızca bir şey değiştiyse yeniden çizilir.
let tgSon = "";
function telegramCiz(a) {
  const ekli = (a.telegram_sohbetler || []).map(String);
  const yeni = Object.entries(a.telegram_bulunan || {}).filter(([id]) => !ekli.includes(id));
  const anahtar = JSON.stringify([!!a.telegram_token, a.telegram_bot, a.telegram_hata, ekli, yeni]);
  if (anahtar === tgSon) return;
  tgSon = anahtar;
  const hata = a.telegram_hata ? ` Hata: ${a.telegram_hata}` : "";
  $("#tg-durum").replaceChildren(...(!a.telegram_token ? ["Token girilmedi."] : !a.telegram_bot
    ? [hata ? `Bota ulaşılamadı.${hata}` : "Bot kontrol ediliyor…"]
    : ["Bot bulundu: ", el("a", { href: `https://t.me/${a.telegram_bot}`, target: "_blank", rel: "noopener" }, `@${a.telegram_bot}`), hata]));
  $("#tg-bulunan").replaceChildren(
    yeni.length ? "Bota yazanlar: " : ekli.length ? `${ekli.length} sohbete bildirim gidiyor.` : "Bota henüz kimse yazmadı.",
    ...yeni.map(([id, ad]) => el("button", { class: "btn kucuk", onclick: async () => {
      await api("/api/ayarlar", { telegram_sohbetler: [...ekli, id] });
      $("#tg-sohbetler").value = [...ekli, id].join(", ");
      bildir(`${ad} eklendi`);
      telegramYenile();
    } }, `Ekle: ${ad} (${id})`)));
}
async function telegramYenile() {
  if (aktifSekme !== "ayarlar" || document.hidden) return;
  try { telegramCiz(await api("/api/ayarlar")); } catch (_) { /* sonraki turda */ }
}
async function ayarlarYukle() {
  const a = await api("/api/ayarlar");
  $("#kisi").value = a.aktif_kisi || "";
  $("#tg-token").value = a.telegram_token || "";
  $("#tg-sohbetler").value = (a.telegram_sohbetler || []).join(", ");
  $("#a-sic-alt").value = a.sicaklik_alt;
  $("#a-sic-ust").value = a.sicaklik_ust;
  $("#a-cevrim").value = a.cevrimdisi_uyari_sn;
  $("#a-elektrot").value = a.elektrot_uyari_sn;
  $("#a-acil").value = a.acil_tekrar_sn;
  telegramCiz(a);
  $("#sistem-bilgi").replaceChildren(
    el("dt", {}, "Cihaz adı"), el("dd", {}, a.cihaz.ad),
    el("dt", {}, "MQTT / keşif"), el("dd", {}, `${a.cihaz.mqtt_portu} / UDP ${a.cihaz.kesif_portu}`),
    el("dt", {}, "Bu panel"), el("dd", {}, location.host),
    el("dt", {}, "Bakıcı adı"), el("dd", {}, el("input", { id: "bakici", value: bakiciAdi(), maxlength: 16,
      onchange: (ev) => { localStorage.setItem("bakici", ev.target.value || "Bakıcı"); bildir("Kaydedildi"); } })));
}
$("#tg-kaydet").addEventListener("click", async () => {
  await api("/api/ayarlar", { telegram_token: $("#tg-token").value.trim(),
    telegram_sohbetler: $("#tg-sohbetler").value.split(",").map((s) => s.trim()).filter(Boolean) });
  bildir("Telegram ayarları kaydedildi");
  ayarlarYukle();
});
$("#tg-test").addEventListener("click", async () => {
  const r = await api("/api/telegram/test", {});
  $("#tg-sonuc").textContent = r.ok ? `${r.adet} sohbete gönderildi` : `Gönderilemedi: ${r.hata || "sohbet ekli değil"}`;
});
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
setInterval(telegramYenile, 3000);
setInterval(() => { if (aktifSekme === "veri") { kayitlarYenile(); modelYenile(); } }, 3000);
window.addEventListener("resize", grafikCiz);
