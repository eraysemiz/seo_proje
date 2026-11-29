<?php

namespace SeoDenetim\Kopru;

defined('ABSPATH') || exit;

function site_alanlari(): array {
    return [
        'robots_txt' => ['normalize' => __NAMESPACE__ . '\robots_normallestir'],
        'redirects' => ['normalize' => __NAMESPACE__ . '\yonlendirmeleri_normallestir'],
        'sitemap' => ['normalize' => __NAMESPACE__ . '\sitemap_normallestir'],
        'defer' => ['normalize' => __NAMESPACE__ . '\defer_normallestir'],
    ];
}

function site_kancalari(): void {
    add_filter('robots_txt', __NAMESPACE__ . '\robots_ciktisi', 99, 2);
    add_action('template_redirect', __NAMESPACE__ . '\site_yonlendirmesini_uygula', 9);
    add_filter('wp_sitemaps_post_types', __NAMESPACE__ . '\sitemap_yazi_turleri');
    add_filter('wp_sitemaps_taxonomies', __NAMESPACE__ . '\sitemap_taksonomileri');
    add_filter('wp_sitemaps_add_provider', __NAMESPACE__ . '\sitemap_saglayicisi', 10, 2);
    add_action('wp_print_scripts', __NAMESPACE__ . '\betikleri_ertele', PHP_INT_MAX);
    add_action('wp_print_footer_scripts', __NAMESPACE__ . '\betikleri_ertele', 9);
}

function site_degeri_hatasi(string $mesaj): \WP_Error {
    return new \WP_Error('seo_kopru_gecersiz_site_degeri', $mesaj, ['status' => 400]);
}

function yonlendirme_yolu($yol): ?string {
    if (!is_string($yol) || strlen($yol) > 2048 || !preg_match('//u', $yol)) {
        return null;
    }
    $yol = preg_replace_callback('/[\x80-\xff]+/', static fn($m) => rawurlencode($m[0]), $yol);
    $yol = preg_replace_callback('/%([0-9a-f]{2})/i', static function ($m) {
        $karakter = chr(hexdec($m[1]));
        return preg_match('/^[a-z0-9._~-]$/iD', $karakter) ? $karakter : strtoupper($m[0]);
    }, $yol);
    if (!preg_match('~^/(?:[a-z0-9._\~/-]|%[89A-F][0-9A-F])*$~iD', $yol) || !preg_match('//u', rawurldecode($yol))
        || strpos($yol, '//') !== false || preg_match('~(?:^|/)\.{1,2}(?:/|$)~D', $yol)) {
        return null;
    }
    return $yol;
}

function site_yol_koku(): ?string {
    return yonlendirme_yolu(wp_parse_url(home_url('/'), PHP_URL_PATH) ?: '/');
}

function site_yolunda_mi(string $yol, ?string $kok): bool {
    return $kok !== null && ($yol === rtrim($kok, '/') || strpos($yol, rtrim($kok, '/') . '/') === 0);
}

function yonlendirme_yolu_uygun_mu(?string $yol, ?string $kok): bool {
    return $yol !== null && site_yolunda_mi($yol, $kok) && !preg_match(
        '~/(?:wp-admin|wp-includes|wp-content|wp-json|wp-[^/]+\.php|xmlrpc\.php|robots\.txt|[^/]*sitemap[^/]*\.xml)(?:/|$)~iD',
        $yol
    );
}

function yonlendirmeleri_normallestir($deger, $_id = 0) {
    if ($deger === '') {
        return '';
    }
    $veri = is_string($deger) && strlen($deger) <= 65536 ? json_decode($deger, false, 8) : null;
    if (!($veri instanceof \stdClass) || count(get_object_vars($veri)) > 200) {
        return site_degeri_hatasi('Yönlendirmeler aynı sitedeki yollardan oluşan bir JSON nesnesi olmalı.');
    }
    $kok = site_yol_koku();
    $yonler = [];
    $baglar = [];
    foreach (get_object_vars($veri) as $kaynak => $hedef) {
        $kaynak = yonlendirme_yolu($kaynak);
        $hedef = yonlendirme_yolu($hedef);
        if (!yonlendirme_yolu_uygun_mu($kaynak, $kok) || !yonlendirme_yolu_uygun_mu($hedef, $kok)) {
            return site_degeri_hatasi('Yönlendirme yolları WordPress ana adresinin altında ve sorgusuz olmalı.');
        }
        // WordPress son eğik çizgiyi kendisi düzeltebildiğinden döngü denetimi iki yazımı bir sayar.
        $anahtar = rtrim($kaynak, '/');
        if (isset($baglar[$anahtar])) {
            return site_degeri_hatasi('Yönlendirme kaynağı birden fazla kez kullanılamaz.');
        }
        $baglar[$anahtar] = rtrim($hedef, '/');
        $yonler[$kaynak] = $hedef;
    }
    foreach ($baglar as $baslangic => $_hedef) {
        $goruldu = [];
        for ($yol = $baslangic; isset($baglar[$yol]); $yol = $baglar[$yol]) {
            if (isset($goruldu[$yol])) {
                return site_degeri_hatasi('Yönlendirme döngüsü kaydedilemez.');
            }
            $goruldu[$yol] = true;
        }
    }
    ksort($yonler, SORT_STRING);
    return $yonler ? wp_json_encode((object) $yonler, JSON_UNESCAPED_SLASHES) : '';
}

function yonlendirme_hedefi(string $yontem, string $adres): ?string {
    if (!in_array($yontem, ['GET', 'HEAD'], true) || strpos($adres, '?') !== false) {
        return null;
    }
    $kok = site_yol_koku();
    $kaynak = yonlendirme_yolu($adres);
    if (!yonlendirme_yolu_uygun_mu($kaynak, $kok)) {
        return null;
    }
    $yonler = json_decode(deger('redirects', 0), true, 8);
    $hedef = yonlendirme_yolu($yonler[$kaynak] ?? null);
    return yonlendirme_yolu_uygun_mu($hedef, $kok) && rtrim($kaynak, '/') !== rtrim($hedef, '/') ? $hedef : null;
}

function site_yonlendirmesini_uygula(): void {
    $hedef = yonlendirme_hedefi($_SERVER['REQUEST_METHOD'] ?? '', $_SERVER['REQUEST_URI'] ?? '');
    if ($hedef !== null && wp_safe_redirect($hedef, 301, 'SEO Denetim Köprüsü')) {
        exit;
    }
}

function robots_sitemap_uygun_mu(string $adres): bool {
    $site = wp_parse_url(home_url('/'));
    $url = wp_parse_url($adres);
    if (!is_array($site) || !is_array($url) || !isset($url['scheme'], $url['host'])
        || isset($url['user']) || isset($url['fragment']) || preg_match('/\s/u', $adres)) {
        return false;
    }
    $sema = strtolower($url['scheme']);
    $varsayilan_port = $sema === 'https' ? 443 : 80;
    $yol = yonlendirme_yolu($url['path'] ?? '/');
    return in_array($sema, ['http', 'https'], true) && $sema === strtolower($site['scheme'] ?? '')
        && strtolower($url['host']) === strtolower($site['host'] ?? '')
        && ($url['port'] ?? $varsayilan_port) === ($site['port'] ?? $varsayilan_port)
        && $yol !== null && site_yolunda_mi($yol, site_yol_koku());
}

function robots_normallestir($deger, $_id = 0) {
    if (!is_string($deger) || strlen($deger) > 16384 || !preg_match('//u', $deger)
        || preg_match('/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/', $deger)) {
        return site_degeri_hatasi('Robots kuralları geçerli UTF-8 metin olmalı.');
    }
    $metin = trim(str_replace(["\r\n", "\r"], "\n", $deger));
    if ($metin === '') {
        return '';
    }
    $ajan_var = false;
    foreach (explode("\n", $metin) as $satir) {
        $kural = trim(explode('#', $satir, 2)[0]);
        if ($kural === '') {
            continue;
        }
        $parcalar = explode(':', $kural, 2);
        $ad = strtolower(trim($parcalar[0]));
        $icerik = trim($parcalar[1] ?? '');
        if ($ad === 'user-agent' && preg_match('/^(?:\*|[a-z0-9_-]+)$/iD', $icerik)) {
            $ajan_var = true;
        } elseif (in_array($ad, ['allow', 'disallow'], true) && isset($parcalar[1]) && $ajan_var
            && ($icerik === '' || preg_match('~^/\S*$~uD', $icerik))) {
            continue;
        } elseif ($ad === 'sitemap' && robots_sitemap_uygun_mu($icerik)) {
            continue;
        } else {
            return site_degeri_hatasi('Robots kurallarında geçerli User-agent, Allow, Disallow ve aynı siteye ait Sitemap satırları kullanılmalı.');
        }
    }
    return $metin . "\n";
}

function robots_ciktisi(string $cikti, $herkese_acik): string {
    if (!$herkese_acik) {
        return $cikti;
    }
    $metin = robots_normallestir(deger('robots_txt', 0));
    return is_string($metin) && $metin !== '' ? rtrim($cikti, "\r\n") . "\n\n" . $metin : $cikti;
}

function ad_listesi($veri, string $desen): ?array {
    if (!is_array($veri) || count($veri) > 100) {
        return null;
    }
    $adlar = [];
    foreach ($veri as $ad) {
        if (!is_string($ad) || !preg_match($desen, $ad)) {
            return null;
        }
        $adlar[] = $ad;
    }
    $adlar = array_values(array_unique($adlar));
    sort($adlar, SORT_STRING);
    return $adlar;
}

function sitemap_normallestir($deger, $_id = 0) {
    if ($deger === '') {
        return '';
    }
    $veri = is_string($deger) && strlen($deger) <= 16384 ? json_decode($deger, false, 8) : null;
    if (!($veri instanceof \stdClass)) {
        return site_degeri_hatasi('Sitemap ayarları bir JSON nesnesi olmalı.');
    }
    $ayarlar = [];
    foreach (get_object_vars($veri) as $alan => $deger) {
        if (in_array($alan, ['exclude_post_types', 'exclude_taxonomies'], true)) {
            $deger = ad_listesi($deger, '/^[a-z0-9_-]{1,32}$/D');
        } elseif ($alan !== 'include_users' || !is_bool($deger)) {
            $deger = null;
        }
        if ($deger === null) {
            return site_degeri_hatasi('Sitemap seçenekleri exclude_post_types, exclude_taxonomies ve include_users ile sınırlıdır.');
        }
        $ayarlar[$alan] = $deger;
    }
    ksort($ayarlar, SORT_STRING);
    return $ayarlar ? wp_json_encode((object) $ayarlar) : '';
}

function sitemap_disindakiler(array $kaynaklar, string $anahtar): array {
    $ayarlar = json_decode(deger('sitemap', 0), true, 8);
    $adlar = ad_listesi($ayarlar[$anahtar] ?? [], '/^[a-z0-9_-]{1,32}$/D') ?? [];
    return array_diff_key($kaynaklar, array_fill_keys($adlar, true));
}

function sitemap_yazi_turleri(array $turler): array {
    return sitemap_disindakiler($turler, 'exclude_post_types');
}

function sitemap_taksonomileri(array $taksonomiler): array {
    return sitemap_disindakiler($taksonomiler, 'exclude_taxonomies');
}

function sitemap_saglayicisi($saglayici, string $ad) {
    $ayarlar = json_decode(deger('sitemap', 0), true, 8);
    return $ad === 'users' && ($ayarlar['include_users'] ?? true) === false ? false : $saglayici;
}

function defer_normallestir($deger, $_id = 0) {
    if ($deger === '') {
        return '';
    }
    $veri = is_string($deger) && strlen($deger) <= 16384 ? json_decode($deger, false, 8) : null;
    $adlar = ad_listesi($veri, '/^[a-z0-9_.-]{1,128}$/iD');
    if ($adlar === null) {
        return site_degeri_hatasi('Defer ayarı WordPress betik adlarından oluşan bir JSON dizisi olmalı.');
    }
    return $adlar ? wp_json_encode($adlar) : '';
}

function betikleri_ertele(): void {
    $adlar = ad_listesi(json_decode(deger('defer', 0), false, 8), '/^[a-z0-9_.-]{1,128}$/iD');
    if (!$adlar || is_admin()) {
        return;
    }
    $betikler = wp_scripts();
    foreach ($adlar as $ad) {
        if (wp_script_is($ad, 'enqueued') && !empty($betikler->registered[$ad]->src)
            && !$betikler->get_data($ad, 'strategy')) {
            wp_script_add_data($ad, 'strategy', 'defer');
        }
    }
}
