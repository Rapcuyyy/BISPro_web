from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

LAT_VALIDATORS = [MinValueValidator(-90), MaxValueValidator(90)]
LNG_VALIDATORS = [MinValueValidator(-180), MaxValueValidator(180)]


class Lokasi(models.Model):
    """Field yang dipakai bersama oleh semua titik di peta."""

    nama = models.CharField(max_length=120)
    alamat = models.TextField()
    kota = models.CharField(max_length=60)
    no_hp = models.CharField("No. HP/WA", max_length=20, blank=True)
    latitude = models.FloatField(validators=LAT_VALIDATORS)
    longitude = models.FloatField(validators=LNG_VALIDATORS)
    aktif = models.BooleanField(default=True, help_text="Hanya yang aktif tampil di peta.")
    # null (bukan "") untuk data tanpa kode, supaya banyak baris kosong tidak bentrok dengan unique.
    kode = models.CharField(
        max_length=20, unique=True, null=True, blank=True,
        help_text="ID dari data asli, misalnya SUP-01. Dipakai sebagai kunci saat impor ulang.",
    )
    status_kemitraan = models.CharField(max_length=80, blank=True)
    presisi = models.CharField("Presisi koordinat", max_length=80, blank=True)
    catatan = models.TextField(blank=True, help_text="Internal, hanya terlihat di admin. Tidak pernah dikirim ke peta.")
    dibuat = models.DateTimeField(auto_now_add=True)
    diubah = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["nama"]

    def __str__(self):
        return f"{self.nama} ({self.kota})"


class Toko(Lokasi):
    """Toko, agen, atau koperasi yang menjual BISPro."""

    class Jenis(models.TextChoices):
        TOKO = "toko", "Toko pakan"
        AGEN = "agen", "Agen"
        KOPERASI = "koperasi", "Koperasi/KTT"

    jenis = models.CharField(max_length=10, choices=Jenis.choices, default=Jenis.TOKO)

    class Meta(Lokasi.Meta):
        verbose_name = "toko"
        verbose_name_plural = "toko"


class PemasokSawit(Lokasi):
    """Produsen atau unit pengolahan sawit yang memasok bungkil inti sawit (BIS)."""

    class Jenis(models.TextChoices):
        PKS = "pks", "Pabrik kelapa sawit (PKS)"
        PENGOLAH = "pengolah", "Unit pengolahan minyak sawit"
        KEBUN = "kebun", "Kebun sawit"
        MAGGOT = "maggot", "Pemasok maggot"

    jenis = models.CharField(max_length=10, choices=Jenis.choices, default=Jenis.PENGOLAH)

    class Meta(Lokasi.Meta):
        verbose_name = "pemasok sawit"
        verbose_name_plural = "pemasok sawit"


class PilotPlant(Lokasi):
    """Fasilitas produksi BISPro."""

    class Meta(Lokasi.Meta):
        verbose_name = "pilot plant"
        verbose_name_plural = "pilot plant"


class Konsumen(Lokasi):
    """Pembeli atau calon pembeli BISPro."""

    class Jenis(models.TextChoices):
        FEEDMILL = "feedmill", "Pabrik pakan (feedmill)"
        PETERNAK = "peternak", "Peternak mandiri"
        KOPERASI = "koperasi", "Koperasi peternak"
        KTT = "ktt", "Kelompok Tani Ternak (KTT)"
        CSR = "csr", "Program CSR/ESG"
        AGEN = "agen", "Calon agen/toko pakan"

    jenis = models.CharField(max_length=10, choices=Jenis.choices, default=Jenis.PETERNAK)
    tampil_publik = models.BooleanField(
        default=False,
        help_text="Centang untuk usaha (bukan rumah pribadi): nama, alamat, dan koordinat asli tampil di peta.",
    )

    class Meta(Lokasi.Meta):
        verbose_name = "konsumen"
        verbose_name_plural = "konsumen"


class MitraQC(Lokasi):
    """Laboratorium atau institusi mitra untuk uji mutu (QC) dan riset."""

    layanan = models.CharField("Layanan uji", max_length=200, blank=True)

    class Meta(Lokasi.Meta):
        verbose_name = "mitra QC & lab"
        verbose_name_plural = "mitra QC & lab"
