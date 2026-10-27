/**
 * FindNest AI Captioning & Object Localization Service
 * Interacts with backend /api/v1/caption/ endpoints to leverage
 * object localization (Faster R-CNN) and fine-tuned Florence-2 transformer description.
 */

import { getFullApiUrl } from './apiConfig';

export const captionService = {
  /**
   * Attempts automatic object localization using Faster R-CNN and optional item title hint.
   * @param {Object} params
   * @param {File} [params.file] - The uploaded image file
   * @param {string} [params.imageUrl] - An existing image URL or relative path
   * @param {string} [params.title] - Item title to guide object selection
   * @param {number} [params.confidenceThreshold] - Min detection confidence (0.1 - 0.95)
   * @param {number} [params.paddingRatio] - Context padding ratio (0.0 - 0.35)
   * @param {string} [params.token] - Optional JWT token
   * @returns {Promise<{
   *   success: boolean,
   *   detected: boolean,
   *   label?: string,
   *   confidence?: number,
   *   crop_box?: { unit: string, x: number, y: number, width: number, height: number },
   *   crop_box_percent?: { unit: string, x: number, y: number, width: number, height: number },
   *   message: string,
   *   candidates: Array<any>
   * }>}
   */
  async detectObject({ file, imageUrl, title, confidenceThreshold, paddingRatio, token } = {}) {
    if (!file && !imageUrl) {
      throw new Error('Please select an image file or provide an image URL to detect objects.');
    }

    const formData = new FormData();
    if (file) {
      formData.append('file', file);
    }
    if (imageUrl) {
      formData.append('image_url', imageUrl);
    }
    if (title && title.trim()) {
      formData.append('title', title.trim());
    }
    if (confidenceThreshold !== undefined && confidenceThreshold !== null) {
      formData.append('confidence_threshold', String(confidenceThreshold));
    }
    if (paddingRatio !== undefined && paddingRatio !== null) {
      formData.append('padding_ratio', String(paddingRatio));
    }

    const headers = {};
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    const response = await fetch(getFullApiUrl('/api/v1/caption/detect'), {
      method: 'POST',
      headers,
      body: formData,
    });

    const data = await response.json().catch(() => null);

    if (!response.ok) {
      const errorMsg = data?.detail || 'Failed to detect objects in image.';
      throw new Error(errorMsg);
    }

    return data;
  },

  /**
   * Generates a smart caption and metadata suggestions from an image File or image URL,
   * with optional crop coordinates to focus inference on the target item.
   * @param {Object} params
   * @param {File} [params.file] - The uploaded image file
   * @param {string} [params.imageUrl] - An existing image URL or relative path
   * @param {string} [params.title] - Item title to guide description
   * @param {string} [params.prompt] - Optional conditioning text prompt
   * @param {Object} [params.cropBox] - Optional crop region { x, y, width, height, unit }
   * @param {boolean} [params.autoLocalize] - Whether backend should auto-detect & crop
   * @param {string} [params.token] - Optional JWT token
   * @returns {Promise<{
   *   success: boolean,
   *   caption: string,
   *   description: string,
   *   suggested_title?: string,
   *   suggested_category?: string,
   *   suggested_color?: string,
   *   model_name: string,
   *   device: string,
   *   crop_applied?: boolean,
   *   crop_box?: any,
   *   detected_label?: string
   * }>}
   */
  async generateCaption({
    file,
    fileBrand,
    fileDamage,
    imageUrl,
    imageUrlBrand,
    imageUrlDamage,
    title,
    prompt,
    cropBox,
    autoLocalize,
    token,
  } = {}) {
    if (!file && !imageUrl) {
      throw new Error('Please select Photo 1 (Full item) or provide an image URL to generate an AI description.');
    }

    const formData = new FormData();
    if (file) {
      formData.append('file', file);
    }
    if (fileBrand) {
      formData.append('file_brand', fileBrand);
    }
    if (fileDamage) {
      formData.append('file_damage', fileDamage);
    }
    if (imageUrl) {
      formData.append('image_url', imageUrl);
    }
    if (imageUrlBrand) {
      formData.append('image_url_brand', imageUrlBrand);
    }
    if (imageUrlDamage) {
      formData.append('image_url_damage', imageUrlDamage);
    }
    if (title && title.trim()) {
      formData.append('title', title.trim());
    }
    if (prompt && prompt.trim()) {
      formData.append('prompt', prompt.trim());
    }
    if (cropBox && cropBox.width > 0 && cropBox.height > 0) {
      formData.append('crop_x', String(cropBox.x));
      formData.append('crop_y', String(cropBox.y));
      formData.append('crop_width', String(cropBox.width));
      formData.append('crop_height', String(cropBox.height));
      formData.append('crop_unit', cropBox.unit || 'percent');
    }
    if (autoLocalize) {
      formData.append('auto_localize', 'true');
    }

    const headers = {};
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    const response = await fetch(getFullApiUrl('/api/v1/caption/generate'), {
      method: 'POST',
      headers,
      body: formData,
    });

    const data = await response.json().catch(() => null);

    if (!response.ok) {
      const errorMsg = data?.detail || 'Failed to generate image caption using vision-language transformer.';
      throw new Error(errorMsg);
    }

    return data;
  },


  /**
   * Checks the status and availability of the local Florence-2 and detection models.
   * @returns {Promise<{ available: boolean, is_loaded: boolean, detector_loaded: boolean, model_path?: string, device: string, error?: string }>}
   */
  async getModelStatus() {
    try {
      const response = await fetch(getFullApiUrl('/api/v1/caption/status'));
      if (!response.ok) {
        return { available: false, is_loaded: false, detector_loaded: false, device: 'cpu' };
      }
      return await response.json();
    } catch {
      return { available: false, is_loaded: false, detector_loaded: false, device: 'cpu' };
    }
  },
};
