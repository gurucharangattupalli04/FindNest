/**
 * Global API Configuration for FindNest.
 * Adapts seamlessly between local development (Vite proxy)
 * and production deployment (Render/Railway/Custom Domain).
 */

export function getApiBaseUrl() {
  // 1. Build-time environment variable (e.g. from Vercel)
  const envBase = (
    (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_BASE_URL) ||
    (typeof process !== 'undefined' && process.env && process.env.VITE_API_BASE_URL) ||
    ''
  ).trim();

  // 2. Runtime override via URL query param (?api_url=https://...) or localStorage
  let runtimeOverride = '';
  if (typeof window !== 'undefined') {
    try {
      const params = new URLSearchParams(window.location.search);
      const queryOverride = params.get('api_url') || params.get('backend_url');
      if (queryOverride) {
        runtimeOverride = queryOverride.trim();
        window.localStorage?.setItem('FINDNEST_API_URL', runtimeOverride);
      } else {
        runtimeOverride = window.localStorage?.getItem('FINDNEST_API_URL') || '';
      }
    } catch {
      // Ignore if localStorage/window is restricted
    }
  }

  const selected = (runtimeOverride || envBase || '').trim();
  return selected.replace(/\/+$/, '').replace(/\/api\/v1\/?$/, '');
}

export const API_BASE_URL = getApiBaseUrl();

/**
 * Returns full URL for an API endpoint path (e.g. '/api/v1/auth/register')
 */
export function getFullApiUrl(path) {
  const base = getApiBaseUrl();
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  return base ? `${base}${cleanPath}` : cleanPath;
}

/**
 * Normalizes an image URL: prepends backend origin if it's a relative /static/ path
 */
export function getImageUrl(imageUrl) {
  if (!imageUrl) return '';
  if (
    imageUrl.startsWith('http://') || 
    imageUrl.startsWith('https://') || 
    imageUrl.startsWith('blob:') || 
    imageUrl.startsWith('data:')
  ) {
    return imageUrl;
  }
  const base = getApiBaseUrl();
  const cleanPath = imageUrl.startsWith('/') ? imageUrl : `/${imageUrl}`;
  return base ? `${base}${cleanPath}` : cleanPath;
}

