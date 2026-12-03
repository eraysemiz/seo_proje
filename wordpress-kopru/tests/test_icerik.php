<?php
// Standalone hook contract checks. Run with PHP CLI; no WordPress installation is required.

namespace {
    define('ABSPATH', __DIR__);
    $GLOBALS['hooks'] = [];
    $GLOBALS['veri'] = [];
    $GLOBALS['tema'] = ['title-tag'];
    $GLOBALS['genel'] = true;
    $GLOBALS['onizleme'] = false;
    $GLOBALS['parola'] = '';

    final class WP_Error {
        public function __construct(public $code, public $message, public $data) {}
    }

    function is_wp_error($value) { return $value instanceof WP_Error; }
    function get_post_field($name, $id, $context) { return $GLOBALS['parola']; }
    function get_option($key) { return $key === 'blog_public' ? $GLOBALS['genel'] : 'UTF-8'; }
    function current_theme_supports($feature) { return in_array($feature, $GLOBALS['tema'], true); }
    function wp_is_block_theme() { return false; }
    function wp_parse_url($url) { return parse_url($url); }
    function wp_json_encode($value, $flags = 0) { return json_encode($value, $flags); }
    function add_filter($ad, $fn, $priority = 10, $arguments = 1) { $GLOBALS['hooks'][$ad][] = $fn; }
    function add_action($ad, $fn, $priority = 10) { add_filter($ad, $fn, $priority); }
    function has_action($ad, $callback) { return $ad === 'wp_head' && in_array($callback, ['wp_robots', 'rel_canonical'], true) ? 1 : false; }
    function is_singular($types) { return in_array('page', $types, true); }
    function is_feed() { return false; }
    function is_preview() { return $GLOBALS['onizleme']; }
    function is_embed() { return false; }
    function is_paged() { return false; }
    function get_query_var($ad) { return 0; }
    function post_password_required() { return $GLOBALS['parola'] !== ''; }
    function get_queried_object_id() { return 12; }
    function get_post_status($id) { return 'publish'; }
    function get_post_type($id) { return $id === 7 || $id === 8 ? 'attachment' : 'page'; }
    function wp_attachment_is_image($id) { return $id === 7; }
    function esc_attr($metin) { return htmlspecialchars($metin, ENT_QUOTES, 'UTF-8'); }
    function esc_html($metin) { return esc_attr($metin); }
}

namespace Yoast\WP\SEO\Presenters\Open_Graph {
    class Image_Presenter {}
    class Title_Presenter {}
}

namespace SeoDenetim\Kopru {
    function deger($field, $id) { return $GLOBALS['veri'][$field] ?? ''; }
    function kontrol($gecerli, $mesaj) {
        if (!$gecerli) {
            throw new \RuntimeException($mesaj);
        }
    }

    require __DIR__ . '/../seo-denetim-kopru/icerik.php';
    icerik_kancalari();
    kontrol(count($GLOBALS['hooks']['wp']) === 1, 'WordPress kancası yalnızca bir kez bağlanır.');
    icerik_yayina_bagla();
    kontrol(array_keys($GLOBALS['hooks']) === ['wp'], 'Boş durumda mevcut üreticiler korunur.');

    $alanlar = icerik_alanlari();
    kontrol(!isset($alanlar['viewport'], $alanlar['charset']), 'Tema etiketleri destek beyanı olmadan düzenlenmez.');
    $GLOBALS['tema'][] = 'seo-denetim-kopru-viewport';
    $GLOBALS['tema'][] = 'seo-denetim-kopru-charset';
    $alanlar = icerik_alanlari();
    $normalize = static function ($alan, $metin) use ($alanlar) {
        return $alanlar[$alan]['normalize']($metin, 12);
    };
    kontrol($normalize('viewport', 'width=device-width,initial-scale=1.0') === 'width=device-width, initial-scale=1',
        'Viewport değeri standart biçime dönüşür.');
    kontrol(is_wp_error($normalize('viewport', 'width=device-width, user-scalable=no')), 'Yakınlaştırma kapatılmaz.');
    kontrol($normalize('charset', 'utf-8') === 'UTF-8', 'Karakter kodlaması HTTP içeriğiyle uyumludur.');
    kontrol(is_wp_error($normalize('canonical', 'https://admin:pass@site.test/x')), 'Canonical kimlik bilgisi alamaz.');
    kontrol(is_wp_error($normalize('canonical', 'https://site.test/x#frag')), 'Canonical parça alamaz.');
    kontrol(is_wp_error($normalize('canonical', 'javascript:bad')), 'Canonical protokolü sınırlıdır.');
    $canonical = $normalize('canonical', 'https://site.test/x?a=1&b=2');
    kontrol($canonical === 'https://site.test/x?a=1&b=2', 'Adresin geçerli sorgusu korunur.');

    kontrol(is_wp_error($normalize('robots_meta', 'index,noindex')), 'Çelişen robots yönergeleri reddedilir.');
    $robots = $normalize('robots_meta', 'index, nofollow, max-image-preview : large');
    kontrol($robots === 'index, nofollow, max-image-preview:large', 'Robots biçimi normalize edilir.');
    $GLOBALS['genel'] = false;
    kontrol(is_wp_error($normalize('robots_meta', 'index')), 'Özel sitede görünürlük ayarı korunur.');
    $GLOBALS['genel'] = true;
    $GLOBALS['parola'] = 'test';
    kontrol(is_wp_error($normalize('seo_title', 'Özel')) && $normalize('seo_title', '') === '',
        'Parolalı içeriğe yeni üst yazma uygulanmaz, mevcut değer temizlenebilir.');
    $GLOBALS['parola'] = '';

    $alt = $normalize('theme_image_alt', '{"7":""}');
    kontrol($alt === '{"7":""}', 'Dekoratif görsel alt metni boş olabilir.');
    kontrol(is_wp_error($normalize('theme_image_alt', '{"8":"Bir belge"}'))
        && is_wp_error($normalize('theme_image_alt', '{"12":"Bir sayfa"}')),
        'Sadece var olan WordPress görsel ekleri hedeflenir.');

    $og = $normalize('og', '{"og:title":"Çay & bahçe","image":"https://site.test/a.jpg"}');
    kontrol($og === '{"title":"Çay & bahçe","image":"https://site.test/a.jpg"}', 'Open Graph anahtarı standartlaşır.');
    kontrol(is_wp_error($normalize('og', '{"title":"a","og:title":"b"}')), 'Yinelenen Open Graph anahtarı reddedilir.');
    kontrol(is_wp_error($normalize('json_ld', '{"@context":"https://another.test/context","@type":"Article"}')),
        'Harici JSON-LD bağlamı reddedilir.');
    $sema = $normalize('json_ld', '{"@type":"Article","name":"</script><p>Çay</p>"}');
    kontrol(is_string($sema), 'JSON-LD metin alanları güvenli kodlama için saklanır.');

    $GLOBALS['veri'] = ['canonical' => $canonical, 'robots_meta' => $robots, 'og' => $og, 'json_ld' => $sema,
        'seo_title' => 'Çay & Bahçe', 'viewport' => 'width=device-width, initial-scale=1', 'theme_image_alt' => $alt];
    icerik_yayina_bagla();
    $kancalar = $GLOBALS['hooks'];
    kontrol($kancalar['get_canonical_url'][0]('eski', (object) ['ID' => 12]) === $canonical,
        'Yalnızca eşleşen nesnenin canonical değeri değişir.');
    kontrol($kancalar['get_canonical_url'][0]('eski', (object) ['ID' => 22]) === 'eski', 'Başka nesne korunur.');
    kontrol($kancalar['pre_get_document_title'][0]() === 'Çay &amp; Bahçe', 'Çekirdek başlık güvenle yazılır.');
    kontrol($kancalar['wp_robots'][0](['noindex' => true, 'follow' => true, 'nosnippet' => true]) === [
        'nosnippet' => true, 'index' => true, 'nofollow' => true, 'max-image-preview' => 'large',
    ], 'Robots yalnızca ilgili direktifleri değiştirir.');
    kontrol($kancalar['seo_denetim_kopru/viewport'][0]() === $GLOBALS['veri']['viewport'],
        'Viewport mevcut tema etiketine devredilir.');
    $img = $kancalar['wp_get_attachment_image_attributes'][0];
    kontrol($img(['alt' => 'eski'], (object) ['ID' => 7])['alt'] === '', 'Yalnızca seçilen ekin alt metni değişir.');
    kontrol($img(['alt' => 'eski'], (object) ['ID' => 8])['alt'] === 'eski', 'Başka görsel korunur.');
    ob_start();
    foreach ($kancalar['wp_head'] as $yaz) {
        $yaz();
    }
    $html = ob_get_clean();
    kontrol(substr_count($html, '</script>') === 1 && !str_contains($html, '<p>Çay</p>'),
        'Yapısal verinin metni script etiketini kapatamaz.');
    kontrol(substr_count($html, 'property="og:title"') === 1 && str_contains($html, 'Çay &amp; bahçe'),
        'Open Graph güvenle bir kez yazılır.');
    kontrol(!str_contains($html, 'viewport'), 'Köprü, tema için ikinci viewport etiketi eklemez.');

    $GLOBALS['onizleme'] = true;
    $GLOBALS['hooks'] = [];
    icerik_yayina_bagla();
    kontrol($GLOBALS['hooks'] === [], 'Önizlemede üst yazma yok.');
    $GLOBALS['onizleme'] = false;

    $onceki_veri = $GLOBALS['veri'];
    $GLOBALS['hooks'] = [];
    $GLOBALS['veri'] = ['seo_title' => 'Başlık'];
    icerik_yayina_bagla();
    kontrol(!isset($GLOBALS['hooks']['jetpack_seo_meta_tags']) && !isset($GLOBALS['hooks']['jetpack_open_graph_tags']),
        'Açıklama ve Open Graph devralınmadıysa Jetpack etiketlerine dokunulmaz.');

    $GLOBALS['hooks'] = [];
    $GLOBALS['veri'] = ['seo_description' => 'Köprü açıklaması',
        'og' => '{"title":"Köprü başlığı","image":"https://site.test/a.jpg"}'];
    icerik_yayina_bagla();
    $kancalar = $GLOBALS['hooks'];
    kontrol(isset($kancalar['jetpack_seo_meta_tags'])
        && $kancalar['jetpack_seo_meta_tags'][0](['description' => 'eski', 'robots' => 'noindex'])
            === ['robots' => 'noindex'], 'Jetpack açıklaması devralınır; diğer meta etiketleri korunur.');
    kontrol(isset($kancalar['jetpack_open_graph_tags']) && $kancalar['jetpack_open_graph_tags'][0]([
        'og:title' => 'eski', 'og:image' => 'eski', 'og:image:secure_url' => 'eski', 'og:image:width' => 1,
        'og:image:height' => 1, 'og:image:alt' => 'eski', 'og:image:type' => 'eski', 'og:url' => 'kalır',
        'twitter:image' => 'kalır',
    ]) === ['og:url' => 'kalır', 'twitter:image' => 'kalır'], 'Jetpack yalnızca devralınan Open Graph alanlarını bırakır.');

    $GLOBALS['veri'] = $onceki_veri;
    $GLOBALS['hooks'] = [];
    icerik_robots_kancasi('rank_math', 'noindex, follow');
    icerik_og_kancasi('rank_math', ['image' => 'https://site.test/a.jpg']);
    $kancalar = $GLOBALS['hooks'];
    $eski = ['index' => 'index', 'follow' => 'nofollow', 'nosnippet' => 'nosnippet'];
    kontrol($kancalar['rank_math/frontend/robots'][0]($eski) === [
        'index' => 'noindex', 'follow' => 'follow', 'nosnippet' => 'nosnippet',
    ], 'Rank Math robots anahtarları ve diğer yönergeleri korunur.');
    kontrol(isset($kancalar['rank_math/opengraph/facebook/og_image'], $kancalar['rank_math/opengraph/facebook/og_image_width'])
        && !isset($kancalar['rank_math/opengraph/facebook/og_title']), 'Rank Math yalnızca değişen OG görselini devreder.');

    define('WPSEO_VERSION', 'test');
    $GLOBALS['hooks'] = [];
    $GLOBALS['veri']['og'] = '{"image":"https://site.test/a.jpg"}';
    icerik_yayina_bagla();
    $kancalar = $GLOBALS['hooks'];
    $sunucular = [
        new \Yoast\WP\SEO\Presenters\Open_Graph\Image_Presenter(),
        new \Yoast\WP\SEO\Presenters\Open_Graph\Title_Presenter(),
    ];
    $kalan = array_values($kancalar['wpseo_frontend_presenters'][0]($sunucular));
    kontrol($kalan === [$sunucular[1]] && !isset($kancalar['get_canonical_url']),
        'Yoast yalnızca devralınan Open Graph alanını bırakır; canonical üreticisi tek başına kalır.');
    kontrol(!isset($kancalar['wpseo_json_ld_output']) && isset($kancalar['wp_robots']),
        'Yoast şema ve robots üreticileri doğru kancaları kullanır.');

    define('RANK_MATH_VERSION', 'test');
    unset($GLOBALS['veri']['theme_image_alt'], $GLOBALS['veri']['viewport']);
    $GLOBALS['hooks'] = [];
    icerik_yayina_bagla();
    kontrol($GLOBALS['hooks'] === [] && is_wp_error($normalize('canonical', $canonical)),
        'İki SEO eklentisi etkinse köprü çıktı üretmez veya yeni değer kabul etmez.');
    echo "WordPress post-field checks passed.\n";
}
