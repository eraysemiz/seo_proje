"""Yonetici modunda siteye yazma katmani.

Siteye yapilan her erisim SiteAdaptoru arayuzunden gecer: oku, yaz, listele, yedekle, geri_al.
Simdilik yalnizca yerel dosya sistemi adaptoru vardir (YerelDosyaAdaptoru). FTP/SFTP ya da bir
CMS API'si icin ayni arayuzu uygulayan bir sinif yazilip ADAPTORLER sozlugune eklenmesi yeterlidir;
yonetici akisi (yonetici.py) adaptorun turunu bilmez.

Guvenlik: adaptor yalnizca kurulurken verilen koke yazabilir. Mutlak yollar, '..' parcalari,
sembolik baglantilar ve Windows baglanti noktalari (junction) uzerinden kok disina cikis reddedilir
(YolGuvenligiHatasi). Yedek klasoru kokun icinde olamaz (yedek sitenin parcasi gibi sunulmasin).
Standart modda (Mod 2) bu modul hic kullanilmaz.
"""
import errno
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath


class YolGuvenligiHatasi(PermissionError):
    """Yapilandirilan hedefin disina erisim denemesi."""


def ozet_hash(veri):
    return hashlib.sha256(veri).hexdigest()


def yerine_koy(kaynak, hedef):
    """os.replace; Windows'ta baska surec (masaustu, virus tarayici) dosyayi o an aciksa yeniden dener."""
    for kalan in range(19, -1, -1):
        try:
            os.replace(kaynak, hedef)
            return
        except PermissionError:
            if not kalan:
                raise
            time.sleep(0.05)


def _eski_yedegi_ayir(hedef):
    try:
        if (hedef / "manifest.json").exists():
            raise FileExistsError(hedef)
        try:
            hedef.rmdir()
            return
        except OSError as e:
            if e.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                raise
        kimlik = hedef.stat().st_ino
        if (hedef / "manifest.json").exists():
            raise FileExistsError(hedef)
        # Ayni yari yedegi tasiyanlar ayni dolu hedefe carpar; yeni yedek yerinden oynatilmaz.
        yerine_koy(hedef, hedef.with_name(f"{hedef.name}_yarim_{kimlik:x}"))
    except FileNotFoundError:
        pass


def yedek_yaz(hedef, veriler, tanim):
    """(yol, bayt) ciftlerini hedef/dosyalar/<yol> + manifest.json olarak yazar; {yol: sha256} dondurur.

    Yedek yandaki gecici klasorde kurulur, her dosyasi geri okunup denetlenir ve tamamlaninca adi degistirilir:
    hedef varsa yedek tamdir. Surec oldurulurse gecici klasor kalir; adi her seferinde farkli oldugundan
    sonraki denemeyi engellemez. Manifesti olan klasore dokunulmaz (FileExistsError); manifestsiz hedef
    (yarida kalmis eski bir yedek) bos degilse silinmeden kenara alinir."""
    hedef = Path(hedef)
    try:
        _eski_yedegi_ayir(hedef)
    except OSError:
        if (hedef / "manifest.json").exists():
            raise FileExistsError("Yedek klasörü zaten var: " + str(hedef)) from None
        raise
    hedef.parent.mkdir(parents=True, exist_ok=True)       # dongu disinda: ust yol dosyaysa hata verir, donmez
    while True:
        # "yedek" kadar kisa ad: gecici klasorde Windows yol siniri (260) yedegin kendisinden once asilmasin
        ek = uuid.uuid4().hex[:4]
        gecici = hedef.with_name("~" + ek)
        try:
            gecici.mkdir()
            break
        except FileExistsError:                           # onceki bir kesintiden kalmis: dokunulmaz
            continue
    try:
        dosyalar, manifest = gecici / "dosyalar", {}
        dosyalar.mkdir()
        for yol, veri in veriler:
            (dosyalar / yol).parent.mkdir(parents=True, exist_ok=True)
            (dosyalar / yol).write_bytes(veri)
            manifest[yol] = ozet_hash(veri)
        # hepsi yazildiktan sonra: yalnizca harf buyuklugu farkli yollar ayni dosyaya dusebilir, Windows
        # aygit adlarinda (con, nul) dosya hic olusmaz
        for yol, beklenen in manifest.items():
            if not (dosyalar / yol).is_file() or ozet_hash((dosyalar / yol).read_bytes()) != beklenen:
                raise OSError("Yedek doğrulanamadı, siteye yazılmadı: " + yol)
        (gecici / "manifest.json").write_text(json.dumps({
            "adaptor": tanim, "zaman": time.strftime("%Y-%m-%d %H:%M:%S"), "dosyalar": manifest},
            ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            yerine_koy(gecici, hedef)
        except OSError:
            if (hedef / "manifest.json").exists():
                raise FileExistsError("Yedek klasörü zaten var: " + str(hedef)) from None
            raise
    except BaseException:
        if not (gecici / "manifest.json").exists():       # manifesti olan klasor hicbir zaman silinmez
            shutil.rmtree(gecici, ignore_errors=True)    # yalnizca bu cagrinin olusturdugu klasor
        raise
    return manifest


class SiteAdaptoru(ABC):
    """Siteye erisim arayuzu. Yollar her zaman koke gore, '/' ayracli goreli yollardir."""
    tur = "soyut"

    @abstractmethod
    def oku(self, yol) -> bytes: ...

    @abstractmethod
    def yaz(self, yol, veri: bytes):
        """Yazar. Hedef icerigi degistirerek kaydedebiliyorsa gercekte kaydedilen baytlari, yoksa None dondurur."""

    @abstractmethod
    def var_mi(self, yol) -> bool: ...

    @abstractmethod
    def listele(self) -> list: ...

    @abstractmethod
    def yedekle(self, hedef_klasor) -> dict:
        """Sitenin tam yedegini alir; {yol: sha256} manifestini dondurur."""

    @abstractmethod
    def geri_al(self, yedek_klasor, son_yazilan=None, geri_yazildi=None) -> dict:
        """Siteyi yedekteki haline dondurur; dogrulama ozetini dondurur. son_yazilan: {yol: sha256 ya da
        [sha256...]}, aracin yazmis olabilecegi icerikler (sozlukte olmayan yola arac hic yazmamistir; None:
        bilinmiyor); sonraki duzenlemeleri ezmemesi gereken adaptorler kullanir. Ozetin istege bagli alanlari:
        "atlanan" ({"yol", "neden"}; geri yazilmayanlar), "disarida_degisen" (bu geri almada dokunulmayan, yedekten
        farkli ya da okunamayan yollar), "kalan_hashler" ({yol: [sha256...]}; geri almadan sonra sitede kalmis
        olabilecek, aracin yazdigi kanitlanan icerikler).
        geri_yazildi(yol): son_yazilan'i kullanan adaptor her dogrulanmis geri yazmadan hemen sonra cagirir."""

    def hashler(self) -> dict:
        return {y: ozet_hash(self.oku(y)) for y in self.listele()}

    def tanim(self) -> dict:
        return {"tur": self.tur}


def goreli_yol_denetle(yol):
    """Adaptore verilen yolun yalnizca kok altinda kalan goreli bir yol oldugunu denetler."""
    if not isinstance(yol, str) or not yol or "\x00" in yol:
        raise YolGuvenligiHatasi("Geçersiz yol: " + repr(yol))
    duz = yol.replace("\\", "/")
    p = PurePosixPath(duz)
    if duz.startswith("/") or p.is_absolute() or (len(duz) > 1 and duz[1] == ":"):
        raise YolGuvenligiHatasi("Mutlak yola yazılamaz: " + yol)
    if any(parca in ("..", "") for parca in duz.split("/")):
        raise YolGuvenligiHatasi("Hedef dışına çıkan yol reddedildi: " + yol)
    return duz


class YerelDosyaAdaptoru(SiteAdaptoru):
    """Yerel bir klasorde duran sitenin belge koku (ornegin test_sitesi/site)."""
    tur = "yerel"

    def __init__(self, kok):
        kok_yolu = Path(kok)
        if not kok_yolu.is_dir():
            raise FileNotFoundError("Site kök klasörü bulunamadı: " + str(kok))
        if kok_yolu.is_symlink() or _baglanti_noktasi_mi(kok_yolu):
            raise YolGuvenligiHatasi("Site kökü sembolik bağlantı olamaz: " + str(kok))
        self.kok = kok_yolu.resolve()

    def tanim(self):
        return {"tur": self.tur, "kok": str(self.kok)}

    def _guvenli(self, yol):
        duz = goreli_yol_denetle(yol)
        hedef = self.kok
        for parca in duz.split("/"):
            hedef = hedef / parca
            # yol uzerindeki herhangi bir sembolik baglanti ya da junction kok disina cikabilir
            if hedef.is_symlink() or _baglanti_noktasi_mi(hedef):
                raise YolGuvenligiHatasi("Sembolik bağlantı üzerinden yazma reddedildi: " + yol)
        cozulmus = hedef.resolve()
        if cozulmus != self.kok and self.kok not in cozulmus.parents:
            raise YolGuvenligiHatasi("Hedef dışına yazma reddedildi: " + yol)
        return cozulmus

    def oku(self, yol):
        return self._guvenli(yol).read_bytes()

    def var_mi(self, yol):
        try:
            return self._guvenli(yol).is_file()
        except YolGuvenligiHatasi:
            return False

    def yaz(self, yol, veri):
        hedef = self._guvenli(yol)
        hedef.parent.mkdir(parents=True, exist_ok=True)
        # once ayni klasorde gecici dosyaya yazilir, sonra yerine konur: yarim yazilmis dosya kalmaz
        fd, gecici = tempfile.mkstemp(dir=hedef.parent, prefix=".yaziliyor_")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(veri)
            os.replace(gecici, hedef)
        except BaseException:
            Path(gecici).unlink(missing_ok=True)
            raise

    def listele(self):
        sonuc = []
        for kok, klasorler, dosyalar in os.walk(self.kok, followlinks=False):
            klasorler[:] = [k for k in klasorler if not (Path(kok, k).is_symlink() or _baglanti_noktasi_mi(Path(kok, k)))]
            for ad in dosyalar:
                p = Path(kok, ad)
                if not p.is_symlink():
                    sonuc.append(p.relative_to(self.kok).as_posix())
        return sorted(sonuc)

    def _kok_disi(self, klasor):
        klasor = Path(klasor).resolve()
        if klasor == self.kok or self.kok in klasor.parents:
            raise YolGuvenligiHatasi("Yedek klasörü site kökünün içinde olamaz: " + str(klasor))
        return klasor

    def yedekle(self, hedef_klasor):
        return yedek_yaz(self._kok_disi(hedef_klasor), ((yol, self.oku(yol)) for yol in self.listele()),
                         self.tanim())

    def geri_al(self, yedek_klasor, son_yazilan=None, geri_yazildi=None):
        # son_yazilan ve geri_yazildi yerelde kullanilmaz: tum kok geri yuklenir
        yedek = self._kok_disi(yedek_klasor)
        bilgi = json.loads((yedek / "manifest.json").read_text(encoding="utf-8"))
        if Path(bilgi["adaptor"]["kok"]).resolve() != self.kok:
            raise YolGuvenligiHatasi("Yedek başka bir site köküne ait: " + bilgi["adaptor"]["kok"])
        manifest = bilgi["dosyalar"]
        silinen = [y for y in self.listele() if y not in manifest]
        for y in silinen:                           # uygulamadan sonra eklenen dosyalar kaldirilir
            self._guvenli(y).unlink()
        geri_yazilan = 0
        for yol, beklenen in manifest.items():
            veri = (yedek / "dosyalar" / yol).read_bytes()
            if ozet_hash(veri) != beklenen:
                raise ValueError("Yedekteki dosya bozulmuş: " + yol)
            if not self.var_mi(yol) or ozet_hash(self.oku(yol)) != beklenen:
                self.yaz(yol, veri)
                geri_yazilan += 1
        simdi = self.hashler()
        return {"eslesiyor": simdi == manifest, "dosya_sayisi": len(manifest),
                "geri_yazilan": geri_yazilan, "silinen": silinen}


def _baglanti_noktasi_mi(p):
    """Windows'ta junction da bir dizin baglantisidir (Python 3.12+ is_junction)."""
    try:
        return bool(getattr(p, "is_junction", lambda: False)())
    except OSError:
        return False


# FTP/SFTP adaptorleri ayni arayuzle eklenebilir. "wordpress" dongusel ice aktarmayi onlemek icin
# adaptor_olustur icinde tembel kaydedilir (seo_app.wordpress bu modulu ice aktarir).
ADAPTORLER = {"yerel": YerelDosyaAdaptoru}


def adaptor_olustur(tur, **ayar):
    if tur == "wordpress":
        from .wordpress import WordPressAdaptoru
        ADAPTORLER.setdefault("wordpress", WordPressAdaptoru)
    if tur not in ADAPTORLER:
        raise NotImplementedError("Bu erişim türü henüz desteklenmiyor: " + str(tur) +
                                  " (desteklenen: " + ", ".join(sorted(set(ADAPTORLER) | {"wordpress"})) + ")")
    return ADAPTORLER[tur](**ayar)
