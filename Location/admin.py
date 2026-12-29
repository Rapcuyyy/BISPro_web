from django.contrib import admin

from .models import Konsumen, MitraQC, PemasokSawit, PilotPlant, Toko

PETUNJUK_KOORDINAT = (
    "Koordinat bisa disalin dari Google Maps: klik kanan titik lokasi, "
    "lalu klik angka koordinat yang muncul paling atas (latitude, longitude)."
)


FIELDSET_LOKASI = ("Lokasi", {"fields": ("alamat", "kota", "latitude", "longitude", "presisi"),
                              "description": PETUNJUK_KOORDINAT})
FIELDSET_INTERNAL = ("Data internal", {"fields": ("kode", "status_kemitraan", "catatan"),
                                       "description": "Catatan tidak pernah tampil di peta publik."})


class LokasiAdmin(admin.ModelAdmin):
    """Admin untuk model turunan Lokasi yang punya field jenis."""

    list_display = ("nama", "kode", "kota", "jenis", "aktif")
    list_filter = ("aktif", "kota", "jenis")
    list_editable = ("aktif",)
    search_fields = ("nama", "kode", "kota", "alamat")
    fieldsets = (
        (None, {"fields": ("nama", "jenis", "no_hp", "aktif")}),
        FIELDSET_LOKASI,
        FIELDSET_INTERNAL,
    )


class KonsumenAdmin(LokasiAdmin):
    """Konsumen punya tampil_publik untuk mengatur aturan privasi di peta."""

    list_display = ("nama", "kode", "kota", "jenis", "tampil_publik", "aktif")
    list_filter = ("aktif", "tampil_publik", "kota", "jenis")
    fieldsets = (
        (None, {"fields": ("nama", "jenis", "no_hp", "aktif", "tampil_publik")}),
        FIELDSET_LOKASI,
        FIELDSET_INTERNAL,
    )


class PilotPlantAdmin(LokasiAdmin):
    """PilotPlant tidak punya field jenis."""

    list_display = ("nama", "kode", "kota", "aktif")
    list_filter = ("aktif", "kota")
    fieldsets = (
        (None, {"fields": ("nama", "no_hp", "aktif")}),
        FIELDSET_LOKASI,
        FIELDSET_INTERNAL,
    )


class MitraQCAdmin(PilotPlantAdmin):
    """Mitra QC juga tanpa jenis, tetapi punya field layanan."""

    fieldsets = (
        (None, {"fields": ("nama", "layanan", "no_hp", "aktif")}),
        FIELDSET_LOKASI,
        FIELDSET_INTERNAL,
    )


admin.site.register(Toko, LokasiAdmin)
admin.site.register(PemasokSawit, LokasiAdmin)
admin.site.register(Konsumen, KonsumenAdmin)
admin.site.register(PilotPlant, PilotPlantAdmin)
admin.site.register(MitraQC, MitraQCAdmin)
