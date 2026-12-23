"""
Found Items CRUD API endpoints for FindNest (Cloud Firestore backend).
Includes full creation, listing with multi-field search and pagination,
individual retrieval, and owner-restricted updates and deletions.
"""
import logging
import math
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_current_user, get_optional_current_user
from app.core.rate_limit import contact_rate_limiter
from app.db.repositories import found_item_repo, notification_repo
from app.db.session import get_db
from app.models.enums import ItemCategory, ItemStatus
from app.models.found_item import FoundItem
from app.models.user import User
from app.schemas.found_item import (
    FoundItemCreate,
    FoundItemResponse,
    FoundItemUpdate,
    ItemContactResponse,
    PaginatedFoundItemsResponse,
)
from app.schemas.matching import ItemMatchesResponse
from app.services.embedding_service import embedding_service
from app.services.matching_service import matching_service
from app.services.notification_service import notification_service

logger = logging.getLogger(__name__)
router = APIRouter()


def _mask_found_item(item: FoundItem, viewer: Optional[User] = None) -> FoundItemResponse:
    """
    Returns FoundItemResponse, masking private contact_phone and contact_email to None
    unless viewer is authenticated and owns this report.
    """
    is_owner = viewer is not None and item.user_id is not None and viewer.id == item.user_id
    res = FoundItemResponse.model_validate(item)
    if not is_owner:
        res.contact_phone = None
        res.contact_email = None
    return res


@router.post(
    "",
    response_model=FoundItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Found Item Report",
    description="Publishes a new found item listing. Requires authentication.",
)
def create_found_item(
    item_in: FoundItemCreate,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FoundItem:
    contact_name = item_in.contact_name or current_user.full_name or "Community Finder"
    contact_email = item_in.contact_email or current_user.email
    contact_phone = item_in.contact_phone or current_user.phone_number

    new_item = FoundItem(
        id=0,
        title=item_in.title.strip(),
        category=item_in.category,
        description=item_in.description.strip(),
        color=item_in.color.strip() if item_in.color else None,
        brand=item_in.brand.strip() if item_in.brand else None,
        location=item_in.location.strip(),
        storage_location=item_in.storage_location.strip() if item_in.storage_location else None,
        latitude=item_in.latitude,
        longitude=item_in.longitude,
        date_found=item_in.date_found,
        contact_name=contact_name,
        contact_phone=contact_phone,
        contact_email=contact_email,
        image_url=item_in.image_url,
        status=item_in.status,
        is_featured=item_in.is_featured,
        ai_metadata=item_in.ai_metadata,
        user_id=current_user.id,
    )

    embedding_service.generate_item_embedding(new_item)
    new_item = found_item_repo.create(db, new_item)

    try:
        notification_service.process_and_notify_matches_for_found_item(db, new_item)
    except Exception as notif_err:
        logger.error(
            "Failed processing smart match notifications for found item %s: %s",
            new_item.id,
            notif_err,
            exc_info=True,
        )

    return new_item


@router.get(
    "",
    response_model=PaginatedFoundItemsResponse,
    summary="List Found Items",
    description="Public list of found items with search, categorization, and pagination. Private contact details are redacted by default.",
)
def list_found_items(
    db=Depends(get_db),
    optional_user: Optional[User] = Depends(get_optional_current_user),
    search: Optional[str] = Query(None, description="Search across title, description, brand, color, location, storage"),
    category: Optional[ItemCategory] = Query(None, description="Filter by category"),
    location: Optional[str] = Query(None, description="Filter by location substring"),
    status: Optional[ItemStatus] = Query(None, description="Filter by status (e.g. active, claimed)"),
    user_id: Optional[int] = Query(None, description="Filter by owner user ID"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
) -> PaginatedFoundItemsResponse:
    items, total = found_item_repo.list_items(
        db,
        search=search,
        category=category,
        location=location,
        status=status,
        user_id=user_id,
        page=page,
        limit=limit,
    )
    pages = max(1, math.ceil(total / limit)) if total > 0 else 1
    masked_items = [_mask_found_item(i, optional_user) for i in items]

    return PaginatedFoundItemsResponse(
        items=masked_items,
        total=total,
        page=page,
        limit=limit,
        pages=pages,
    )


@router.get(
    "/{item_id}",
    response_model=FoundItemResponse,
    summary="Get Single Found Item",
    description="Retrieves information for a specific found item. Private contact details are redacted for non-owners.",
)
def get_found_item(
    item_id: int,
    db=Depends(get_db),
    optional_user: Optional[User] = Depends(get_optional_current_user),
) -> FoundItemResponse:
    item = found_item_repo.get_by_id(db, item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Found item with ID {item_id} was not found.",
        )
    return _mask_found_item(item, optional_user)


@router.get(
    "/{item_id}/contact",
    response_model=ItemContactResponse,
    summary="Get Authorized Found Item Contact Information",
    description="Authorized endpoint to retrieve finder contact details for returning or claiming an item. Restricted to item owners, verified match counterparties, and platform administrators. Rate-limited to 10 requests per minute.",
)
def get_found_item_contact(
    item_id: int,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ItemContactResponse:
    contact_rate_limiter.check_rate_limit(f"contact_user_{current_user.id}")

    item = found_item_repo.get_by_id(db, item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Found item with ID {item_id} was not found.",
        )

    is_owner = item.user_id is not None and item.user_id == current_user.id
    is_admin = bool(getattr(current_user, "is_superuser", False))
    is_match_counterparty = False

    if not (is_owner or is_admin):
        is_match_counterparty = notification_repo.has_smart_match_for_found(
            db, current_user.id, item.id
        )

    if not (is_owner or is_admin or is_match_counterparty):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Personal contact details are restricted to item owners, verified match counterparties, and platform administrators.",
        )

    return ItemContactResponse(
        item_id=item.id,
        item_title=item.title,
        item_type="found",
        contact_name=item.contact_name,
        contact_phone=item.contact_phone,
        contact_email=item.contact_email,
    )


@router.put(
    "/{item_id}",
    response_model=FoundItemResponse,
    summary="Update Found Item",
    description="Updates a found item report. Requires authentication and ownership.",
)
def update_found_item(
    item_id: int,
    item_in: FoundItemUpdate,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FoundItem:
    item = found_item_repo.get_by_id(db, item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Found item with ID {item_id} was not found.",
        )

    if item.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this item.",
        )

    update_data = item_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(item, field, value)

    embedding_service.generate_item_embedding(item)
    return found_item_repo.save(db, item)


@router.delete(
    "/{item_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete Found Item",
    description="Permanently deletes a found item report. Requires authentication and ownership.",
)
def delete_found_item(
    item_id: int,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    item = found_item_repo.get_by_id(db, item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Found item with ID {item_id} was not found.",
        )

    if item.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to delete this item.",
        )

    notification_repo.nullify_found_item(db, item_id)
    found_item_repo.delete(db, item_id)
    return {"message": "Found item deleted successfully.", "id": item_id}


@router.get(
    "/{item_id}/matches",
    response_model=ItemMatchesResponse,
    summary="Find Smart AI Matches for Found Item",
    description="Analyzes active lost items using the 5-factor hybrid scoring engine and returns explainable matches >= 35% confidence.",
)
def get_found_item_matches(
    item_id: int,
    limit: int = Query(10, ge=1, le=50, description="Maximum number of matches to return"),
    db=Depends(get_db),
) -> ItemMatchesResponse:
    item = found_item_repo.get_by_id(db, item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Found item with ID {item_id} was not found.",
        )

    return matching_service.find_matches_for_found_item(db=db, found_item=item, limit=limit)
