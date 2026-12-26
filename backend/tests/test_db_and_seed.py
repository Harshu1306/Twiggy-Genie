from datetime import timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.db import build_engine
from app.models import (
    Cart,
    CartItem,
    Dish,
    OrderConfirmation,
    Restaurant,
    User,
    utcnow,
)
from scripts.seed import seed_database

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic(db_url: str, action: str = "upgrade", target: str = "head") -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    if action == "upgrade":
        command.upgrade(cfg, target)
    elif action == "downgrade":
        command.downgrade(cfg, target)


def test_alembic_upgrade_downgrade_and_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    _run_alembic(db_url, "upgrade", "head")
    engine = build_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    expected = {
        "users",
        "api_tokens",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "order_confirmations",
        "orders",
        "order_items",
        "chat_sessions",
        "chat_messages",
        "alembic_version",
    }
    assert expected.issubset(tables)

    # Verify clean downgrade and re-upgrade
    _run_alembic(db_url, "downgrade", "base")
    _run_alembic(db_url, "upgrade", "head")
    engine.dispose()


def test_seed_loads_exact_dataset_and_is_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "seed_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _run_alembic(db_url, "upgrade", "head")

    engine = build_engine(db_url)
    with Session(engine) as session:
        r_count, d_count = seed_database(session)
        assert (r_count, d_count) == (120, 3000)

        # Idempotency check: second run must succeed with identical row counts
        r_count2, d_count2 = seed_database(session)
        assert (r_count2, d_count2) == (120, 3000)

        assert session.scalar(select(func.count(Restaurant.id))) == 120
        assert session.scalar(select(func.count(Dish.id))) == 3000
        assert session.scalar(select(func.count(Restaurant.id)).where(~Restaurant.is_open)) == 9

        # Exact IDs preserved
        r001 = session.get(Restaurant, "R001")
        assert r001 is not None
        assert r001.city == "Bengaluru"
        assert r001.is_open is True

        d0001 = session.get(Dish, "D0001")
        assert d0001 is not None
        assert d0001.restaurant_id == "R001"
        assert d0001.veg_type == "veg"
        assert d0001.allergens == []

        d0003 = session.get(Dish, "D0003")
        assert d0003 is not None
        assert set(d0003.allergens or []) == {"gluten", "tree_nut"}

        # Spice level 0..5 and egg veg_type exist in DB
        min_spice = session.scalar(select(func.min(Dish.spice_level)))
        max_spice = session.scalar(select(func.max(Dish.spice_level)))
        assert (min_spice, max_spice) == (0, 5)
        egg_count = session.scalar(select(func.count(Dish.id)).where(Dish.veg_type == "egg"))
        assert egg_count == 193

    engine.dispose()


def test_schema_constraints_and_nullable_allergens(tmp_path: Path) -> None:
    db_file = tmp_path / "constraints_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    _run_alembic(db_url, "upgrade", "head")

    engine = build_engine(db_url)
    with Session(engine) as session:
        seed_database(session)

        # Missing allergen metadata (NULL) is distinct from [] (verified allergen-free)
        unknown_dish = Dish(
            id="D9999",
            restaurant_id="R001",
            name="Mystery Dish",
            veg_type="veg",
            jain_friendly=False,
            spice_level=1,
            allergens=None,
            price=150,
            prep_minutes=15,
            rating=4.0,
        )
        session.add(unknown_dish)
        session.commit()

        loaded = session.get(Dish, "D9999")
        assert loaded is not None
        assert loaded.allergens is None

        # Invalid diet rejected by CHECK constraint
        bad_user = User(
            email="bad@example.com",
            password_hash="hash",
            name="Bad Diet",
            address="123 Main",
            city="Bengaluru",
            lat=12.97,
            lng=77.59,
            diet="keto",
            allergens=[],
        )
        session.add(bad_user)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Valid user + cart restrictions + 2-step confirmation chain
        user = User(
            email="ok@example.com",
            password_hash="hash",
            name="Test User",
            address="123 Main",
            city="Bengaluru",
            lat=12.97,
            lng=77.59,
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
        )
        session.add(user)
        session.flush()

        cart = Cart(
            user_id=user.id,
            restaurant_id="R001",
            restricted_diet="jain",
            restricted_allergens=["dairy"],
            restricted_max_budget=400,
        )
        session.add(cart)
        session.flush()

        # Quantity <= 0 rejected
        session.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=0))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Re-add valid user, cart, and step-1 -> step-2 confirmations
        session.add(user)
        session.flush()
        cart = Cart(
            user_id=user.id,
            restaurant_id="R001",
            restricted_diet="jain",
            restricted_allergens=["dairy"],
            restricted_max_budget=400,
        )
        session.add(cart)
        session.flush()
        session.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=10))

        now = utcnow()
        step1 = OrderConfirmation(
            id="conf_step1_test",
            user_id=user.id,
            cart_id=cart.id,
            step=1,
            cart_hash="a" * 64,
            total_rupees=3430,
            requires_high_value_ack=True,
            effective_diet="jain",
            effective_allergens=["dairy", "peanut"],
            max_budget=None,
            override_profile_budget=True,
            expires_at=now + timedelta(minutes=5),
            consumed_at=now,
        )
        step2 = OrderConfirmation(
            id="conf_step2_test",
            user_id=user.id,
            cart_id=cart.id,
            step=2,
            parent_confirmation_id="conf_step1_test",
            cart_hash="a" * 64,
            total_rupees=3430,
            requires_high_value_ack=True,
            effective_diet="jain",
            effective_allergens=["dairy", "peanut"],
            max_budget=None,
            override_profile_budget=True,
            expires_at=now + timedelta(minutes=5),
        )
        session.add_all([step1, step2])
        session.commit()

        loaded_s2 = session.get(OrderConfirmation, "conf_step2_test")
        assert loaded_s2 is not None
        assert loaded_s2.step == 2
        assert loaded_s2.parent_confirmation_id == "conf_step1_test"
        assert loaded_s2.expires_at.tzinfo is not None

    engine.dispose()
