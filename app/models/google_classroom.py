from app import db
from app.timeutils import agora_utc


class GoogleClassroomConnection(db.Model):
    """Credenciais OAuth2 protegidas para consultar o Google Sala de Aula."""

    __tablename__ = "google_classroom_connection"

    id = db.Column(db.Integer, primary_key=True)
    professor_id = db.Column(db.Integer, db.ForeignKey("professor.id"), nullable=False, unique=True)
    access_token_encrypted = db.Column(db.Text, nullable=False)
    refresh_token_encrypted = db.Column(db.Text, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=agora_utc)
    updated_at = db.Column(db.DateTime, nullable=False, default=agora_utc, onupdate=agora_utc)


class GoogleCourseImport(db.Model):
    """Relação entre uma turma do Google Classroom e sua cópia local."""

    __tablename__ = "google_course_import"
    __table_args__ = (
        db.UniqueConstraint("professor_id", "google_course_id", name="uq_google_course_import"),
    )

    id = db.Column(db.Integer, primary_key=True)
    professor_id = db.Column(db.Integer, db.ForeignKey("professor.id"), nullable=False, index=True)
    google_course_id = db.Column(db.String(128), nullable=False)
    team_id = db.Column(db.Integer, db.ForeignKey("team.id"), nullable=False)
    imported_at = db.Column(db.DateTime, nullable=False, default=agora_utc)
