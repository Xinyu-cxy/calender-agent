"""分类业务逻辑。"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models import Category
from app.schemas.category import CategoryCreate, CategoryUpdate


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.id)))


def get_category(db: Session, category_id: int) -> Category:
    category = db.get(Category, category_id)
    if category is None:
        raise NotFoundError(f"分类 {category_id} 不存在")
    return category


def create_category(db: Session, payload: CategoryCreate) -> Category:
    exists = db.scalar(select(Category.id).where(Category.name == payload.name))
    if exists is not None:
        raise ConflictError(f"分类「{payload.name}」已存在")
    category = Category(**payload.model_dump())
    db.add(category)
    db.commit()
    db.refresh(category)
    return category


def update_category(db: Session, category_id: int, payload: CategoryUpdate) -> Category:
    category = get_category(db, category_id)
    changes = payload.model_dump(exclude_unset=True)

    new_name = changes.get("name")
    if new_name is not None and new_name != category.name:
        exists = db.scalar(
            select(Category.id).where(Category.name == new_name, Category.id != category_id)
        )
        if exists is not None:
            raise ConflictError(f"分类「{new_name}」已存在")

    for field, value in changes.items():
        setattr(category, field, value)
    db.commit()
    db.refresh(category)
    return category


def delete_category(db: Session, category_id: int) -> None:
    """删除分类。关联日程/待办的外键 ondelete=SET NULL 会自动把它们的
    category_id 置空（依赖 SQLite PRAGMA foreign_keys=ON，见 db/session.py）。"""
    category = get_category(db, category_id)
    db.delete(category)
    db.commit()
