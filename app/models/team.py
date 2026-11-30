from app import db
from app.timeutils import agora_utc

class Team(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(128), nullable=False)
    professor_id = db.Column(db.Integer, db.ForeignKey('professor.id'), nullable=False)
    access_code = db.Column(db.String(6), unique=True, nullable=True, index=True)
    access_code_active = db.Column(db.Boolean, nullable=False, default=True)
    archived_at = db.Column(db.DateTime, nullable=True)

    memberships = db.relationship('TeamMembership', back_populates='team', lazy='dynamic')

    @property
    def students(self):
        from app.models.student import Student
        from app import db
        return db.session.query(Student).join(TeamMembership).filter(
            TeamMembership.team_id == self.id,
            TeamMembership.left_at.is_(None),
        )


class TeamMembership(db.Model):
    """Histórico de períodos em que um aluno pertenceu a uma turma."""

    __tablename__ = "team_membership"
    __table_args__ = (
        db.Index("ix_team_membership_student_team", "student_id", "team_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    team_id = db.Column(db.Integer, db.ForeignKey("team.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False, index=True)
    # NULL indica vínculos anteriores ao início do histórico na aplicação.
    joined_at = db.Column(db.DateTime, nullable=True, default=agora_utc)
    left_at = db.Column(db.DateTime, nullable=True)

    team = db.relationship("Team", back_populates="memberships")
    student = db.relationship("Student", backref=db.backref("team_memberships", lazy="dynamic"))


class TeamInvitation(db.Model):
    """Convite para uma turma, associado ao e-mail do estudante."""

    __tablename__ = "team_invitation"
    __table_args__ = (
        db.UniqueConstraint("team_id", "email", name="uq_team_invitation_email"),
    )

    id = db.Column(db.Integer, primary_key=True)
    team_id = db.Column(db.Integer, db.ForeignKey("team.id"), nullable=False, index=True)
    email = db.Column(db.String(128), nullable=False, index=True)
    invited_by_id = db.Column(db.Integer, db.ForeignKey("professor.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=agora_utc)
    accepted_at = db.Column(db.DateTime, nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)

    team = db.relationship("Team", backref=db.backref("invitations", lazy="dynamic"))


class TeamAnnouncement(db.Model):
    """Aviso visível somente aos participantes atuais da turma."""

    __tablename__ = "team_announcement"

    id = db.Column(db.Integer, primary_key=True)
    team_id = db.Column(db.Integer, db.ForeignKey("team.id"), nullable=False, index=True)
    professor_id = db.Column(db.Integer, db.ForeignKey("professor.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=agora_utc)

    team = db.relationship("Team", backref=db.backref("announcements", lazy="dynamic"))
