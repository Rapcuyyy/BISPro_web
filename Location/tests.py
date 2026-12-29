import json

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Konsumen, PemasokSawit, PilotPlant, Toko
from .views import LIMIT_MAKS, haversine_km

# Titik asal pengujian: pusat Kota Bogor.
BOGOR = {"lat": -6.5971, "lng": 106.8060}

# Koordinat asli peternak sengaja punya banyak desimal supaya kebocoran mudah dideteksi.
PETERNAK_LAT, PETERNAK_LNG = -6.66789, 106.85432
PETERNAK_LAT_BULAT, PETERNAK_LNG_BULAT = -6.67, 106.85


def buat(model, nama, lat, lng, **extra):
    data = {"nama": nama, "alamat": f"Jl. {nama} No. 1", "kota": "Bogor", "no_hp": "0812-0000-0000",
            "latitude": lat, "longitude": lng}
    data.update(extra)
    return model.objects.create(**data)


class DataLokasiMixin:
    @classmethod
    def setUpTestData(cls):
        # Toko: urutan jarak dari Bogor -> A (dekat), C (Depok), B (Jakarta)
        buat(Toko, "Toko A Bogor", -6.5950, 106.7970, jenis=Toko.Jenis.TOKO)
        buat(Toko, "Toko B Jakarta", -6.2088, 106.8456, jenis=Toko.Jenis.AGEN)
        buat(Toko, "Toko C Depok", -6.4025, 106.7942, jenis=Toko.Jenis.KOPERASI)
        buat(Toko, "Toko D Nonaktif", -6.5971, 106.8060, aktif=False)

        buat(PemasokSawit, "Pemasok Sukabumi", -6.9277, 106.9300, jenis=PemasokSawit.Jenis.PKS)
        buat(PemasokSawit, "Pemasok Nonaktif", -6.6, 106.8, aktif=False)

        buat(PilotPlant, "Pilot Citayam", -6.4480, 106.8020)
        buat(PilotPlant, "Pilot Nonaktif", -6.5, 106.8, aktif=False)

        cls.peternak = buat(Konsumen, "Pak Budi Rahasia", PETERNAK_LAT, PETERNAK_LNG,
                            jenis=Konsumen.Jenis.PETERNAK, alamat="Jl. Rumah Pak Budi 7", no_hp="0812-1111-2222")
        cls.feedmill = buat(Konsumen, "Feedmill Cikarang", -6.31234, 107.14567,
                            jenis=Konsumen.Jenis.FEEDMILL, alamat="Kawasan Industri Blok A", no_hp="021-555-0000")
        buat(Konsumen, "Konsumen Nonaktif", -6.6, 106.8, jenis=Konsumen.Jenis.KTT, aktif=False)

    def get_json(self, nama_url, params=None):
        r = self.client.get(reverse(nama_url), params or {})
        self.assertEqual(r.status_code, 200, r.content)
        return r, r.json()

    @staticmethod
    def nama_fitur(data):
        return [f["properties"]["nama"] for f in data["features"]]


class EndpointDaftarTest(DataLokasiMixin, TestCase):
    def test_api_toko_format_lama_tidak_berubah(self):
        _, data = self.get_json("location:api_toko")
        self.assertEqual(data["type"], "FeatureCollection")
        self.assertEqual(self.nama_fitur(data), ["Toko A Bogor", "Toko B Jakarta", "Toko C Depok"])
        f = data["features"][0]
        self.assertEqual(f["type"], "Feature")
        self.assertEqual(f["geometry"], {"type": "Point", "coordinates": [106.7970, -6.5950]})  # [lng, lat]
        self.assertEqual(set(f["properties"]), {"id", "tipe", "nama", "jenis", "alamat", "kota", "no_hp"})
        self.assertEqual(f["properties"]["tipe"], "toko")
        self.assertEqual(f["properties"]["jenis"], "Toko pakan")
        self.assertEqual(f["properties"]["no_hp"], "0812-0000-0000")

    def test_api_pemasok(self):
        _, data = self.get_json("location:api_pemasok")
        self.assertEqual(self.nama_fitur(data), ["Pemasok Sukabumi"])
        self.assertEqual(data["features"][0]["properties"]["jenis"], "Pabrik kelapa sawit (PKS)")

    def test_api_pilot_tanpa_jenis(self):
        _, data = self.get_json("location:api_pilot")
        self.assertEqual(self.nama_fitur(data), ["Pilot Citayam"])
        p = data["features"][0]["properties"]
        self.assertEqual(p["tipe"], "pilot")
        self.assertEqual(p["jenis"], "Pilot plant")
        self.assertEqual(p["alamat"], "Jl. Pilot Citayam No. 1")

    def test_api_konsumen(self):
        _, data = self.get_json("location:api_konsumen")
        self.assertEqual(len(data["features"]), 2)
        self.assertEqual({f["properties"]["tipe"] for f in data["features"]}, {"konsumen"})

    def test_data_nonaktif_tidak_tampil(self):
        for nama_url in ("location:api_toko", "location:api_pemasok", "location:api_konsumen", "location:api_pilot"):
            r, _ = self.get_json(nama_url)
            self.assertNotContains(r, "Nonaktif")
        r, _ = self.get_json("location:api_terdekat", {**BOGOR, "limit": LIMIT_MAKS})
        self.assertNotContains(r, "Nonaktif")

    def test_hanya_get(self):
        for nama_url in ("location:api_toko", "location:api_konsumen", "location:api_pilot", "location:api_terdekat"):
            self.assertEqual(self.client.post(reverse(nama_url)).status_code, 405)


class TerdekatTest(DataLokasiMixin, TestCase):
    def test_urutan_terdekat(self):
        _, data = self.get_json("location:api_terdekat", BOGOR)
        self.assertEqual(self.nama_fitur(data), ["Toko A Bogor", "Toko C Depok", "Toko B Jakarta"])
        jarak = [f["properties"]["jarak_km"] for f in data["features"]]
        self.assertEqual(jarak, sorted(jarak))
        self.assertEqual(data["asal"], BOGOR)

    def test_tipe_baru_di_terdekat(self):
        _, data = self.get_json("location:api_terdekat", {**BOGOR, "tipe": "pilot"})
        self.assertEqual(self.nama_fitur(data), ["Pilot Citayam"])
        self.assertEqual(data["features"][0]["properties"]["jenis"], "Pilot plant")
        _, data = self.get_json("location:api_terdekat", {**BOGOR, "tipe": "konsumen"})
        # Peternak (Ciawi) lebih dekat ke Bogor daripada feedmill (Cikarang)
        self.assertEqual(self.nama_fitur(data), ["Peternak mitra", "Feedmill Cikarang"])

    def test_limit(self):
        _, data = self.get_json("location:api_terdekat", {**BOGOR, "limit": 1})
        self.assertEqual(len(data["features"]), 1)

    def test_limit_maks_500(self):
        self.assertEqual(LIMIT_MAKS, 500)
        Toko.objects.bulk_create(
            Toko(nama=f"Toko massal {i:03}", alamat="x", kota="Bogor", latitude=-6.6, longitude=106.8)
            for i in range(LIMIT_MAKS + 10)
        )
        _, data = self.get_json("location:api_terdekat", {**BOGOR, "limit": 10000})
        self.assertEqual(len(data["features"]), LIMIT_MAKS)

    def test_tipe_tidak_valid(self):
        r = self.client.get(reverse("location:api_terdekat"), {**BOGOR, "tipe": "gudang"})
        self.assertEqual(r.status_code, 400)
        pesan = r.json()["error"]
        for tipe in ("toko", "pemasok", "konsumen", "pilot"):
            self.assertIn(tipe, pesan)

    def test_input_salah(self):
        for params in ({}, {"lat": "abc", "lng": 1}, {"lat": 100, "lng": 1}, {"lat": "nan", "lng": 1},
                       {**BOGOR, "limit": "x"}):
            r = self.client.get(reverse("location:api_terdekat"), params)
            self.assertEqual(r.status_code, 400, params)
            self.assertIn("error", r.json())


class PrivasiKonsumenTest(DataLokasiMixin, TestCase):
    """Aturan privasi harus berlaku di server, di semua endpoint yang mengirim konsumen."""

    def respons_konsumen(self):
        """Respons api/konsumen/ dan api/terdekat/?tipe=konsumen."""
        yield self.get_json("location:api_konsumen")
        yield self.get_json("location:api_terdekat", {**BOGOR, "tipe": "konsumen", "limit": LIMIT_MAKS})

    def fitur(self, data, tipe_jenis):
        """Cari fitur peternak atau feedmill berdasarkan id."""
        obj = self.peternak if tipe_jenis == "peternak" else self.feedmill
        return next(f for f in data["features"] if f["properties"]["id"] == obj.pk)

    def test_semua_konsumen_tanpa_alamat_dan_no_hp(self):
        for r, data in self.respons_konsumen():
            for f in data["features"]:
                self.assertEqual(f["properties"]["alamat"], "")
                self.assertEqual(f["properties"]["no_hp"], "")
            raw = r.content.decode()
            for bocor in ("Jl. Rumah Pak Budi", "0812-1111-2222", "Kawasan Industri", "021-555-0000"):
                self.assertNotIn(bocor, raw)

    def test_konsumen_non_peternak_tetap_bernama_dan_koordinat_asli(self):
        for _, data in self.respons_konsumen():
            f = self.fitur(data, "feedmill")
            self.assertEqual(f["properties"]["nama"], "Feedmill Cikarang")
            self.assertEqual(f["properties"]["jenis"], "Pabrik pakan (feedmill)")
            self.assertEqual(f["geometry"]["coordinates"], [107.14567, -6.31234])

    def test_peternak_nama_disamarkan(self):
        for r, data in self.respons_konsumen():
            f = self.fitur(data, "peternak")
            self.assertEqual(f["properties"]["nama"], "Peternak mitra")
            self.assertEqual(f["properties"]["jenis"], "Peternak mandiri")
            self.assertNotIn("Pak Budi", r.content.decode())

    def test_peternak_koordinat_dibulatkan_dan_asli_tidak_terkirim(self):
        for r, data in self.respons_konsumen():
            f = self.fitur(data, "peternak")
            self.assertEqual(f["geometry"]["coordinates"], [PETERNAK_LNG_BULAT, PETERNAK_LAT_BULAT])
            raw = r.content.decode()
            self.assertNotIn(str(PETERNAK_LAT), raw)
            self.assertNotIn(str(PETERNAK_LNG), raw)
            # bentuk lain yang bisa bocor (misal dibulatkan ke 3-4 desimal)
            for bocor in ("-6.6679", "-6.668", "106.8543", "106.854"):
                self.assertNotIn(bocor, raw)

    def test_jarak_peternak_dari_koordinat_bulat(self):
        _, data = self.get_json("location:api_terdekat", {**BOGOR, "tipe": "konsumen"})
        f = self.fitur(data, "peternak")
        jarak_bulat = round(haversine_km(BOGOR["lat"], BOGOR["lng"], PETERNAK_LAT_BULAT, PETERNAK_LNG_BULAT), 2)
        jarak_asli = round(haversine_km(BOGOR["lat"], BOGOR["lng"], PETERNAK_LAT, PETERNAK_LNG), 2)
        self.assertNotEqual(jarak_bulat, jarak_asli)  # pastikan tes ini memang membedakan keduanya
        self.assertEqual(f["properties"]["jarak_km"], jarak_bulat)

    def test_data_asli_tetap_utuh_di_database(self):
        self.client.get(reverse("location:api_konsumen"))
        self.peternak.refresh_from_db()
        self.assertEqual(self.peternak.nama, "Pak Budi Rahasia")
        self.assertEqual((self.peternak.latitude, self.peternak.longitude), (PETERNAK_LAT, PETERNAK_LNG))
        self.assertEqual(self.peternak.no_hp, "0812-1111-2222")

    def test_toko_dan_pemasok_tidak_terkena_aturan_privasi(self):
        _, data = self.get_json("location:api_toko")
        self.assertTrue(all(f["properties"]["alamat"] and f["properties"]["no_hp"] for f in data["features"]))

    def test_respons_bisa_diparse_sebagai_json(self):
        for r, _ in self.respons_konsumen():
            json.loads(r.content)


# STORAGES di settings memakai CompressedManifestStaticFilesStorage yang butuh collectstatic,
# jadi tes yang merender halaman memakai storage static biasa.
STORAGE_TES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=STORAGE_TES)
class HalamanPetaTest(TestCase):
    def ambil(self):
        r = self.client.get(reverse("location:peta"))
        self.assertEqual(r.status_code, 200)
        return r

    def test_semua_tipe_ada_data(self):
        buat(Toko, "Toko A", -6.6, 106.8)
        buat(PemasokSawit, "Pemasok A", -6.9, 106.9)
        buat(Konsumen, "Konsumen A", -6.3, 107.1, jenis=Konsumen.Jenis.FEEDMILL)
        buat(PilotPlant, "Pilot A", -6.45, 106.8)
        r = self.ambil()
        self.assertEqual([t["tipe"] for t in r.context["tipe_tersedia"]], ["toko", "pemasok", "konsumen", "pilot"])
        for tipe in ("toko", "pemasok", "konsumen", "pilot"):
            self.assertContains(r, f'data-tipe="{tipe}"', count=1)
        self.assertContains(r, 'data-tipe="toko" aria-pressed="true"')
        self.assertContains(r, 'aria-pressed="true"', count=1)
        self.assertNotContains(r, 'id="kosong-semua"')
        # Endpoint baru tersedia untuk JS, dan judul mencakup empat tipe
        self.assertContains(r, reverse("location:api_konsumen"))
        self.assertContains(r, reverse("location:api_pilot"))
        self.assertContains(r, "<title>Peta Toko, Pemasok, Konsumen & Pilot Plant · BISPro</title>")
        config = r.context["config_peta"]
        self.assertEqual(config["jenis_peternak"], "Peternak mandiri")

    def test_tipe_tanpa_data_aktif_disembunyikan(self):
        buat(Toko, "Toko Nonaktif", -6.6, 106.8, aktif=False)  # nonaktif tidak dihitung
        buat(Konsumen, "Konsumen A", -6.3, 107.1)
        buat(PilotPlant, "Pilot A", -6.45, 106.8)
        r = self.ambil()
        self.assertEqual([t["tipe"] for t in r.context["tipe_tersedia"]], ["konsumen", "pilot"])
        self.assertNotContains(r, 'data-tipe="toko"')
        self.assertNotContains(r, 'data-tipe="pemasok"')
        # tab awal = tipe pertama yang punya data
        self.assertContains(r, 'data-tipe="konsumen" aria-pressed="true"')
        self.assertContains(r, 'data-tipe="pilot" aria-pressed="false"')
        # legenda di JS dibangun dari data-config, jadi tipe kosong juga tidak masuk legenda
        self.assertEqual([t["tipe"] for t in r.context["config_peta"]["tipe"]], ["konsumen", "pilot"])

    def test_semua_kosong(self):
        buat(Toko, "Toko Nonaktif", -6.6, 106.8, aktif=False)
        r = self.ambil()
        self.assertEqual(r.context["tipe_tersedia"], [])
        self.assertEqual(r.context["config_peta"]["tipe"], [])
        self.assertContains(r, 'id="kosong-semua"')
        self.assertContains(r, "Belum ada lokasi yang bisa ditampilkan")
        self.assertNotContains(r, 'class="segment"')
        self.assertContains(r, 'id="data-config"')  # JS tetap mendapat config (daftar tipe kosong)
