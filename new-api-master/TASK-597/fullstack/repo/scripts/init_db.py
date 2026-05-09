import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app
from app.services.seed_service import seed_base_data
from flask_migrate import upgrade


def main():
    app = create_app()
    with app.app_context():
        upgrade()
        seed_base_data()
        print("Database initialized.")


if __name__ == "__main__":
    main()
