"""待办路由：CRUD + 状态过滤。"""
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.todo import TodoCreate, TodoRead, TodoUpdate
from app.services import todos as todos_service

router = APIRouter(prefix="/api/todos", tags=["todos"])


@router.get("", response_model=list[TodoRead])
def list_todos(
    status: Literal["pending", "done", "all"] = "all",
    db: Session = Depends(get_db),
):
    return todos_service.list_todos(db, status=status)


@router.post("", response_model=TodoRead, status_code=201)
def create_todo(payload: TodoCreate, db: Session = Depends(get_db)):
    return todos_service.create_todo(db, payload)


@router.get("/{todo_id}", response_model=TodoRead)
def get_todo(todo_id: int, db: Session = Depends(get_db)):
    return todos_service.get_todo(db, todo_id)


@router.patch("/{todo_id}", response_model=TodoRead)
def update_todo(todo_id: int, payload: TodoUpdate, db: Session = Depends(get_db)):
    return todos_service.update_todo(db, todo_id, payload)


@router.delete("/{todo_id}", status_code=204)
def delete_todo(todo_id: int, db: Session = Depends(get_db)):
    todos_service.delete_todo(db, todo_id)
