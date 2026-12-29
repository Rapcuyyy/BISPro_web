// Halaman peta BISPro: daftar toko/pemasok + peta Leaflet.
// Data diambil dari endpoint di Location/views.py (format GeoJSON).
// Desktop: panel kiri + popup Leaflet. HP (<= 860px): peta fixed + bottom sheet berisi daftar/detail.
(function () {
  "use strict";

  const API = window.BISPRO_API;
  const KOTA = JSON.parse(document.getElementById("data-kota").textContent);
  // Dari view peta(): tipe yang punya data aktif (urut toko, pemasok, konsumen, pilot) dan label jenis peternak.
  const CONFIG = JSON.parse(document.getElementById("data-config").textContent);
  const TIPE = CONFIG.tipe;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const mobile = window.matchMedia("(max-width: 860px)");

  const LABEL = { toko: "toko", pemasok: "pemasok sawit", konsumen: "konsumen", pilot: "pilot plant" };
  const LIMIT_DAFTAR = 500; // sama dengan LIMIT_MAKS di views.py, supaya daftar tidak terpotong

  // Bintang untuk pilot plant (dipakai di marker, swatch daftar, dan legenda).
  const SVG_BINTANG =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l2.9 6 6.6.8-4.9 4.5 1.3 6.5L12 17l-5.9 3.3 1.3-6.5-4.9-4.5 6.6-.8z"/></svg>';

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
    tipe: TIPE.length ? TIPE[0].tipe : null, // tab awal: tipe pertama yang punya data
    asal: null,          // { lat, lng, label }
    cache: {},           // tipe -> GeoJSON semua lokasi
    lokasi: new Map(),   // id -> { p, latlng, marker }
    aktifId: null,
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
  L.control.layers({ Peta: osm, Satelit: satelit }, null, { position: "topright" }).addTo(map);

  // Swatch kecil yang bentuknya sama dengan marker tiap tipe.
  function buatSwatch(tipe) {
    const span = document.createElement("span");
    span.className = `swatch swatch-${tipe}`;
    span.setAttribute("aria-hidden", "true");
    if (tipe === "pilot") span.innerHTML = SVG_BINTANG; // SVG statis
    return span;
  }

  // Legenda hanya untuk tipe yang punya data, ditambah penanda lokasi pengguna.
  const legenda = L.control({ position: "bottomleft" });
  legenda.onAdd = () => {
    const div = L.DomUtil.create("div", "legenda");
    const baris = [...TIPE.map((t) => [t.tipe, t.label]), ["asal", "Lokasi kamu"]];
    for (const [tipe, label] of baris) {
      const item = document.createElement("div");
      item.append(buatSwatch(tipe), label);
      div.append(item);
    }
    return div;
  };
  if (TIPE.length) legenda.addTo(map); // tanpa data sama sekali, legenda tidak perlu

  const lapisanLokasi = L.layerGroup().addTo(map);
  let markerAsal = null;

  const ikon = (kelas, ukuran) =>
    L.divIcon({ className: `marker ${kelas}`, html: "<span></span>", iconSize: [ukuran, ukuran] });
  const ikonBintang = (kelas) =>
    L.divIcon({ className: `marker ${kelas}`, html: SVG_BINTANG, iconSize: [26, 26] });
  const IKON = {
    toko: ikon("marker-toko", 22),
    pemasok: ikon("marker-pemasok", 24),
    konsumen: ikon("marker-konsumen", 20),
    pilot: ikonBintang("marker-pilot"),
    asal: ikon("marker-asal", 20),
  };
  const IKON_AKTIF = {
    toko: ikon("marker-toko is-aktif", 22),
    pemasok: ikon("marker-pemasok is-aktif", 24),
    konsumen: ikon("marker-konsumen is-aktif", 20),
    pilot: ikonBintang("marker-pilot is-aktif"),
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
  function isiDetail(p, latlng, { headingId } = {}) {
    const wrap = buat("div");
    const nama = buat(headingId ? "h2" : "p", "popup-nama", p.nama);
    if (headingId) nama.id = headingId;
    wrap.append(nama, buat("p", "popup-jenis", p.jenis));
    // Alamat bisa kosong (konsumen), jadi gabungkan hanya bagian yang terisi.
    const tempat = [p.alamat, p.kota].filter(Boolean).join(", ");
    if (tempat) wrap.append(buat("p", "popup-baris", tempat));
    // Peternak: server sudah membulatkan koordinatnya, jadi titiknya hanya perkiraan.
    const perkiraan = p.tipe === "konsumen" && p.jenis === CONFIG.jenis_peternak;
    if (perkiraan) wrap.append(buat("p", "popup-baris popup-perkiraan", "Lokasi perkiraan (sekitar 1 km)"));
    if (p.no_hp) {
      const baris = buat("p", "popup-baris");
      const tel = buat("a", null, p.no_hp);
      tel.href = `tel:${p.no_hp.replace(/[^\d+]/g, "")}`;
      baris.append("Telp/WA: ", tel);
      wrap.append(baris);
    }
    if (p.jarak_km != null) wrap.append(buat("p", "popup-baris", `Jarak garis lurus ${formatJarak(p.jarak_km)}`));
    if (perkiraan) return wrap; // tidak ada petunjuk arah ke lokasi perkiraan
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

  function tampilkanDetail(id) {
    const data = state.lokasi.get(id);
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
    if (fokus && state.aktifId != null) {
      el.hasil.querySelector(`.hasil-item[data-id="${state.aktifId}"]`)?.focus({ preventScroll: true });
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
  function gambarMarker(geojson, jarakPerId) {
    lapisanLokasi.clearLayers();
    map.closePopup();
    state.lokasi.clear();
    state.aktifId = null;
    for (const f of geojson.features) {
      const [lng, lat] = f.geometry.coordinates;
      const p = { ...f.properties, jarak_km: jarakPerId.get(f.properties.id) };
      const latlng = L.latLng(lat, lng);
      const marker = L.marker(latlng, { icon: IKON[state.tipe], title: p.nama, alt: p.nama })
        .on("click", () => pilih(p.id, { dariMarker: true }));
      marker.addTo(lapisanLokasi);
      state.lokasi.set(p.id, { p, latlng, marker });
    }
  }

  function renderDaftar(features) {
    el.hasil.replaceChildren();
    if (!features.length) {
      el.hasil.append(buat("li", "hasil-kosong", `Belum ada ${LABEL[state.tipe]} yang terdaftar.`));
      return;
    }
    features.forEach((f, i) => {
      const p = f.properties;
      const btn = buat("button", "hasil-item");
      btn.type = "button";
      btn.dataset.id = p.id;
      btn.append(buatSwatch(state.tipe));
      btn.append(buat("span", "hasil-nama", state.asal ? `${i + 1}. ${p.nama}` : p.nama));
      btn.append(buat("span", "hasil-jarak", p.jarak_km != null ? formatJarak(p.jarak_km) : ""));
      btn.append(buat("span", "hasil-meta", `${p.jenis} · ${p.kota}`));
      btn.addEventListener("click", () => pilih(p.id));
      const li = buat("li");
      li.append(btn);
      el.hasil.append(li);
    });
  }

  function tandaiAktif(id) {
    const lama = state.lokasi.get(state.aktifId);
    if (lama) lama.marker.setIcon(IKON[state.tipe]);
    state.aktifId = id;
    const baru = state.lokasi.get(id);
    if (baru) baru.marker.setIcon(IKON_AKTIF[state.tipe]);
    el.hasil.querySelectorAll(".hasil-item").forEach((b) =>
      b.setAttribute("aria-current", Number(b.dataset.id) === id ? "true" : "false")
    );
  }

  // Pilih lokasi dari daftar atau marker.
  function pilih(id, { dariMarker = false } = {}) {
    const data = state.lokasi.get(id);
    if (!data) return;
    tandaiAktif(id);

    if (mobile.matches) {
      tampilkanDetail(id);
      geser(data.latlng, Math.max(map.getZoom(), 13));
      return;
    }

    // Desktop: popup Leaflet seperti sebelumnya
    const bukaPopup = () =>
      L.popup({ offset: [0, -10] }).setLatLng(data.latlng).setContent(isiDetail(data.p, data.latlng)).openOn(map);
    if (dariMarker) {
      el.hasil.querySelector(`.hasil-item[data-id="${id}"]`)
        ?.scrollIntoView({ block: "nearest", behavior: animasi() ? "smooth" : "auto" });
      bukaPopup();
    } else {
      // Buka popup setelah peta selesai bergeser, supaya auto-pan Leaflet menghitung dari posisi akhir
      // (kalau dibuka saat animasi berjalan, popup bisa terpotong di tepi peta).
      map.stop();
      map.once("moveend", bukaPopup);
      geser(data.latlng, Math.max(map.getZoom(), 13));
    }
  }

  function pasBatas(features) {
    const titik = features.map((f) => [f.geometry.coordinates[1], f.geometry.coordinates[0]]);
    if (state.asal) titik.push([state.asal.lat, state.asal.lng]);
    if (!titik.length) return;
    if (titik.length === 1) return geser(L.latLng(titik[0]), 13);
    const bawah = tinggiSheetTerlihat();
    map.fitBounds(titik, {
      paddingTopLeft: [48, 48],
      paddingBottomRight: [48, 48 + bawah],
      maxZoom: 13,
      animate: animasi(),
    });
  }

  // ---------- Alur utama ----------
  async function muat() {
    const reqId = ++state.requestId;
    const tipe = state.tipe;
    el.hasil.setAttribute("aria-busy", "true");
    setStatus(state.asal ? `Mengurutkan ${LABEL[tipe]} dari ${state.asal.label}…` : `Memuat ${LABEL[tipe]}…`);

    try {
      if (!state.cache[tipe]) state.cache[tipe] = await ambilJSON(API[tipe]);
      let daftar = state.cache[tipe].features;
      const jarakPerId = new Map();

      if (state.asal) {
        const q = new URLSearchParams({ lat: state.asal.lat, lng: state.asal.lng, tipe, limit: LIMIT_DAFTAR });
        const terdekat = await ambilJSON(`${API.terdekat}?${q}`);
        daftar = terdekat.features;
        daftar.forEach((f) => jarakPerId.set(f.properties.id, f.properties.jarak_km));
      }
      if (reqId !== state.requestId) return; // ada permintaan yang lebih baru

      tutupDetail({ fokus: false });
      gambarMarker(state.cache[tipe], jarakPerId);
      renderDaftar(daftar);
      pasBatas(state.asal ? daftar.slice(0, 3) : daftar);

      const n = daftar.length;
      if (!n) setStatus("");
      else if (state.asal) setStatus(`${n} ${LABEL[tipe]} diurutkan dari yang terdekat ke ${state.asal.label}.`);
      else setStatus(`${n} ${LABEL[tipe]}. Gunakan lokasi atau pilih kota untuk melihat jarak.`);
    } catch (err) {
      if (reqId !== state.requestId) return;
      setStatus(err.message || "Gagal memuat data. Coba muat ulang halaman.", true);
    } finally {
      if (reqId === state.requestId) el.hasil.removeAttribute("aria-busy");
    }
  }

  function setAsal(lat, lng, label) {
    state.asal = { lat, lng, label };
    if (markerAsal) markerAsal.remove();
    markerAsal = L.marker([lat, lng], { icon: IKON.asal, title: label, alt: label, zIndexOffset: 1000, keyboard: false })
      .bindTooltip(label)
      .addTo(map);
    muat();
  }

  // Toggle Toko / Pemasok
  el.segments.forEach((btn) =>
    btn.addEventListener("click", () => {
      if (btn.dataset.tipe === state.tipe) return;
      state.tipe = btn.dataset.tipe;
      el.segments.forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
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
  if (state.tipe) {
    muat();
  } else {
    // Belum ada data aktif sama sekali: pesan sudah tampil dari template, matikan kontrol pencarian.
    el.panel.classList.add("is-kosong");
    el.btnLokasi.disabled = true;
    el.pilihKota.disabled = true;
    setStatus("");
  }
})();
