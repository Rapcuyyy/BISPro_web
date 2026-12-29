from django.contrib import admin

from .models import Konsumen, PemasokSawit, PilotPlant, Toko

PETUNJUK_KOORDINAT = (
    "Koordinat bisa disalin dari Google Maps: klik kanan titik lokasi, "
    "lalu klik angka koordinat yang muncul paling atas (latitude, longitude)."
)


class LokasiAdmin(admin.ModelAdmin):
    """Admin untuk model turunan Lokasi yang punya field jenis."""

    list_display = ("nama", "kota", "jenis", "aktif")
    list_filter = ("aktif", "kota", "jenis")
    list_editable = ("aktif",)
    search_fields = ("nama", "kota", "alamat")
    fieldsets = (
        (None, {"fields": ("nama", "jenis", "no_hp", "aktif")}),
        ("Lokasi", {"fields": ("alamat", "kota", "latitude", "longitude"), "description": PETUNJUK_KOORDINAT}),
    )


class PilotPlantAdmin(LokasiAdmin):
    """PilotPlant tidak punya field jenis."""

    list_display = ("nama", "kota", "aktif")
    list_filter = ("aktif", "kota")
    fieldsets = (
        (None, {"fields": ("nama", "no_hp", "aktif")}),
        ("Lokasi", {"fields": ("alamat", "kota", "latitude", "longitude"), "description": PETUNJUK_KOORDINAT}),
    )


admin.site.register(Toko, LokasiAdmin)
admin.site.register(PemasokSawit, LokasiAdmin)
admin.site.register(Konsumen, LokasiAdmin)
admin.site.register(PilotPlant, PilotPlantAdmin)
