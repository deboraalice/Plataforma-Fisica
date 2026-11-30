import secrets
import string
from email_validator import validate_email, EmailNotValidError

from app import db
from app.models.team import Team, TeamMembership, TeamInvitation
from app.timeutils import agora_utc


class TeamService:
    CODE_LENGTH = 6
    CODE_ALPHABET = string.ascii_uppercase + string.digits

    @staticmethod
    def _novo_codigo():
        for _ in range(20):
            code = "".join(
                secrets.choice(TeamService.CODE_ALPHABET)
                for _ in range(TeamService.CODE_LENGTH)
            )
            if Team.query.filter_by(access_code=code).first() is None:
                return code
        raise RuntimeError("Não foi possível gerar um código de turma único.")

    @staticmethod
    def listar_do_professor(professor_id):
        return (
            Team.query.filter_by(professor_id=professor_id)
            .order_by(Team.archived_at.is_(None).desc(), Team.id.desc())
            .all()
        )

    @staticmethod
    def buscar_do_professor(team_id, professor_id):
        return Team.query.filter_by(
            id=team_id,
            professor_id=professor_id,
        ).first()

    @staticmethod
    def criar(professor_id, nome):
        team = Team(
            nome=nome.strip(),
            professor_id=professor_id,
            access_code=TeamService._novo_codigo(),
            access_code_active=True,
        )
        db.session.add(team)
        db.session.commit()
        return team

    @staticmethod
    def renomear(team, nome):
        team.nome = nome.strip()
        db.session.commit()
        return team

    @staticmethod
    def renovar_codigo(team):
        if team.archived_at is not None:
            raise ValueError("Turmas arquivadas não podem receber novos códigos.")
        team.access_code = TeamService._novo_codigo()
        team.access_code_active = True
        db.session.commit()
        return team.access_code

    @staticmethod
    def desativar_codigo(team):
        team.access_code_active = False
        db.session.commit()

    @staticmethod
    def buscar_por_codigo(code):
        return Team.query.filter_by(
            access_code=code.strip().upper(),
            access_code_active=True,
            archived_at=None,
        ).first()

    @staticmethod
    def entrar(student, team):
        if team.archived_at is not None:
            raise ValueError("Esta turma foi arquivada.")
        if TeamMembership.query.filter_by(
            student_id=student.id, team_id=team.id, left_at=None
        ).first():
            raise ValueError("Você já participa desta turma.")

        membership = TeamMembership(
            student_id=student.id,
            team_id=team.id,
            joined_at=agora_utc(),
        )
        db.session.add(membership)
        db.session.commit()
        return membership

    @staticmethod
    def convidar_emails(team, professor_id, emails):
        if team.professor_id != professor_id or team.archived_at is not None:
            raise ValueError("Esta turma não pode receber convites.")
        normalized = []
        for raw_email in emails:
            if not (raw_email or "").strip():
                continue
            try:
                normalized.append(validate_email(
                    raw_email.strip(), check_deliverability=False
                ).normalized.lower())
            except EmailNotValidError as erro:
                raise ValueError(f"O e-mail '{raw_email.strip()}' não parece válido.") from erro
        convites = []
        for email in dict.fromkeys(normalized):
            convite = TeamInvitation.query.filter_by(team_id=team.id, email=email).first()
            if convite is not None and convite.cancelled_at is None and convite.accepted_at is None:
                continue
            if TeamMembership.query.filter_by(
                team_id=team.id, left_at=None
            ).join(TeamMembership.student).filter_by(email=email).first():
                continue
            if convite is None:
                convite = TeamInvitation(team_id=team.id, email=email, invited_by_id=professor_id)
                db.session.add(convite)
            else:
                convite.cancelled_at = None
                convite.accepted_at = None
                convite.created_at = agora_utc()
            convites.append(convite)
        db.session.commit()
        return convites

    @staticmethod
    def aceitar_convite(convite, student):
        if convite.cancelled_at is not None or convite.accepted_at is not None:
            raise ValueError("Este convite não está mais disponível.")
        if convite.email.lower() != student.email.lower():
            raise ValueError("Este convite foi enviado para outro e-mail.")
        if convite.team.archived_at is not None:
            raise ValueError("Esta turma foi arquivada.")
        TeamService.entrar(student, convite.team)
        convite.accepted_at = agora_utc()
        db.session.commit()
        return convite

    @staticmethod
    def _encerrar_vinculo(student, team_id):
        membership = (
            TeamMembership.query.filter_by(
                student_id=student.id,
                team_id=team_id,
                left_at=None,
            )
            .order_by(TeamMembership.id.desc())
            .first()
        )
        agora = agora_utc()
        if membership is None:
            # Vínculo legado: sabe-se que estava ativo, mas não quando começou.
            membership = TeamMembership(
                student_id=student.id,
                team_id=team_id,
                joined_at=None,
                left_at=agora,
            )
            db.session.add(membership)
        else:
            membership.left_at = agora

    @staticmethod
    def sair(student):
        vinculos = TeamMembership.query.filter_by(student_id=student.id, left_at=None).all()
        if not vinculos:
            return False
        agora = agora_utc()
        for vinculo in vinculos:
            vinculo.left_at = agora
        db.session.commit()
        return True

    @staticmethod
    def remover_aluno(team, student):
        membership = TeamMembership.query.filter_by(
            student_id=student.id, team_id=team.id, left_at=None
        ).order_by(TeamMembership.id.desc()).first()
        if membership is None:
            return False
        membership.left_at = agora_utc()
        db.session.commit()
        return True

    @staticmethod
    def arquivar(team):
        if team.archived_at is not None:
            return False
        team.archived_at = agora_utc()
        team.access_code_active = False
        agora = agora_utc()
        TeamMembership.query.filter_by(team_id=team.id, left_at=None).update(
            {TeamMembership.left_at: agora}, synchronize_session=False
        )
        TeamInvitation.query.filter_by(team_id=team.id, cancelled_at=None).update(
            {TeamInvitation.cancelled_at: agora}, synchronize_session=False
        )
        db.session.commit()
        return True

    @staticmethod
    def historico_do_aluno(student_id, limit=20):
        return (
            TeamMembership.query.filter_by(student_id=student_id)
            .order_by(TeamMembership.id.desc())
            .limit(limit)
            .all()
        )
