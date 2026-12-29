// Halaman peta BISPro: daftar lokasi + peta Leaflet dengan beberapa layer.
// Data diambil dari endpoint di Location/views.py (format GeoJSON).
// Setiap tipe punya layer sendiri. Tab di panel menyaring peta dan daftar: tanpa tab terpilih semua tipe
// tampil; klik tab = hanya tipe itu; klik tab yang sama lagi = kembali ke semua. Legenda, radius, dan
// lokasi pengguna tidak ikut disaring. Desktop: panel kiri + popup Leaflet. HP (<= 860px): peta fixed + bottom sheet.
(function () {
  "use strict";

  const API = window.BISPRO_API;
  const KOTA = JSON.parse(document.getElementById("data-kota").textContent);
  // Dari view peta(): tipe yang punya data aktif (urut tab) dan nilai presisi peternak yang disamarkan.
  const CONFIG = JSON.parse(document.getElementById("data-config").textContent);
  const TIPE = CONFIG.tipe;
  const INFO_TIPE = new Map(TIPE.map((t) => [t.tipe, t]));
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const mobile = window.matchMedia("(max-width: 860px)");

  const LABEL = {
    toko: "toko", pemasok: "pemasok bahan", konsumen: "konsumen", pilot: "pilot plant", qc: "mitra QC & lab",
  };
  // Urutan layer di kontrol peta dan legenda (berbeda dari urutan tab).
  const URUTAN_LAYER = ["toko", "pilot", "pemasok", "konsumen", "qc"];
  const LIMIT_DAFTAR = 500; // sama dengan LIMIT_MAKS di views.py, supaya daftar tidak terpotong

  // ID hanya unik di dalam satu tipe, jadi kunci marker = tipe + id.
  const kunci = (tipe, id) => `${tipe}:${id}`;

  // Status yang berarti belum bermitra: ditandai jelas di popup.
  const POLA_BELUM_MITRA = /^(calon|prospek)\b/i;
  const POLA_PERLU_KONFIRMASI = /perlu konfirmasi/i;
  // Presisi tingkat area (bukan titik tempat): titiknya perkiraan.
  const POLA_PRESISI_PERKIRAAN = /perkiraan|kecamatan|kabupaten|kota|desa|kelurahan/i;

  // Bentuk SVG: pilot plant = bintang, mitra QC = segitiga (dipakai di marker, swatch, dan legenda).
  const SVG = {
    pilot: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l2.9 6 6.6.8-4.9 4.5 1.3 6.5L12 17l-5.9 3.3 1.3-6.5-4.9-4.5 6.6-.8z"/></svg>',
    qc: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l9.5 16.5h-19z"/></svg>',
  };

  // Warna radius dari token style.css: makin dekat pilot plant makin pekat (hijau tua, hijau, emas).
  // Cincin terluar paling luas, jadi diberi warna paling terang supaya basemap tetap terbaca.
  const token = (nama) => getComputedStyle(document.documentElement).getPropertyValue(nama).trim();
  const WARNA_RADIUS = { 10: "--color-primary-dark", 25: "--color-primary", 50: "--color-gold" };
  const WARNA_RADIUS_CADANGAN = ["--color-gold", "--color-primary", "--color-primary-dark", "--color-accent"];

  const el = {
    panel: document.getElementById("panel"),
    handle: document.getElementById("sheet-handle"),
    sheetBody: document.getElementById("sheet-body"),
    viewDaftar: document.getElementById("view-daftar"),
    detail: document.getElementById("detail"),
    detailIsi: document.getElementById("detail-isi"),
    detailBack: document.getElementById("detail-back"),
    segmented: document.querySelector(".segmented"),
    kosongSemua: document.getElementById("kosong-semua"),
    judul: document.getElementById("panel-judul"),
    segments: document.querySelectorAll(".segment"),
    btnLokasi: document.getElementById("btn-lokasi"),
    pilihKota: document.getElementById("pilih-kota"),
    status: document.getElementById("status"),
    hasil: document.getElementById("hasil"),
  };

  const state = {
    tipe: null,          // tab terpilih; null = belum ada yang dipilih, semua tipe tampil
    asal: null,          // { lat, lng, label }
    janji: {},           // tipe -> Promise GeoJSON (sekali muat, marker digambar sekali)
    lokasi: new Map(),   // kunci "tipe:id" -> { tipe, p, latlng, marker }
    aktif: null,         // kunci lokasi yang sedang dipilih
    requestId: 0,
    sheet: "half",       // peek | half | full (HP saja)
  };

  // ---------- Peta ----------
  // OSM menolak tile tanpa header Referer, sedangkan Django defaultnya Referrer-Policy: same-origin.
  // Kirim origin situs saja (bukan URL lengkap) untuk request tile.
  const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  });
  const satelit = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 19, attribution: "Citra &copy; Esri, Maxar, Earthstar Geographics" }
  );

  const map = L.map("peta", { layers: [osm], zoomControl: true }).setView([-6.55, 106.75], 9);
  const kontrolLayer = L.control.layers({ Peta: osm, Satelit: satelit }, null, { position: "topright" }).addTo(map);

  // Pane khusus radius: di bawah pane marker (600) dan overlay biasa (400), tidak menangkap klik.
  map.createPane("radius");
  map.getPane("radius").style.zIndex = 350;
  map.getPane("radius").style.pointerEvents = "none";

  // Swatch kecil yang bentuknya sama dengan marker tiap tipe.
  function buatSwatch(tipe) {
    const span = document.createElement("span");
    span.className = `swatch swatch-${tipe}`;
    span.setAttribute("aria-hidden", "true");
    if (SVG[tipe]) span.innerHTML = SVG[tipe]; // SVG statis
    return span;
  }

  function swatchRadius(warna) {
    const span = buatSwatch("radius");
    span.style.setProperty("--warna", warna);
    return span;
  }

  // Nama layer di kontrol Leaflet berupa HTML; teks label di-escape lewat outerHTML.
  function namaLayer(swatch, label) {
    const span = document.createElement("span");
    span.className = "layer-nama";
    span.append(swatch, label);
    return span.outerHTML;
  }

  // Satu layerGroup per tipe yang punya data. Semua menyala di awal.
  const lapisan = {};
  for (const tipe of URUTAN_LAYER) {
    const info = INFO_TIPE.get(tipe);
    if (!info) continue; // tipe tanpa data aktif (misalnya toko) tidak dibuatkan layer
    lapisan[tipe] = L.layerGroup().addTo(map);
    kontrolLayer.addOverlay(lapisan[tipe], namaLayer(buatSwatch(tipe), info.label_layer));
  }

  // Legenda: tipe yang punya data, lokasi pengguna, lalu cincin radius (setelah file radius termuat).
  // Dibungkus <details> supaya bisa dilipat; di HP awalnya terlipat agar tidak menutupi peta.
  let legendaIsi = null;
  const legenda = L.control({ position: "bottomleft" });
  legenda.onAdd = () => {
    const div = L.DomUtil.create("div", "legenda");
    const details = document.createElement("details");
    details.open = !mobile.matches;
    legendaIsi = buat("div", "legenda-isi");
    const baris = [
      ...URUTAN_LAYER.filter((t) => INFO_TIPE.has(t)).map((t) => [buatSwatch(t), INFO_TIPE.get(t).label_layer]),
      [buatSwatch("asal"), "Lokasi kamu"],
    ];
    for (const [swatch, label] of baris) {
      const item = buat("div", "legenda-baris");
      item.append(swatch, label);
      legendaIsi.append(item);
    }
    details.append(buat("summary", null, "Legenda"), legendaIsi);
    div.append(details);
    L.DomEvent.disableClickPropagation(div);
    L.DomEvent.disableScrollPropagation(div);
    return div;
  };
  if (TIPE.length) legenda.addTo(map); // tanpa data sama sekali, legenda tidak perlu

  let markerAsal = null;

  const ikon = (kelas, ukuran) =>
    L.divIcon({ className: `marker ${kelas}`, html: "<span></span>", iconSize: [ukuran, ukuran] });
  const ikonSvg = (tipe, kelas, ukuran) =>
    L.divIcon({ className: `marker ${kelas}`, html: SVG[tipe], iconSize: [ukuran, ukuran] });
  const IKON = {
    toko: ikon("marker-toko", 22),
    pemasok: ikon("marker-pemasok", 24),
    konsumen: ikon("marker-konsumen", 20),
    pilot: ikonSvg("pilot", "marker-pilot", 26),
    qc: ikonSvg("qc", "marker-qc", 24),
    asal: ikon("marker-asal", 20),
  };
  const IKON_AKTIF = {
    toko: ikon("marker-toko is-aktif", 22),
    pemasok: ikon("marker-pemasok is-aktif", 24),
    konsumen: ikon("marker-konsumen is-aktif", 20),
    pilot: ikonSvg("pilot", "marker-pilot is-aktif", 26),
    qc: ikonSvg("qc", "marker-qc is-aktif", 24),
  };

  const animasi = () => !reducedMotion.matches;

  // Geser peta ke titik; di HP titiknya ditaruh di tengah area peta yang tidak tertutup sheet.
  function geser(latlng, zoom) {
    const tertutup = tinggiSheetTerlihat();
    if (!tertutup) return map.setView(latlng, zoom, { animate: animasi() });
    const titik = map.project(latlng, zoom).add([0, tertutup / 2]);
    map.setView(map.unproject(titik, zoom), zoom, { animate: animasi() });
  }

  // ---------- Util ----------
  function formatJarak(km) {
    if (km < 1) return `${Math.round(km * 1000)} m`;
    return `${km.toLocaleString("id-ID", { maximumFractionDigits: 1 })} km`;
  }

  function buat(tag, kelas, teks) {
    const node = document.createElement(tag);
    if (kelas) node.className = kelas;
    if (teks != null) node.textContent = teks;
    return node;
  }

  function setStatus(teks, isError = false) {
    el.status.textContent = teks;
    el.status.classList.toggle("is-error", isError);
  }

  async function ambilJSON(url) {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Gagal memuat data (${res.status}).`);
    return data;
  }

  // ---------- Isi detail (dipakai popup desktop & bottom sheet HP) ----------
  function barisStatus(status) {
    const belum = POLA_BELUM_MITRA.test(status);
    const perlu = POLA_PERLU_KONFIRMASI.test(status);
    const baris = buat("p", `popup-status${belum || perlu ? " is-belum" : ""}`);
    baris.append(buat("span", "popup-status-label", "Status"), buat("strong", null, status));
    if (belum) baris.append(buat("span", "popup-status-ket", "belum bermitra"));
    return baris;
  }

  function isiDetail(p, latlng, { headingId } = {}) {
    const wrap = buat("div");
    const nama = buat(headingId ? "h2" : "p", "popup-nama", p.nama);
    if (headingId) nama.id = headingId;
    wrap.append(nama, buat("p", "popup-jenis", p.jenis));
    if (p.status_kemitraan) wrap.append(barisStatus(p.status_kemitraan));
    // Alamat bisa kosong (konsumen), jadi gabungkan hanya bagian yang terisi.
    // Alamat lengkap biasanya sudah memuat kota ("Kota Depok", "Kabupaten Bogor"), jadi kota tidak diulang.
    const namaKota = (p.kota || "").replace(/^Kab\.\s*/, "").toLowerCase();
    const kotaSudahAda = namaKota && (p.alamat || "").toLowerCase().includes(namaKota);
    const tempat = kotaSudahAda ? p.alamat : [p.alamat, p.kota].filter(Boolean).join(", ");
    if (tempat) wrap.append(buat("p", "popup-baris", tempat));

    // Peternak yang disamarkan: server sudah membulatkan koordinatnya.
    const disamarkan = p.presisi && p.presisi === CONFIG.presisi_disamarkan;
    if (disamarkan) {
      wrap.append(buat("p", "popup-baris popup-perkiraan", "Lokasi perkiraan (sekitar 1 km)"));
    } else if (p.presisi) {
      const perkiraan = POLA_PRESISI_PERKIRAAN.test(p.presisi);
      wrap.append(buat("p", `popup-baris${perkiraan ? " popup-perkiraan" : ""}`,
        perkiraan ? `Titik perkiraan: ${p.presisi}` : `Presisi titik: ${p.presisi}`));
    }
    if (p.no_hp) {
      const baris = buat("p", "popup-baris");
      const tel = buat("a", null, p.no_hp);
      tel.href = `tel:${p.no_hp.replace(/[^\d+]/g, "")}`;
      baris.append("Telp/WA: ", tel);
      wrap.append(baris);
    }
    if (p.jarak_km != null) wrap.append(buat("p", "popup-baris", `Jarak garis lurus ${formatJarak(p.jarak_km)}`));
    if (disamarkan) return wrap; // tidak ada petunjuk arah ke lokasi yang disamarkan
    const arah = buat("a", "popup-arah", "Petunjuk arah");
    arah.href = `https://www.google.com/maps/dir/?api=1&destination=${latlng.lat},${latlng.lng}`;
    arah.target = "_blank";
    arah.rel = "noopener";
    wrap.append(arah);
    return wrap;
  }

  // ---------- Bottom sheet (HP) ----------
  function batasSheet() {
    const tinggi = el.panel.getBoundingClientRect().height;
    // "peek" menampilkan pegangan + judul + toggle Toko/Pemasok (atau judul detail).
    const acuan = el.detail.hidden
      ? el.segmented || el.kosongSemua || el.judul
      : el.detailIsi.querySelector(".popup-jenis") || el.detailBack;
    const peek = Math.min(
      tinggi,
      acuan.getBoundingClientRect().bottom - el.panel.getBoundingClientRect().top + el.sheetBody.scrollTop + 14
    );
    return { tinggi, peek, half: Math.max(peek, Math.round(window.innerHeight * 0.5)), full: tinggi };
  }

  function tinggiSheetTerlihat() {
    if (!mobile.matches) return 0;
    const b = batasSheet();
    return b[state.sheet];
  }

  function terapkanSheet(terlihat) {
    const { tinggi } = batasSheet();
    el.panel.style.setProperty("--sheet-y", `${Math.round(tinggi - terlihat)}px`);
    document.documentElement.style.setProperty("--sheet-offset", `${Math.round(terlihat)}px`);
  }

  const LABEL_SHEET = { peek: "Perbesar panel", half: "Perbesar panel ke layar penuh", full: "Perkecil panel" };

  function setSheet(posisi) {
    state.sheet = posisi;
    if (!mobile.matches) return;
    if (posisi === "peek") el.sheetBody.scrollTop = 0;
    terapkanSheet(batasSheet()[posisi]);
    el.handle.setAttribute("aria-expanded", String(posisi !== "peek"));
    el.handle.setAttribute("aria-label", LABEL_SHEET[posisi]);
  }

  const URUTAN_SHEET = ["peek", "half", "full"];

  // Tap / Enter / Space pada pegangan: peek -> half -> full -> peek (bukan hanya drag).
  let abaikanKlik = false;
  el.handle.addEventListener("click", () => {
    if (abaikanKlik) { abaikanKlik = false; return; }
    const i = URUTAN_SHEET.indexOf(state.sheet);
    setSheet(URUTAN_SHEET[(i + 1) % URUTAN_SHEET.length]);
  });

  // Drag pegangan
  el.handle.addEventListener("pointerdown", (e) => {
    if (!mobile.matches || e.button !== 0) return;
    const b = batasSheet();
    const mulaiY = e.clientY;
    const mulaiTerlihat = b[state.sheet];
    let terakhirY = e.clientY, terakhirT = e.timeStamp, kecepatan = 0, terlihat = mulaiTerlihat, digeser = false;

    el.handle.setPointerCapture(e.pointerId);
    document.documentElement.classList.add("is-dragging-sheet");

    const gerak = (ev) => {
      const dy = ev.clientY - mulaiY;
      if (Math.abs(dy) > 4) digeser = true;
      terlihat = Math.min(b.full, Math.max(b.peek, mulaiTerlihat - dy));
      const dt = ev.timeStamp - terakhirT;
      if (dt > 0) kecepatan = (ev.clientY - terakhirY) / dt; // px/ms, positif = ke bawah
      terakhirY = ev.clientY;
      terakhirT = ev.timeStamp;
      terapkanSheet(terlihat);
    };

    const selesai = () => {
      el.handle.removeEventListener("pointermove", gerak);
      el.handle.removeEventListener("pointerup", selesai);
      el.handle.removeEventListener("pointercancel", selesai);
      document.documentElement.classList.remove("is-dragging-sheet");
      if (!digeser) return; // tap biasa: biarkan event click yang menangani
      abaikanKlik = true;
      setTimeout(() => { abaikanKlik = false; }, 0);

      let tujuan;
      if (Math.abs(kecepatan) > 0.5) {
        // Gerakan cepat: lompat ke posisi berikutnya sesuai arah
        const urut = URUTAN_SHEET.filter((k) => (kecepatan > 0 ? b[k] < terlihat : b[k] > terlihat));
        tujuan = kecepatan > 0 ? urut[urut.length - 1] || "peek" : urut[0] || "full";
      } else {
        tujuan = URUTAN_SHEET.reduce((a, k) => (Math.abs(b[k] - terlihat) < Math.abs(b[a] - terlihat) ? k : a));
      }
      setSheet(tujuan);
    };

    el.handle.addEventListener("pointermove", gerak);
    el.handle.addEventListener("pointerup", selesai);
    el.handle.addEventListener("pointercancel", selesai);
  });

  function tampilkanDetail(k) {
    const data = state.lokasi.get(k);
    if (!data) return;
    el.detailIsi.replaceChildren(isiDetail(data.p, data.latlng, { headingId: "detail-judul" }));
    el.detail.setAttribute("aria-labelledby", "detail-judul");
    el.viewDaftar.hidden = true;
    el.detail.hidden = false;
    el.sheetBody.scrollTop = 0;
    setSheet(state.sheet === "full" ? "full" : "half");
    el.detailBack.focus({ preventScroll: true });
  }

  function tutupDetail({ fokus = true } = {}) {
    if (el.detail.hidden) return;
    el.detail.hidden = true;
    el.viewDaftar.hidden = false;
    if (mobile.matches) setSheet("half");
    if (fokus && state.aktif != null) {
      itemDaftar(state.aktif)?.focus({ preventScroll: true });
    }
  }

  el.detailBack.addEventListener("click", () => tutupDetail());
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && mobile.matches && !el.detail.hidden) tutupDetail();
  });

  // Pindah antara HP dan desktop: rapikan state sheet & ukuran peta.
  mobile.addEventListener("change", (e) => {
    if (e.matches) {
      setSheet(state.sheet);
    } else {
      tutupDetail({ fokus: false });
      el.panel.style.removeProperty("--sheet-y");
      document.documentElement.style.removeProperty("--sheet-offset");
    }
    map.invalidateSize();
  });
  window.addEventListener("resize", () => { if (mobile.matches) setSheet(state.sheet); });

  // ---------- Render ----------
  const itemDaftar = (k) => [...el.hasil.querySelectorAll(".hasil-item")].find((b) => b.dataset.kunci === k);

  function gambarMarker(tipe, geojson) {
    for (const f of geojson.features) {
      const [lng, lat] = f.geometry.coordinates;
      const p = { ...f.properties };
      const k = kunci(tipe, p.id);
      const latlng = L.latLng(lat, lng);
      const marker = L.marker(latlng, { icon: IKON[tipe], title: p.nama, alt: p.nama })
        .on("click", () => pilih(k, { dariMarker: true }));
      marker.addTo(lapisan[tipe]);
      state.lokasi.set(k, { tipe, p, latlng, marker });
    }
  }

  // Data satu tipe dimuat sekali saja; marker digambar saat data pertama kali datang.
  function ambilTipe(tipe) {
    if (!state.janji[tipe]) {
      state.janji[tipe] = ambilJSON(API[tipe])
        .then((data) => { gambarMarker(tipe, data); return data; })
        .catch((err) => { delete state.janji[tipe]; throw err; });
    }
    return state.janji[tipe];
  }

  // features boleh campuran beberapa tipe: tipe tiap item diambil dari properties.tipe.
  function renderDaftar(features, label) {
    el.hasil.replaceChildren();
    if (!features.length) {
      el.hasil.append(buat("li", "hasil-kosong", `Belum ada ${label} yang terdaftar.`));
      return;
    }
    features.forEach((f, i) => {
      const p = f.properties;
      const tipe = p.tipe;
      const k = kunci(tipe, p.id);
      const btn = buat("button", "hasil-item");
      btn.type = "button";
      btn.dataset.kunci = k;
      btn.append(buatSwatch(tipe));
      btn.append(buat("span", "hasil-nama", state.asal ? `${i + 1}. ${p.nama}` : p.nama));
      btn.append(buat("span", "hasil-jarak", p.jarak_km != null ? formatJarak(p.jarak_km) : ""));
      btn.append(buat("span", "hasil-meta", `${p.jenis} · ${p.kota}`));
      btn.addEventListener("click", () => pilih(k));
      const li = buat("li");
      li.append(btn);
      el.hasil.append(li);
    });
  }

  function tandaiAktif(k) {
    const lama = state.lokasi.get(state.aktif);
    if (lama) lama.marker.setIcon(IKON[lama.tipe]).setZIndexOffset(0);
    state.aktif = k;
    const baru = state.lokasi.get(k);
    if (baru) baru.marker.setIcon(IKON_AKTIF[baru.tipe]).setZIndexOffset(500); // marker aktif di depan
    el.hasil.querySelectorAll(".hasil-item").forEach((b) =>
      b.setAttribute("aria-current", b.dataset.kunci === k ? "true" : "false")
    );
  }

  // Layer dimatikan lewat kontrol: tutup popup/detail lokasi yang ada di layer itu.
  map.on("overlayremove", (e) => {
    const aktif = state.lokasi.get(state.aktif);
    if (!aktif || lapisan[aktif.tipe] !== e.layer) return;
    map.closePopup();
    tutupDetail({ fokus: false });
    tandaiAktif(null);
  });

  function nyalakanLayer(tipe) {
    if (lapisan[tipe] && !map.hasLayer(lapisan[tipe])) map.addLayer(lapisan[tipe]); // kontrol layer ikut tercentang
  }

  // Saringan tab: tampilkan hanya layer tipe terpilih, atau semua kalau tidak ada tab yang dipilih.
  // Layer radius dan marker lokasi pengguna bukan bagian dari `lapisan`, jadi selalu tetap tampil.
  function terapkanSaringan() {
    for (const [tipe, layer] of Object.entries(lapisan)) {
      const tampil = state.tipe === null || tipe === state.tipe;
      if (tampil && !map.hasLayer(layer)) map.addLayer(layer);
      if (!tampil && map.hasLayer(layer)) map.removeLayer(layer); // popup lokasinya ikut ditutup (overlayremove)
    }
  }

  // Pilih lokasi dari daftar atau marker.
  function pilih(k, { dariMarker = false } = {}) {
    const data = state.lokasi.get(k);
    if (!data) return;
    nyalakanLayer(data.tipe);
    tandaiAktif(k);

    if (mobile.matches) {
      tampilkanDetail(k);
      geser(data.latlng, Math.max(map.getZoom(), 13));
      return;
    }

    // Desktop: popup Leaflet seperti sebelumnya
    const bukaPopup = () =>
      // autoPanPadding: jaga popup tidak tertutup tombol zoom (kiri atas) dan kontrol layer (kanan atas)
      L.popup({ offset: [0, -10], autoPanPadding: [60, 60] })
        .setLatLng(data.latlng).setContent(isiDetail(data.p, data.latlng)).openOn(map);
    if (dariMarker) {
      itemDaftar(k)?.scrollIntoView({ block: "nearest", behavior: animasi() ? "smooth" : "auto" });
      bukaPopup();
    } else {
      // Buka popup setelah peta selesai bergeser, supaya auto-pan Leaflet menghitung dari posisi akhir
      // (kalau dibuka saat animasi berjalan, popup bisa terpotong di tepi peta).
      map.stop();
      map.once("moveend", bukaPopup);
      geser(data.latlng, Math.max(map.getZoom(), 13));
    }
  }

  // Zoom ke titik-titik ([lat, lng]); poligon radius sengaja tidak dihitung.
  function pasBatas(titik, { animate = animasi() } = {}) {
    if (!titik.length) return;
    if (titik.length === 1) return geser(L.latLng(titik[0]), 13);
    const bawah = tinggiSheetTerlihat();
    map.fitBounds(titik, {
      paddingTopLeft: [48, 48],
      paddingBottomRight: [48, 48 + bawah],
      maxZoom: 13,
      animate,
    });
  }

  const titikDari = (features) => features.map((f) => [f.geometry.coordinates[1], f.geometry.coordinates[0]]);

  // ---------- Radius pilot plant ----------
  const ringLuar = (geometry) => (geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates).map((pol) => pol[0]);

  function kotakBatas(ring) {
    const lng = ring.map((c) => c[0]), lat = ring.map((c) => c[1]);
    return [Math.min(...lng), Math.min(...lat), Math.max(...lng), Math.max(...lat)];
  }

  // Lubangi poligon dengan batas luar poligon yang lebih kecil, supaya cincin tidak bertumpuk
  // (tiga lingkaran penuh bertumpuk membuat bagian tengah jauh lebih pekat dari 0.25).
  function lubangi(geometry, dalam) {
    const poligon = (geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates).map((pol) => [...pol]);
    for (const lubang of dalam.flatMap(ringLuar)) {
      const [x1, y1, x2, y2] = kotakBatas(lubang);
      for (const pol of poligon) {
        const [a1, b1, a2, b2] = kotakBatas(pol[0]);
        if (x1 >= a1 && y1 >= b1 && x2 <= a2 && y2 <= b2) pol.push(lubang);
      }
    }
    return { type: "MultiPolygon", coordinates: poligon };
  }

  async function muatRadius() {
    let data;
    try {
      data = await ambilJSON(API.radius);
    } catch (err) {
      // File radius opsional: peta dan marker tetap jalan tanpa layer ini.
      console.warn("Radius pilot plant tidak dimuat:", err.message);
      return;
    }
    const fitur = (data.features || [])
      .filter((f) => f.geometry && /Polygon$/.test(f.geometry.type) && Number.isFinite(f.properties?.radius_km))
      .sort((a, b) => b.properties.radius_km - a.properties.radius_km); // besar ke kecil: 50, 25, 10
    if (!fitur.length) return;

    const radiusUnik = [...new Set(fitur.map((f) => f.properties.radius_km))]; // urut besar ke kecil
    const warna = new Map(radiusUnik.map((r, i) =>
      [r, token(WARNA_RADIUS[r] || WARNA_RADIUS_CADANGAN[i % WARNA_RADIUS_CADANGAN.length])]));

    const lapisanRadius = L.layerGroup();
    for (const f of fitur) {
      const r = f.properties.radius_km;
      const lebihKecil = radiusUnik[radiusUnik.indexOf(r) + 1];
      const dalam = fitur.filter((g) => g.properties.radius_km === lebihKecil).map((g) => g.geometry);
      L.geoJSON({ type: "Feature", properties: {}, geometry: lubangi(f.geometry, dalam) }, {
        pane: "radius",
        interactive: false,
        style: { color: warna.get(r), weight: 1, opacity: 0.7, fillColor: warna.get(r), fillOpacity: 0.25 },
      }).addTo(lapisanRadius);
    }
    lapisanRadius.addTo(map);
    kontrolLayer.addOverlay(lapisanRadius, namaLayer(swatchRadius(warna.get(radiusUnik.at(-1))), "Radius pilot plant"));

    // Legenda dari dalam ke luar: 0–10, 10–25, 25–50 km
    if (!legendaIsi) return;
    [...radiusUnik].reverse().forEach((r, i, urut) => {
      const item = buat("div", "legenda-baris");
      item.append(swatchRadius(warna.get(r)), `${(urut[i - 1] ?? 0).toLocaleString("id-ID")}–${r.toLocaleString("id-ID")} km dari pilot plant`);
      legendaIsi.append(item);
    });
  }

  // ---------- Alur utama ----------
  // Isi daftar untuk saringan saat ini: satu tipe (tab terpilih) atau semua tipe.
  // Kalau ada lokasi asal, hasil terdekat tiap tipe digabung lalu diurutkan dari yang paling dekat.
  // Setiap pemanggilan punya reqId; hasil yang datang terlambat dibuang, jadi klik cepat berkali-kali
  // tidak membuat daftar berbeda dari titik yang tampil.
  async function muat({ pas = true, animate } = {}) {
    const reqId = ++state.requestId;
    const tipe = state.tipe;
    const tipeDimuat = tipe ? [tipe] : TIPE.map((t) => t.tipe);
    const label = tipe ? LABEL[tipe] : "lokasi";
    const asal = state.asal;
    el.hasil.setAttribute("aria-busy", "true");
    setStatus(asal ? `Mengurutkan ${label} dari ${asal.label}…` : `Memuat ${label}…`);

    try {
      let daftar;
      if (asal) {
        const hasil = await Promise.all(tipeDimuat.map(async (t) => {
          await ambilTipe(t); // marker tipe ini harus sudah ada supaya jaraknya bisa dicatat
          const q = new URLSearchParams({ lat: asal.lat, lng: asal.lng, tipe: t, limit: LIMIT_DAFTAR });
          return (await ambilJSON(`${API.terdekat}?${q}`)).features;
        }));
        // sort stabil: jarak sama tetap urut tab
        daftar = hasil.flat().sort((a, b) => a.properties.jarak_km - b.properties.jarak_km);
      } else {
        daftar = (await Promise.all(tipeDimuat.map(ambilTipe))).flatMap((data) => data.features);
      }
      if (reqId !== state.requestId) return; // ada permintaan yang lebih baru

      tutupDetail({ fokus: false });
      map.closePopup();
      tandaiAktif(null);
      if (asal) {
        for (const f of daftar) {
          const data = state.lokasi.get(kunci(f.properties.tipe, f.properties.id));
          if (data) data.p.jarak_km = f.properties.jarak_km;
        }
      }
      renderDaftar(daftar, label);
      if (pas) {
        // Zoom ke titik yang tampil (poligon radius tidak dihitung)
        const titik = titikDari(asal ? daftar.slice(0, 3) : daftar);
        if (asal) titik.push([asal.lat, asal.lng]);
        pasBatas(titik, animate === undefined ? {} : { animate });
      }

      const n = daftar.length;
      if (!n) setStatus("");
      else if (asal) setStatus(`${n} ${label} diurutkan dari yang terdekat ke ${asal.label}.`);
      else setStatus(`${n} ${label}. Gunakan lokasi atau pilih kota untuk melihat jarak.`);
    } catch (err) {
      if (reqId !== state.requestId) return;
      setStatus(err.message || "Gagal memuat data. Coba muat ulang halaman.", true);
    } finally {
      if (reqId === state.requestId) el.hasil.removeAttribute("aria-busy");
    }
  }

  function setAsal(lat, lng, label) {
    state.asal = { lat, lng, label };
    // Jarak lama (dari titik asal sebelumnya) tidak berlaku lagi
    for (const data of state.lokasi.values()) delete data.p.jarak_km;
    if (markerAsal) markerAsal.remove();
    markerAsal = L.marker([lat, lng], { icon: IKON.asal, title: label, alt: label, zIndexOffset: 1000, keyboard: false })
      .bindTooltip(label)
      .addTo(map);
    muat();
  }

  // Tab sebagai saringan: klik tab = hanya tipe itu; klik tab yang sama lagi = lepas, semua tipe tampil;
  // klik tab lain = langsung pindah. Lokasi asal tidak dihapus.
  el.segments.forEach((btn) =>
    btn.addEventListener("click", () => {
      state.tipe = state.tipe === btn.dataset.tipe ? null : btn.dataset.tipe;
      el.segments.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tipe === state.tipe)));
      terapkanSaringan(); // peta langsung ikut; daftar menyusul lewat muat() (yang terlambat dibuang)
      muat();
    })
  );

  // Lokasi pengguna (izin baru diminta saat tombol diklik)
  el.btnLokasi.addEventListener("click", () => {
    if (!("geolocation" in navigator)) {
      setStatus("Browser ini tidak mendukung lokasi. Pilih kota di bawah.", true);
      return;
    }
    el.btnLokasi.disabled = true;
    setStatus("Mencari lokasimu…");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        el.btnLokasi.disabled = false;
        el.pilihKota.value = "";
        setAsal(pos.coords.latitude, pos.coords.longitude, "lokasi kamu");
      },
      (err) => {
        el.btnLokasi.disabled = false;
        const pesan = {
          1: "Izin lokasi ditolak. Kamu bisa memilih kota di bawah.",
          2: "Lokasi tidak bisa ditentukan. Coba lagi atau pilih kota.",
          3: "Waktu mencari lokasi habis. Coba lagi atau pilih kota.",
        };
        setStatus(pesan[err.code] || "Lokasi tidak tersedia. Pilih kota di bawah.", true);
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  });

  // Cadangan: pilih kota
  el.pilihKota.addEventListener("change", () => {
    const kota = KOTA[el.pilihKota.value];
    if (kota) setAsal(kota.lat, kota.lng, kota.nama);
  });

  setSheet(state.sheet);
  if (TIPE.length) {
    muat({ animate: false }); // semua tipe: daftar gabungan + zoom awal ke semua titik
    muatRadius();
  } else {
    // Belum ada data aktif sama sekali: pesan sudah tampil dari template, matikan kontrol pencarian.
    el.panel.classList.add("is-kosong");
    el.btnLokasi.disabled = true;
    el.pilihKota.disabled = true;
    setStatus("");
  }
})();
