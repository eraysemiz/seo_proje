<?php
/**
 * Plugin Name: SEO Denetim Köprüsü
 * Description: SEO Denetim Aracı'nın onaylı WordPress düzeltmeleri için REST alanları.
 * Version: 0.1.0
 * Requires at least: 6.3
 * Requires PHP: 7.4
 * License: MIT
 */

namespace SeoDenetim\Kopru;

defined('ABSPATH') || exit;

require_once __DIR__ . '/icerik.php';
require_once __DIR__ . '/site.php';

function anahtar(string $alan, int $id): string {
    return '_seo_denetim_kopru_' . $id . '_' . $alan;
}

function deger(string $alan, int $id = 0): string {
    $kayit = json_decode((string) get_option(anahtar($alan, $id), ''), true);
    return is_string($kayit['value'] ?? null) ? $kayit['value'] : '';
}

function hata(string $kod, string $mesaj, int $durum): \WP_Error {
    return new \WP_Error('seo_kopru_' . $kod, $mesaj, ['status' => $durum]);
}

function hedef(\WP_REST_Request $istek) {
    $yol = $istek->get_url_params();
    $tur = $yol['scope'];
    $id = (int) $yol['id'];
    $alan = $yol['field'];
    if (!current_user_can('manage_options')) {
        return hata('yetki', 'Köprü ayarlarını yönetme yetkisi gerekiyor.', 403);
    }
    if ($tur === 'site' && $id === 0) {
        $alanlar = site_alanlari();
        $durum = 'publish';
    } elseif ($tur !== 'site' && $id > 0) {
        $nesne = get_post($id);
        if (!$nesne || $nesne->post_type !== ($tur === 'posts' ? 'post' : 'page')
                || in_array($nesne->post_status, ['auto-draft', 'inherit'], true)) {
            return hata('hedef', 'Yazı veya sayfa bulunamadı.', 404);
        }
        if (!current_user_can('edit_post', $id)) {
            return hata('yetki', 'Bu yazıyı veya sayfayı düzenleme yetkisi gerekiyor.', 403);
        }
        $alanlar = icerik_alanlari();
        $durum = $nesne->post_status;
    } else {
        return hata('hedef', 'Geçersiz köprü hedefi.', 404);
    }
    if (!isset($alanlar[$alan])) {
        return hata('alan', 'Köprü bu alanı desteklemiyor.', 404);
    }
    return [$id, $alan, $alanlar[$alan], $durum];
}

function kayit_oku(string $ad) {
    global $wpdb;
    $ham = $wpdb->get_var($wpdb->prepare("SELECT option_value FROM {$wpdb->options} WHERE option_name = %s", $ad));
    if ($wpdb->last_error) {
        return hata('depo', 'Köprü kaydı okunamadı.', 500);
    }
    if ($ham === null) {
        return [null, ['value' => '', 'revision' => 0]];
    }
    $kayit = json_decode($ham, true);
    if (!is_string($kayit['value'] ?? null) || !is_int($kayit['revision'] ?? null) || $kayit['revision'] < 1) {
        return hata('depo', 'Köprü kaydı geçersiz.', 500);
    }
    return [$ham, $kayit];
}

function alan(\WP_REST_Request $istek) {
    $hedef = hedef($istek);
    if (is_wp_error($hedef)) {
        return $hedef;
    }
    [$id, $alan, $tanim, $durum] = $hedef;
    $yazilabilir = $id === 0 || ($durum === 'publish' && icerik_sahibi() !== 'cakisma'
        && !get_post_field('post_password', $id, 'raw')
        && (!in_array($alan, ['charset', 'viewport'], true) || current_theme_supports('seo-denetim-kopru-' . $alan)));
    $ad = anahtar($alan, $id);
    $okunan = kayit_oku($ad);
    if (is_wp_error($okunan)) {
        return $okunan;
    }
    [$ham, $kayit] = $okunan;
    if ($istek->get_method() === 'POST') {
        $girdi = $istek->get_json_params();
        if (!is_string($girdi['value'] ?? null) || strlen($girdi['value']) > 65536
                || !is_string($girdi['expected'] ?? null) || !is_int($girdi['revision'] ?? null)) {
            return hata('veri', 'Değer, beklenen değer ve revizyon gerekli.', 400);
        }
        if ($girdi['expected'] !== $kayit['value'] || $girdi['revision'] !== $kayit['revision']) {
            return hata('revizyon', 'Alan değişmiş. Yeniden okuyun.', 409);
        }
        if (!$yazilabilir && $girdi['value'] !== '') {
            return hata('hedef', 'Bu içerik veya tema köprü alanını düzenlemeye uygun değil.', 409);
        }
        $yeni = $girdi['value'] === '' ? '' : $tanim['normalize']($girdi['value'], $id);
        if (is_wp_error($yeni)) {
            return $yeni;
        }
        if ($yeni !== $kayit['value']) {
            $kayit = ['value' => $yeni, 'revision' => $kayit['revision'] + 1];
            $yeni_ham = wp_json_encode($kayit);
            global $wpdb;
            // Tekil option_name ilk yazmayı da yarıştırır. Boş değer revizyonu sıfırlamaz.
            if ($ham === null) {
                $yazilan = $wpdb->query($wpdb->prepare(
                    "INSERT IGNORE INTO {$wpdb->options} (option_name, option_value, autoload) VALUES (%s, %s, 'no')",
                    $ad, $yeni_ham
                ));
            } else {
                $yazilan = $wpdb->query($wpdb->prepare(
                    "UPDATE {$wpdb->options} SET option_value = %s WHERE option_name = %s AND option_value = %s",
                    $yeni_ham, $ad, $ham
                ));
            }
            if ($yazilan === false) {
                return hata('depo', 'Köprü kaydı yazılamadı.', 500);
            }
            if ($yazilan !== 1) {
                return hata('revizyon', 'Alan değişmiş. Yeniden okuyun.', 409);
            }
            wp_cache_delete($ad, 'options');
            wp_cache_delete('notoptions', 'options');
        }
    }
    $yanit = rest_ensure_response($kayit + ['status' => $durum, 'writable' => $yazilabilir]);
    $yanit->header('Cache-Control', 'private, no-store');
    return $yanit;
}

add_action('rest_api_init', static function (): void {
    register_rest_route('seo-denetim/v1', '/alan/(?P<scope>posts|pages|site)/(?P<id>0|[1-9][0-9]*)/(?P<field>[a-z_]+)', [
        'methods' => ['GET', 'POST'],
        'permission_callback' => static function (\WP_REST_Request $istek) {
            $hedef = hedef($istek);
            return is_wp_error($hedef) ? $hedef : true;
        },
        'callback' => __NAMESPACE__ . '\alan',
    ]);
});

icerik_kancalari();
site_kancalari();
