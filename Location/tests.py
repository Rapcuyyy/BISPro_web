import json
import shutil
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .management.commands.impor_lokasi import kota_dari_alamat
from .models import Konsumen, MitraQC, PemasokSawit, PilotPlant, Toko
from .views import LIMIT_MAKS, MODEL_PER_TIPE, NAMA_PETERNAK_PUBLIK, PRESISI_DISAMARKAN, haversine_km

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
        # Field lama tetap ada; kode, status_kemitraan, dan presisi ditambahkan di langkah 4A.
        self.assertEqual(set(f["properties"]), {"id", "tipe", "nama", "jenis", "alamat", "kota", "no_hp",
                                                "kode", "status_kemitraan", "presisi"})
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
        for nama_url in ("location:api_toko", "location:api_konsumen", "location:api_pilot", "location:api_qc",
                         "location:api_terdekat"):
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
        for tipe in ("toko", "pemasok", "konsumen", "pilot", "qc"):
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
        buat(MitraQC, "Lab A", -6.36, 106.82)
        r = self.ambil()
        semua = ["toko", "pemasok", "konsumen", "pilot", "qc"]
        self.assertEqual([t["tipe"] for t in r.context["tipe_tersedia"]], semua)
        for tipe in semua:
            self.assertContains(r, f'data-tipe="{tipe}" aria-pressed="false"', count=1)
        # Saat dibuka belum ada tab yang dipilih: semua titik tampil
        self.assertNotContains(r, 'aria-pressed="true"')
        self.assertNotContains(r, 'id="kosong-semua"')
        # Label tab baru: pemasok mencakup maggot, jadi bukan "Pemasok sawit" lagi
        self.assertContains(r, "Pemasok bahan")
        self.assertContains(r, "QC &amp; lab")
        self.assertNotContains(r, "Pemasok sawit")
        # Endpoint dan file radius tersedia untuk JS
        for nama_url in ("location:api_toko", "location:api_pemasok", "location:api_konsumen",
                         "location:api_pilot", "location:api_qc", "location:api_terdekat"):
            self.assertContains(r, reverse(nama_url))
        self.assertContains(r, 'radius: "/static/data/buffer_radius.geojson"')
        self.assertContains(r, "<title>Peta Pilot Plant, Pemasok, Konsumen & Mitra QC · BISPro</title>")
        # Config untuk JS: label layer di kontrol peta dan penanda peternak yang disamarkan
        config = r.context["config_peta"]
        self.assertEqual({t["tipe"]: t["label_layer"] for t in config["tipe"]}, {
            "toko": "Toko BISPro", "pemasok": "Pemasok hulu", "konsumen": "Konsumen & agen",
            "pilot": "Pilot plant", "qc": "Mitra QC & lab",
        })
        self.assertEqual(config["presisi_disamarkan"], PRESISI_DISAMARKAN)
        self.assertContains(r, 'id="data-config"')

    def test_tanpa_toko_tab_dan_layer_toko_tidak_ada(self):
        # Kondisi data asli: belum ada toko
        buat(PemasokSawit, "Pemasok A", -6.9, 106.9)
        buat(Konsumen, "Konsumen A", -6.3, 107.1, jenis=Konsumen.Jenis.FEEDMILL)
        buat(PilotPlant, "Pilot A", -6.45, 106.8)
        buat(MitraQC, "Lab A", -6.36, 106.82)
        r = self.ambil()
        self.assertEqual([t["tipe"] for t in r.context["config_peta"]["tipe"]], ["pemasok", "konsumen", "pilot", "qc"])
        self.assertNotContains(r, 'data-tipe="toko"')
        self.assertContains(r, 'data-tipe="pemasok" aria-pressed="false"')
        self.assertNotContains(r, 'aria-pressed="true"')

    def test_tipe_tanpa_data_aktif_disembunyikan(self):
        buat(Toko, "Toko Nonaktif", -6.6, 106.8, aktif=False)  # nonaktif tidak dihitung
        buat(Konsumen, "Konsumen A", -6.3, 107.1)
        buat(PilotPlant, "Pilot A", -6.45, 106.8)
        r = self.ambil()
        self.assertEqual([t["tipe"] for t in r.context["tipe_tersedia"]], ["konsumen", "pilot"])
        self.assertNotContains(r, 'data-tipe="toko"')
        self.assertNotContains(r, 'data-tipe="pemasok"')
        # belum ada tab yang dipilih saat halaman dibuka
        self.assertContains(r, 'data-tipe="konsumen" aria-pressed="false"')
        self.assertContains(r, 'data-tipe="pilot" aria-pressed="false"')
        self.assertNotContains(r, 'aria-pressed="true"')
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


# ---------- Impor data asli (python manage.py impor_lokasi) ----------

CATATAN_RAHASIA = "Catatan internal jangan bocor"


def titik(props, lng, lat):
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [lng, lat]}}


def koleksi(features):
    return {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
            "features": features}


def poligon(radius_km):
    cincin = [[106.8, -6.4], [106.9, -6.4], [106.9, -6.5], [106.8, -6.4]]
    return {"type": "Feature",
            "properties": {"fid": 1, "ID": "PP-01", "radius_km": radius_km, "tier_label": "In Range",
                           "path": "C:/Users/rahasia/Documents/buf.gpkg", "Catatan / Sumber": CATATAN_RAHASIA},
            "geometry": {"type": "MultiPolygon", "coordinates": [[cincin]]}}


def data_impor_kecil():
    """Data tes kecil. Nama file sengaja berbeda huruf besar, spasi, "&", dan underscore dari aslinya."""
    return {
        "Pilot_Plant.geojson": koleksi([titik({
            "ID": "PP-01", "Nama Fasilitas": "Pilot Plant Tes (Rumah Tim)",
            "Alamat / Area": "Sekitar Kampus, Kota Depok, Jawa Barat",
            "Latitude (WGS84)": -6.441, "Longitude (WGS84)": 106.8127,
            "Kapasitas Produksi": "10\ufffd20 ton/bulan", "Presisi Koordinat": "Area Perkiraan",
            "Status": "Pilot / Rencana", "Catatan / Sumber": CATATAN_RAHASIA,
        }, 106.8127, -6.441)]),
        "suppliers hulu.geojson": koleksi([
            titik({"ID": "SUP-01", "Nama Pemasok / PKS": "PKS Tes", "Alamat Lengkap": "Mekarjaya, Kec. Cigudeg, Kabupaten Bogor, Jawa Barat 16660",
                   "Latitude (WGS84)": -6.5194, "Longitude (WGS84)": 106.5059, "Presisi Koordinat": "Area Kecamatan",
                   "Harga Indikatif (Rp/kg)": "2.500 (\ufffd2.500)", "Status Kemitraan": "Calon",
                   "Jarak Garis Lurus (km) [Auto]": 35.01, "Radius Tier [Auto]": "In Range (50km)"}, 106.5059, -6.5194),
            titik({"ID": "SUP-05", "Nama Pemasok / PKS": "Maggot Tes", "Alamat Lengkap": "Jl. Jatijajar 1, Kec. Tapos, Kota Depok, Jawa Barat 16451",
                   "Latitude (WGS84)": -6.422, "Longitude (WGS84)": 106.8609, "Status Kemitraan": "Calon"}, 106.8609, -6.422),
        ]),
        "CONSUMERS&AGEN.geojson": koleksi([
            titik({"ID": "CON-01", "Nama Konsumen / Mitra / Agen": "Peternakan Tes", "Alamat Lengkap": "Jl. Legok, Kec. Sawangan, Kota Depok, Jawa Barat 16518",
                   "Latitude (WGS84)": -6.43812, "Longitude (WGS84)": 106.75583, "Presisi Koordinat": "Area Tempat",
                   "Status Kemitraan": "Mitra Uji Coba", "Status Data": "Tervalidasi"}, 106.75583, -6.43812),
            titik({"ID": "CON-04", "Nama Konsumen / Mitra / Agen": "Feedmill Tes", "Alamat Lengkap": "Jl. Raya Narogong, Kec. Cileungsi, Kabupaten Bogor, Jawa Barat 16820",
                   "Latitude (WGS84)": -6.3895, "Longitude (WGS84)": 106.9731, "Status Kemitraan": "Prospek"}, 106.9731, -6.3895),
        ]),
        "QC & Lab Partners.geojson": koleksi([titik({
            "ID": "QC-01", "Nama Institusi / Lab": "Lab Tes", "Jenis Layanan Uji": "Uji proksimat",
            "Alamat Lengkap": "Pondok Cina, Kecamatan Beji, Kota Depok, Jawa Barat 16424",
            "Latitude (WGS84)": -6.3675, "Longitude (WGS84)": 106.8261, "Status Kemitraan": "Diskusi Pakar",
        }, 106.8261, -6.3675)]),
        "buffer_radius.geojson": koleksi([poligon(10), poligon(25)]),
    }


class ImporMixin:
    """Data tes ditulis ke folder sementara. File buffer juga ditulis di sana, bukan di static/data/."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.folder = tmp / "data_tes"
        self.folder.mkdir()
        self.file_buffer = tmp / "keluaran" / "buffer_radius.geojson"
        self.data = data_impor_kecil()
        self.simpan_data()
        # File selain .geojson harus diabaikan
        (self.folder / "Consumers & Agen.csv").write_text("ID,Nama\nCON-99,Tidak dibaca\n", encoding="utf-8")

    def simpan_data(self):
        for nama, isi in self.data.items():
            (self.folder / nama).write_text(json.dumps(isi, ensure_ascii=False), encoding="utf-8")

    def ubah(self, nama_file, kode, **props):
        fitur = next(f for f in self.data[nama_file]["features"] if f["properties"].get("ID") == kode)
        if "coordinates" in props:
            fitur["geometry"]["coordinates"] = props.pop("coordinates")
        fitur["properties"].update(props)
        self.simpan_data()

    def impor(self, **opsi):
        out = StringIO()
        call_command("impor_lokasi", str(self.folder), file_buffer=str(self.file_buffer),
                     stdout=out, stderr=StringIO(), **opsi)
        return out.getvalue()

    def jumlah_semua(self):
        return {tipe: model.objects.count() for tipe, model in MODEL_PER_TIPE.items()}


class KotaDariAlamatTest(SimpleTestCase):
    def test_kota_dan_kabupaten(self):
        self.assertEqual(kota_dari_alamat("Sekitar Kampus UI, Kota Depok, Jawa Barat"), ["Depok"])
        self.assertEqual(kota_dari_alamat("Mekarjaya, Kec. Cigudeg, Kabupaten Bogor, Jawa Barat 16660"), ["Kab. Bogor"])
        self.assertEqual(kota_dari_alamat("Gandaria Sel., Kec. Cilandak, Kota Jakarta Selatan, Daerah Khusus Ibukota Jakarta 12420"),
                         ["Jakarta Selatan"])
        self.assertEqual(kota_dari_alamat("Barengkok, Kec. Kibin, Kabupaten Serang, Banten 42185"), ["Kab. Serang"])

    def test_kecamatan_bukan_kota_dan_tidak_menebak(self):
        self.assertEqual(kota_dari_alamat("Pondok Cina, Kecamatan Beji, Kota Depok, Jawa Barat 16424"), ["Depok"])
        self.assertEqual(kota_dari_alamat("Jl. Raya Bogor, Kec. Kemang, Jawa Barat"), [])
        self.assertEqual(kota_dari_alamat("Kota Depok, Kabupaten Bogor"), ["Depok", "Kab. Bogor"])


class ImporLokasiTest(ImporMixin, TestCase):
    def test_impor_data(self):
        out = self.impor()
        self.assertIn("Impor selesai", out)
        self.assertEqual(self.jumlah_semua(), {"toko": 0, "pemasok": 2, "konsumen": 2, "pilot": 1, "qc": 1})

        pilot = PilotPlant.objects.get(kode="PP-01")
        self.assertEqual(pilot.nama, "Pilot Plant Tes")  # "(Rumah Tim)" dihapus
        self.assertEqual((pilot.kota, pilot.latitude, pilot.longitude), ("Depok", -6.441, 106.8127))
        self.assertEqual(pilot.presisi, "Area Perkiraan")
        self.assertIn("Status: Pilot / Rencana", pilot.catatan)

        pks = PemasokSawit.objects.get(kode="SUP-01")
        self.assertEqual((pks.jenis, pks.kota, pks.status_kemitraan), (PemasokSawit.Jenis.PKS, "Kab. Bogor", "Calon"))
        self.assertIn("Harga Indikatif (Rp/kg):", pks.catatan)
        self.assertNotIn("Jarak", pks.catatan)
        self.assertNotIn("Radius Tier", pks.catatan)
        self.assertEqual(PemasokSawit.objects.get(kode="SUP-05").jenis, PemasokSawit.Jenis.MAGGOT)

        peternak = Konsumen.objects.get(kode="CON-01")
        self.assertEqual(peternak.jenis, Konsumen.Jenis.PETERNAK)
        self.assertTrue(peternak.tampil_publik)
        self.assertEqual(peternak.status_kemitraan, "Perlu konfirmasi")  # bukan status dari file
        self.assertIn("Status Kemitraan di file: Mitra Uji Coba", peternak.catatan)
        feedmill = Konsumen.objects.get(kode="CON-04")
        self.assertEqual((feedmill.jenis, feedmill.status_kemitraan), (Konsumen.Jenis.FEEDMILL, "Prospek"))
        self.assertTrue(feedmill.tampil_publik)

        qc = MitraQC.objects.get(kode="QC-01")
        self.assertEqual((qc.layanan, qc.kota, qc.status_kemitraan), ("Uji proksimat", "Depok", "Diskusi Pakar"))
        self.assertTrue(self.file_buffer.exists())

    def test_impor_ulang_memperbarui_tanpa_dobel(self):
        self.impor()
        # Perubahan lewat admin pada field yang tidak ada di file harus bertahan
        PemasokSawit.objects.filter(kode="SUP-01").update(aktif=False, no_hp="0812-3333-4444")
        self.ubah("suppliers hulu.geojson", "SUP-01", **{"Nama Pemasok / PKS": "PKS Tes Baru"})

        out = self.impor()
        self.assertIn("0 baru, 2 diperbarui", out)
        self.assertEqual(self.jumlah_semua(), {"toko": 0, "pemasok": 2, "konsumen": 2, "pilot": 1, "qc": 1})
        pks = PemasokSawit.objects.get(kode="SUP-01")
        self.assertEqual(pks.nama, "PKS Tes Baru")
        self.assertFalse(pks.aktif)
        self.assertEqual(pks.no_hp, "0812-3333-4444")

    def test_dry_run_tidak_menyimpan_apa_pun(self):
        buat(Toko, "Contoh Toko Tes", -6.6, 106.8)
        out = self.impor(dry_run=True, hapus_contoh=True)
        self.assertIn("Dry-run", out)
        self.assertIn("+ CON-01", out)
        self.assertIn("Akan dihapus 1 toko", out)
        self.assertEqual(self.jumlah_semua(), {"toko": 1, "pemasok": 0, "konsumen": 0, "pilot": 0, "qc": 0})
        self.assertFalse(self.file_buffer.exists())

    def test_hapus_contoh(self):
        buat(Toko, "Contoh Toko Tes", -6.6, 106.8)
        buat(Konsumen, "Contoh Peternak Tes", -6.6, 106.8)
        buat(PilotPlant, "Contoh Pilot Tes", -6.6, 106.8)
        buat(Toko, "Toko Asli", -6.6, 106.8)
        self.impor(hapus_contoh=True)
        for model in MODEL_PER_TIPE.values():
            self.assertFalse(model.objects.filter(nama__startswith="Contoh").exists(), model)
        self.assertTrue(Toko.objects.filter(nama="Toko Asli").exists())
        self.assertEqual(Konsumen.objects.count(), 2)

    def test_tanpa_hapus_contoh_data_contoh_tetap_ada(self):
        buat(Toko, "Contoh Toko Tes", -6.6, 106.8)
        self.impor()
        self.assertTrue(Toko.objects.filter(nama="Contoh Toko Tes").exists())

    def test_karakter_rusak(self):
        self.impor()
        self.assertIn("10–20 ton/bulan", PilotPlant.objects.get().catatan)      # setelah angka -> tanda pisah
        self.assertIn("(±2.500)", PemasokSawit.objects.get(kode="SUP-01").catatan)  # setelah "(" -> plus-minus
        for model in MODEL_PER_TIPE.values():
            for obj in model.objects.all():
                for field in ("nama", "alamat", "kota", "catatan", "presisi", "status_kemitraan"):
                    self.assertNotIn("\ufffd", getattr(obj, field))

    def test_peringatan_kalau_kolom_koordinat_berbeda(self):
        self.ubah("CONSUMERS&AGEN.geojson", "CON-04", **{"Latitude (WGS84)": -6.5})
        out = self.impor()
        self.assertIn("Peringatan", out)
        self.assertIn("CON-04", out)
        self.assertEqual(Konsumen.objects.get(kode="CON-04").latitude, -6.3895)  # dari geometry

    def test_isi_file_buffer(self):
        self.impor()
        raw = self.file_buffer.read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual(set(data), {"type", "features"})
        self.assertEqual([f["properties"] for f in data["features"]], [{"radius_km": 10}, {"radius_km": 25}])
        for f in data["features"]:
            self.assertEqual(set(f), {"type", "properties", "geometry"})
            self.assertEqual(set(f["geometry"]), {"type", "coordinates"})
            self.assertEqual(f["geometry"]["type"], "MultiPolygon")
        for bocor in ("rahasia", "path", "gpkg", CATATAN_RAHASIA, "PP-01", "tier_label"):
            self.assertNotIn(bocor, raw)


class ImporErrorTest(ImporMixin, TestCase):
    def assertImporGagal(self, *potongan_pesan, **opsi):
        with self.assertRaises(CommandError) as ctx:
            self.impor(**opsi)
        pesan = str(ctx.exception)
        for potongan in potongan_pesan:
            self.assertIn(potongan, pesan)
        return pesan

    def test_file_hilang(self):
        (self.folder / "QC & Lab Partners.geojson").unlink()
        self.assertImporGagal("File tidak ditemukan", "QC & Lab Partners.geojson")
        self.assertEqual(sum(self.jumlah_semua().values()), 0)

    def test_semua_error_ditampilkan_dan_tidak_ada_yang_disimpan(self):
        buat(Toko, "Contoh Toko Tes", -6.6, 106.8)
        self.ubah("suppliers hulu.geojson", "SUP-05", ID="SUP-99")
        self.ubah("CONSUMERS&AGEN.geojson", "CON-04", **{"Alamat Lengkap": "Jl. Raya Narogong, Kec. Cileungsi, Jawa Barat"})
        self.ubah("QC & Lab Partners.geojson", "QC-01", coordinates=[-6.3675, 106.8261])  # urutan tertukar
        pesan = self.assertImporGagal("3 error", "SUP-99", "JENIS_PEMASOK", "CON-04", "kota/kabupaten tidak ditemukan",
                                      "QC-01", "di luar Indonesia", hapus_contoh=True)
        self.assertIn("tidak ada yang disimpan", pesan)
        self.assertEqual(self.jumlah_semua(), {"toko": 1, "pemasok": 0, "konsumen": 0, "pilot": 0, "qc": 0})
        self.assertFalse(self.file_buffer.exists())

    def test_id_konsumen_baru_tidak_ditebak(self):
        self.ubah("CONSUMERS&AGEN.geojson", "CON-04", ID="CON-11")
        self.assertImporGagal("CON-11", "JENIS_KONSUMEN")

    def test_id_dobel_dan_nama_kosong(self):
        self.ubah("suppliers hulu.geojson", "SUP-05", ID="SUP-01", **{"Nama Pemasok / PKS": ""})
        self.assertImporGagal("SUP-01", "lebih dari sekali")
        self.ubah("suppliers hulu.geojson", "SUP-01", **{"Nama Pemasok / PKS": ""})  # fitur pertama
        self.data["suppliers hulu.geojson"]["features"].pop()
        self.simpan_data()
        self.assertImporGagal("SUP-01", "nama")

    def test_buffer_tidak_valid(self):
        self.data["buffer_radius.geojson"]["features"][0]["properties"]["radius_km"] = None
        self.simpan_data()
        self.assertImporGagal("buffer_radius.geojson", "radius_km")
        self.assertFalse(self.file_buffer.exists())


class ImporPrivasiApiTest(ImporMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.impor()
        # no_hp yang terisi di admin tetap tidak boleh terkirim untuk konsumen
        Konsumen.objects.update(no_hp="0812-9999-8888")

    def konsumen(self, kode, data):
        obj = Konsumen.objects.get(kode=kode)
        return next(f for f in data["features"] if f["properties"]["id"] == obj.pk)

    def semua_respons(self):
        for nama_url in ("location:api_toko", "location:api_pemasok", "location:api_konsumen",
                         "location:api_pilot", "location:api_qc"):
            yield self.client.get(reverse(nama_url))
        for tipe in MODEL_PER_TIPE:
            yield self.client.get(reverse("location:api_terdekat"), {**BOGOR, "tipe": tipe, "limit": LIMIT_MAKS})

    def test_konsumen_tampil_publik_dikirim_apa_adanya(self):
        data = self.client.get(reverse("location:api_konsumen")).json()
        f = self.konsumen("CON-01", data)
        p = f["properties"]
        self.assertEqual(p["nama"], "Peternakan Tes")  # peternak, tetapi tampil_publik
        self.assertEqual(p["alamat"], "Jl. Legok, Kec. Sawangan, Kota Depok, Jawa Barat 16518")
        self.assertEqual(f["geometry"]["coordinates"], [106.75583, -6.43812])
        self.assertEqual(p["no_hp"], "")
        self.assertEqual((p["kode"], p["status_kemitraan"], p["presisi"]), ("CON-01", "Perlu konfirmasi", "Area Tempat"))

    def test_konsumen_tidak_publik_tetap_disamarkan(self):
        Konsumen.objects.update(tampil_publik=False)
        r = self.client.get(reverse("location:api_konsumen"))
        data = r.json()
        peternak = self.konsumen("CON-01", data)
        self.assertEqual(peternak["properties"]["nama"], NAMA_PETERNAK_PUBLIK)
        self.assertEqual(peternak["properties"]["alamat"], "")
        self.assertEqual(peternak["properties"]["presisi"], PRESISI_DISAMARKAN)
        self.assertEqual(peternak["geometry"]["coordinates"], [106.76, -6.44])
        self.assertNotContains(r, "Peternakan Tes")
        self.assertNotContains(r, "6.43812")
        feedmill = self.konsumen("CON-04", data)
        self.assertEqual(feedmill["properties"]["nama"], "Feedmill Tes")
        self.assertEqual(feedmill["properties"]["alamat"], "")
        self.assertTrue(all(f["properties"]["no_hp"] == "" for f in data["features"]))

    def test_catatan_tidak_pernah_dikirim(self):
        self.assertTrue(PilotPlant.objects.get().catatan)
        for r in self.semua_respons():
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, CATATAN_RAHASIA)
            self.assertNotContains(r, "Mitra Uji Coba")
            for f in r.json()["features"]:
                self.assertNotIn("catatan", f["properties"])

    def test_api_qc(self):
        data = self.client.get(reverse("location:api_qc")).json()
        self.assertEqual(len(data["features"]), 1)
        p = data["features"][0]["properties"]
        self.assertEqual((p["tipe"], p["jenis"], p["kode"]), ("qc", "Mitra QC & lab", "QC-01"))
