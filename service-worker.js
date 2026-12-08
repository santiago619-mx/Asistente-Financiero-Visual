/**
 * Service worker del Asistente Financiero Visual.
 *
 * Estrategia:
 *  - La interfaz y los recursos locales se guardan en caché para funcionar sin
 *    conexión después de la primera visita.
 *  - Las navegaciones usan red primero y, si fallan, el index.html guardado.
 *  - El modelo y su configuración usan red primero con respaldo en caché para
 *    poder reemplazarlo sin quedar atados a una versión antigua.
 *  - Nunca se guardan imágenes de la cámara ni datos personales.
 *
 * Al publicar cambios importantes, incrementa CACHE_VERSION para limpiar la
 * caché anterior y activar el aviso de actualización de la app.
 */

const CACHE_VERSION = 'afv-v1.0.0-6';
const STATIC_CACHE = `${CACHE_VERSION}-static`;
const MODEL_CACHE = `${CACHE_VERSION}-model`;
const APP_BASE = new URL('./', self.location.href);
const INDEX_URL = new URL('index.html', APP_BASE).href;

const CORE_ASSETS = [
  './',
  './index.html',
  './estilos.css',
  './escripts.js',
  './manifest.json',
  './vendor/tf.min.js',
  './vendor/TFJS-LICENSE.txt',
  './js/app.js',
  './js/camera.js',
  './js/config.js',
  './js/demo-scene.js',
  './js/detector.js',
  './js/frame-analyzer.js',
  './js/overlay.js',
  './js/storage.js',
  './js/tracker.js',
  './js/ui.js',
  './js/utils.js',
  './js/voice.js',
  './assets/fonts/lexend-latin.woff2',
  './assets/fonts/source-sans-3-latin.woff2',
  './assets/icons/favicon-32.png',
  './assets/icons/favicon-48.png',
  './assets/icons/apple-touch-icon.png',
  './assets/icons/icon-192.png',
  './assets/icons/icon-512.png',
  './assets/icons/icon-maskable-512.png',
].map((path) => new URL(path.replace(/^\.\//, ''), APP_BASE).href);

const NAVIGATION_TIMEOUT_MS = 4500;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE)
      .then((cache) => cache.addAll(CORE_ASSETS))
      .then(() => {
        // No se activa solo: la app muestra "Actualizar" cuando ya hay control.
        console.info('[AFV SW] Recursos base guardados.');
      }),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys
          .filter((key) => !key.startsWith(`${CACHE_VERSION}-`))
          .map((key) => caches.delete(key)),
      ))
      .then(() => self.clients.claim())
      .then(() => {
        console.info('[AFV SW] Versión activa:', CACHE_VERSION);
      }),
  );
});

self.addEventListener('message', (event) => {
  if (event.data?.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', (event) => {
  const { request } = event;

  if (request.method !== 'GET') return;

  const url = new URL(request.url);

  // La app es 100% local; no se cachean recursos de terceros.
  if (url.origin !== self.location.origin) return;

  if (request.headers.has('range')) return;

  if (request.mode === 'navigate') {
    event.respondWith(networkFirstNavigation(request));
    return;
  }

  if (url.pathname.includes('/model/')) {
    event.respondWith(networkFirstModel(request));
    return;
  }

  if (isStaticAsset(url.pathname)) {
    event.respondWith(staleWhileRevalidate(request, STATIC_CACHE));
  }
});

async function networkFirstNavigation(request) {
  const cache = await caches.open(STATIC_CACHE);
  const cached = await cache.match(INDEX_URL);

  try {
    const response = await fetchWithTimeout(request, NAVIGATION_TIMEOUT_MS);
    if (response?.ok) {
      await cache.put(INDEX_URL, response.clone());
    }
    return response;
  } catch {
    if (cached) return cached;
    return new Response(
      '<!doctype html><html lang="es-MX"><meta charset="utf-8"><title>Sin conexión</title><body><h1>Sin conexión</h1><p>Abre la app una vez con internet para guardar los recursos.</p></body></html>',
      { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } },
    );
  }
}

async function networkFirstModel(request) {
  const cache = await caches.open(MODEL_CACHE);
  try {
    const response = await fetch(request, { cache: 'no-cache' });
    if (response?.ok) await cache.put(request, response.clone());
    return response;
  } catch {
    const cached = await cache.match(request);
    if (cached) return cached;
    throw new Error('El modelo no está disponible sin conexión. Abre la app con internet al menos una vez.');
  }
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);

  const network = fetch(request)
    .then((response) => {
      if (response?.ok) cache.put(request, response.clone());
      return response;
    })
    .catch(() => null);

  if (cached) return cached;

  const response = await network;
  if (response) return response;

  return new Response('Recurso no disponible sin conexión.', {
    status: 504,
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  });
}

function fetchWithTimeout(request, timeoutMs) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Tiempo de espera agotado.')), timeoutMs);
    fetch(request)
      .then((response) => {
        clearTimeout(timer);
        resolve(response);
      })
      .catch((error) => {
        clearTimeout(timer);
        reject(error);
      });
  });
}

function isStaticAsset(pathname) {
  return /\.(?:css|js|mjs|woff2?|ttf|otf|png|svg|webp|ico|json|txt|md)$/i.test(pathname);
}
