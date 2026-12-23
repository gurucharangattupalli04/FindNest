"""
Notifications API Endpoints for FindNest (Cloud Firestore backend).
Provides authenticated endpoints for listing, counting unread,
and marking notifications as read with strict user isolation.
"""
import math
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_current_user
from app.db.repositories import notification_repo
from app.db.session import get_db
from app.models.user import User
from app.schemas.notification import (
    NotificationResponse,
    PaginatedNotificationsResponse,
    UnreadCountResponse,
    MarkAllReadResponse,
)

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedNotificationsResponse,
    summary="List User Notifications",
    description="Fetch paginated list of notifications for the currently authenticated user.",
)
def list_notifications(
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
    unread_only: bool = Query(False, description="Filter to only unread notifications"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
) -> PaginatedNotificationsResponse:
    items, total, unread_count = notification_repo.list_for_user(
        db,
        current_user.id,
        unread_only=unread_only,
        page=page,
        limit=limit,
    )
    pages = math.ceil(total / limit) if total > 0 else 1

    return PaginatedNotificationsResponse(
        items=items,
        total=total,
        unread_count=unread_count,
        page=page,
        limit=limit,
        pages=pages,
    )


@router.get(
    "/unread-count",
    response_model=UnreadCountResponse,
    summary="Get Unread Notifications Count",
    description="Lightweight endpoint to fetch the number of unread notifications for the current user.",
)
def get_unread_count(
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UnreadCountResponse:
    count = notification_repo.count_unread(db, current_user.id)
    return UnreadCountResponse(unread_count=count)


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    summary="Mark Notification as Read",
    description="Mark an individual notification as read. Enforces strict user isolation.",
)
def mark_notification_as_read(
    notification_id: int,
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> NotificationResponse:
    notification = notification_repo.get_by_id(
        db, notification_id, user_id=current_user.id, hydrate=True
    )

    if not notification:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found",
        )

    if not notification.is_read:
        notification.is_read = True
        notification_repo.save(db, notification)

    return notification


@router.post(
    "/mark-all-read",
    response_model=MarkAllReadResponse,
    summary="Mark All Notifications as Read",
    description="Marks all unread notifications for the current user as read.",
)
def mark_all_notifications_as_read(
    db=Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MarkAllReadResponse:
    marked_count = notification_repo.mark_all_read(db, current_user.id)

    return MarkAllReadResponse(
        marked_count=marked_count,
        message=f"Successfully marked {marked_count} notification(s) as read",
    )
