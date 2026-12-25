"""Run a loopback-only synthetic server with a fresh migrated SQLite database."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from alembic import command
from alembic.config import Config

def main():
    with TemporaryDirectory(prefix="tutle-e2e-") as directory:
        path = Path(directory) / "synthetic.sqlite"
        os.environ["TUTLE_RESEARCH_KIND"] = "test"
        os.environ["DATABASE_URL"] = f"sqlite:///{path}"
        from app.db import engine
        if engine.url.database != str(path):
            raise RuntimeError("Synthetic server requires its own temporary database")
        command.upgrade(Config("alembic.ini"), "head")
        from app import main as app_main, planning_store
        from tests.planning_fixture import NOW, Synthetic, market_dependency, seed

        provider = Synthetic()
        provider.chart = True
        planning_store.now_utc = lambda: NOW
        with planning_store.write(app_main.engine, planning_store.now_utc) as (db, _):
            seed(db)
        dependency = market_dependency(app_main.engine, provider, lambda: NOW)
        app_main.app.dependency_overrides[app_main.market_service] = dependency
        app_main.app.dependency_overrides[app_main.lifecycle_market_service] = dependency

        # The real application never installs synthetic reference metadata.
        from app import account_scope
        create_paper = account_scope.create_paper
        def synthetic_paper(default, label, initial_cash="60000"):
            account = create_paper(default, label, initial_cash)
            selected = account_scope.resolve(default, account["id"])
            with planning_store.write(selected, planning_store.now_utc) as (db, _):
                seed(db)
            return account
        account_scope.create_paper = synthetic_paper
        @app_main.app.post("/api/test-only/analyzer")
        def add_research_rows():
            from datetime import datetime, timedelta, timezone
            from sqlalchemy.orm import Session
            from app.lifecycle_db import TradeRecord
            from tests.test_research import trade
            from random import Random
            rng = Random(42)
            with Session(engine) as db:
                for i in range(100):
                    r = rng.choice([-3,-1,-1,-1,-.5,0,.5,1,2,3,4,6])
                    entry = datetime(2025,1,1,tzinfo=timezone.utc)+timedelta(days=3*i)
                    row = trade(1000+i, 100*r, "100", buy_amount="1000", sell_amount=str(1010+100*r),
                                total_fees="10", corporate_cash="0", add_count=0,
                                opened_at=entry.isoformat(),closed_at=(entry+timedelta(days=2)).isoformat())
                    db.merge(TradeRecord(id=row["id"],symbol=row["symbol"],status="CLOSED",data=row))
                db.commit()
            return {"ok": True}

        uvicorn.run(app_main.app, host="127.0.0.1", port=8766, access_log=False)


if __name__ == "__main__":
    main()
