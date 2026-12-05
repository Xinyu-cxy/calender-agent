"""待办业务逻辑。"""
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models import Todo
from app.schemas.todo import TodoCreate, TodoStatus, TodoUpdate


def list_todos(db: Session, *, status: TodoStatus | Literal["all"] = "all") -> list[Todo]:
    """默认按 DDL 升序、无 DDL 的排最后（nulls_last），方便前端直接展示。"""
    stmt = select(Todo)
    if status != "all":
        stmt = stmt.where(Todo.status == status)
    stmt = stmt.order_by(Todo.due_at.asc().nulls_last(), Todo.id)
    return list(db.scalars(stmt))


def get_todo(db: Session, todo_id: int) -> Todo:
    todo = db.get(Todo, todo_id)
    if todo is None:
        raise NotFoundError(f"待办 {todo_id} 不存在")
    return todo


def create_todo(db: Session, payload: TodoCreate) -> Todo:
    todo = Todo(**payload.model_dump())
    db.add(todo)
    db.commit()
    db.refresh(todo)
    return todo


def update_todo(db: Session, todo_id: int, payload: TodoUpdate) -> Todo:
    todo = get_todo(db, todo_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(todo, field, value)
    db.commit()
    db.refresh(todo)
    return todo


def delete_todo(db: Session, todo_id: int) -> None:
    todo = get_todo(db, todo_id)
    db.delete(todo)
    db.commit()
