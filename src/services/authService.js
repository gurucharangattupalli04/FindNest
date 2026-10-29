/**
 * Authentication API client for FindNest.
 * Connects to FastAPI backend authentication endpoints.
 */

import { getFullApiUrl } from './apiConfig';

function getAuthApiBase() {
  return getFullApiUrl('/api/v1/auth');
}

function parseResponseData(text) {
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function formatErrorMessage(data, text, status, defaultMsg) {
  // If response is HTML (e.g. Vercel 405 rewrite or cloud host 404/502 HTML error page)
  if (status === 405 || (text && (text.includes('<!doctype') || text.includes('<html')))) {
    return 'Backend server is not connected. The website requires the Render/FastAPI backend to be deployed and running.';
  }
  if (status === 502 || status === 503 || status === 504) {
    return 'Backend server is waking up from sleep on Render. Please wait 30 seconds and try again.';
  }
  if (!data) return defaultMsg;
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map((err) => err.msg || `${err.loc?.join('.')} is invalid`).join(', ');
  }
  return defaultMsg;
}

export const authService = {
  /**
   * Register a new user
   * @param {Object} userData - { email, full_name, password, phone_number }
   */
  async register(userData) {
    const endpoint = `${getAuthApiBase()}/register`;
    let response;
    try {
      response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(userData),
      });
    } catch (networkErr) {
      throw new Error(
        'Unable to reach backend server. Please verify your internet connection or check if the Render backend service is awake.'
      );
    }

    const text = await response.text().catch(() => '');
    const data = parseResponseData(text);

    if (!response.ok) {
      throw new Error(
        formatErrorMessage(data, text, response.status, 'Registration failed. Please check your information.')
      );
    }

    return data;
  },

  /**
   * Log in user and receive JWT access token
   * @param {Object} credentials - { email, password }
   */
  async login(credentials) {
    const endpoint = `${getAuthApiBase()}/login`;
    let response;
    try {
      response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(credentials),
      });
    } catch (networkErr) {
      throw new Error(
        'Unable to reach backend server. Please verify your internet connection or check if the Render backend service is awake.'
      );
    }

    const text = await response.text().catch(() => '');
    const data = parseResponseData(text);

    if (!response.ok) {
      throw new Error(
        formatErrorMessage(data, text, response.status, 'Invalid email or password.')
      );
    }

    return data;
  },

  /**
   * Retrieve current authenticated user profile
   * @param {string} token - JWT bearer token
   */
  async getMe(token) {
    const endpoint = `${getAuthApiBase()}/me`;
    let response;
    try {
      response = await fetch(endpoint, {
        method: 'GET',
        headers: {
          'Authorization': `Bearer ${token}`,
        },
      });
    } catch (networkErr) {
      throw new Error('Unable to reach backend server.');
    }

    const text = await response.text().catch(() => '');
    const data = parseResponseData(text);

    if (!response.ok) {
      throw new Error(
        formatErrorMessage(data, text, response.status, 'Session expired. Please log in again.')
      );
    }

    return data;
  },
};

