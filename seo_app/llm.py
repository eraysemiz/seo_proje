"""LM Studio istemcisi: oneri uretme, bicim/sadakat dogrulamasi.

Model yalnizca sayfa katmanindaki dort alan icin oneri uretir: title, meta_description,
h1, img_alt. Canli erisim denetimlerinden (robots, sitemap, HTTPS, hiz...) gelen sorunlar
modele hic gonderilmez; bunlar kural tabanli duzeltme veya elle mudahale isidir.
"""
import json
import re
import time

import requests

from .cikarma import ALT_LIMIT, GENEL_KOKLER, dosya_adi, kelimeler, kokler
from .kurallar import ALAN_SORUN, IZINLI_ALANLAR

# alan basina izinli karakter araligi (sistem istemindeki sinirlarla ayni)
UZUNLUK_SINIRLARI = {"title": (30, 60), "meta_description": (70, 160), "h1": (5, 70), "img_alt": (3, 125)}
_UZUNLUK_NEDENI = re.compile(r"^(title|meta|h1|alt)_uzunluk_(\d+)$")
_NEDEN_ALANI = {"title": "title", "meta": "meta_description", "h1": "h1", "alt": "img_alt"}


def sema_olustur(alanlar):
    """Yalnizca verilen (sorunu olan) alanlara izin veren JSON semasi: sorunsuz alana oneri sema duzeyinde
    engellenir. Uzunluk kisiti (minLength/maxLength) bilerek konmaz: LM Studio maxLength'i metni kelime
    ortasindan keserek uyguluyor (16 Kasim olcumu) ve kesik metin dogrulayicidan gecebiliyor. Uzunluk
    dogrulayicida (UZUNLUK_SINIRLARI) kalir."""
    ogeler = []
    for a in alanlar:
        ogeler.append({"type": "object", "properties": {
            "alan": {"const": a}, "hedef": {"type": "string"},
            "yeni_deger": {"type": "string"},
            "gerekce": {"type": "string"}, "kaynaklar": {"type": "array", "items": {"type": "string"}}},
            "required": ["alan", "hedef", "yeni_deger", "gerekce"]})
    return {"type": "object", "properties": {"fixes": {"type": "array", "items": {"anyOf": ogeler}}},
            "required": ["fixes"]}


SYSTEM = (
    "Sen deneyimli bir SEO denetcisisin. Sana bir web sayfasindan cikarilmis veriler ve "
    "tespit edilmis sorunlar verilecek. Sadece asagidaki 4 alan icin oneri uretebilirsin:\n"
    "- title: sadece duz metin, 30-60 karakter, HTML etiketi YOK.\n"
    "- meta_description: sadece duz metin, 70-160 karakter, HTML etiketi YOK.\n"
    "- h1: sayfada h1 yoksa, sayfaya uygun kisa duz metin (5-70 karakter), <h1> etiketi YAZMA.\n"
    "- img_alt: 'hedef' alanina alt_metni_eksik_gorseller listesindeki 'id' degerini (ornek g1) AYNEN yaz. "
    "yeni_deger o gorsel icin kisa duz metin olsun; yalnizca dosya_adi ve baglam bilgisinden anlasilanlari yaz, "
    "bilgi yoksa genel ve dogru bir ifade kullan (ornek: 'Duyuru gorseli'). Her gorsel icin ayri oneri ver. "
    "Gorselde mevcut_alt varsa o deger dosya adi ya da genel bir sozcuktur; onu tekrar etme.\n"
    "tespit_edilen_sorunlar listesindeki HER sorun icin, sinirda olsa bile "
    "(ornegin 29 karakterlik title), bir oneri uret. Listede olmayan sorunlar icin oneri URETME. "
    "Ayni alan icin birden fazla oneri verme (img_alt haric). Sayfa verisinde gecmeyen hicbir bilgi veya "
    "iddia ekleme: title, meta_description ve h1 icinde yalnizca sayfa verisinde (title, meta, h1, h2, metin_ozeti) "
    "gecen kavramlari kullan; 'uzmanlasmis', 'basarili', 'lider' gibi dogrulanamayan nitelemeler yazma, "
    "'bizim/universitemiz' gibi birinci kisi anlatim kullanma. Metin Turkce olsun. title, meta_description ve h1 icin 'hedef' bos birakilir. "
    "Sayfa verisi kisa gorunse bile oneriyi her zaman sayfanin kendi verisinden kur: site_adi, title, h1, h2, h3, "
    "metin_ozeti ve gorsel baglamlarindaki kavramlari birlestir; bunlar listedeki her sorun icin dogru bir oneriye yeter. "
    "SEO BILGI TABANI parcalari yazim yonergesidir, sayfa bilgisi degildir: oradaki ornek ifadeleri sayfaya ait bilgi gibi yazma. "
    "Her oneride dayandigin bilgi tabani parcalarinin kimliklerini (ornek t02) 'kaynaklar' listesine yaz. "
    "Cevabin SADECE su bicimde tek bir JSON nesnesi olsun, baska hicbir sey yazma: "
    '{"fixes":[{"alan":"title|meta_description|h1|img_alt","hedef":"","yeni_deger":"...","gerekce":"...","kaynaklar":["t02"]}]}'
)

# yalnizca sayfa getirme kosullarinda sisteme eklenir; diger kosullarin istemi aynen kalir
SAYFA_NOTU = ("\nilgili_sayfa_bolumleri ve ek_sayfa_bolumleri bu sayfanin ana iceriginden alinmis metinlerdir; "
              "sayfa verisidir. Oneride kavramlari metin_ozeti ile birlikte bunlardan da alabilirsin.")


def istek_adresi(url):
    """Windows'ta 'localhost' once IPv6 (::1) adresine cozulur; LM Studio yalnizca IPv4'te
    dinlediginde her istek ~2 sn bekleyip IPv4'e duser. Istekler dogrudan 127.0.0.1'e gider;
    kullaniciya gosterilen adres degismez."""
    return re.sub(r"//localhost(?=[:/]|$)", "//127.0.0.1", url or "")


# Sistem isteminde yasaklanan, dogrulanamayan ovgu/nitelemelerin kelime basi bicimleri.
# Kelime kokunun sayfada bir yerde gecmesi iddianin dogru oldugunu gostermez; bu yuzden
# bunlar, sayfanin kendi title/meta/h1 metninde aynen gecmedikce reddedilir.
YASAKLI_ONEKLER = ("uzmanlaş", "uzmanlas", "başarıl", "basaril", "lider", "öncü", "oncu",
                   "mükemmel", "mukemmel", "seçkin", "seckin", "prestij", "saygın", "saygin",
                   "köklü", "koklu")
YASAKLI_IFADELER = ("dünya çapında", "dunya capinda", "en iyi")


def _yasakli_ifadeler(v, d):
    """Onerideki dogrulanamayan nitelemeleri dondurur (sayfanin kendi metninde gecenler haric)."""
    izinli = d.get("sayfa_kelimeleri", set())
    kel = kelimeler(v)
    bulunan = {k for k in kel if k.startswith(YASAKLI_ONEKLER) and k not in izinli}
    duz = " " + " ".join(kel) + " "
    bulunan |= {i for i in YASAKLI_IFADELER if " " + i + " " in duz}
    return sorted(bulunan)


def modelleri_listele(url, timeout=10):
    r = requests.get(istek_adresi(url) + "/models", timeout=timeout)
    r.raise_for_status()
    return [m["id"] for m in r.json().get("data", [])]


def model_durumlari(url, timeout=10):
    """Modellerin bellekte yuklu olup olmadigini dondurur.
    /v1/models, LM Studio'da 'anında yukleme' acikken indirilmis TUM modelleri listeler;
    gercek durum LM Studio'ya ozgu /api/v0/models ucundan okunur. Bu uc yoksa
    (baska bir sunucu) durum bilinmiyor (None) olarak isaretlenir."""
    kok = istek_adresi(url).rstrip("/")
    kok = kok[:-3] if kok.endswith("/v1") else kok
    try:
        r = requests.get(kok + "/api/v0/models", timeout=timeout)
        r.raise_for_status()
        return [{"id": m["id"], "tur": m.get("type"), "yuklu": m.get("state") == "loaded"}
                for m in r.json().get("data", [])]
    except (requests.RequestException, KeyError, ValueError):
        return [{"id": m, "tur": "embeddings" if "embed" in m.lower() else None, "yuklu": None}
                for m in modelleri_listele(url, timeout)]


class ModelHatasi(RuntimeError):
    """LM Studio'ya ulasilamadiginda veya secilen model kullanilamadiginda firlatilir.
    Mesaj kullaniciya oldugu gibi gosterilir."""


def modelleri_dogrula(url, modeller, timeout=10):
    """Taramadan once LM Studio sunucusunun acik ve secilen modellerin yuklu oldugunu denetler.
    Sorun varsa ModelHatasi firlatir; sessizce baska bir modele veya modelsiz calismaya gecilmez."""
    modeller = [m for m in modeller if m]
    if not modeller:
        raise ModelHatasi("Sohbet modeli seçilmedi. 'Modelleri getir' ile listeyi yenileyip bir model seçin.")
    try:
        durumlar = {m["id"]: m for m in model_durumlari(url, timeout)}
    except (requests.RequestException, ValueError, KeyError) as e:
        raise ModelHatasi("LM Studio sunucusuna ulaşılamadı (" + url + "). LM Studio'yu açıp Developer "
                          "sekmesinden sunucuyu başlatın ve adresin doğru olduğunu kontrol edin. "
                          "Ayrıntı: " + type(e).__name__) from e
    bulunamayan = [m for m in modeller if m not in durumlar]
    if bulunamayan:
        raise ModelHatasi("Seçilen model LM Studio'da bulunamadı: " + ", ".join(bulunamayan) +
                          " (" + url + "). Mevcut modeller: " + (", ".join(durumlar) or "yok") + ".")
    yuklu_degil = [m for m in modeller if durumlar[m].get("yuklu") is False]
    if yuklu_degil:
        raise ModelHatasi("Seçilen model LM Studio'da yüklü değil: " + ", ".join(yuklu_degil) +
                          " (" + url + "). Modeli LM Studio'da yükleyip tekrar deneyin.")


def json_ayikla(metin):
    """<think> bloklarini temizler, metindeki ilk JSON nesnesini okur."""
    metin = re.sub(r"<think>.*?</think>", "", metin, flags=re.S)
    metin = re.sub(r"<think>.*", "", metin, flags=re.S)      # kapanmamis dusunme blogu
    a, b = metin.find("{"), metin.rfind("}")
    if a == -1 or b <= a:
        return None
    try:
        return json.loads(metin[a:b + 1])
    except json.JSONDecodeError:
        return None


def girdi_kokleri(veri):
    """Modele giden sayfa verisinin kelime kokleri (tespit edilen sorunlarin aciklamalari haric).
    Dogrulayicinin sozlugu (cikarma: ana icerik + title/meta/h1) menu/ust bilgideki h2'leri ve gorsel
    baglamlarini icermez; model ise bunlari gorur. Uydurma retlerinin kaynagini ayirmak icin kullanilir."""
    parcalar = [veri.get("title") or "", veri.get("meta_description") or "", veri.get("site_adi") or "",
                veri.get("metin_ozeti") or ""]
    for alan in ("h1", "h2", "h3", "ilgili_sayfa_bolumleri", "ek_sayfa_bolumleri"):
        parcalar += [str(x) for x in (veri.get(alan) or [])]
    for g in veri.get("alt_metni_eksik_gorseller") or []:
        parcalar += [g.get("dosya_adi") or "", g.get("baglam") or "", g.get("mevcut_alt") or ""]
    return kokler(" ".join(parcalar))


def _ret_kokleri(neden):
    """'sayfada_olmayan_ifade: a, b' nedenindeki kokler; baska nedenlerde None."""
    if not str(neden).startswith("sayfada_olmayan_ifade:"):
        return None
    return [k.strip() for k in str(neden).split(":", 1)[1].split(",") if k.strip()]


def dogrula(f, d, sorun_kodlari, kabul_edilen, gorsel_id, ek_kokler=frozenset()):
    """Onerinin biciminin ve gerekliliginin kontrolu. (gecerli_mi, neden) dondurur.
    ek_kokler: sayfada gecmese de bilinen sayilan kokler (sadakat_sozlugu="girdi": modele verilen veri)."""
    if not isinstance(f, dict) or f.get("alan") not in IZINLI_ALANLAR:
        return False, "gecersiz_alan"
    if not isinstance(f.get("hedef") or "", str):   # model hedefi liste/nesne verebiliyor (22 Kasim, aday3)
        return False, "gecersiz_hedef"
    v = f.get("yeni_deger")
    if not isinstance(v, str) or not v.strip():
        return False, "bos_deger"
    v = v.strip()
    if "<" in v or ">" in v:
        return False, "html_etiketi_iceriyor"
    alan, hedef = f["alan"], (f.get("hedef") or "").strip()
    if not any(k in sorun_kodlari for k in ALAN_SORUN[alan]):
        return False, "sorun_yok_gereksiz_degisiklik"
    for a, onek in (("title", "title"), ("meta_description", "meta"), ("h1", "h1")):
        alt_s, ust_s = UZUNLUK_SINIRLARI[a]
        if alan == a and not alt_s <= len(v) <= ust_s:
            return False, onek + "_uzunluk_" + str(len(v))
    from .yz_oneri import kalip_denetimi           # dongusel ice aktarma: yz_oneri llm'i kullanir
    neden = kalip_denetimi(alan, v, d.get("site_adi"))
    if neden:
        return False, neden
    if alan in ("title", "meta_description", "h1"):
        yasakli = _yasakli_ifadeler(v, d)
        if yasakli:
            return False, "dogrulanamayan_niteleme: " + ", ".join(yasakli)
        bilinmeyen = sorted(k for k in kokler(v) if k not in d["kelime_kokleri"] and k not in GENEL_KOKLER
                            and k not in ek_kokler)
        if len(bilinmeyen) >= 2:                      # sayfada gecmeyen en az 2 icerik kelimesi
            return False, "sayfada_olmayan_ifade: " + ", ".join(bilinmeyen)
    if alan == "img_alt":
        if hedef not in gorsel_id:
            return False, "hedef_gorsel_listede_yok"
        alt_s, ust_s = UZUNLUK_SINIRLARI["img_alt"]
        if not alt_s <= len(v) <= ust_s:
            return False, "alt_uzunluk_" + str(len(v))
    anahtar = (alan, hedef if alan == "img_alt" else "")
    if anahtar in kabul_edilen:
        return False, "ayni_alan_tekrar"
    return True, ""


def ret_aciklamasi(alan, deger, neden):
    """Ret nedenini modelin uygulayabilecegi somut bir talimata cevirir (yeniden deneme geri bildirimi).
    Uzunlukta kac karakter kisaltilip uzatilacagi, uydurmada hangi koklerin sayfada olmadigi yazilir;
    diger nedenler oldugu gibi doner."""
    m = _UZUNLUK_NEDENI.match(str(neden))
    if m:
        a = _NEDEN_ALANI[m.group(1)]
        n, (alt_s, ust_s) = int(m.group(2)), UZUNLUK_SINIRLARI[a]
        islem = (f"en az {n - ust_s} karakter kısalt" if n > ust_s else f"en az {alt_s - n} karakter uzat")
        return f"{n} karakter; {a} {alt_s}-{ust_s} karakter olmalı: {islem}."
    kokler_ = _ret_kokleri(neden)
    if kokler_:
        return ("Sayfa verisinde geçmeyen kelimeler kullanıldı (" + ", ".join(k + "*" for k in kokler_) +
                "); yalnızca sayfa verisindeki kavramları kullan.")
    return str(neden)


def _cagri(url, payload, timeout, ilerleme=None):
    """Akisli (stream) istek: uzun uretimde zaman asimi olmaz."""
    t0 = time.time()
    icerik, dusunme, bitis, n = [], [], None, 0
    ilk, son_t, parca = None, None, 0        # ilk token zamani, son token zamani, token parcasi sayisi
    with requests.post(istek_adresi(url) + "/chat/completions", json=payload, stream=True,
                       timeout=(10, timeout)) as r:
        r.raise_for_status()
        r.encoding = "utf-8"
        for satir in r.iter_lines(decode_unicode=True):
            if not satir or not satir.startswith("data:"):
                continue
            veri = satir[5:].strip()
            if veri == "[DONE]":
                break
            try:
                ch = json.loads(veri)["choices"][0]
            except (json.JSONDecodeError, KeyError, IndexError):
                continue
            delta = ch.get("delta") or {}
            if delta.get("content"):
                icerik.append(delta["content"])
            if delta.get("reasoning_content"):
                dusunme.append(delta["reasoning_content"])
            if delta.get("content") or delta.get("reasoning_content"):
                son_t = time.time()
                parca += 1
                if ilk is None:
                    ilk = son_t
            if ch.get("finish_reason"):
                bitis = ch["finish_reason"]
            n += 1
            if ilerleme and n % 40 == 0:
                ilerleme(round(time.time() - t0), sum(map(len, dusunme)), sum(map(len, icerik)))
    hiz = round((parca - 1) / (son_t - ilk), 1) if ilk and son_t and parca > 2 and son_t > ilk else None
    return {"icerik": "".join(icerik), "dusunme": "".join(dusunme), "bitis": bitis, "sure": time.time() - t0,
            "ilk_token_sn": round(ilk - t0, 2) if ilk else None,   # istemin islenme suresi
            "parca": parca, "uretim_hizi": hiz}                    # yaklasik token/sn (1 parca ~ 1 token)


def _oneri_anahtari(f):
    """Kabul edilen oneriler kumesindeki anahtar: (alan, gorsel hedefi ya da "")."""
    return f.get("alan"), ((f.get("hedef") or "").strip() if f.get("alan") == "img_alt" else "")


def _kapanmis_mi(f, kabul):
    """Oneri, zaten kabul edilmis bir alana mi (gecersiz bicimdeki oneri hayir: dogrulayici karar verir)."""
    if not isinstance(f, dict) or f.get("alan") not in IZINLI_ALANLAR or not isinstance(f.get("hedef") or "", str):
        return False
    return _oneri_anahtari(f) in kabul


def _eksik_alanlar(kodlar, gecerli):
    return [a for a in IZINLI_ALANLAR
            if any(k in kodlar for k in ALAN_SORUN[a]) and not any(f["alan"] == a for f in gecerli)]


def llm_fixes(d, issues, model, filename, url, max_tokens, timeout, use_schema,
              retry=1, few_shot="", ilerleme=None, kaynak_kimlikleri=(), sayfa_bolumleri=(), tekrar_getir=None,
              sadakat_sozlugu="icerik", geri_bildirim="kod", aday_sayisi=1, aday_sicakligi=0.7):
    """Modelden oneri ister, dogrular ve eksik kalan alanlar icin bir kez daha sorar.
    kaynak_kimlikleri: isteme eklenen bilgi tabani parcalarinin kimlikleri; onerideki
    'kaynaklar' bunlarla sinirlanir (verilmemis bir kimlige atif kayda gecmez, sayilir).
    sayfa_bolumleri: ana icerikten getirilmis, ozette olmayan bolumler (ogretme.sayfa_getir).
    tekrar_getir(reddedilenler, eksik_alanlar): yeniden denemede ret nedenine gore ek sayfa bolumu getirir.
    geri_bildirim: "kod" (varsayilan, yalnizca ret kodlari) ya da "sayisal" (onceki deger + ret_aciklamasi).
    aday_sayisi: ilk denemede uretilen cevap sayisi; ilki sicaklik 0, digerleri aday_sicakligi ile.
    sadakat_sozlugu: "icerik" (varsayilan) ya da "girdi"; "girdi"de modele verilen verideki kokler de sayfada
    gecmis sayilir. Her sayfada_olmayan_ifade retine, koklerinden modelin girdisinde olanlar
    ("girdide_olan_kokler") yazilir: ret dogrulayici ile girdi uyumsuzlugundan mi, uydurmadan mi."""
    kodlar = [i["sorun"] for i in issues]
    # model uzun src yollarini bozabildigi icin gorselleri kisa kimliklerle (g1, g2...) adlandiriyoruz
    # gorsel kimligi belge icindeki sira numarasina baglidir; ayni src'yi paylasan
    # (ornegin tembel yukleme yer tutucusu) gorsellere tek oneri topluca yazilmaz
    # alt metni dosya adi ya da genel sozcuk olan gorseller de ayni listede, mevcut degerleriyle verilir
    hedefler = list(d["img_no_alt"]) + (list(d.get("img_anlamsiz_alt") or [])
                                        if "alt_metni_anlamsiz" in kodlar else [])
    gorsel_id = {"g" + str(i + 1): g for i, g in enumerate(hedefler[:ALT_LIMIT])}
    gorseller = [{"id": k, "dosya_adi": dosya_adi(g["src"]), "baglam": d["img_baglam"].get(g["sira"], ""),
                  **({"mevcut_alt": g["alt"]} if g.get("alt") else {})}
                 for k, g in gorsel_id.items()]
    # metin_ozeti: menu ve baglanti listeleri ayiklanmis icerik bolgesi (cikarma.extract)
    veri = {"dosya": filename, "site_adi": d.get("site_adi"), "title": d["title"],
            "meta_description": d["meta_description"], "h1": d["h1"], "h2": d["h2"], "h3": d.get("h3", []),
            "alt_metni_eksik_gorseller": gorseller,
            "metin_ozeti": d.get("icerik_ozeti") or d["text_sample"], "tespit_edilen_sorunlar": issues}
    if sayfa_bolumleri:
        veri["ilgili_sayfa_bolumleri"] = list(sayfa_bolumleri)
    sistem = {"role": "system", "content": SYSTEM + (SAYFA_NOTU if sayfa_bolumleri or tekrar_getir else "") + few_shot}
    mesajlar = [sistem, {"role": "user", "content": json.dumps(veri, ensure_ascii=False)}]
    girdi = girdi_kokleri(veri)
    sema = sema_olustur([a for a in IZINLI_ALANLAR if any(k in kodlar for k in ALAN_SORUN[a])]) if use_schema else None

    # yok_sayilan: yeniden denemede modelin zaten kabul edilmis alanlari tekrar gondermesi.
    # Bunlar kalite reddi degildir; ret sayisini sisirmemeleri icin ayri tutulur.
    gecerli, reddedilen, yok_sayilan, kabul = [], [], [], set()
    izinli_kaynak, gecersiz_kaynak = set(kaynak_kimlikleri), 0
    denemeler, toplam_sure, ilk_json, son = [], 0.0, None, None
    ek_sayi = 0                     # bu denemenin istemine eklenen ek sayfa bolumu (ret nedenine gore)
    for deneme in range(retry + 1):
        yeni_red = []
        # ilk denemede aday_sayisi kadar cevap uretilir (ilki sicaklik 0, digerleri aday_sicakligi);
        # dogrulayicidan gecen ilk oneri alani kapatir. Yeniden deneme her zaman tek cevaptir.
        for aday in range(max(1, aday_sayisi) if deneme == 0 else 1):
            payload = {"model": model, "temperature": 0 if aday == 0 else aday_sicakligi, "max_tokens": max_tokens,
                       "stream": True, "messages": mesajlar}
            if use_schema:
                payload["response_format"] = {"type": "json_schema",
                                              "json_schema": {"name": "seo_fixes", "strict": True,
                                                              "schema": sema}}
            son = _cagri(url, payload, timeout, ilerleme)
            toplam_sure += son["sure"]
            obj = json_ayikla(son["icerik"])
            liste_var = isinstance(obj, dict) and isinstance(obj.get("fixes"), list)
            if ilk_json is None:
                ilk_json = liste_var
            aday_red, yeni_yok, kabul_say = [], [], 0
            for f in (obj["fixes"] if liste_var else []):
                if aday > 0 and _kapanmis_mi(f, kabul):
                    yeni_yok.append({"deneme": deneme + 1, "aday": aday + 1, "oneri": f})   # alan zaten kapandi
                    continue
                ok_f, neden = dogrula(f, d, kodlar, kabul, gorsel_id,
                                      girdi if sadakat_sozlugu == "girdi" else frozenset())
                if not ok_f and neden == "ayni_alan_tekrar" and deneme > 0:
                    yeni_yok.append({"deneme": deneme + 1, "oneri": f})
                elif ok_f:
                    f["yeni_deger"] = f["yeni_deger"].strip()
                    f.setdefault("gerekce", "")
                    ham = f.get("kaynaklar") if isinstance(f.get("kaynaklar"), list) else []
                    f["kaynaklar"] = [x for x in ham if isinstance(x, str) and x in izinli_kaynak]
                    gecersiz_kaynak += len(ham) - len(f["kaynaklar"])
                    h = (f.get("hedef") or "").strip()
                    f["hedef"] = h
                    if f["alan"] == "img_alt":
                        f["hedef_src"] = gorsel_id[h]["src"]
                        f["hedef_sira"] = gorsel_id[h]["sira"]
                    kabul.add(_oneri_anahtari(f))
                    gecerli.append(f)
                    kabul_say += 1
                else:
                    red = {"deneme": deneme + 1, "neden": neden, "oneri": f}
                    ret_kokleri = _ret_kokleri(neden)
                    if ret_kokleri is not None:
                        red["girdide_olan_kokler"] = [k for k in ret_kokleri if k in girdi]
                    aday_red.append(red)
            yeni_red += aday_red
            reddedilen += aday_red
            yok_sayilan += yeni_yok
            denemeler.append({"deneme": deneme + 1, "aday": aday + 1, "sure_sn": round(son["sure"], 2),
                              "bitis_nedeni": son["bitis"],
                              "kabul": kabul_say, "reddedilen": len(aday_red), "yok_sayilan": len(yeni_yok),
                              "dusunme_karakter": len(son["dusunme"]), "cevap_karakter": len(son["icerik"]),
                              "istem_karakter": sum(len(m["content"]) for m in mesajlar),
                              "ilk_token_sn": son["ilk_token_sn"], "uretilen_parca": son["parca"],
                              "uretim_hizi_tps": son["uretim_hizi"], "ek_sayfa_bolumu": ek_sayi})
        eksik = _eksik_alanlar(kodlar, gecerli)
        if not eksik or deneme == retry:
            break
        geri = {"gorev": "Onceki cevapta asagidaki alanlar icin gecerli oneri yok. SADECE bu alanlar icin, "
                         "kurallara uyan oneri uret ve ayni JSON bicimini kullan.",
                "eksik_alanlar": eksik}
        # cok adayli denemede baska adayin kapattigi alanlarin retleri geri bildirime girmez; tek adayli
        # "kod" mesaji 16 Kasim oncesiyle ayni kalsin diye filtrelenmez
        geri_red = ([r for r in yeni_red if isinstance(r.get("oneri"), dict) and r["oneri"].get("alan") in eksik]
                    if aday_sayisi > 1 or geri_bildirim == "sayisal" else yeni_red)
        if geri_bildirim == "sayisal":       # onceki deger ve somut duzeltme talimati (ret_aciklamasi)
            geri["reddedilen_oneriler"] = [
                {"alan": r["oneri"].get("alan"), "onceki_deger": r["oneri"].get("yeni_deger"),
                 "sorun": ret_aciklamasi(r["oneri"].get("alan"), r["oneri"].get("yeni_deger"), r["neden"]),
                 **({"hedef": r["oneri"].get("hedef")} if r["oneri"].get("alan") == "img_alt" else {})}
                for r in geri_red]
        else:                                # varsayilan: yalnizca ret kodlari (16 Kasim oncesi mesaj)
            geri["reddedilme_nedenleri"] = [r["neden"] for r in geri_red]
        geri["sayfa_verisi"] = veri
        if tekrar_getir:
            ek = tekrar_getir(yeni_red, eksik)
            ek_sayi = len(ek)
            if ek:
                geri["ek_sayfa_bolumleri"] = ek
                girdi = girdi | girdi_kokleri({"ek_sayfa_bolumleri": ek})
        mesajlar = [sistem, {"role": "user", "content": json.dumps(geri, ensure_ascii=False)}]

    return {
        "fixes": gecerli, "reddedilen": reddedilen, "yok_sayilan": yok_sayilan, "json_gecerli": bool(ilk_json),
        "sayfa_bolumu": len(sayfa_bolumleri or ()),
        "ek_sayfa_bolumu": sum(x.get("ek_sayfa_bolumu", 0) for x in denemeler),
        "gecersiz_kaynak": gecersiz_kaynak,
        "sure_sn": round(toplam_sure, 2), "bitis_nedeni": son["bitis"],
        "dusunme_karakter": sum(x["dusunme_karakter"] for x in denemeler),
        "cevap_karakter": sum(x["cevap_karakter"] for x in denemeler),
        "denemeler": denemeler, "ham": son["icerik"][:1500], "dusunme_basi": son["dusunme"][:300],
    }
