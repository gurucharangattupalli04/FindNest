import React, { useState, useEffect } from 'react';
import { PlusCircle, MapPin, User, Phone, Building, AlertCircle, LogIn } from 'lucide-react';
import { Modal } from '../../components/common/Modal';
import { Button } from '../../components/common/Button';
import { Input } from '../../components/common/Input';
import { ImageUploader } from '../../components/common/ImageUploader';
import { ItemDescriptionField } from '../../components/common/ItemDescriptionField';
import { uploadService } from '../../services/uploadService';
import { useAuth } from '../../context/AuthContext';
import { CATEGORIES } from '../../services/mockItems';

export function ReportFoundModal({ isOpen, onClose, onSubmit, editingItem = null, onNavigateAuth }) {
  const { user, token, isAuthenticated } = useAuth();

  const [formData, setFormData] = useState({
    title: '',
    category: 'wallets',
    description: '',
    color: '',
    brand: '',
    location: '',
    storageLocation: '',
    date: new Date().toISOString().split('T')[0],
    contactName: '',
    contactPhone: '',
    contactEmail: '',
    imageUrl: '',
  });

  const [imageFile, setImageFile] = useState(null);
  const [additionalPhotos, setAdditionalPhotos] = useState({ photo2: null, photo3: null });
  const [aiAttributes, setAiAttributes] = useState(null);
  const [uploadingImage, setUploadingImage] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState('');
  const [aiCaptionInfo, setAiCaptionInfo] = useState(null);
  const [cropBox, setCropBox] = useState(null);

  const handleCaptionGenerated = (captionData) => {
    if (!captionData) return;
    setAiCaptionInfo(captionData);
    if (captionData.attributes) {
      setAiAttributes(captionData.attributes);
    }
    setFormData((prev) => ({
      ...prev,
      description: captionData.description || captionData.caption || prev.description,
      title: (!prev.title || prev.title.trim() === '') && captionData.suggested_title
        ? captionData.suggested_title
        : prev.title,
      color: (!prev.color || prev.color.trim() === '') && (captionData.suggested_color || captionData.primary_color)
        ? (captionData.suggested_color || captionData.primary_color)
        : prev.color,
      category: (!prev.category || prev.category === 'wallets') && captionData.suggested_category && captionData.suggested_category !== 'other'
        ? captionData.suggested_category
        : prev.category,
    }));
  };

  useEffect(() => {
    setImageFile(null);
    if (editingItem && editingItem.type === 'FOUND') {
      const dateVal = editingItem.date
        ? new Date(editingItem.date).toISOString().split('T')[0]
        : new Date().toISOString().split('T')[0];

      setFormData({
        title: editingItem.title || '',
        category: editingItem.category || 'wallets',
        description: editingItem.description || '',
        color: editingItem.color || '',
        brand: editingItem.brand || '',
        location: editingItem.location || '',
        storageLocation: editingItem.storage_location || editingItem.storageLocation || '',
        date: dateVal,
        contactName: editingItem.contactName || editingItem.contact_name || user?.full_name || '',
        contactPhone: editingItem.contactPhone || editingItem.contact_phone || user?.phone_number || '',
        contactEmail: editingItem.contactEmail || editingItem.contact_email || user?.email || '',
        imageUrl: editingItem.image_url || '',
      });
    } else {
      setFormData({
        title: '',
        category: 'wallets',
        description: '',
        color: '',
        brand: '',
        location: '',
        storageLocation: '',
        date: new Date().toISOString().split('T')[0],
        contactName: user?.full_name || '',
        contactPhone: user?.phone_number || '',
        contactEmail: user?.email || '',
        imageUrl: '',
      });
    }
    setFormError('');
  }, [editingItem, isOpen, user]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError('');

    if (!formData.title.trim()) {
      setFormError('Please provide an item title.');
      return;
    }
    if (!formData.location.trim()) {
      setFormError('Please specify where the item was found.');
      return;
    }
    if (!formData.description.trim()) {
      setFormError('Please provide a brief description.');
      return;
    }

    // Upload primary and additional images if chosen
    let finalImageUrl = formData.imageUrl.trim() || null;
    let brandImageUrl = null;
    let damageImageUrl = null;

    if (imageFile || additionalPhotos.photo2 || additionalPhotos.photo3) {
      setUploadingImage(true);
      try {
        if (imageFile) {
          const uploadResult = await uploadService.uploadImage(imageFile, token);
          finalImageUrl = uploadResult.image_url;
        }
        if (additionalPhotos.photo2) {
          const p2Res = await uploadService.uploadImage(additionalPhotos.photo2, token);
          brandImageUrl = p2Res.image_url;
        }
        if (additionalPhotos.photo3) {
          const p3Res = await uploadService.uploadImage(additionalPhotos.photo3, token);
          damageImageUrl = p3Res.image_url;
        }
      } catch (err) {
        setFormError(`Image upload failed: ${err.message}`);
        setUploadingImage(false);
        return;
      } finally {
        setUploadingImage(false);
      }
    } else if (formData.imageUrl === '') {
      finalImageUrl = null;
    }

    const additionalImages = [brandImageUrl, damageImageUrl].filter(Boolean);
    const aiMetadata = aiAttributes ? {
      ...aiAttributes,
      additional_images: additionalImages,
      photos_analyzed: (finalImageUrl ? 1 : 0) + additionalImages.length || 1,
    } : null;

    const payload = {
      title: formData.title.trim(),
      category: formData.category,
      description: formData.description.trim(),
      color: formData.color.trim() || undefined,
      brand: formData.brand.trim() || undefined,
      location: formData.location.trim(),
      storage_location: formData.storageLocation.trim() || undefined,
      date_found: new Date(formData.date).toISOString(),
      contact_name: formData.contactName.trim() || user?.full_name || 'Community Finder',
      contact_phone: formData.contactPhone.trim() || undefined,
      contact_email: formData.contactEmail.trim() || user?.email || undefined,
      image_url: finalImageUrl,
      status: 'active',
      is_featured: false,
      ai_metadata: aiMetadata || undefined,
    };

    setSubmitting(true);
    try {
      await onSubmit(payload, token);
      onClose();
    } catch (err) {
      setFormError(err.message || 'Submission failed. Please verify your inputs.');
    } finally {
      setSubmitting(false);
    }
  };

  const isEditing = Boolean(editingItem);

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={isEditing ? "Edit Found Item Report" : "Report a Found Item"}
      maxWidth="max-w-xl"
    >
      {!isAuthenticated ? (
        <div className="text-center py-6 space-y-4">
          <div className="w-12 h-12 rounded-2xl bg-aurora-success-bg border border-aurora-success/30 text-aurora-success flex items-center justify-center mx-auto">
            <PlusCircle className="w-6 h-6" />
          </div>
          <h3 className="text-lg font-bold text-aurora-text">Sign In Required</h3>
          <p className="text-xs text-aurora-muted max-w-sm mx-auto">
            Thank you for finding an item! Please sign in to publish this listing and safely manage inquiries.
          </p>
          <div className="pt-2 flex justify-center gap-3">
            <Button variant="outline" size="sm" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="found"
              size="sm"
              icon={LogIn}
              onClick={() => {
                onClose();
                if (onNavigateAuth) onNavigateAuth('login');
              }}
            >
              Sign In to Report
            </Button>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Informational banner */}
          <div className="p-3.5 bg-aurora-success-bg border border-aurora-success/20 rounded-2xl flex items-start gap-3 text-xs text-aurora-success">
            <PlusCircle className="w-5 h-5 text-aurora-success shrink-0 mt-0.5" />
            <p>
              {isEditing
                ? "Update details about this found item. Changes will immediately sync to PostgreSQL."
                : "Thank you for reporting a found item! Providing details and a photo dramatically increases reunion rates."}
            </p>
          </div>

          {/* Error notice */}
          {formError && (
            <div className="p-3 rounded-xl bg-aurora-error-bg border border-aurora-error/30 text-aurora-error text-xs flex items-center gap-2">
              <AlertCircle className="w-4 h-4 text-aurora-error shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          <Input
            id="found-item-title"
            label="Item Title / Name"
            placeholder="e.g. Black Leather Bifold Wallet"
            value={formData.title}
            onChange={(e) => {
              setFormData({ ...formData, title: e.target.value });
              setFormError('');
            }}
            required
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-semibold text-aurora-text tracking-wide uppercase block mb-1.5">
                Category <span className="text-aurora-success">*</span>
              </label>
              <select
                value={formData.category}
                onChange={(e) => setFormData({ ...formData, category: e.target.value })}
                className="w-full bg-aurora-card border border-aurora-border rounded-2xl px-3.5 py-2.5 text-sm text-aurora-text focus:outline-none focus:border-aurora-accent focus:ring-2 focus:ring-aurora-accent/20 cursor-pointer"
              >
                {CATEGORIES.filter((c) => c.id !== 'all').map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))}
              </select>
            </div>

            <Input
              id="found-item-date"
              label="Date Found"
              type="date"
              value={formData.date}
              onChange={(e) => setFormData({ ...formData, date: e.target.value })}
              required
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input
              id="found-item-brand"
              label="Brand / Make (Optional)"
              placeholder="e.g. Bellroy, Apple, Samsung"
              value={formData.brand}
              onChange={(e) => setFormData({ ...formData, brand: e.target.value })}
            />

            <Input
              id="found-item-color"
              label="Color (Optional)"
              placeholder="e.g. Black, Navy, Brown"
              value={formData.color}
              onChange={(e) => setFormData({ ...formData, color: e.target.value })}
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input
              id="found-item-location"
              label="Where was it found?"
              placeholder="e.g. Central Metro Station, Exit 4"
              icon={MapPin}
              value={formData.location}
              onChange={(e) => {
                setFormData({ ...formData, location: e.target.value });
                setFormError('');
              }}
              required
            />

            <Input
              id="found-item-storage"
              label="Current Safekeeping / Holding Location"
              placeholder="e.g. Central Station Security Office, Locker 12"
              icon={Building}
              value={formData.storageLocation}
              onChange={(e) => setFormData({ ...formData, storageLocation: e.target.value })}
              helperText="Where the owner can collect the item"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input
              id="found-item-contact"
              label="Finder Name / Contact Person"
              placeholder="e.g. Security Officer Ramirez"
              icon={User}
              value={formData.contactName}
              onChange={(e) => setFormData({ ...formData, contactName: e.target.value })}
              required
            />

            <Input
              id="found-item-phone"
              label="Contact Phone (Optional)"
              placeholder="e.g. +1-555-0144"
              icon={Phone}
              value={formData.contactPhone}
              onChange={(e) => setFormData({ ...formData, contactPhone: e.target.value })}
            />
          </div>

          <ImageUploader
            onFileSelect={(file) => {
              setImageFile(file);
              if (!file) {
                setFormData((prev) => ({ ...prev, imageUrl: '' }));
              }
            }}
            existingImageUrl={formData.imageUrl || null}
            itemTitle={formData.title}
            uploading={uploadingImage}
            onAdditionalPhotosSelected={(photos) => setAdditionalPhotos(photos)}
            onAttributesGenerated={(attrs) => setAiAttributes(attrs)}
            onCropChange={(crop) => setCropBox(crop)}
            autoGenerateCaption={false}
          />

          <ItemDescriptionField
            id="found-modal-description"
            label="Description / Instructions to Claim"
            value={formData.description}
            onChange={(val) => {
              setFormData((prev) => ({ ...prev, description: val }));
              setFormError('');
            }}
            imageFile={imageFile}
            imageUrl={formData.imageUrl}
            cropBox={cropBox}
            itemTitle={formData.title}
            onMetadataGenerated={handleCaptionGenerated}
            required
            rows={3}
            placeholder="Discovered near the ticket machines. Contains a metro transit pass. Owner must verify student ID..."
          />

          <div className="flex items-center justify-end gap-3 pt-4 border-t border-aurora-border">
            <Button variant="outline" onClick={onClose} disabled={submitting || uploadingImage}>
              Cancel
            </Button>
            <Button type="submit" variant="found" disabled={submitting || uploadingImage}>
              {uploadingImage ? 'Uploading Image...' : submitting ? 'Saving Report...' : isEditing ? 'Update Found Report' : 'Publish Found Report'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  );
}
