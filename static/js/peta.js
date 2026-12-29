// Halaman peta BISPro: daftar toko/pemasok + peta Leaflet.
// Data diambil dari endpoint di Location/views.py (format GeoJSON).
(function () {
  "use strict";

  const API = window.BISPRO_API;
  const KOTA = JSON.parse(document.getElementById("data-kota").textContent);
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  const LABEL = { toko: "toko", pemasok: "pemasok sawit" };

  const el = {
    segments: document.querySelectorAll(".segment"),
    btnLokasi: document.getElementById("btn-lokasi"),
    pilihKota: document.getElementById("pilih-kota"),
    status: document.getElementById("status"),
    hasil: document.getElementById("hasil"),
  };

  const state = {
    tipe: "toko",
    asal: null,          // { lat, lng, label }
    cache: {},           // tipe -> GeoJSON semua lokasi
    markers: new Map(),  // id -> L.marker
    aktifId: null,
    requestId: 0,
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

  const legenda = L.control({ position: "bottomleft" });
  legenda.onAdd = () => {
    const div = L.DomUtil.create("div", "legenda");
    div.innerHTML =
      '<div><span class="swatch swatch-toko"></span>Toko BISPro</div>' +
      '<div><span class="swatch swatch-pemasok"></span>Pemasok sawit</div>' +
      '<div><span class="swatch swatch-asal"></span>Lokasi kamu</div>';
    return div;
  };
  legenda.addTo(map);

  const lapisanLokasi = L.layerGroup().addTo(map);
  let markerAsal = null;

  const ikon = (kelas, ukuran) =>
    L.divIcon({ className: `marker ${kelas}`, html: "<span></span>", iconSize: [ukuran, ukuran] });
  const IKON = { toko: ikon("marker-toko", 22), pemasok: ikon("marker-pemasok", 24), asal: ikon("marker-asal", 20) };
  const IKON_AKTIF = { toko: ikon("marker-toko is-aktif", 22), pemasok: ikon("marker-pemasok is-aktif", 24) };

  const geser = (latlng, zoom) => map.setView(latlng, zoom, { animate: !reducedMotion.matches });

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

  // ---------- Popup ----------
  function isiPopup(p) {
    const wrap = buat("div");
    wrap.append(buat("p", "popup-nama", p.nama), buat("p", "popup-jenis", p.jenis));
    wrap.append(buat("p", "popup-baris", `${p.alamat}, ${p.kota}`));
    if (p.no_hp) {
      const baris = buat("p", "popup-baris");
      const tel = buat("a", null, p.no_hp);
      tel.href = `tel:${p.no_hp.replace(/[^\d+]/g, "")}`;
      baris.append("Telp/WA: ", tel);
      wrap.append(baris);
    }
    if (p.jarak_km != null) wrap.append(buat("p", "popup-baris", `Jarak garis lurus ${formatJarak(p.jarak_km)}`));
    return wrap;
  }

  function tambahArah(wrap, lat, lng) {
    const arah = buat("a", "popup-arah", "Petunjuk arah");
    arah.href = `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}`;
    arah.target = "_blank";
    arah.rel = "noopener";
    wrap.append(arah);
  }

  // ---------- Render ----------
  function gambarMarker(geojson, jarakPerId) {
    lapisanLokasi.clearLayers();
    state.markers.clear();
    state.aktifId = null;
    for (const f of geojson.features) {
      const [lng, lat] = f.geometry.coordinates;
      const p = { ...f.properties, jarak_km: jarakPerId.get(f.properties.id) };
      const popup = isiPopup(p);
      tambahArah(popup, lat, lng);
      const m = L.marker([lat, lng], { icon: IKON[state.tipe], title: p.nama, alt: p.nama })
        .bindPopup(popup)
        .on("click", () => tandaiAktif(p.id, { dariMarker: true }));
      m.addTo(lapisanLokasi);
      state.markers.set(p.id, m);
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
      btn.append(buat("span", `swatch swatch-${state.tipe}`));
      btn.firstChild.setAttribute("aria-hidden", "true");
      btn.append(buat("span", "hasil-nama", state.asal ? `${i + 1}. ${p.nama}` : p.nama));
      btn.append(buat("span", "hasil-jarak", p.jarak_km != null ? formatJarak(p.jarak_km) : ""));
      btn.append(buat("span", "hasil-meta", `${p.jenis} · ${p.kota}`));
      btn.addEventListener("click", () => tandaiAktif(p.id, { buka: true }));
      const li = buat("li");
      li.append(btn);
      el.hasil.append(li);
    });
  }

  function tandaiAktif(id, { buka = false, dariMarker = false } = {}) {
    if (state.aktifId != null && state.markers.has(state.aktifId)) {
      state.markers.get(state.aktifId).setIcon(IKON[state.tipe]);
    }
    state.aktifId = id;
    const marker = state.markers.get(id);
    if (marker) marker.setIcon(IKON_AKTIF[state.tipe]);

    el.hasil.querySelectorAll(".hasil-item").forEach((b) => {
      const aktif = Number(b.dataset.id) === id;
      b.setAttribute("aria-current", aktif ? "true" : "false");
      if (aktif && dariMarker && window.matchMedia("(min-width: 861px)").matches) {
        b.scrollIntoView({ block: "nearest", behavior: reducedMotion.matches ? "auto" : "smooth" });
      }
    });

    if (buka && marker) {
      geser(marker.getLatLng(), Math.max(map.getZoom(), 13));
      marker.openPopup();
    }
  }

  function pasBatas(features) {
    const titik = features.map((f) => [f.geometry.coordinates[1], f.geometry.coordinates[0]]);
    if (state.asal) titik.push([state.asal.lat, state.asal.lng]);
    if (!titik.length) return;
    if (titik.length === 1) return geser(titik[0], 13);
    map.fitBounds(titik, { padding: [48, 48], maxZoom: 13, animate: !reducedMotion.matches });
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
        const q = new URLSearchParams({ lat: state.asal.lat, lng: state.asal.lng, tipe, limit: 50 });
        const terdekat = await ambilJSON(`${API.terdekat}?${q}`);
        daftar = terdekat.features;
        daftar.forEach((f) => jarakPerId.set(f.properties.id, f.properties.jarak_km));
      }
      if (reqId !== state.requestId) return; // ada permintaan yang lebih baru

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

  muat();
})();
