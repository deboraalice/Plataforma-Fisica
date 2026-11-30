"""adiciona escopo do professor aos quizzes

Revision ID: 83ac1f7b5e24
Revises: 6d95b9fca2d4
Create Date: 2026-11-30

"""
from alembic import op
import sqlalchemy as sa


revision = "83ac1f7b5e24"
down_revision = "6d95b9fca2d4"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("quiz")}
    if "professor_id" not in columns:
        op.add_column(
            "quiz",
            sa.Column("professor_id", sa.Integer(), nullable=True),
        )
        op.create_foreign_key(
            "fk_quiz_professor_id_professor",
            "quiz",
            "professor",
            ["professor_id"],
            ["id"],
        )

    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("quiz")}
    if "ix_quiz_professor_id" not in indexes:
        op.create_index("ix_quiz_professor_id", "quiz", ["professor_id"])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "quiz" not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes("quiz")}
    if "ix_quiz_professor_id" in indexes:
        op.drop_index("ix_quiz_professor_id", table_name="quiz")
    columns = {column["name"] for column in sa.inspect(bind).get_columns("quiz")}
    if "professor_id" in columns:
        foreign_keys = sa.inspect(bind).get_foreign_keys("quiz")
        fk_name = next((fk["name"] for fk in foreign_keys
                        if fk.get("constrained_columns") == ["professor_id"]), None)
        if fk_name:
            op.drop_constraint(fk_name, "quiz", type_="foreignkey")
        op.drop_column("quiz", "professor_id")
