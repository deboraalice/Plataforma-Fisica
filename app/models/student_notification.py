from app import db
from app.timeutils import agora_utc


class StudentNotification(db.Model):
    """Notificação persistente de convite ou aviso exibida ao estudante."""

    __tablename__ = "student_notification"
    __table_args__ = (
        db.UniqueConstraint("student_id", "invitation_id", name="uq_student_notification_invitation"),
        db.UniqueConstraint("student_id", "announcement_id", name="uq_student_notification_announcement"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False, index=True)
    invitation_id = db.Column(db.Integer, db.ForeignKey("team_invitation.id"), nullable=True)
    announcement_id = db.Column(db.Integer, db.ForeignKey("team_announcement.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=agora_utc)
    read_at = db.Column(db.DateTime, nullable=True)

    invitation = db.relationship("TeamInvitation")
    announcement = db.relationship("TeamAnnouncement")
