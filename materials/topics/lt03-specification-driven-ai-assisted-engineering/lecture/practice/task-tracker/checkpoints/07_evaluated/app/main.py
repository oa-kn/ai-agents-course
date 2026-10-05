"""HTTP-ендпоінти трекера задач."""

from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Response

from .clock import get_today
from .models import ParsedTask, ParseRequest, Task, TaskCreate
from .parser import TaskParser, get_parser
from .service import parse_task
from .storage import TaskStore, get_store

app = FastAPI(title="Трекер задач")


@app.get("/tasks", response_model=list[Task])
def list_tasks(store: TaskStore = Depends(get_store)) -> list[Task]:
    return store.list()


@app.post("/tasks", response_model=Task, status_code=201)
def create_task(data: TaskCreate, store: TaskStore = Depends(get_store)) -> Task:
    return store.add(data)


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int, store: TaskStore = Depends(get_store)) -> Response:
    if not store.delete(task_id):
        raise HTTPException(status_code=404, detail="Задачу не знайдено")
    return Response(status_code=204)


@app.post("/tasks/parse", response_model=ParsedTask, status_code=201)
def parse_and_create_task(
    request: ParseRequest,
    store: TaskStore = Depends(get_store),
    parser: TaskParser = Depends(get_parser),
    today: date = Depends(get_today),
) -> ParsedTask:
    outcome = parse_task(request.text, parser, today)
    task = store.add(outcome.task)
    return ParsedTask(
        **task.model_dump(),
        parsed=outcome.parsed,
        path=outcome.path,
        reason=outcome.reason,
        needs_review=not outcome.parsed,
    )
