<?php

namespace {
    define('ABSPATH', __DIR__);

    final class WP_Error {
        public function __construct($code, $message, $data = []) {}
    }

    function home_url($path = '') {
        return 'https://site.test/blog' . $path;
    }

    function wp_parse_url($url, $component = -1) {
        return parse_url($url, $component);
    }

    function wp_json_encode($value, $flags = 0) {
        return json_encode($value, $flags);
    }

    function wp_script_is($handle, $state) {
        return $state === 'enqueued' && in_array($handle, ['shop', 'async', 'alias'], true);
    }

    function wp_scripts() {
        return $GLOBALS['scripts'];
    }

    function wp_script_add_data($handle, $key, $value) {
        $GLOBALS['deferred'][$handle] = [$key, $value];
    }

    function is_admin() {
        return false;
    }
}

namespace SeoDenetim\Kopru {
    function deger($field, $id) {
        return $GLOBALS['options'][$field] ?? '';
    }

    function kontrol($passed, $description) {
        if (!$passed) {
            throw new \RuntimeException($description);
        }
    }

    require __DIR__ . '/../seo-denetim-kopru/site.php';

    $alanlar = site_alanlari();
    foreach (['robots_txt', 'redirects', 'sitemap', 'defer'] as $alan) {
        kontrol($alanlar[$alan]['normalize']('', 0) === '', "$alan boş değerde köprüyü devre dışı bırakır");
    }

    $robots = $alanlar['robots_txt']['normalize']("User-Agent: *\r\nDisallow: /arsiv/\r\nSitemap: https://site.test/blog/wp-sitemap.xml", 0);
    kontrol(is_string($robots) && strpos($robots, "\r") === false, 'robots satır sonları normalize edilir');
    kontrol($alanlar['robots_txt']['normalize']("User-agent: *\nSitemap: https://other.test/wp-sitemap.xml", 0) instanceof \WP_Error,
            'başka siteye sitemap ilan edilmez');
    $GLOBALS['options']['robots_txt'] = $robots;
    $temel = "User-agent: *\nDisallow: /blog/wp-admin/\n";
    kontrol(strpos(robots_ciktisi($temel, true), $temel) === 0 && strpos(robots_ciktisi($temel, true), $robots) !== false,
            'köprü kuralları WordPress metnine eklenir');
    kontrol(robots_ciktisi($temel, false) === $temel, 'arama görünürlüğü kapalıysa WP metni korunur');

    $yonler = $alanlar['redirects']['normalize']('{"/blog/eski/":"/blog/yeni/","/blog/çay/":"/blog/cay/"}', 0);
    kontrol(is_string($yonler), 'aynı WordPress ana adresi içindeki yollar kabul edilir');
    $GLOBALS['options']['redirects'] = $yonler;
    kontrol(yonlendirme_hedefi('GET', '/blog/eski/') === '/blog/yeni/', 'GET yolu tam eşleşir');
    kontrol(yonlendirme_hedefi('HEAD', '/blog/%c3%a7ay/') === '/blog/cay/', 'UTF-8 URI eşleşir');
    kontrol(yonlendirme_hedefi('GET', '/blog/eski') === null, 'son eğik çizgi tam eşleşir');
    kontrol(yonlendirme_hedefi('GET', '/blog/eski/?preview=true') === null, 'WordPress sorguları korunur');
    kontrol(yonlendirme_hedefi('POST', '/blog/eski/') === null, 'POST yönlendirilmez');
    foreach (['{"/blog/a":"https://other.test/a"}', '{"/blog/a":"//other.test/a"}',
              '{"/blog/a":"/outside/a"}', '{"/blog/a":"/blog/wp-json/"}',
              '{"/blog/a":"/blog/../a"}', '{"/blog/a":"/blog/%2Fa"}',
              '{"/blog/a":"/blog/%0aa"}', '{"/blog/a":"/blog/a/"}',
              '{"/blog/a":"/blog/b/","/blog/b":"/blog/a/"}'] as $gecersiz) {
        kontrol($alanlar['redirects']['normalize']($gecersiz, 0) instanceof \WP_Error, 'geçersiz yönlendirme reddedilir');
    }
    $GLOBALS['options']['redirects'] = '{"/blog/eski/":"//other.test/"}';
    kontrol(yonlendirme_hedefi('GET', '/blog/eski/') === null, 'saklanan geçersiz hedef uygulanmaz');

    $sitemap = $alanlar['sitemap']['normalize']('{"exclude_taxonomies":["post_tag"],"exclude_post_types":["post"],"include_users":false}', 0);
    kontrol(is_string($sitemap), 'sitemap ayarları kabul edilir');
    kontrol($alanlar['sitemap']['normalize']('{"enabled":true}', 0) instanceof \WP_Error, 'çekirdek görünürlük ayarı değiştirilmez');
    $GLOBALS['options']['sitemap'] = $sitemap;
    kontrol(sitemap_yazi_turleri(['post' => 1, 'page' => 2]) === ['page' => 2], 'yalnızca seçilen yazı türü çıkarılır');
    kontrol(sitemap_taksonomileri(['post_tag' => 1, 'category' => 2]) === ['category' => 2], 'yalnızca seçilen taksonomi çıkarılır');
    kontrol(sitemap_saglayicisi('kip', 'users') === false && sitemap_saglayicisi('kip', 'posts') === 'kip',
            'yalnızca üyeler sağlayıcısı çıkarılır');

    $GLOBALS['options']['defer'] = $alanlar['defer']['normalize']('["shop","async","alias","missing"]', 0);
    $GLOBALS['deferred'] = [];
    $GLOBALS['scripts'] = new class {
        public $registered;
        public function __construct() {
            $this->registered = [
                'shop' => (object) ['src' => '/shop.js'],
                'async' => (object) ['src' => '/async.js'],
                'alias' => (object) ['src' => false],
            ];
        }
        public function get_data($handle, $key) {
            return $handle === 'async' ? 'async' : false;
        }
    };
    betikleri_ertele();
    kontrol($GLOBALS['deferred'] === ['shop' => ['strategy', 'defer']], 'yalnızca kuyruktaki uygun betik ertelenir');

    echo "WordPress site PHP kontrolleri geçti.\n";
}
