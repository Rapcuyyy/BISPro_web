"""
Endpoint data untuk peta Leaflet.

Semua view mengembalikan GeoJSON (FeatureCollection), jadi di frontend cukup:
    fetch(url).then(r => r.json()).then(data => L.geoJSON(data).addTo(map));

Catatan: GeoJSON menyimpan koordinat sebagai [longitude, latitude].
"""
import math

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .models import PemasokSawit, Toko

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
}

RADIUS_BUMI_KM = 6371.0088
LIMIT_DEFAULT = 5
LIMIT_MAKS = 50


def haversine_km(lat1, lng1, lat2, lng2):
    """Jarak garis lurus antara dua titik di permukaan bumi, dalam kilometer."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * RADIUS_BUMI_KM * math.asin(math.sqrt(a))


def ke_feature(obj, tipe, jarak_km=None):
    properties = {
        "id": obj.pk,
        "tipe": tipe,
        "nama": obj.nama,
        "jenis": obj.get_jenis_display(),
        "alamat": obj.alamat,
        "kota": obj.kota,
        "no_hp": obj.no_hp,
    }
    if jarak_km is not None:
        properties["jarak_km"] = round(jarak_km, 2)
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [obj.longitude, obj.latitude]},
        "properties": properties,
    }


def feature_collection(features):
    return {"type": "FeatureCollection", "features": features}


def error(pesan, status=400):
    return JsonResponse({"error": pesan}, status=status)


@require_GET
def peta(request):
    """GET /location/ : halaman peta. Datanya diambil lewat endpoint api/ di bawah."""
    return render(request, "location/peta.html", {"kota_pilihan": KOTA_PILIHAN})


@require_GET
def daftar_toko(request):
    """GET /location/api/toko/ : semua toko aktif."""
    features = [ke_feature(t, "toko") for t in Toko.objects.filter(aktif=True)]
    return JsonResponse(feature_collection(features))


@require_GET
def daftar_pemasok(request):
    """GET /location/api/pemasok/ : semua pemasok sawit aktif."""
    features = [ke_feature(p, "pemasok") for p in PemasokSawit.objects.filter(aktif=True)]
    return JsonResponse(feature_collection(features))


@require_GET
def terdekat(request):
    """
    GET /location/api/terdekat/?lat=-6.59&lng=106.80&tipe=toko&limit=5

    Mengurutkan lokasi aktif dari yang paling dekat ke titik (lat, lng).
    - tipe : "toko" (default) atau "pemasok"
    - limit: jumlah hasil, 1 sampai 50 (default 5)
    Jarak dihitung garis lurus (haversine), bukan jarak lewat jalan.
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
        ((obj, haversine_km(lat, lng, obj.latitude, obj.longitude)) for obj in model.objects.filter(aktif=True)),
        key=lambda pasangan: pasangan[1],
    )[:limit]

    data = feature_collection([ke_feature(obj, tipe, jarak) for obj, jarak in hasil])
    data["asal"] = {"lat": lat, "lng": lng}
    return JsonResponse(data)
