<?php
/**
 * Published post SEO overrides. Ownership is delegated to the supported SEO plugin where possible.
 */

namespace SeoDenetim\Kopru;

defined('ABSPATH') || exit;

function icerik_hatasi($message, $status = 400) {
    return new \WP_Error('seo_kopru_alan', $message, ['status' => $status]);
}

function icerik_sahibi() {
    $yoast = defined('WPSEO_VERSION');
    $rank_math = defined('RANK_MATH_VERSION');
    if ($yoast && $rank_math) {
        return 'cakisma';
    }
    return $yoast ? 'yoast' : ($rank_math ? 'rank_math' : 'wordpress');
}

function icerik_alanlari() {
    $alanlar = [];
    $adlar = ['canonical', 'og', 'json_ld', 'robots_meta', 'seo_title', 'seo_description', 'theme_image_alt'];
    foreach (['charset', 'viewport'] as $alan) {
        if (current_theme_supports('seo-denetim-kopru-' . $alan)) {
            $adlar[] = $alan;
        }
    }
    foreach ($adlar as $alan) {
        $alanlar[$alan] = ['normalize' => static function ($value, $post_id) use ($alan) {
            return icerik_normalize($alan, $value, $post_id);
        }];
    }
    return $alanlar;
}

function icerik_normalize($alan, $value, $post_id) {
    if (!is_string($value)) {
        return icerik_hatasi('Alan değeri bir metin olmalı.');
    }
    if ($value === '') {
        return '';
    }
    if (icerik_sahibi() === 'cakisma' && !in_array($alan, ['charset', 'viewport', 'theme_image_alt'], true)) {
        return icerik_hatasi('Yoast SEO ve Rank Math birlikte etkin. Bir SEO çıktısı sahibi seçin.', 409);
    }
    if (!empty(get_post_field('post_password', $post_id, 'raw'))) {
        return icerik_hatasi('Parolalı yazı veya sayfalarda SEO üst yazması uygulanamaz.', 409);
    }
    switch ($alan) {
        case 'canonical':
            return icerik_url($value);
        case 'charset':
            if (strcasecmp(trim($value), 'UTF-8') !== 0 || strcasecmp(get_option('blog_charset'), 'UTF-8') !== 0) {
                return icerik_hatasi('Karakter kodlaması, WordPress yapılandırmasındaki UTF-8 ile eşleşmeli.');
            }
            return 'UTF-8';
        case 'viewport':
            if (!preg_match('/^width=device-width\s*,\s*initial-scale=1(?:\.0+)?$/D', strtolower(trim($value)))) {
                return icerik_hatasi('Viewport için width=device-width, initial-scale=1 kullanın.');
            }
            return 'width=device-width, initial-scale=1';
        case 'robots_meta':
            if (!get_option('blog_public')) {
                return icerik_hatasi('Site görünürlük ayarı robots meta etiketine önceliklidir.', 409);
            }
            $yonergeler = icerik_robots_ayristir($value);
            return is_wp_error($yonergeler) ? $yonergeler : implode(', ', $yonergeler);
        case 'seo_title':
            if (!current_theme_supports('title-tag') && !wp_is_block_theme()) {
                return icerik_hatasi('Etkin tema yönetilebilir belge başlığı desteği bildirmiyor.', 409);
            }
            return icerik_metin($value, 1024);
        case 'seo_description':
            return icerik_metin($value, 4096);
        case 'theme_image_alt':
            return icerik_gorsel_alt($value);
        case 'og':
            return icerik_og($value);
        case 'json_ld':
            return icerik_json_ld($value);
    }
    return icerik_hatasi('WordPress alanı desteklenmiyor.');
}

function icerik_metin($value, $sinir) {
    $metin = preg_replace('/\s+/u', ' ', trim($value));
    if (!is_string($metin) || $metin === '' || strlen($metin) > $sinir
        || preg_match('/[\x00-\x1f\x7f]|<\/?[a-z][^>]*>/i', $metin)) {
        return icerik_hatasi('Alan geçerli, düz bir metin olmalı.');
    }
    return $metin;
}

function icerik_url($value) {
    $url = trim($value);
    $parcalar = wp_parse_url($url);
    if (strlen($url) > 2048 || preg_match('/[\x00-\x20\x7f]/', $url) || strpbrk($url, "\\\\<>\"'") !== false
        || !is_array($parcalar) || empty($parcalar['host'])
        || !in_array(strtolower($parcalar['scheme'] ?? ''), ['http', 'https'], true)
        || array_intersect(['user', 'pass', 'fragment'], array_keys($parcalar))
        || !filter_var($url, FILTER_VALIDATE_URL)) {
        return icerik_hatasi('Kimlik bilgisi ve URL parçası içermeyen tam bir HTTP(S) adresi gerekli.');
    }
    return $url;
}

function icerik_robots_ayristir($value) {
    $gruplar = [
        'index' => 'index', 'noindex' => 'index',
        'follow' => 'follow', 'nofollow' => 'follow',
    ];
    $bayraklar = ['noarchive', 'nosnippet', 'noimageindex', 'notranslate', 'indexifembedded'];
    $yonergeler = [];
    foreach (explode(',', strtolower(trim($value))) as $parca) {
        $parca = preg_replace('/\s*:\s*/', ':', trim($parca));
        if (isset($gruplar[$parca])) {
            $grup = $gruplar[$parca];
        } elseif (in_array($parca, $bayraklar, true)) {
            $grup = $parca;
        } elseif (preg_match('/^(max-(?:snippet|video-preview)):(?:-1|0|[1-9][0-9]{0,8})$/D', $parca, $m)) {
            $grup = $m[1];
        } elseif (preg_match('/^max-image-preview:(?:none|standard|large)$/D', $parca)) {
            $grup = 'max-image-preview';
        } else {
            return icerik_hatasi('Robots meta etiketinde desteklenmeyen bir yönerge var.');
        }
        if (isset($yonergeler[$grup]) && $yonergeler[$grup] !== $parca) {
            return icerik_hatasi('Robots meta etiketinde çelişen yönergeler var.');
        }
        $yonergeler[$grup] = $parca;
    }
    return $yonergeler;
}

function icerik_gorsel_alt($value) {
    if (strlen($value) > 16000) {
        return icerik_hatasi('Görsel alt metni listesi çok uzun.');
    }
    $nesne = json_decode($value, false, 8);
    if (!is_object($nesne) || !get_object_vars($nesne)) {
        return icerik_hatasi('Görsel alt metinleri, ek kimliğini metinle eşleyen bir JSON nesnesi olmalı.');
    }
    $sonuc = [];
    foreach (get_object_vars($nesne) as $kimlik => $metin) {
        $id = filter_var($kimlik, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]);
        if (!$id || !is_string($metin) || get_post_type($id) !== 'attachment' || !wp_attachment_is_image($id)) {
            return icerik_hatasi('Her alt metni kaydı bir görsel ek kimliği ve metin içermeli.');
        }
        $metin = $metin === '' ? '' : icerik_metin($metin, 1024);
        if (is_wp_error($metin)) {
            return $metin;
        }
        $sonuc[$id] = $metin;
    }
    return wp_json_encode((object) $sonuc, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
}

function icerik_og($value) {
    if (strlen($value) > 12000) {
        return icerik_hatasi('Open Graph verisi çok uzun.');
    }
    $nesne = json_decode($value, false, 8);
    if (!is_object($nesne) || !get_object_vars($nesne)) {
        return icerik_hatasi('Open Graph verisi boş olmayan bir JSON nesnesi olmalı.');
    }
    $gecerli = ['title', 'description', 'type', 'url', 'image', 'site_name', 'locale'];
    $sonuc = [];
    foreach (get_object_vars($nesne) as $ad => $metin) {
        $ad = preg_replace('/^og:/', '', $ad);
        if (!in_array($ad, $gecerli, true) || isset($sonuc[$ad]) || !is_string($metin)) {
            return icerik_hatasi('Open Graph alanı bilinmiyor, geçersiz veya yinelenmiş.');
        }
        $metin = in_array($ad, ['url', 'image'], true) ? icerik_url($metin) : icerik_metin($metin, 4096);
        if (is_wp_error($metin)) {
            return $metin;
        }
        $sonuc[$ad] = $metin;
    }
    return wp_json_encode($sonuc, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
}

function icerik_schema_baglamlari($deger) {
    if (!is_array($deger) && !is_object($deger)) {
        return true;
    }
    foreach ($deger as $ad => $oge) {
        if ($ad === '@context' && !in_array($oge, ['https://schema.org', 'https://schema.org/'], true)) {
            return false;
        }
        if (!icerik_schema_baglamlari($oge)) {
            return false;
        }
    }
    return true;
}

function icerik_json_ld($value) {
    if (strlen($value) > 64000) {
        return icerik_hatasi('JSON-LD verisi çok uzun.');
    }
    $veri = json_decode($value, false, 24);
    $nesneler = is_array($veri) ? $veri : [$veri];
    if (!$nesneler || !icerik_schema_baglamlari($veri)) {
        return icerik_hatasi('JSON-LD için yalnızca Schema.org bağlamı desteklenir.');
    }
    foreach ($nesneler as $nesne) {
        if (!is_object($nesne) || (empty($nesne->{'@type'}) && empty($nesne->{'@graph'}))) {
            return icerik_hatasi('Her JSON-LD nesnesinde bir @type veya @graph olmalı.');
        }
        if (isset($nesne->{'@graph'}) && (!is_array($nesne->{'@graph'}) || !$nesne->{'@graph'}
            || count(array_filter($nesne->{'@graph'}, 'is_object')) !== count($nesne->{'@graph'}))) {
            return icerik_hatasi('JSON-LD grafiği boş olmayan bir nesne dizisi olmalı.');
        }
        if (isset($nesne->{'@type'}) && (!is_string($nesne->{'@type'}) || trim($nesne->{'@type'}) === '')) {
            if (!is_array($nesne->{'@type'}) || !$nesne->{'@type'} || count(array_filter(
                $nesne->{'@type'}, static function ($tur) { return is_string($tur) && trim($tur) !== ''; }
            )) !== count($nesne->{'@type'})) {
                return icerik_hatasi('JSON-LD @type geçerli bir tür adı veya tür adları dizisi olmalı.');
            }
        }
        $nesne->{'@context'} = 'https://schema.org';
    }
    return wp_json_encode($veri, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
}

function icerik_robots_kancasi($sahibi, $value) {
    if (!get_option('blog_public') || isset($_GET['replytocom'])) {
        return;
    }
    $yonergeler = icerik_robots_ayristir($value);
    if (is_wp_error($yonergeler)) {
        return;
    }
    if ($sahibi === 'rank_math') {
        add_filter('rank_math/frontend/robots', static function ($eski) use ($yonergeler) {
            return array_replace($eski, $yonergeler);
        }, PHP_INT_MAX);
        return;
    }
    $birlesik = static function ($eski) use ($yonergeler) {
        foreach ($yonergeler as $grup => $yonerge) {
            if ($grup === 'index') {
                unset($eski['index'], $eski['noindex']);
            } elseif ($grup === 'follow') {
                unset($eski['follow'], $eski['nofollow']);
            }
            $parcalar = explode(':', $yonerge, 2);
            $eski[$parcalar[0]] = $parcalar[1] ?? true;
        }
        return $eski;
    };
    if ($sahibi === 'yoast' && !has_action('wp_head', 'wp_robots')) {
        add_filter('wpseo_robots', static function ($eski) use ($yonergeler) {
            $varsayilan = [];
            foreach (explode(',', (string) $eski) as $parca) {
                $parca = trim($parca);
                if ($parca !== '') {
                    $grup = ['noindex' => 'index', 'nofollow' => 'follow'][$parca] ?? explode(':', $parca, 2)[0];
                    $varsayilan[$grup] = $parca;
                }
            }
            return implode(', ', array_replace($varsayilan, $yonergeler));
        }, PHP_INT_MAX);
    } else {
        add_filter('wp_robots', $birlesik, PHP_INT_MAX);
    }
}

function icerik_og_kancasi($sahibi, $og) {
    if (!is_array($og) || !$og) {
        return;
    }
    if ($sahibi === 'yoast') {
        $sunucular = [
            'title' => 'Title', 'description' => 'Description', 'type' => 'Type', 'url' => 'Url',
            'image' => 'Image', 'site_name' => 'Site_Name', 'locale' => 'Locale',
        ];
        $kaldir = [];
        foreach (array_keys($og) as $ad) {
            if (isset($sunucular[$ad])) {
                $kaldir[] = 'Yoast\WP\SEO\Presenters\Open_Graph\\' . $sunucular[$ad] . '_Presenter';
            }
        }
        add_filter('wpseo_frontend_presenters', static function ($mevcut) use ($kaldir) {
            return array_filter($mevcut, static function ($sunucu) use ($kaldir) {
                return !is_object($sunucu) || !in_array(get_class($sunucu), $kaldir, true);
            });
        }, PHP_INT_MAX);
    } elseif ($sahibi === 'rank_math') {
        $kaldir = array_keys($og);
        if (isset($og['image'])) {
            $kaldir = array_merge($kaldir, ['image_secure_url', 'image_type', 'image_width', 'image_height', 'image_alt']);
        }
        foreach ($kaldir as $ad) {
            add_filter('rank_math/opengraph/facebook/og_' . $ad, '__return_false', PHP_INT_MAX);
        }
    } else {
        // Jetpack prints its own Open Graph tags; drop only the ones the bridge replaces.
        $kaldir = array_keys($og);
        if (isset($og['image'])) {
            $kaldir = array_merge($kaldir,
                ['image:url', 'image:secure_url', 'image:type', 'image:width', 'image:height', 'image:alt']);
        }
        add_filter('jetpack_open_graph_tags', static function ($etiketler) use ($kaldir) {
            foreach ($kaldir as $ad) {
                unset($etiketler['og:' . $ad]);
            }
            return $etiketler;
        }, PHP_INT_MAX);
    }
    add_action('wp_head', static function () use ($og) {
        foreach ($og as $ad => $metin) {
            printf("<meta property=\"og:%s\" content=\"%s\" />\n", esc_attr($ad), esc_attr($metin));
        }
    }, 99);
}

function icerik_yayina_bagla() {
    if (!is_singular(['post', 'page']) || is_feed() || is_preview() || is_embed() || is_paged()
        || (int) get_query_var('page') > 1 || post_password_required()) {
        return;
    }
    $kimlik = get_queried_object_id();
    if (!$kimlik || get_post_status($kimlik) !== 'publish'
        || !empty(get_post_field('post_password', $kimlik, 'raw'))) {
        return;
    }
    $altlar = json_decode(deger('theme_image_alt', $kimlik), true);
    if (is_array($altlar) && $altlar) {
        add_filter('wp_get_attachment_image_attributes', static function ($nitelikler, $ek) use ($altlar) {
            if (isset($altlar[$ek->ID])) {
                $nitelikler['alt'] = $altlar[$ek->ID];
                $nitelikler['data-seo-denetim-attachment'] = (string) $ek->ID;
            }
            return $nitelikler;
        }, PHP_INT_MAX, 2);
    }
    foreach (['charset', 'viewport'] as $alan) {
        if (!current_theme_supports('seo-denetim-kopru-' . $alan)) {
            continue;
        }
        $deger = deger($alan, $kimlik);
        if ($deger !== '' && ($alan !== 'charset' || strcasecmp(get_option('blog_charset'), 'UTF-8') === 0)) {
            // The opt-in theme renders this value in its existing tag, so the bridge adds no tag.
            add_filter('seo_denetim_kopru/' . $alan, static function () use ($deger) {
                return $deger;
            }, PHP_INT_MAX);
        }
    }
    $sahibi = icerik_sahibi();
    if ($sahibi === 'cakisma') {
        return;
    }
    $baslik = deger('seo_title', $kimlik);
    if ($baslik !== '') {
        if ($sahibi === 'yoast' || $sahibi === 'rank_math') {
            add_filter($sahibi === 'yoast' ? 'wpseo_title' : 'rank_math/frontend/title',
                static function () use ($baslik) { return $baslik; }, PHP_INT_MAX);
        } elseif (current_theme_supports('title-tag') || wp_is_block_theme()) {
            add_filter('pre_get_document_title', static function () use ($baslik) {
                return esc_html($baslik);
            }, PHP_INT_MAX);
        }
    }
    $aciklama = deger('seo_description', $kimlik);
    if ($aciklama !== '') {
        if ($sahibi === 'yoast' || $sahibi === 'rank_math') {
            add_filter($sahibi === 'yoast' ? 'wpseo_metadesc' : 'rank_math/frontend/description',
                static function () use ($aciklama) { return $aciklama; }, PHP_INT_MAX);
        } else {
            add_filter('jetpack_seo_meta_tags', static function ($etiketler) {
                unset($etiketler['description']);
                return $etiketler;
            }, PHP_INT_MAX);
            add_action('wp_head', static function () use ($aciklama) {
                printf("<meta name=\"description\" content=\"%s\" />\n", esc_attr($aciklama));
            });
        }
    }
    $canonical = deger('canonical', $kimlik);
    if ($canonical !== '') {
        if ($sahibi === 'yoast' || $sahibi === 'rank_math') {
            add_filter($sahibi === 'yoast' ? 'wpseo_canonical' : 'rank_math/frontend/canonical',
                static function () use ($canonical) { return $canonical; }, PHP_INT_MAX);
        } elseif (false === has_action('wp_head', 'rel_canonical')
                && current_theme_supports('seo-denetim-kopru-canonical')) {
            add_action('wp_head', static function () use ($canonical) {
                printf('<link rel="canonical" href="%s" />' . "\n", esc_url($canonical));
            });
        } else {
            add_filter('get_canonical_url', static function ($url, $post) use ($canonical, $kimlik) {
                return (int) $post->ID === $kimlik ? $canonical : $url;
            }, PHP_INT_MAX, 2);
        }
    }
    $robots = deger('robots_meta', $kimlik);
    if ($robots !== '') {
        icerik_robots_kancasi($sahibi, $robots);
    }
    $og = deger('og', $kimlik);
    if ($og !== '') {
        icerik_og_kancasi($sahibi, json_decode($og, true));
    }
    $sema = deger('json_ld', $kimlik);
    if ($sema !== '') {
        $veri = json_decode($sema);
        $json = $veri ? wp_json_encode($veri, JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT) : '';
        if (!$json) {
            return;
        }
        add_action('wp_head', static function () use ($json) {
            // JSON_HEX_TAG ensures values cannot close the non-executable script element.
            echo '<script type="application/ld+json">' . $json . "</script>\n";
        }, 99);
    }
}

function icerik_kancalari() {
    add_action('wp', __NAMESPACE__ . '\icerik_yayina_bagla', PHP_INT_MAX);
}
