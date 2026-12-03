# SEO Denetim Köprüsü

Köprü, SEO Denetim Aracı’nın onaylanan değişikliklerini WordPress’e uygular. Gereksinimler WordPress 6.3, PHP 7.4 veya üstü ve HTTPS’tir. Kontrollü yerel geliştirme adreslerinde HTTP kullanılabilir.

## Kurulum

1. Dağıtım ZIP’ini WordPress yönetim panelinde **Eklentiler → Yeni Eklenti Ekle → Eklenti Yükle** üzerinden yükleyip etkinleştirin. Kaynaktan paketliyorsanız ZIP’in kökünde [seo-denetim-kopru](seo-denetim-kopru/) klasörü bulunmalı.
2. **Kullanıcılar → Profil → Uygulama Parolaları** bölümünden araç için bir uygulama parolası oluşturun. Köprü için hesapta siteyi yönetme (`manage_options`) ve hedef yazıyı düzenleme yetkileri gerekir. [WordPress uygulama parolaları](https://developer.wordpress.org/advanced-administration/security/application-passwords/)
3. Masaüstünde **Yönetici → WordPress sitesi** hedefini seçin. Kurulum adresi, kullanıcı adı ve uygulama parolasıyla taramayı başlatın. Belirli köprü değerleri önermek için isteğe bağlı **Köprü JSON dosyası** yolunu girin. Bu dosyaya parola eklemeyin.
4. **Onay** ekranında değişikliği ve etkisini inceleyin. Köprü değişiklikleri tek tek onay ve ayrıca risk onayı ister. **Uygula** alanları yedekler, onaylanan değerleri yazar ve yeniden tarar. **Sonuçlar** ekranından son uygulamayı geri alabilirsiniz.

Köprü kapalıyken WordPress REST akışı yayımlanmış yazı ve sayfa başlıklarını, `unfiltered_html` yetkisiyle ham içerikteki görsel alt metnini ve REST’e açılmış Yoast, Rank Math veya Jetpack SEO başlık ve açıklama alanlarını kullanabilir. Standart mod pasif denetim ve site haritası keşfi yapar.

## JSON dosyası

`site` tüm siteye uygulanan değerleri, `sayfalar` ise tarama sonucunda bulunması gereken tam adreslere ait alanları içerir. İki bölüm de isteğe bağlıdır. Dosyada bulunmayan alanlara dokunulmaz. Bir alana açıkça `""` vermek o köprü ayarını kaldırır ve çıktıyı mevcut WordPress üreticisine bırakır.

~~~json
{
  "site": {
    "robots_txt": "User-agent: *\nDisallow: /tesekkurler/",
    "redirects": {"/eski-hakkimizda/": "/hakkimizda/"},
    "sitemap": {"include_users": false},
    "defer": ["tema-galeri"]
  },
  "sayfalar": {
    "https://site.example/hakkimizda/": {
      "canonical": "https://site.example/hakkimizda/",
      "seo_title": "Hakkımızda | Örnek",
      "seo_description": "Örnek ekibini ve yürüttüğü çalışmaları tanıyın.",
      "robots_meta": "index, follow",
      "og": {"title": "Hakkımızda", "type": "website", "url": "https://site.example/hakkimizda/"},
      "json_ld": {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "url": "https://site.example/hakkimizda/",
        "name": "Hakkımızda"
      },
      "theme_image_alt": {"42": "Örnek ekibi toplantıda"}
    }
  }
}
~~~

PowerShell 7 üzerinden aynı akış kullanılabilir. Örnekteki adresi, kullanıcıyı, sonuç klasörünü ve öneri kimliğini kendi değerlerinizle değiştirin.

~~~powershell
$env:SEO_WP_PAROLA = Read-Host 'WordPress uygulama parolası' -MaskInput
py yonet.py tara --wp-site https://site.example --wp-kullanici seo-yonetici --url https://site.example/ --wp-kopru-degerleri kopru.json
$sonucKlasoru = 'sonuclar/site.example/sonuc_2026-11-29_10-30-00'
py yonet.py onizle $sonucKlasoru --diff
py yonet.py onayla $sonucKlasoru --onay D001 --riski-kabul D001
py yonet.py uygula $sonucKlasoru
py yonet.py geri-al sonuclar/site.example
Remove-Item Env:SEO_WP_PAROLA
~~~

## Desteklenen alanlar

| Alan | Kapsam |
|---|---|
| `seo_title`, `seo_description` | Yayımlanmış yazı veya sayfanın SEO metinleri. WordPress belge başlığı desteği ve bilinen Yoast veya Rank Math kancaları kullanılır. Jetpack SEO açıkken köprü açıklaması Jetpack’in açıklama etiketinin yerine geçer. |
| `canonical` | Tam HTTP(S) adresi. Mevcut SEO eklentisinin indeksleme davranışı korunur. |
| `robots_meta` | Virgülle ayrılmış yönergeler. Desteklenenler arasında `index`, `noindex`, `follow`, `nofollow`, `nosnippet` ve önizleme sınırları yer alır. Site görünürlüğü kapalıysa WordPress ayarı önceliklidir. |
| `og` | `title`, `description`, `type`, `url`, `image`, `site_name` ve `locale` anahtarları. Bilinen üreticilerde (Yoast, Rank Math, Jetpack) yalnızca belirtilen alanlar devralınır. |
| `json_ld` | Schema.org bağlamında bir nesne veya nesne dizisi. Köprü yapılandırılmış veriyi mevcut grafiğin yanında yayımlar. Aynı varlığı tanımlayan verileri ve `@id` değerlerini onaydan önce kontrol edin. |
| `theme_image_alt` | Pozitif WordPress görsel ek kimliğini düz metinle eşleyen nesne. `{"42":""}` görseli dekoratif işaretler. WordPress’in `wp_get_attachment_image()` ile ürettiği görseller etkilenir. Sabit tema HTML’i ve statik blok HTML’i tema veya yazı düzenleyicisinden yönetilir. |
| `viewport`, `charset` | Yalnızca aşağıdaki tema desteğiyle. İzinli değerler `width=device-width, initial-scale=1` ve site kodlamasıyla eşleşen `UTF-8`’dir. |
| `robots_txt` | WordPress’in sanal robots.txt çıktısına eklenen yönergeler. Fiziksel dosya veya sunucu kuralı önce yanıt veriyorsa onu sunucu tarafında yönetin. “Düz” kalıcı bağlantı ayarında sanal robots.txt yayımlanmayabilir; bu durumda değişiklik raporda doğrulanamadı olarak görünür. |
| `redirects` | Aynı WordPress ana adresi altında sorgusuz yol eşlemeleri. Yalnızca GET ve HEAD isteklerinde 301 döner. Kaynak yolun son eğik çizgisi eşleşmeye dahildir. Yönetim, REST, robots ve site haritası yolları dışarıda kalır. |
| `sitemap` | Yalnızca çekirdeğin `wp-sitemap.xml` üreticisi. `exclude_post_types`, `exclude_taxonomies` ve `include_users` kullanılabilir. Yoast ve Rank Math’te kendi site haritası ayarları geçerlidir. |
| `defer` | WordPress’e kaydedilmiş ve kuyruğa alınmış betik adlarının listesi. Mevcut betik stratejisi korunur. WordPress, bağımlılıklarına göre uygulayabileceği stratejiyi belirler. |

Yoast ve Rank Math birlikte etkinse köprü çakışan SEO alanlarını devralmaz. Elle yazılmış tema etiketleri ile diğer eklentilerin ürettiği etiketler mevcut üreticilerinde kalır. Onay sonrası taramada görünen çıktı, kullanılan tema, eklenti ve önbelleğe bağlıdır. [WordPress betik stratejileri](https://developer.wordpress.org/reference/functions/wp_enqueue_script/) · [Yoast meta verileri](https://developer.yoast.com/customization/apis/metadata-api/) · [Rank Math kancaları](https://rankmath.com/kb/filters-hooks-api-developer/)

### Tema entegrasyonu

Tema zaten bu etiketleri üretiyorsa geliştirici, mevcut tek etiketi aşağıdaki filtrelere bağlayabilir. Her alanın desteğini, temada ilgili filtre bağlandıktan sonra bildirin.

~~~php
add_action('after_setup_theme', static function () {
    add_theme_support('seo-denetim-kopru-viewport');
    add_theme_support('seo-denetim-kopru-charset');
});
~~~

~~~php
<meta charset="<?php echo esc_attr(apply_filters('seo_denetim_kopru/charset', get_bloginfo('charset'))); ?>">
<meta name="viewport" content="<?php echo esc_attr(apply_filters('seo_denetim_kopru/viewport', 'width=device-width, initial-scale=1')); ?>">
~~~

Tema görselinde WordPress’in ek kimliğini kullanın. Bu çağrı, köprünün alternatif metne eriştiği `wp_get_attachment_image_attributes` filtresini çalıştırır. [WordPress görsel nitelikleri filtresi](https://developer.wordpress.org/reference/hooks/wp_get_attachment_image_attributes/)

~~~php
echo wp_get_attachment_image($attachment_id, 'large');
~~~

## Yazma ve geri alma kararları

Köprü ayarları WordPress veritabanında tutulur. Tema dosyaları ve PHP şablonları düzenlenmez. Eklentiyi devre dışı bırakınca yayımladığı etkiler durur. Ayarlar veritabanında kaldığından yeniden etkinleştirme davranışı geri getirir.

REST yazımı, okunan değer ve revizyon hâlâ geçerliyse kaydı değiştirir. Başka bir düzenleme çakışırsa işlem durur. Yanıt kaybolur veya yazma durumu güvenilir biçimde doğrulanamazsa işlem başarı olarak kaydedilmez. Geri alma yalnızca araç tarafından yazıldığı doğrulanabilen değeri geri yükler. Sonradan yapılan düzenlemeler ve belirsiz kalan alanlar raporda yer alır. Kaynak ve çıktı sayfalarının önbelleği, değişikliğin ölçümde görünmesini geciktirebilir.
