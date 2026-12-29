"""
Endpoint data untuk peta Leaflet.

Semua view mengembalikan GeoJSON (FeatureCollection), jadi di frontend cukup:
    fetch(url).then(r => r.json()).then(data => L.geoJSON(data).addTo(map));

Tipe lokasi: toko, pemasok, konsumen, pilot, qc.

Catatan: GeoJSON menyimpan koordinat sebagai [longitude, latitude].
Field catatan bersifat internal dan tidak pernah dikirim.

Privasi konsumen (peta ini publik, titik peternak bisa jadi rumah orang):
- Semua konsumen: no_hp dikirim sebagai string kosong.
- Konsumen tampil_publik=True (usaha): nama, alamat, dan koordinat dikirim apa adanya.
- Konsumen tampil_publik=False: alamat dikirim kosong. Kalau jenisnya peternak, nama diganti
  "Peternak mitra", koordinat dibulatkan ke 2 desimal (sekitar 1 km), presisi diganti
  keterangan perkiraan, dan jarak dihitung dari koordinat yang sudah dibulatkan.
  Koordinat asli tidak pernah keluar dari server. Nama asli hanya terlihat di admin.
"""
import math

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .models import Konsumen, MitraQC, PemasokSawit, PilotPlant, Toko

# Titik awal kalau pengguna tidak mau berbagi lokasi (koordinat pusat kota).
KOTA_PILIHAN = [
    {"nama": "Bogor", "lat": -6.5971, "lng": 106.8060},
    {"nama": "Depok", "lat": -6.4025, "lng": 106.7942},
    {"nama": "Jakarta", "lat": -6.2088, "lng": 106.8456},
    {"nama": "Bekasi", "lat": -6.2383, "lng": 106.9756},
    {"nama": "Tangerang", "lat": -6.1783, "lng": 106.6319},
    {"nama": "Sukabumi", "lat": -6.9277, "lng": 106.9300},
    {"nama": "Serang", "lat": -6.1201, "lng": 106.1503},
]

MODEL_PER_TIPE = {
    "toko": Toko,
    "pemasok": PemasokSawit,
    "konsumen": Konsumen,
    "pilot": PilotPlant,
    "qc": MitraQC,
}

RADIUS_BUMI_KM = 6371.0088
LIMIT_DEFAULT = 5
LIMIT_MAKS = 500

NAMA_PETERNAK_PUBLIK = "Peternak mitra"
JENIS_PILOT = "Pilot plant"
JENIS_QC = "Mitra QC & lab"
# Tipe tanpa field jenis: API mengisi jenis dengan label tetap.
JENIS_TETAP = {"pilot": JENIS_PILOT, "qc": JENIS_QC}
DESIMAL_KOORDINAT_PETERNAK = 2  # sekitar 1 km
PRESISI_DISAMARKAN = "Perkiraan, sekitar 1 km"


def haversine_km(lat1, lng1, lat2, lng2):
    """Jarak garis lurus antara dua titik di permukaan bumi, dalam kilometer."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * RADIUS_BUMI_KM * math.asin(math.sqrt(a))


def is_konsumen_privat(obj, tipe):
    """Konsumen yang belum ditandai tampil_publik: aturan privasi berlaku."""
    return tipe == "konsumen" and not obj.tampil_publik


def is_peternak(obj, tipe):
    """Peternak yang disamarkan (nama, koordinat, presisi). Peternak tampil_publik tidak termasuk."""
    return is_konsumen_privat(obj, tipe) and obj.jenis == Konsumen.Jenis.PETERNAK


def koordinat_publik(obj, tipe):
    """(lat, lng) yang boleh dikirim ke peta. Untuk peternak yang disamarkan: dibulatkan, bukan koordinat asli."""
    if is_peternak(obj, tipe):
        return (
            round(obj.latitude, DESIMAL_KOORDINAT_PETERNAK),
            round(obj.longitude, DESIMAL_KOORDINAT_PETERNAK),
        )
    return obj.latitude, obj.longitude


def ke_feature(obj, tipe, jarak_km=None):
    """
    Satu lokasi sebagai GeoJSON Feature. Semua aturan privasi konsumen diterapkan di sini.
    Field dipilih satu per satu (bukan semua field model), jadi catatan tidak ikut terkirim.
    """
    lat, lng = koordinat_publik(obj, tipe)
    disamarkan = is_peternak(obj, tipe)
    properties = {
        "id": obj.pk,
        "tipe": tipe,
        "kode": obj.kode or "",
        "nama": NAMA_PETERNAK_PUBLIK if disamarkan else obj.nama,
        "jenis": JENIS_TETAP[tipe] if tipe in JENIS_TETAP else obj.get_jenis_display(),
        "alamat": "" if is_konsumen_privat(obj, tipe) else obj.alamat,
        "kota": obj.kota,
        "no_hp": "" if tipe == "konsumen" else obj.no_hp,
        "status_kemitraan": obj.status_kemitraan,
        "presisi": PRESISI_DISAMARKAN if disamarkan else obj.presisi,
    }
    if jarak_km is not None:
        properties["jarak_km"] = round(jarak_km, 2)
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lng, lat]},
        "properties": properties,
    }


def daftar_aktif(tipe):
    """Semua lokasi aktif satu tipe sebagai FeatureCollection."""
    model = MODEL_PER_TIPE[tipe]
    features = [ke_feature(obj, tipe) for obj in model.objects.filter(aktif=True)]
    return JsonResponse(feature_collection(features))


def feature_collection(features):
    return {"type": "FeatureCollection", "features": features}


def error(pesan, status=400):
    return JsonResponse({"error": pesan}, status=status)


# Urutan tab di halaman peta: (tipe, label tab, label layer di kontrol peta).
# Tab berfungsi sebagai saringan; saat halaman dibuka belum ada tab yang dipilih.
PILIHAN_TIPE = [
    ("toko", "Toko BISPro", "Toko BISPro"),
    ("pemasok", "Pemasok bahan", "Pemasok hulu"),
    ("konsumen", "Konsumen", "Konsumen & agen"),
    ("pilot", "Pilot plant", "Pilot plant"),
    ("qc", "QC & lab", "Mitra QC & lab"),
]


@require_GET
def peta(request):
    """
    GET /location/ : halaman peta. Datanya diambil lewat endpoint api/ di bawah.
    Hanya tipe yang punya data aktif yang ditampilkan sebagai tab, layer, dan di legenda.
    """
    tipe_tersedia = [
        {"tipe": tipe, "label": label, "label_layer": label_layer}
        for tipe, label, label_layer in PILIHAN_TIPE
        if MODEL_PER_TIPE[tipe].objects.filter(aktif=True).exists()
    ]
    config = {
        "tipe": tipe_tersedia,
        # Nilai presisi yang dikirim API untuk peternak yang disamarkan (popup: "Lokasi perkiraan",
        # tanpa petunjuk arah). Peternak tampil_publik tidak memakai nilai ini.
        "presisi_disamarkan": PRESISI_DISAMARKAN,
    }
    return render(request, "location/peta.html", {
        "kota_pilihan": KOTA_PILIHAN,
        "tipe_tersedia": tipe_tersedia,
        "config_peta": config,
    })


@require_GET
def daftar_toko(request):
    """GET /location/api/toko/ : semua toko aktif."""
    return daftar_aktif("toko")


@require_GET
def daftar_pemasok(request):
    """GET /location/api/pemasok/ : semua pemasok sawit aktif."""
    return daftar_aktif("pemasok")


@require_GET
def daftar_konsumen(request):
    """GET /location/api/konsumen/ : semua konsumen aktif (dengan aturan privasi)."""
    return daftar_aktif("konsumen")


@require_GET
def daftar_pilot(request):
    """GET /location/api/pilot/ : semua pilot plant aktif."""
    return daftar_aktif("pilot")


@require_GET
def daftar_qc(request):
    """GET /location/api/qc/ : semua mitra QC & lab aktif."""
    return daftar_aktif("qc")


@require_GET
def terdekat(request):
    """
    GET /location/api/terdekat/?lat=-6.59&lng=106.80&tipe=toko&limit=5

    Mengurutkan lokasi aktif dari yang paling dekat ke titik (lat, lng).
    - tipe : "toko" (default), "pemasok", "konsumen", "pilot", atau "qc"
    - limit: jumlah hasil, 1 sampai 500 (default 5)
    Jarak dihitung garis lurus (haversine), bukan jarak lewat jalan.
    Untuk peternak yang disamarkan, jarak dihitung dari koordinat yang sudah dibulatkan.
    """
    try:
        lat = float(request.GET["lat"])
        lng = float(request.GET["lng"])
    except KeyError:
        return error("Parameter lat dan lng wajib diisi.")
    except ValueError:
        return error("lat dan lng harus berupa angka.")
    if not (math.isfinite(lat) and math.isfinite(lng)) or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return error("lat harus di antara -90 dan 90, lng di antara -180 dan 180.")

    tipe = request.GET.get("tipe", "toko")
    model = MODEL_PER_TIPE.get(tipe)
    if model is None:
        return error(f"tipe harus salah satu dari: {', '.join(MODEL_PER_TIPE)}.")

    try:
        limit = int(request.GET.get("limit", LIMIT_DEFAULT))
    except ValueError:
        return error("limit harus berupa bilangan bulat.")
    limit = max(1, min(limit, LIMIT_MAKS))

    hasil = sorted(
        ((obj, haversine_km(lat, lng, *koordinat_publik(obj, tipe))) for obj in model.objects.filter(aktif=True)),
        key=lambda pasangan: pasangan[1],
    )[:limit]

    data = feature_collection([ke_feature(obj, tipe, jarak) for obj, jarak in hasil])
    data["asal"] = {"lat": lat, "lng": lng}
    return JsonResponse(data)
