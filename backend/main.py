"""Demo app backend: a tiny expense tracker.

This file is the backend developer's (and later the backend agent's) code.
FastAPI turns it into the OpenAPI contract the hub keeps.
"""
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Expense Tracker API", version="1.0.0")


class ExpenseCreate(BaseModel):
    title: str
    amount: float


class Expense(ExpenseCreate):
    id: int


_expenses: list[Expense] = [
    Expense(id=1, title="Groceries", amount=1250.0),
    Expense(id=2, title="Metro card recharge", amount=500.0),
    Expense(id=3, title="Coffee with Ishan", amount=320.0),
    Expense(id=4, title="Electricity bill", amount=1840.0),
    Expense(id=5, title="Train to Pune", amount=410.0),
    Expense(id=6, title="Movie tickets", amount=600.0),
    Expense(id=7, title="Phone recharge", amount=299.0),
    Expense(id=8, title="Dinner out", amount=1150.0),
]


@app.get("/expenses", response_model=list[Expense], operation_id="listExpenses")
def list_expenses() -> list[Expense]:
    return _expenses


@app.post("/expenses", response_model=Expense, status_code=201, operation_id="createExpense")
def create_expense(body: ExpenseCreate) -> Expense:
    expense = Expense(id=max((e.id for e in _expenses), default=0) + 1, **body.model_dump())
    _expenses.append(expense)
    return expense
