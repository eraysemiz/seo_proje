# WordPress desteği: tasarım

Tarih: 2026-11-28 · Dal: `wordpress-destegi` (`42c73d2`'den) · Durum: taslak, kullanıcı onayı bekliyor

## Amaç ve neden

Yönetici modu bugün yalnızca statik HTML kök klasörüne yazabiliyor (`YerelDosyaAdaptoru`). WordPress
sitelerinde tarayıcıya giden HTML bir dosya değil, PHP + veritabanından üretiliyor; bu yüzden araç WP
sitelerini tarayıp öneri üretebiliyor ama düzeltmeyi uygulayamıyor. Hedef: WP sitesinde de
tara → plan → onay → uygula → yeniden tara → geri al döngüsünün çalışması; ayrıca WP'ye özgü sorunların
taramada görünmesi.

## Kullanıcının kararları

- Yazma yolu: **WP REST API**, uygulama parolası ile.
- Taramaya **WordPress'e özgü denetimler** eklenir.
- Arayüz: **yalnızca masaüstü** (`masaustu/`). CLI (`yonet.py`) masaüstünün alt süreci olduğu için
  gereken argümanları alır; web arayüzü (`seo_app/web.py`) kapsam dışı.
- Test: elde WP sitesi yok; testler sahte HTTP yanıtlarıyla (enjekte edilen `requests.Session`).
- Yaklaşım: **A — sanal alan adaptörü** (aşağıda).

## Hedefler

1. `WordPressAdaptoru(SiteAdaptoru)`: her yazılabilir WP alanı sanal bir yol.
2. WP planlayıcı: taranan sayfanın bulgularını o sayfanın WP alanlarına eşleyen öneriler.
3. Yazma, `duzeltme.uygula` / `kararlari_coz` / `toplu_onaylanabilir_mi` üzerinden — **onay akışı
   değişmeden** geçerli.
4. Alan düzeyinde yedek, hash doğrulama, geri alma.
5. WP tarama denetimleri (salt okuma).
6. Masaüstünde WP hedefi seçme ve parola girme.

## Hedef dışı

- WP'ye eklenti/PHP kurmak, tema dosyası düzenlemek, `wp-config` ya da sunucu ayarına dokunmak.
- `<head>` düzeyi kural düzeltmeleri (charset, viewport, OG, canonical, robots meta, JSON-LD, defer):
  bunlar tema/eklenti işi → **elle** listesine WP'ye özgü talimatla gider.
- robots.txt / sitemap / yönlendirme yazımı (WP'de sanal ya da eklenti üretimi) → elle.
- Medya kütüphanesindeki `alt_text` alanını güncellemek (aşağıda neden).
- Web arayüzü, çoklu site (multisite) özel durumları, WooCommerce ürün alanları.

## Anti-hedefler (çalışsa bile başarısızlık sayılır)

- Onaysız tek bir REST yazma isteği gönderilmesi.
- Uygulama parolasının komut satırına, `degisiklikler.json`'a, `son_uygulama.json`'a, yedek
  manifestine, günlüğe ya da ayar dosyasına düşmesi.
- Geri almanın WP'de bir şey silmesi.
- WP'nin kayıtta içeriği değiştirmesi yüzünden sonraki aşamanın/geri almanın sessizce yanlış
  "eşleşiyor" demesi.

## Kısıtlar (doğrulanmış)

- Uygulama parolaları WP 5.6+ ve **HTTPS** ister (yerel ortam türünde istisna).
  [developer.wordpress.org](https://developer.wordpress.org/advanced-administration/security/application-passwords/),
  [Trac #53658](https://core.trac.wordpress.org/ticket/53658)
- Çekirdekte REST'ten yazılabilen: yazı/sayfa `title`, `content`, `excerpt`. Ham değerler
  `?context=edit` ile `title.raw` / `content.raw` olarak okunur.
- **Yoast / RankMath SEO başlığı ve açıklaması REST'ten varsayılan olarak yazılamaz.** Alanlar ancak
  `register_post_meta(..., show_in_rest)` yapan bir eklenti/kod varsa yazıya `meta` nesnesinde görünür.
  RankMath'in `updateMeta` rotası iç kullanım içindir.
  [SEO Fields API Support](https://wordpress.org/plugins/seo-fields-api-support/),
  [RankMath destek](https://support.rankmath.com/ticket/can-i-use-wp-json-rankmath-v1-updatemeta-to-change-focus-keyword-in-rankmath/)
- Yazı içindeki `<img alt>` yazının `content` HTML'inde durur; medya `alt_text` alanını değiştirmek var
  olan yazılardaki görseli düzeltmez. Bu yüzden alt metni düzeltmesi **yazı içeriğine** yapılır.
- Mevcut kod: `uygula` her öneriyi bir "dosya"nın özgün metnindeki `parcalar` (bas, son, yeni) olarak
  uygular; `_ozgun_icerik` yedeği diskten `yedek/dosyalar/<dosya>` olarak okur; `uygula` adaptörün
  `tanim()`'ını plandakiyle eşitlik için karşılaştırır; `hedef_dogrula`, `asama_uygula`,
  `yonetici.geri_al` adaptörü `YerelDosyaAdaptoru(kok)` olarak sabit kurar.
- Yeni dış bağımlılık yok (`requests` zaten var). `masaustu/` değişeceği için `.exe` yeniden derlenir.

## Yaklaşımlar

| | Yaklaşım | Artı | Eksi |
|---|---|---|---|
| **A (seçildi)** | Sanal alan adaptörü: her WP alanı bir sanal yol; mevcut uygulama/onay/yedek hattı aynen kullanılır | Onay kuralları tek yerde kalır; aşamalar, geri çekme, toplu onay, hash denetimi bedava | WP alanlarını "dosya" gibi göstermek için küçük uyarlamalar (`yaz` dönüş değeri, adaptör seçimi) |
| B | WP için ayrı alan düzeyinde uygulama hattı | Alan modeline daha doğal | Onay mantığının kopyası; `42c73d2` kuralları iki yerde ayrışır |
| C | Taranan HTML'e bayt yaması → REST | — | WP'de yazılacak bayt yok; uygulanamaz |

## Tasarım

### 1. Sanal yollar

```
wp/<tur>/<id>/title          -> title.raw            (tur: posts | pages)
wp/<tur>/<id>/content.html   -> content.raw          (.html: gecerlilik_bozuluyor_mu HTML denetimi çalışır)
wp/<tur>/<id>/meta/<anahtar> -> meta[<anahtar>]      (yalnızca REST'te görünen anahtarlar)
```

Skaler alanda (title, meta) öneri tek parçadır: `(0, len(eski), yeni)`, `duzenleme.kacis = "duz"`
(WP kendi kaçışını yapar; `_deger_kacis` bilinmeyen kaçışta değeri olduğu gibi döndürür). İçerik
alanında öneri, ham içerikteki `<img>` etiketinin `alt` niteliğine konumlu parçadır (bugünkü `yz_alt`
ile aynı biçim).

### 2. `WordPressAdaptoru` (`seo_app/wordpress.py`)

- `__init__(site_url, kullanici, parola, alanlar=(), oturum=None)`. `site_url` http(s) olmalı; http
  yalnızca `localhost`, `127.0.0.1`, `*.localhost`, `*.test`, `*.local` için kabul edilir (WP'nin yerel
  ortam istisnasına paralel). REST kökü `site_url + "/wp-json/"`; `rest_route` biçimine geri düşüş
  builder'a bırakıldı.
- `tanim()` → `{"tur": "wordpress", "site": site_url, "kullanici": kullanici}`. **Parola yok.**
- `oku(yol)` → `GET /wp/v2/<tur>/<id>?context=edit`, alanın ham değeri UTF-8 bayt. Yanıt önbelleğe
  alınır; `yaz` sonrası geçersizlenir.
- `yaz(yol, veri)` → `POST /wp/v2/<tur>/<id>` gövdesi `{"title": ...}`, `{"content": ...}` ya da
  `{"meta": {anahtar: ...}}`. Ardından alan **geri okunur** ve gerçek kaydedilen bayt **döndürülür**.
  HTTP hatası / 401 / 403 → `OSError` alt sınıfı `WordPressHatasi` (mevcut `uygula` bunu "yazılamadı"
  olarak işler).
- `var_mi`, `listele()` → kurulurken verilen `alanlar` ∪ okunanlar. Tüm siteyi listelemez.
- `yedekle(hedef)` → `listele()`'deki her alanı `hedef/dosyalar/<yol>` olarak yazar + `manifest.json`
  (`adaptor: tanim()`). Yedek klasörü yereldir; `_kok_disi` karşılığı gerekmez.
- `geri_al(yedek)` → manifest'in `adaptor`'ı `tanim()` ile eşleşmeli; yalnızca hash'i farklı alanları
  geri yazar; **hiçbir şey silmez** (`silinen: []`); `eslesiyor` yalnızca manifest anahtarları üzerinden.
- `sayfa_bul(url)` → `(tur, id)` ya da None. Önce taranan HTML'deki
  `<link rel="alternate" type="application/json" href=".../wp/v2/<tur>/<id>">`, yoksa son yol
  parçasından `?slug=` araması (posts, pages) ve dönen `link`'in URL ile eşleşmesi.
- `seo_alanlari(tur, id)` → yazının `meta` nesnesinde görünen bilinen anahtarlar:
  Yoast `_yoast_wpseo_title`, `_yoast_wpseo_metadesc`; RankMath `rank_math_title`,
  `rank_math_description`.
- Kimlik: `requests.Session.auth = (kullanici, parola)`. Testler sahte `Session` enjekte eder.

### 3. Adaptör seçimi (`yonetici.py`, `yazma.py`)

- `ADAPTORLER["wordpress"] = WordPressAdaptoru`.
- `hedef_dogrula` adaptör tanımına göre dallanır: `tur == "yerel"` bugünkü yol;
  `tur == "wordpress"` → adres denetimi + parola ortam değişkeninden (`SEO_WP_PAROLA`; kullanıcı adı
  `SEO_WP_KULLANICI` ya da tanımdan). Parola yoksa açık `YoneticiHatasi`.
- `asama_uygula` ve `geri_al` adaptörü planın/son uygulamanın `adaptor` tanımından kurar; WP için
  `alanlar = plan["dosya_hashleri"]` anahtarları.

### 4. `duzeltme.uygula` uyarlaması (tek küçük değişiklik)

`yazilan = adaptor.yaz(dosya, yeni)`; dönüş `bytes` ise gerçek kaydedilen içerik odur. `guncel[dosya]`,
`dosyalar[dosya]["sonra"]` ve günlükteki `sonra` hash'i **gerçek** içerikten hesaplanır. `yazilan != yeni`
ise öneri yine `uygulandi` olur ama `durum_nedeni`ne "WordPress kaydederken içeriği değiştirdi" notu
düşülür. Yerel adaptör `None` döndürür; davranışı aynı kalır.

### 5. WP planlayıcı (`seo_app/wp_plan.py`)

`plan_uret` imzasıyla aynı dönüş biçimi (`hedef`, `dosya_hashleri`, `degisiklikler`, `elle`, `atlanan`,
`ek_bulgular`, `kaynak_metinleri`, `esik`, `model`). `duzeltme.Plan` yeniden kullanılır (`ekle`, `atla`,
güven değerlendirmesi, `_model_metni`, `dogrula_metin`). Her taranan sayfa için:

1. Taranan (render edilmiş) HTML'den `Sayfa` kurulur — model bağlamı ve görsel listesi için.
2. `sayfa_bul` ile WP nesnesi bulunur; bulunamazsa sayfa bulguları `atla` ("WordPress yazısına
   eşlenemedi").
3. Bulgu → alan eşlemesi:

| Bulgu ailesi | Alan | Koşul / not |
|---|---|---|
| title (`TITLE_KODLARI`) | `meta/_yoast_wpseo_title` ya da `meta/rank_math_title` | alan REST'te görünüyorsa; yoksa **elle** ("SEO eklentisinin sayfa ayarından düzeltin" + eklenti/snippet notu) |
| meta açıklaması (`META_KODLARI`) | `meta/_yoast_wpseo_metadesc` ya da `meta/rank_math_description` | aynı |
| H1 değiştirme (`H1_KODLARI`, `h1_yok` hariç) | `title` | `risk = "yuksek"`, `etki`: "SEO eklentisi yoksa sayfa `<title>`'ı da değişir; menü/breadcrumb metinleri etkilenebilir" → toplu onaya girmez |
| `h1_yok` | — | elle (tema şablonu) |
| `img_alt_eksik`, `alt_metni_anlamsiz` | `content.html` | görsel ham içerikte `src` ile bulunursa `alt` niteliğine parça; yoksa `atla` ("görsel tema/eklenti tarafından basılıyor") |
| diğer sayfa/`<head>` bulguları | — | elle, WP'ye özgü talimatla |

Model önerileri `uretici="model"`, `kategori="yz"`; mevcut doğrulama ve yer tutucu kuralları geçerli.
`tara_ve_planla` hedef türü `wordpress` ise `duzeltme.plan_uret` yerine `wp_plan.plan_uret`'i çağırır;
`oto_uygula` varsayılanı False ve "otomatik" işaretinin kaldırılması aynen geçerli.
`onizleme_diff` sanal yollarla çalışır (`a/wp/pages/12/title`).

### 6. WP tarama denetimleri (salt okuma)

Site katmanında, WP algılandığında (generator meta, `/wp-content/`, `/wp-json/` bağlantısı). Yeni
sorun kodları `kategoriler.py`'de `elle`, açıklama + düzeltme metniyle:

| Kod | Denetim |
|---|---|
| `wp_surum_gorunuyor` | `<meta name="generator" content="WordPress x.y">` sürüm sızdırıyor |
| `wp_kullanici_adi_gorunuyor` | `/?author=1` `/author/<ad>/`'a yönleniyor ya da `/wp-json/wp/v2/users` herkese açık liste döndürüyor |
| `wp_xmlrpc_acik` | `/xmlrpc.php` erişilebilir (GET 405 "accepts POST requests only") |
| `wp_seo_eklentisi_yok` | Yoast/RankMath izi yok: title/meta merkezi yönetilemiyor |
| `wp_seo_eklentisi_cakisiyor` | Hem Yoast hem RankMath izi: çift meta/şema riski |
| `wp_seo_alanlari_rest_kapali` | (yalnızca yönetici modu) SEO eklentisi var ama alanları REST'te yok → title/meta elle kalır |

Sitemap keşfi (`canli.sitemap_bilgisi`) robots.txt'de bildirim yoksa WP'de `/sitemap_index.xml`
(Yoast/RankMath) ve `/wp-sitemap.xml` (çekirdek) adreslerini de dener. Sıklık/ciddiyet ağırlıkları
builder'a bırakıldı; puanlamaya etkisi küçük tutulur.

### 7. Masaüstü

- Yönetici modu hedefinde seçim: "Yerel klasör" | "WordPress sitesi". WP için site adresi + kullanıcı adı
  (ayarlarda saklanır) + uygulama parolası (**saklanmaz**; yalnızca oturum belleğinde).
- `yonet.py`'ye `--wp-site`, `--wp-kullanici`; parola alt sürece **ortam değişkeniyle** (`SEO_WP_PAROLA`)
  geçer. Onay ve geri alma ekranları değişmez (aynı plan biçimi). `.exe` yeniden derlenir.

### 8. Güvenlik ayrıntıları (gözden geçirme sonrası)

- **Kayıt farkı = başarısızlık.** `yaz` geri okuduğu değer gönderilenle aynı değilse (kses, blok
  normalizasyonu) eski değeri hemen geri yazar ve `WordPressHatasi` yükseltir → öneri `basarisiz`
  ("WordPress içeriği kaydederken değiştirdi, değişiklik geri alındı"). Böylece tüm `content.raw`'ın
  sessizce budanması olmaz. Bölüm 4'teki "not düşüp uygulandi say" yerine bu geçerlidir; `yaz` yine
  gerçek baytı döndürür (eşitse).
- **İçerik yazımı yalnızca `unfiltered_html` yetkisiyle.** `/wp/v2/users/me?context=edit`
  `capabilities.unfiltered_html` yoksa `content.html` önerileri üretilmez (`atla`).
- **Geri alma sonradan yapılan düzenlemeyi ezmez.** Alanın şimdiki hash'i `dosya_guncel`'deki (araç
  son yazdığı) hash'ten farklıysa o alan geri yazılmaz, `atlanan` listesinde raporlanır;
  `eslesiyor` False olur ve nedeni yazılır. Geri yazılan değer de geri okunup doğrulanır; uymazsa
  "UYUMSUZ" olarak raporlanır.
- **Yalnızca yayımlanmış içerik.** `status != "publish"` olan yazı/sayfa hedef alınmaz.
- **SEO şablon değerleri.** Mevcut SEO başlığı/açıklaması boşsa ya da `%%…%%` (Yoast) / `%…%`
  (RankMath) değişkeni içeriyorsa öneri `zorunlu_onay` alır ("sayfa SEO şablonundan kopar") →
  toplu onaya girmez.
- **Etkin yoklamalar yalnızca yönetici modunda.** `/?author=1`, `/wp-json/wp/v2/users`,
  `/xmlrpc.php` istekleri yalnızca site sahibinin yönetici modunda yapılır; standart modda yalnızca
  taranan HTML'deki pasif izler (generator, eklenti izleri) ve sitemap keşfi.
- **Önbellek.** Yönetici modu yeniden taramaları `Cache-Control: no-cache` / `Pragma: no-cache`
  gönderir; WP hedefinde raporda "sayfa önbelleği varsa sonuçlar gecikebilir" notu çıkar.

### 9. İkinci aşama: WordPress köprü eklentisi (bu dalda yapılmaz)

Kullanıcı isteğiyle kapsama yapılacak iş olarak eklendi. Gerçek bir yerel ya da staging WP kurulumu
olduğunda yapılacak, çünkü PHP tarafı sahte yanıtlarla doğrulanamaz.

- Tek dosyalık PHP eklentisi; kullanıcı WP paneline bir kez yükler. Kendi REST uç noktalarını açar;
  uç noktalar yalnızca `manage_options` yetkisi ve HTTPS ile çalışır.
- Çekirdek REST'in yazamadığı alanlar:
  - Yoast/RankMath SEO başlığı ve açıklaması (alanları `show_in_rest` ile kaydeder).
  - Sayfa başına canonical, robots meta, OG ve JSON-LD. `wp_head` ile basılır; Yoast/RankMath varsa
    onların filtreleri kullanılır, çift etiket üretilmez.
  - robots.txt ekleri, `robots_txt` filtresiyle. Diskte fiziksel robots.txt varsa bu yol çalışmaz;
    araç bunu algılayıp elle listesine koyar.
  - 301 yönlendirmeleri, eklentinin kendi kural tablosunda.
- Eklenti devre dışı kalınca hepsi kalkar. Her değer ayrı sanal alan: `wp/posts/7/kopru/canonical` gibi;
  mevcut onay, yedek ve geri alma akışı aynen geçerli.
- Bilinen bedel: eklenti siteye çalıştırılabilir kod ekler (yeni saldırı yüzeyi); bakımı bu projeye geçer.

**Bu dal için gereken:** `WordPressAdaptoru` alan yazılabilirliğini alan türü başına algılar (çekirdek
alan, REST'e açık meta, ileride köprü uç noktası). Planlayıcı her öneriden önce "bu alan yazılabilir mi?"
diye sorar; yazılamayan alan elle listesine düşer. Köprü sonradan yeni bir alan sağlayıcısı olarak
takılır; planlayıcı ve onay akışı değişmez.

## Kabul testleri (TDD)

- Sahte oturumla: onaysız (oto_uygula kapalı, karar yok) hiçbir POST gönderilmez.
- `oto_uygula` varsayılanı False; esik onay yerine geçmez.
- Toplu onay yüksek riskli (H1→title), yer tutuculu ve zorunlu onaylı WP önerilerini kapsamaz.
- Onaylı title/meta önerisi doğru uç noktaya doğru gövdeyle yazılır; geri okunan değer hash'e girer.
- WP kayıtta içeriği değiştirirse sonraki aşama "elle değişmiş" demez; not düşülür.
- Geri alma yalnızca alanları geri yazar, DELETE göndermez, `eslesiyor` doğru.
- Parola `degisiklikler.json`, `son_uygulama.json`, manifest, günlük ve `tanim()` içinde geçmez.
- http + yerel olmayan adres reddedilir.
- SEO alanları REST'te yoksa title/meta önerisi `elle`'ye düşer.
- WP tarama denetimleri sahte yanıtlarla her kod için pozitif/negatif.
- Mevcut 395 test yeşil kalır.

## Builder'a bırakılanlar

- REST kökü bulunamazsa `?rest_route=` geri düşüşü, sayfalama ayrıntıları.
- Yeni kodların ciddiyet ağırlıkları ve rapor metinleri.
- Masaüstü form yerleşimi (mevcut stile uyarak).

## Benim verdiğim kararlar (kullanıcı kontrol etmeli)

- Parola saklanmaz; her masaüstü oturumunda yeniden girilir (keyring bağımlılığı eklememek için).
- http yalnızca yerel ana makinelerde.
- H1 düzeltmesi post başlığını değiştirir ve yüksek risk sayılır.
- Medya `alt_text` güncellenmez; yalnızca yazı içeriğindeki `<img alt>`.
- SEO eklentisi alanları REST'te yoksa araç eklenti kurmaz; elle talimatı verir.
- Bölüm 8'in tamamı: kayıt farkında anında geri alıp başarısız sayma, `unfiltered_html` şartı,
  geri almanın sonraki düzenlemeyi ezmemesi, yalnızca yayımlanmış içerik, şablon değerinde zorunlu
  onay, etkin yoklamaların yalnızca yönetici modunda olması, no-cache başlıkları.
