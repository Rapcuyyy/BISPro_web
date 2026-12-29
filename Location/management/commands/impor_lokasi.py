"""
Impor data lokasi asli dari file GeoJSON hasil QGIS.

    python manage.py impor_lokasi data_asli/
    python manage.py impor_lokasi data_asli/ --dry-run
    python manage.py impor_lokasi data_asli/ --hapus-contoh

File yang dibaca (nama dicocokkan tanpa membedakan huruf besar, spasi, "&", dan underscore):
    pilot plant.geojson        -> PilotPlant
    Suppliers Hulu.geojson     -> PemasokSawit
    Consumers & Agen.geojson   -> Konsumen
    QC & Lab Partners.geojson  -> MitraQC
    buffer_radius.geojson      -> static/data/buffer_radius.geojson (hanya geometry dan radius_km)
File lain (.csv, .xlsx, .qmd, .qgz, .gpkg) diabaikan.

Aturan:
- Koordinat diambil dari geometry ([longitude, latitude], EPSG:4326).
- Kolom ID menjadi kode, dan kode adalah kuncinya: impor ulang memperbarui, tidak membuat data dobel.
  Field aktif dan no_hp yang diubah lewat admin tidak ditimpa.
- Satu error membatalkan seluruh impor. Semua error ditampilkan sekaligus.
"""
import json
import math
import os
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from Location.models import Konsumen, PemasokSawit
from Location.views import MODEL_PER_TIPE

# Nama file asli -> tipe. Urutan ini juga urutan impor.
FILE_DATA = {
    "pilot plant.geojson": "pilot",
    "Suppliers Hulu.geojson": "pemasok",
    "Consumers & Agen.geojson": "konsumen",
    "QC & Lab Partners.geojson": "qc",
}
FILE_BUFFER = "buffer_radius.geojson"
FILE_BUFFER_KELUARAN = Path(settings.BASE_DIR) / "static" / "data" / "buffer_radius.geojson"

LABEL_TIPE = {"toko": "toko", "pemasok": "pemasok", "konsumen": "konsumen", "pilot": "pilot plant", "qc": "mitra QC"}

# Jenis ditentukan per ID. ID baru harus ditambahkan di sini dulu, supaya jenisnya tidak ditebak.
JENIS_PEMASOK = {
    "SUP-01": PemasokSawit.Jenis.PKS,
    "SUP-02": PemasokSawit.Jenis.PKS,
    "SUP-03": PemasokSawit.Jenis.KEBUN,
    "SUP-04": PemasokSawit.Jenis.KEBUN,
    "SUP-05": PemasokSawit.Jenis.MAGGOT,
}
JENIS_KONSUMEN = {
    "CON-01": Konsumen.Jenis.PETERNAK,
    "CON-02": Konsumen.Jenis.KTT,
    "CON-03": Konsumen.Jenis.KOPERASI,
    "CON-04": Konsumen.Jenis.FEEDMILL,
    "CON-05": Konsumen.Jenis.FEEDMILL,
    "CON-06": Konsumen.Jenis.FEEDMILL,
    "CON-07": Konsumen.Jenis.FEEDMILL,
    "CON-08": Konsumen.Jenis.FEEDMILL,
    "CON-09": Konsumen.Jenis.AGEN,
    "CON-10": Konsumen.Jenis.AGEN,
}
JENIS_PER_TIPE = {"pemasok": JENIS_PEMASOK, "konsumen": JENIS_KONSUMEN}

# Konsumen yang semuanya usaha (bukan rumah pribadi): nama, alamat, dan koordinat boleh tampil apa adanya.
KONSUMEN_TAMPIL_PUBLIK = {f"CON-{nomor:02d}" for nomor in range(1, 11)}

# Status kemitraan yang menggantikan isi file. Status dari file tetap disimpan di catatan.
# Hapus baris di sini kalau statusnya sudah dikonfirmasi.
STATUS_PENGGANTI = {
    "CON-01": "Perlu konfirmasi",
    "CON-02": "Perlu konfirmasi",
}

# Batas kasar wilayah Indonesia. Juga menangkap koordinat yang urutannya tertukar.
BATAS_LAT = (-11.5, 6.5)
BATAS_LNG = (94.5, 141.5)
SELISIH_KOORDINAT_MAKS = 1e-6

KARAKTER_RUSAK = "�"
POLA_RUSAK_SETELAH_HURUF = re.compile(r"(?<=[^\W_])�")  # tepat setelah huruf atau angka
POLA_RUMAH_TIM = re.compile(r"\s*\(Rumah Tim\)", re.IGNORECASE)
# Satu bagian alamat (dipisah koma) yang diawali Kota/Kabupaten, misalnya "Kabupaten Bogor"
# atau "Kota Depok 16424" (kode pos di belakang dibuang).
POLA_KOTA = re.compile(r"^(kota|kabupaten|kab\.)\s+(?:administrasi\s+)?(.+?)(?:\s+\d{5})?$", re.IGNORECASE)


def normalisasi_nama_file(nama):
    """'Consumers & Agen.geojson' -> 'consumersagen.geojson'."""
    return re.sub(r"[\s&_]+", "", nama.lower())


def bersihkan_teks(nilai, penghitung):
    """Ubah nilai properti menjadi teks rapi dan perbaiki karakter rusak U+FFFD."""
    if nilai is None:
        return ""
    teks = str(nilai).strip()
    penghitung["rusak"] += teks.count(KARAKTER_RUSAK)
    teks = POLA_RUSAK_SETELAH_HURUF.sub("–", teks)  # 10�20 -> 10–20
    return teks.replace(KARAKTER_RUSAK, "±")          # (�25.000 -> (±25.000


def kota_dari_alamat(alamat):
    """Daftar kota/kabupaten yang ditemukan di alamat, misalnya ['Kab. Bogor']."""
    hasil = []
    for bagian in alamat.split(","):
        cocok = POLA_KOTA.match(bagian.strip())
        if cocok:
            awalan, nama = cocok.group(1).lower(), cocok.group(2).strip()
            kota = nama if awalan == "kota" else f"Kab. {nama}"
            if kota not in hasil:
                hasil.append(kota)
    return hasil


def peran_kolom(nama_kolom, tipe):
    """Field tujuan sebuah kolom: nama field, 'catatan', atau None (diabaikan)."""
    k = nama_kolom.strip().lower()
    if k == "id":
        return "kode"
    if k.startswith("nama"):
        return "nama"
    if k.startswith("alamat"):
        return "alamat"
    if k.startswith("latitude"):
        return "kolom_lat"
    if k.startswith("longitude"):
        return "kolom_lng"
    if k.startswith("presisi"):
        return "presisi"
    if k == "status kemitraan":
        return "status_kemitraan"
    if tipe == "qc" and k.startswith("jenis layanan"):
        return "layanan"
    if "jarak" in k or k.startswith("radius tier"):
        return None
    return "catatan"


def angka(nilai):
    return isinstance(nilai, (int, float)) and not isinstance(nilai, bool) and math.isfinite(nilai)


def baca_geojson(path, errors):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        errors.append(f"{path.name}: tidak bisa dibaca sebagai GeoJSON ({e}).")
        return None
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        errors.append(f"{path.name}: bukan FeatureCollection.")
        return None
    crs = ((data.get("crs") or {}).get("properties") or {}).get("name", "")
    if crs and "CRS84" not in crs and "4326" not in crs:
        errors.append(f"{path.name}: sistem koordinat {crs}, harus EPSG:4326 (longitude, latitude).")
        return None
    return data


class Command(BaseCommand):
    help = "Impor pilot plant, pemasok, konsumen, mitra QC, dan buffer radius dari folder GeoJSON."

    def add_arguments(self, parser):
        parser.add_argument("folder", help="Folder berisi file .geojson, misalnya data_asli/")
        parser.add_argument("--dry-run", action="store_true",
                            help="Periksa dan tampilkan hasil tanpa menyimpan apa pun.")
        parser.add_argument("--hapus-contoh", action="store_true",
                            help='Hapus data berawalan "Contoh" di semua tipe, hanya kalau impor berhasil.')
        parser.add_argument("--file-buffer", default=str(FILE_BUFFER_KELUARAN),
                            help="Lokasi file buffer radius yang ditulis (default: static/data/buffer_radius.geojson).")

    def handle(self, *args, folder, dry_run, hapus_contoh, file_buffer, **options):
        folder = Path(folder)
        if not folder.is_dir():
            raise CommandError(f"Folder tidak ditemukan: {folder}")

        files = self.cari_file(folder)
        errors, peringatan = [], []
        penghitung = {"rusak": 0}

        rencana = []  # (tipe, obj, baru)
        for nama_file, tipe in FILE_DATA.items():
            data = baca_geojson(files[nama_file], errors)
            if data is not None:
                rencana += self.olah_lokasi(files[nama_file].name, tipe, data, errors, peringatan, penghitung)

        buffer = None
        data = baca_geojson(files[FILE_BUFFER], errors)
        if data is not None:
            buffer = self.olah_buffer(files[FILE_BUFFER].name, data, errors)

        for pesan in peringatan:
            self.stdout.write(self.style.WARNING(f"Peringatan: {pesan}"))
        if errors:
            daftar = "\n".join(f"  - {e}" for e in errors)
            raise CommandError(f"Impor dibatalkan, tidak ada yang disimpan. {len(errors)} error:\n{daftar}")

        self.laporkan_rencana(rencana, penghitung)
        keluaran = Path(file_buffer)
        radius = ", ".join(f"{f['properties']['radius_km']:g}" for f in buffer["features"])
        self.stdout.write(f"\nBuffer radius: {len(buffer['features'])} poligon ({radius} km) -> {keluaran}")

        with transaction.atomic():
            if not dry_run:
                for _, obj, _ in rencana:
                    obj.save()
            if hapus_contoh:
                self.hapus_contoh(rencana, dry_run)
            if not dry_run:
                # Ditulis paling akhir di dalam transaksi: kalau gagal, data di database ikut dibatalkan.
                self.tulis_buffer(buffer, keluaran)

        if dry_run:
            self.stdout.write(self.style.WARNING("\nDry-run: tidak ada yang disimpan ke database, file buffer tidak ditulis."))
        else:
            self.stdout.write(self.style.SUCCESS(f"\nImpor selesai: {len(rencana)} lokasi disimpan, file buffer ditulis."))

    def cari_file(self, folder):
        """Cocokkan file di folder dengan FILE_DATA dan FILE_BUFFER. Batalkan kalau ada yang hilang."""
        ditemukan = {}
        for path in folder.iterdir():
            if path.is_file() and path.name.lower().endswith(".geojson"):
                ditemukan.setdefault(normalisasi_nama_file(path.name), []).append(path)

        hasil, hilang, ganda = {}, [], []
        for nama in [*FILE_DATA, FILE_BUFFER]:
            cocok = ditemukan.get(normalisasi_nama_file(nama), [])
            if not cocok:
                hilang.append(nama)
            elif len(cocok) > 1:
                ganda.append(f"{nama} cocok dengan lebih dari satu file: {', '.join(p.name for p in cocok)}")
            else:
                hasil[nama] = cocok[0]
        if hilang or ganda:
            pesan = [f"File tidak ditemukan di {folder}: {nama}" for nama in hilang] + ganda
            raise CommandError("Impor dibatalkan.\n" + "\n".join(f"  - {p}" for p in pesan))
        return hasil

    def olah_lokasi(self, nama_file, tipe, data, errors, peringatan, penghitung):
        model = MODEL_PER_TIPE[tipe]
        rencana, kode_dipakai = [], set()

        for nomor, feature in enumerate(data["features"], start=1):
            props = feature.get("properties") or {}
            kode = bersihkan_teks(props.get("ID"), penghitung)
            asal = f"{nama_file} [{kode or f'fitur ke-{nomor}'}]"

            def gagal(pesan):
                errors.append(f"{asal}: {pesan}")

            if not kode:
                gagal("kolom ID kosong.")
                continue
            if kode in kode_dipakai:
                gagal("ID muncul lebih dari sekali di file ini.")
                continue
            kode_dipakai.add(kode)

            # Kelompokkan kolom menurut field tujuannya
            nilai, catatan = {}, []
            for kolom, isi in props.items():
                peran = peran_kolom(kolom, tipe)
                if peran is None or peran == "kode":
                    continue
                if peran == "catatan":
                    teks = bersihkan_teks(isi, penghitung)
                    if teks:
                        catatan.append(f"{kolom.strip()}: {teks}")
                elif peran in nilai:
                    gagal(f"lebih dari satu kolom untuk {peran}.")
                elif peran in ("kolom_lat", "kolom_lng"):
                    nilai[peran] = isi
                else:
                    nilai[peran] = bersihkan_teks(isi, penghitung)

            # Koordinat dari geometry
            geometry = feature.get("geometry") or {}
            koordinat = geometry.get("coordinates")
            if geometry.get("type") != "Point" or not isinstance(koordinat, list) or len(koordinat) < 2 \
                    or not (angka(koordinat[0]) and angka(koordinat[1])):
                gagal("geometry harus Point dengan koordinat angka [longitude, latitude].")
                continue
            lng, lat = float(koordinat[0]), float(koordinat[1])
            koordinat_salah = not (BATAS_LAT[0] <= lat <= BATAS_LAT[1] and BATAS_LNG[0] <= lng <= BATAS_LNG[1])
            if koordinat_salah:
                gagal(f"koordinat ({lat}, {lng}) di luar Indonesia. Periksa urutan [longitude, latitude].")
            for kolom, dari_geometry in (("kolom_lat", lat), ("kolom_lng", lng)):
                isi_kolom = nilai.get(kolom)
                if angka(isi_kolom) and abs(isi_kolom - dari_geometry) > SELISIH_KOORDINAT_MAKS:
                    label = "Latitude" if kolom == "kolom_lat" else "Longitude"
                    peringatan.append(f"{asal}: kolom {label} ({isi_kolom}) berbeda dari geometry "
                                      f"({dari_geometry}). Yang dipakai: geometry.")

            # Kota dari alamat, tanpa menebak
            alamat = nilai.get("alamat", "")
            kota = kota_dari_alamat(alamat)
            if not kota:
                gagal(f'kota/kabupaten tidak ditemukan di alamat "{alamat}". Tulis "Kota ..." atau "Kabupaten ...".')
            elif len(kota) > 1:
                gagal(f"alamat berisi lebih dari satu kota/kabupaten ({', '.join(kota)}).")

            field = {
                "nama": POLA_RUMAH_TIM.sub("", nilai.get("nama", "")).strip(),
                "alamat": alamat,
                "kota": kota[0] if len(kota) == 1 else "",
                "latitude": lat,
                "longitude": lng,
                "presisi": nilai.get("presisi", ""),
                "status_kemitraan": nilai.get("status_kemitraan", ""),
            }
            if kode in STATUS_PENGGANTI and tipe == "konsumen":
                if field["status_kemitraan"]:
                    catatan.append(f"Status Kemitraan di file: {field['status_kemitraan']}")
                field["status_kemitraan"] = STATUS_PENGGANTI[kode]
            field["catatan"] = "\n".join(catatan)

            if tipe in JENIS_PER_TIPE:
                jenis = JENIS_PER_TIPE[tipe].get(kode)
                if jenis is None:
                    nama_konstanta = "JENIS_PEMASOK" if tipe == "pemasok" else "JENIS_KONSUMEN"
                    gagal(f"ID baru, jenisnya belum ditentukan. Tambahkan {kode} ke {nama_konstanta} "
                          f"di Location/management/commands/impor_lokasi.py.")
                    continue
                field["jenis"] = jenis
            if tipe == "konsumen":
                field["tampil_publik"] = kode in KONSUMEN_TAMPIL_PUBLIK
            if tipe == "qc":
                field["layanan"] = nilai.get("layanan", "")

            obj = model.objects.filter(kode=kode).first() or model(kode=kode)
            baru = obj.pk is None
            for nama_field, isi in field.items():
                setattr(obj, nama_field, isi)
            try:
                obj.full_clean()
            except ValidationError as e:
                for nama_field, pesan in e.message_dict.items():
                    if (nama_field == "kota" and not field["kota"]) or                             (nama_field in ("latitude", "longitude") and koordinat_salah):
                        continue  # sudah dilaporkan di atas
                    gagal(f"{nama_field}: {' '.join(pesan)}")
                continue
            rencana.append((tipe, obj, baru))
        return rencana

    def olah_buffer(self, nama_file, data, errors):
        """Ambil geometry dan radius_km saja. Properti lain (path komputer, catatan internal) dibuang."""
        features = []
        for nomor, feature in enumerate(data["features"], start=1):
            geometry = feature.get("geometry") or {}
            radius = (feature.get("properties") or {}).get("radius_km")
            if geometry.get("type") not in ("Polygon", "MultiPolygon") or not isinstance(geometry.get("coordinates"), list):
                errors.append(f"{nama_file} [fitur ke-{nomor}]: geometry harus Polygon atau MultiPolygon.")
                continue
            if not angka(radius) or radius <= 0:
                errors.append(f"{nama_file} [fitur ke-{nomor}]: radius_km harus angka lebih dari 0.")
                continue
            features.append({
                "type": "Feature",
                "properties": {"radius_km": radius},
                "geometry": {"type": geometry["type"], "coordinates": geometry["coordinates"]},
            })
        if not features and not errors:
            errors.append(f"{nama_file}: tidak ada poligon buffer.")
        return {"type": "FeatureCollection", "features": features}

    def laporkan_rencana(self, rencana, penghitung):
        for tipe in FILE_DATA.values():
            baris = [(obj, baru) for t, obj, baru in rencana if t == tipe]
            jumlah_baru = sum(baru for _, baru in baris)
            label = LABEL_TIPE[tipe]
            self.stdout.write(f"\n{label[0].upper()}{label[1:]}: {jumlah_baru} baru, "
                              f"{len(baris) - jumlah_baru} diperbarui")
            for obj, baru in baris:
                keterangan = [obj.kota]
                if hasattr(obj, "jenis"):
                    keterangan.insert(0, obj.get_jenis_display())
                if obj.status_kemitraan:
                    keterangan.append(f"status: {obj.status_kemitraan}")
                if tipe == "konsumen":
                    keterangan.append("tampil publik" if obj.tampil_publik else "disamarkan")
                tanda = "+" if baru else "~"
                self.stdout.write(f"  {tanda} {obj.kode:<7} {obj.nama}  ({' · '.join(keterangan)})")
        if penghitung["rusak"]:
            self.stdout.write(f"\nKarakter rusak (U+FFFD) yang diperbaiki: {penghitung['rusak']}")

    def hapus_contoh(self, rencana, dry_run):
        """Hapus data berawalan kata "Contoh" di semua tipe, kecuali yang baru diimpor."""
        kode_impor = {tipe: [obj.kode for t, obj, _ in rencana if t == tipe] for tipe in MODEL_PER_TIPE}
        ringkasan = []
        for tipe, model in MODEL_PER_TIPE.items():
            qs = model.objects.filter(Q(nama="Contoh") | Q(nama__startswith="Contoh ")).exclude(kode__in=kode_impor[tipe])
            jumlah = qs.count()
            if jumlah:
                ringkasan.append(f"{jumlah} {LABEL_TIPE[tipe]}")
                if not dry_run:
                    qs.delete()
        kata = "Akan dihapus" if dry_run else "Dihapus"
        self.stdout.write(f"\n--hapus-contoh: {kata} {', '.join(ringkasan) if ringkasan else 'tidak ada data contoh'}.")

    def tulis_buffer(self, buffer, keluaran):
        keluaran.parent.mkdir(parents=True, exist_ok=True)
        isi = json.dumps(buffer, ensure_ascii=False, separators=(",", ":"))
        # Tulis ke file sementara dulu, lalu ganti, supaya file lama tidak setengah tertimpa.
        fd, sementara = tempfile.mkstemp(dir=keluaran.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(isi + "\n")
            os.replace(sementara, keluaran)
        except BaseException:
            Path(sementara).unlink(missing_ok=True)
            raise
