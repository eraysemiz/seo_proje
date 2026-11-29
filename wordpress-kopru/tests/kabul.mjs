import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const playgroundRequire = createRequire(new URL('../../build/wordpress-playground/package.json', import.meta.url));
const { runCLI } = playgroundRequire('@wp-playground/cli');
const pluginYolu = '/wordpress/wp-content/plugins/seo-denetim-kopru';
const cli = await runCLI({
  command: 'server',
  port: 0,
  php: '8.3',
  workers: 1,
  verbosity: 'quiet',
  login: false,
  mount: [
    { hostPath: fileURLToPath(new URL('../seo-denetim-kopru', import.meta.url)), vfsPath: pluginYolu },
  ],
  blueprint: { steps: [{ step: 'activatePlugin', pluginPath: pluginYolu + '/seo-denetim-kopru.php' }] },
});

try {
  await cli.playground.mkdir('/wordpress/wp-content/mu-plugins');
  await cli.playground.writeFile('/wordpress/wp-content/mu-plugins/seo-kabul.php', `<?php
    add_action('wp_enqueue_scripts', static function () {
        wp_enqueue_script('seo-kabul', home_url('/seo-kabul.js'), [], null);
        wp_enqueue_script('seo-kabul-async', home_url('/seo-kabul-async.js'), [], null, ['strategy' => 'async']);
    });
  `);
  const kok = new URL(cli.serverUrl);
  assert.equal(kok.hostname, '127.0.0.1');

  async function php(kod) {
    const sonuc = await cli.playground.run({ code: `<?php require '/wordpress/wp-load.php'; ${kod}` });
    assert.equal(sonuc.exitCode, 0, sonuc.errors);
    return JSON.parse(sonuc.text);
  }

  const { editor, sayfa, adres } = await php(`
    update_option('blog_public', '1');
    update_option('permalink_structure', '/%postname%/');
    flush_rewrite_rules(false);
    $editor = wp_insert_user([
        'user_login' => 'seo-kabul-editor',
        'user_pass' => wp_generate_password(),
        'role' => 'editor',
    ]);
    $sayfa = wp_insert_post([
        'post_type' => 'page',
        'post_status' => 'publish',
        'post_title' => 'SEO köprü kabul sayfası',
        'post_name' => 'kopru-kabul',
    ]);
    echo wp_json_encode(['editor' => $editor, 'sayfa' => $sayfa, 'adres' => get_permalink($sayfa)]);
  `);
  assert.ok(Number.isInteger(editor) && editor > 0);
  assert.ok(Number.isInteger(sayfa) && sayfa > 0);
  assert.equal(adres, new URL('/kopru-kabul/', kok).href);

  const apiKoku = '/seo-denetim/v1/alan';
  const canonicalAlan = `${apiKoku}/pages/${sayfa}/canonical`;
  const siteAlani = alan => `${apiKoku}/site/0/${alan}`;
  async function rest(kullanici, alan, veri = null) {
    const kodlu = Buffer.from(JSON.stringify({ kullanici, alan, veri })).toString('base64');
    return php(`
      $girdi = json_decode(base64_decode('${kodlu}'), true);
      wp_set_current_user($girdi['kullanici']);
      $istek = new WP_REST_Request($girdi['veri'] === null ? 'GET' : 'POST', $girdi['alan']);
      if ($girdi['veri'] !== null) {
          $istek->set_header('Content-Type', 'application/json');
          $istek->set_body(wp_json_encode($girdi['veri']));
      }
      $yanit = rest_do_request($istek);
      echo wp_json_encode([
          'durum' => $yanit->get_status(),
          'veri' => $yanit->get_data(),
          'onbellek' => $yanit->get_headers()['Cache-Control'] ?? '',
      ]);
    `);
  }

  async function yaz(alan, value, expected = '', revision = 0) {
    const yanit = await rest(1, alan, { value, expected, revision });
    assert.equal(yanit.durum, 200, JSON.stringify(yanit.veri));
    return yanit.veri;
  }

  const http = (yol, secenek = {}) => fetch(new URL(yol, kok), {
    redirect: 'manual', signal: AbortSignal.timeout(15000), ...secenek,
  });
  async function belge(yol) {
    const yanit = await http(yol);
    assert.equal(yanit.status, 200, yol);
    return yanit.text();
  }

  function etiketler(html, ad) {
    return [...html.matchAll(new RegExp(`<${ad}\\b[^>]*>`, 'gi'))].map(([etiket]) => etiket);
  }

  async function canonicalAdresi() {
    const canonical = etiketler(await belge('/kopru-kabul/'), 'link')
      .filter(etiket => /\brel=['"]canonical['"]/i.test(etiket));
    assert.equal(canonical.length, 1, canonical.join('\n'));
    return canonical[0].match(/\bhref=['"]([^'"]+)['"]/i)?.[1];
  }

  const restAdresi = '/?rest_route=' + encodeURIComponent(canonicalAlan);
  let anonim = await http(restAdresi);
  // Playground ilk HTTP isteğini WordPress'e iletmeden aynı adrese bir kez yönlendirir.
  if (anonim.status === 302 && anonim.headers.get('location') === restAdresi) {
    anonim = await http(restAdresi);
  }
  assert.equal(anonim.status, 403, anonim.headers.get('location') ?? 'REST anonim durumu');
  assert.equal((await rest(0, canonicalAlan)).durum, 403);
  assert.equal((await rest(editor, canonicalAlan, { value: adres, expected: '', revision: 0 })).durum, 403);
  assert.equal((await rest(1, `${apiKoku}/posts/${sayfa}/canonical`)).durum, 404);
  assert.equal((await rest(1, siteAlani('bilinmeyen'))).durum, 404);
  const ilk = await rest(1, canonicalAlan);
  assert.equal(ilk.durum, 200);
  assert.match(ilk.onbellek, /no-store/);
  assert.deepEqual([ilk.veri.value, ilk.veri.revision], ['', 0]);
  assert.equal(await canonicalAdresi(), adres);

  const yeniCanonical = new URL('/kopru-kanonik/', kok).href;
  const kayit = await yaz(canonicalAlan, yeniCanonical);
  assert.deepEqual([kayit.value, kayit.revision], [yeniCanonical, 1]);
  assert.equal(await canonicalAdresi(), yeniCanonical);
  assert.equal((await rest(1, canonicalAlan, { value: '', expected: '', revision: 0 })).durum, 409);
  assert.equal((await rest(1, canonicalAlan, { value: '', expected: yeniCanonical, revision: 0 })).durum, 409);
  const temiz = await yaz(canonicalAlan, '', yeniCanonical, 1);
  assert.deepEqual([temiz.value, temiz.revision], ['', 2]);
  assert.equal(await canonicalAdresi(), adres);
  console.log('REST yetkileri, canonical çıktı ve CAS geri alma geçti.');

  const robotsIlk = await belge('/robots.txt');
  const robotsKurali = 'User-agent: *\r\nDisallow: /kopru-robots-kabul/';
  const robots = await yaz(siteAlani('robots_txt'), robotsKurali);
  assert.equal(robots.value, 'User-agent: *\nDisallow: /kopru-robots-kabul/\n');
  const robotsSonra = await belge('/robots.txt');
  assert.ok(robotsSonra.includes('/kopru-robots-kabul/'));
  assert.ok(robotsSonra.startsWith(robotsIlk.trimEnd()));
  await php("update_option('blog_public', '0'); echo wp_json_encode(true);");
  assert.doesNotMatch(await belge('/robots.txt'), /kopru-robots-kabul/);
  await php("update_option('blog_public', '1'); echo wp_json_encode(true);");
  await yaz(siteAlani('robots_txt'), '', robots.value, robots.revision);
  assert.equal(await belge('/robots.txt'), robotsIlk);

  const yonRaw = JSON.stringify({ '/kopru-eski/': '/kopru-kabul/' });
  const yon = await yaz(siteAlani('redirects'), yonRaw);
  for (const method of ['GET', 'HEAD']) {
    const yanit = await http('/kopru-eski/', { method });
    assert.equal(yanit.status, 301);
    assert.equal(yanit.headers.get('location'), '/kopru-kabul/');
  }
  for (const [yol, method] of [['/kopru-eski/?preview=true', 'GET'], ['/kopru-eski/', 'POST']]) {
    assert.notEqual((await http(yol, { method })).headers.get('location'), '/kopru-kabul/');
  }
  for (const value of ['{"/kopru-a/":"//outside.invalid/"}', '{"/kopru-a/":"/kopru-b/","/kopru-b/":"/kopru-a/"}']) {
    assert.equal((await rest(1, siteAlani('redirects'), { value, expected: yon.value, revision: yon.revision })).durum, 400);
  }
  await yaz(siteAlani('redirects'), '', yon.value, yon.revision);
  assert.notEqual((await http('/kopru-eski/')).headers.get('location'), '/kopru-kabul/');

  const sitemapIlk = await belge('/wp-sitemap.xml');
  assert.match(sitemapIlk, /wp-sitemap-posts-page-1\.xml/);
  const sitemap = await yaz(siteAlani('sitemap'), '{"exclude_post_types":["page"],"include_users":false}');
  assert.doesNotMatch(await belge('/wp-sitemap.xml'), /wp-sitemap-(posts-page|users)-1\.xml/);
  await yaz(siteAlani('sitemap'), '', sitemap.value, sitemap.revision);
  assert.match(await belge('/wp-sitemap.xml'), /wp-sitemap-posts-page-1\.xml/);

  async function betik(handle) {
    const tag = etiketler(await belge('/kopru-kabul/'), 'script')
      .find(etiket => etiket.includes(`id="${handle}-js"`) || etiket.includes(`id='${handle}-js'`));
    assert.ok(tag, handle);
    return tag;
  }
  assert.doesNotMatch(await betik('seo-kabul'), /\bdefer\b/);
  const defer = await yaz(siteAlani('defer'), '["seo-kabul","seo-kabul-async"]');
  assert.match(await betik('seo-kabul'), /\bdefer\b/);
  assert.match(await betik('seo-kabul-async'), /\sasync(?:[\s=>]|$)/);
  await yaz(siteAlani('defer'), '', defer.value, defer.revision);
  assert.doesNotMatch(await betik('seo-kabul'), /\bdefer\b/);

  console.log('WordPress robots, yönlendirme, XML sitemap ve betik stratejisi geçti.');
} finally {
  await cli[Symbol.asyncDispose]();
}
