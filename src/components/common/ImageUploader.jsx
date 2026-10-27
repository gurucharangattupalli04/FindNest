import React, { useState, useRef, useEffect, useCallback } from 'react';
import ReactCrop from 'react-image-crop';
import 'react-image-crop/dist/ReactCrop.css';
import {
  X,
  AlertCircle,
  RefreshCw,
  CheckCircle2,
  Sparkles,
  Crop as CropIcon,
  RotateCcw,
  Check,
  Camera,
  Upload,
} from 'lucide-react';
import { captionService } from '../../services/captionService';

const MAX_SIZE_MB = 5;
const MAX_BYTES = MAX_SIZE_MB * 1024 * 1024;
const ALLOWED_MIME = ['image/jpeg', 'image/png', 'image/webp'];

export function ImageUploader({
  onFileSelect,
  onFileSelected,
  onAdditionalPhotosSelected,
  selectedFile: propSelectedFile = null,
  existingImageUrl = null,
  uploading = false,
  error = null,
  className = '',
  onCaptionGenerated = null,
  onAttributesGenerated = null,
  autoGenerateCaption = false,
  onCropChange = null,
  itemTitle = '',
}) {
  // Single image state
  const [file, setFile] = useState(propSelectedFile);
  const [preview, setPreview] = useState(existingImageUrl || null);
  const [isDragOver, setIsDragOver] = useState(false);
  const [validationError, setValidationError] = useState(null);

  // AI Inference & Localization States
  const [detectionLoading, setDetectionLoading] = useState(false);
  const [detectionResult, setDetectionResult] = useState(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisResult, setAnalysisResult] = useState(null);
  const [analysisError, setAnalysisError] = useState(null);

  // Florence-2 Generated Description State
  const [generatedDescription, setGeneratedDescription] = useState('');

  // Cropping States
  const [crop, setCrop] = useState(null);
  const [completedCrop, setCompletedCrop] = useState(null);
  const [isManualCropMode, setIsManualCropMode] = useState(false);
  const [cropApplied, setCropApplied] = useState(false);

  const fileInputRef = useRef(null);
  const imageRef = useRef(null);

  // Sync propSelectedFile
  useEffect(() => {
    if (propSelectedFile !== undefined) {
      setFile(propSelectedFile);
      if (propSelectedFile) {
        const objUrl = URL.createObjectURL(propSelectedFile);
        setPreview(objUrl);
        return () => URL.revokeObjectURL(objUrl);
      }
    }
  }, [propSelectedFile]);

  // Sync existingImageUrl
  useEffect(() => {
    if (!file && existingImageUrl) {
      setPreview(existingImageUrl);
    }
  }, [existingImageUrl, file]);

  const notifyFileChange = (newFile) => {
    if (onFileSelected) onFileSelected(newFile);
    if (onFileSelect) onFileSelect(newFile);
    if (onAdditionalPhotosSelected) {
      onAdditionalPhotosSelected({ photo2: null, photo3: null });
    }
  };

  /**
   * Generates caption and metadata using the fine-tuned vision-language transformer.
   */
  const handleGenerateAI = useCallback(async (customCrop = null, targetFile = null) => {
    const activeFile = targetFile || file;
    const activePreview = preview;

    if (!activeFile && !activePreview) {
      setValidationError('Please upload an image before generating AI description.');
      return;
    }

    setAnalysisLoading(true);
    setAnalysisError(null);

    // Determine crop region to apply
    const activeCrop = customCrop !== null ? customCrop : (cropApplied ? completedCrop || crop : null);
    let cropPayload = null;
    if (activeCrop && activeCrop.width > 2 && activeCrop.height > 2) {
      if (!(activeCrop.x <= 1 && activeCrop.y <= 1 && activeCrop.width >= 98 && activeCrop.height >= 98)) {
        cropPayload = {
          unit: activeCrop.unit || '%',
          x: activeCrop.x,
          y: activeCrop.y,
          width: activeCrop.width,
          height: activeCrop.height,
        };
      }
    }

    try {
      const data = await captionService.generateCaption({
        file: activeFile || undefined,
        imageUrl: !activeFile ? activePreview : undefined,
        title: itemTitle || undefined,
        cropBox: cropPayload || undefined,
      });

      setAnalysisResult(data);
      const descText = data.description || data.caption || '';
      setGeneratedDescription(descText);

      if (onCaptionGenerated) {
        onCaptionGenerated({
          ...data,
          description: descText,
          caption: data.caption,
          suggested_title: data.suggested_title || itemTitle,
          suggested_category: data.item_category || data.suggested_category,
          suggested_color: data.primary_color || data.suggested_color,
          attributes: data,
        });
      }

      if (onAttributesGenerated) {
        onAttributesGenerated(data);
      }
    } catch (err) {
      console.warn('AI Analysis Error:', err.message);
      setAnalysisError(err.message || 'Failed to complete AI item analysis.');
    } finally {
      setAnalysisLoading(false);
    }
  }, [
    file,
    preview,
    cropApplied,
    completedCrop,
    crop,
    itemTitle,
    onCaptionGenerated,
    onAttributesGenerated,
  ]);

  /**
   * Automatic object localization on the uploaded image.
   */
  const handleAutoLocalize = useCallback(async (activeFile, activeUrl) => {
    if (!activeFile && !activeUrl) return;
    setDetectionLoading(true);
    setDetectionResult(null);

    try {
      const result = await captionService.detectObject({
        file: activeFile || undefined,
        imageUrl: activeUrl || undefined,
        title: itemTitle || undefined,
      });

      setDetectionResult(result);

      if (result.success && result.detected && result.crop_box_percent) {
        const proposedCrop = {
          unit: '%',
          x: result.crop_box_percent.x,
          y: result.crop_box_percent.y,
          width: result.crop_box_percent.width,
          height: result.crop_box_percent.height,
        };
        setCrop(proposedCrop);
        setCompletedCrop(proposedCrop);
        setCropApplied(true);
        if (onCropChange) {
          onCropChange(proposedCrop);
        }
      }
    } catch (err) {
      console.warn('Localization check bypassed:', err.message);
    } finally {
      setDetectionLoading(false);
    }
  }, [itemTitle, onCropChange]);

  /**
   * Handle single file selection with immediate validation & optional auto-captioning
   */
  const handleFileChange = (newFile) => {
    setValidationError(null);
    setAnalysisError(null);
    setDetectionResult(null);
    setAnalysisResult(null);
    handleResetCrop();

    if (!newFile) {
      setFile(null);
      setPreview(null);
      notifyFileChange(null);
      return;
    }

    if (!ALLOWED_MIME.includes(newFile.type)) {
      setValidationError('Please select a valid JPG, PNG, or WebP image.');
      return;
    }

    if (newFile.size > MAX_BYTES) {
      setValidationError(`Image size exceeds ${MAX_SIZE_MB}MB limit.`);
      return;
    }

    setFile(newFile);
    const objUrl = URL.createObjectURL(newFile);
    setPreview(objUrl);
    notifyFileChange(newFile);

    // Auto-localize and generate AI description
    if (autoGenerateCaption) {
      handleAutoLocalize(newFile, null);
      handleGenerateAI(null, newFile);
    }
  };

  const removePhoto = () => {
    setFile(null);
    setPreview(null);
    setValidationError(null);
    setAnalysisResult(null);
    setDetectionResult(null);
    setGeneratedDescription('');
    handleResetCrop();
    notifyFileChange(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOver(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOver(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOver(false);

    const droppedFiles = Array.from(e.dataTransfer.files || []);
    if (droppedFiles.length === 0) return;

    handleFileChange(droppedFiles[0]);
  };

  const handleStartManualCrop = () => {
    setIsManualCropMode(true);
    if (!crop || crop.width < 5 || crop.height < 5) {
      const defaultCrop = { unit: '%', x: 15, y: 15, width: 70, height: 70 };
      setCrop(defaultCrop);
      setCompletedCrop(defaultCrop);
    }
  };

  const handleResetCrop = () => {
    setCrop(null);
    setCompletedCrop(null);
    setCropApplied(false);
    setIsManualCropMode(false);
    if (onCropChange) {
      onCropChange(null);
    }
  };

  const handleApplyCrop = () => {
    setCropApplied(true);
    setIsManualCropMode(false);
    const active = completedCrop || crop;
    if (onCropChange && active) {
      onCropChange(active);
    }
  };

  return (
    <div className={`space-y-4 ${className}`}>
      {/* Hidden single file input */}
      <input
        ref={fileInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        onChange={(e) => e.target.files?.[0] && handleFileChange(e.target.files[0])}
        className="hidden"
        disabled={uploading}
      />

      {/* Error Notices */}
      {(validationError || error) && (
        <div className="p-3 bg-aurora-error-bg border border-aurora-error/20 rounded-xl text-xs text-aurora-error flex items-center gap-2 animate-fade-in">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{validationError || error}</span>
        </div>
      )}

      {/* ------------------------------------------------------------- */}
      {/* Single Image Upload Slot (Drag & Drop or Preview) */}
      {/* ------------------------------------------------------------- */}
      <div className="border border-aurora-border rounded-2xl p-3.5 bg-aurora-card shadow-sm space-y-3">
        <div className="flex items-center justify-between text-xs">
          <span className="font-bold text-aurora-text flex items-center gap-1.5">
            <Camera className="w-4 h-4 text-aurora-accent" />
            Item Photo
          </span>
          <span className="text-[10px] font-semibold text-aurora-muted uppercase tracking-wider">
            JPG, PNG, or WebP (max 5MB)
          </span>
        </div>

        {preview ? (
          <div className="relative rounded-xl overflow-hidden bg-black/10 dark:bg-black/50 border border-aurora-border/60 min-h-[220px] max-h-[360px] flex items-center justify-center group">
            <img
              src={preview}
              alt="Item Preview"
              className="max-h-[340px] w-auto max-w-full object-contain rounded"
            />

            {/* Visual crop outline indicator */}
            {cropApplied && crop && !isManualCropMode && (
              <div
                className="absolute border-2 border-aurora-accent rounded pointer-events-none shadow-sm"
                style={{
                  left: `${crop.x}%`,
                  top: `${crop.y}%`,
                  width: `${crop.width}%`,
                  height: `${crop.height}%`,
                }}
              />
            )}

            {/* Overlay buttons: Change and Remove */}
            <div className="absolute top-2.5 right-2.5 flex items-center gap-1.5 opacity-90 group-hover:opacity-100 transition-opacity">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="px-2.5 py-1 bg-black/75 hover:bg-black text-white text-xs font-semibold rounded-lg backdrop-blur transition-colors"
              >
                Change Photo
              </button>
              <button
                type="button"
                onClick={removePhoto}
                className="p-1.5 bg-aurora-error hover:bg-aurora-error/90 text-white rounded-lg transition-colors shadow-sm"
                title="Remove image"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>

            <span className="absolute bottom-2 left-2.5 bg-black/70 text-white text-[10px] px-2 py-0.5 rounded-md backdrop-blur truncate max-w-[240px]">
              {file ? file.name : 'Uploaded Image'}
            </span>
          </div>
        ) : (
          <div
            onClick={() => fileInputRef.current?.click()}
            onDragOver={handleDragOver}
            onDragEnter={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            className={`border-2 border-dashed rounded-xl min-h-[180px] flex flex-col items-center justify-center gap-2 p-6 text-center cursor-pointer transition-all duration-200 ${
              isDragOver
                ? 'border-aurora-accent bg-aurora-accent/15 scale-[1.01] ring-2 ring-aurora-accent/30'
                : 'border-aurora-border hover:border-aurora-accent bg-aurora-card hover:bg-aurora-chip/30'
            }`}
          >
            {isDragOver ? (
              <>
                <Upload className="w-8 h-8 text-aurora-accent animate-bounce" />
                <span className="text-sm font-bold text-aurora-accent">Drop image to upload</span>
                <span className="text-xs text-aurora-muted">Upload an image to generate optional AI description</span>
              </>
            ) : (
              <>
                <div className="w-12 h-12 rounded-full bg-aurora-accent/10 flex items-center justify-center text-aurora-accent mb-1 group-hover:scale-105 transition-transform">
                  <Upload className="w-6 h-6" />
                </div>
                <span className="text-xs sm:text-sm font-bold text-aurora-text">
                  Click to upload or drag & drop item image
                </span>
                <span className="text-[11px] text-aurora-muted">
                  Supports clear photos of electronics, wallets, keys, bags, clothing, or other lost items
                </span>
              </>
            )}
          </div>
        )}
      </div>

      {/* ------------------------------------------------------------- */}
      {/* Interactive Cropper & Object Localization (Single Image) */}
      {/* ------------------------------------------------------------- */}
      {preview && (
        <div className="border border-aurora-border rounded-2xl p-3 bg-aurora-card space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-aurora-text uppercase tracking-wider flex items-center gap-1.5">
              <CropIcon className="w-3.5 h-3.5 text-aurora-accent" />
              Object Localization & Cropping Focus
            </span>
            <div className="flex items-center gap-2">
              {isManualCropMode ? (
                <>
                  <button
                    type="button"
                    onClick={handleResetCrop}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-aurora-chip hover:bg-aurora-border text-xs font-semibold text-aurora-text transition-colors"
                  >
                    <RotateCcw className="w-3 h-3" />
                    Reset
                  </button>
                  <button
                    type="button"
                    onClick={handleApplyCrop}
                    className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-aurora-accent hover:bg-aurora-accent/90 text-white text-xs font-semibold shadow-sm transition-all"
                  >
                    <Check className="w-3.5 h-3.5" />
                    Apply Crop & Update
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    id="select-object-manually-btn"
                    onClick={handleStartManualCrop}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-aurora-chip hover:bg-aurora-border text-xs font-semibold text-aurora-text border border-aurora-border transition-colors cursor-pointer"
                  >
                    <CropIcon className="w-3.5 h-3.5" />
                    <span>Select Object Manually</span>
                  </button>
                  {cropApplied && (
                    <button
                      type="button"
                      id="reset-crop-btn"
                      onClick={handleResetCrop}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-aurora-chip hover:bg-aurora-border text-xs font-semibold text-aurora-muted hover:text-aurora-text transition-colors cursor-pointer"
                    >
                      <RotateCcw className="w-3 h-3" />
                      <span>Use Full Image</span>
                    </button>
                  )}
                </>
              )}
            </div>
          </div>

          {/* Interactive Manual Crop Display */}
          {isManualCropMode && (
            <div className="max-h-[380px] w-full flex items-center justify-center bg-black/20 rounded-xl p-2 overflow-hidden select-none">
              <ReactCrop
                crop={crop || { unit: '%', x: 15, y: 15, width: 70, height: 70 }}
                onChange={(pixelCrop, percentCrop) => setCrop(percentCrop)}
                onComplete={(pixelCrop, percentCrop) => setCompletedCrop(percentCrop)}
                ruleOfThirds
              >
                <img
                  ref={imageRef}
                  src={preview}
                  alt="Crop Target"
                  className="max-h-[350px] w-auto max-w-full object-contain rounded"
                />
              </ReactCrop>
            </div>
          )}

          {/* Localization feedback banner */}
          {detectionLoading ? (
            <div className="p-2.5 bg-aurora-accent/10 border border-aurora-accent/20 rounded-xl text-xs text-aurora-accent flex items-center gap-2 animate-pulse">
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              <span>Scanning image to locate item...</span>
            </div>
          ) : detectionResult ? (
            <div
              className={`p-2.5 rounded-xl text-xs flex items-center justify-between gap-2 ${
                detectionResult.detected
                  ? 'bg-aurora-success-bg/40 border border-aurora-success/30 text-aurora-success'
                  : 'bg-aurora-warning-bg/40 border border-aurora-warning/30 text-aurora-warning'
              }`}
            >
              <div className="flex items-center gap-2">
                {detectionResult.detected ? (
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                ) : (
                  <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                )}
                <span>
                  {detectionResult.detected
                    ? `Item localized: ${detectionResult.label} (${Math.round((detectionResult.confidence || 0) * 100)}% confidence).`
                    : detectionResult.message || 'Item localization uncertain. Use manual crop if needed.'}
                </span>
              </div>
            </div>
          ) : null}
        </div>
      )}

    </div>
  );
}
