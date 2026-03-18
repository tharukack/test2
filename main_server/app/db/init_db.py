from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig

async def init_tables():
    project_root = Path(__file__).resolve().parents[2]
    alembic_ini = project_root / "alembic.ini"
    alembic_cfg = AlembicConfig(str(alembic_ini))
    alembic_cfg.set_main_option("script_location", str(project_root / "alembic"))
    command.upgrade(alembic_cfg, "head")
    print("✅ DB migrations applied")
