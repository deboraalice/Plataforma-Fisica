from sqlalchemy import func
from sqlalchemy.orm import defer

from app import db
from app.models.google_classroom import GoogleClassroomConnection, GoogleCourseImport
from app.models.physics import (
    FirstQuestionScore,
    FirstQuizCompletion,
    PhysicsResource,
    Quiz,
    QuizAnswer,
    QuizAttempt,
    QuizCompletion,
    TopicCompletion,
    VideoWatch,
    physics_resource_teams,
    quiz_teams,
)
from app.models.professor import Professor
from app.models.student import Student
from app.models.team import Team, TeamAnnouncement, TeamInvitation, TeamMembership


class AccountError(ValueError):
    """Erro de regra de negócio; a mensagem pode ser mostrada ao usuário."""


class AccountService:
    MODOS = {
        "padrao": {
            "rotulo": "Padrão",
            "descricao": "Visual original da plataforma.",
        },
        "contraste-escuro": {
            "rotulo": "Alto contraste escuro",
            "descricao": "Fundo preto, textos brancos e destaques em amarelo.",
        },
        "contraste-claro": {
            "rotulo": "Alto contraste claro",
            "descricao": "Fundo branco, textos pretos e bordas reforçadas.",
        },
        "cinza": {
            "rotulo": "Escala de cinza",
            "descricao": "Preto e branco em todo o site e nos vídeos.",
        },
        "protanopia": {
            "rotulo": "Protanopia (vermelho-verde)",
            "descricao": "Correção de cores para dificuldade com tons de vermelho.",
        },
        "deuteranopia": {
            "rotulo": "Deuteranopia (verde-vermelho)",
            "descricao": "Correção de cores para dificuldade com tons de verde.",
        },
        "tritanopia": {
            "rotulo": "Tritanopia (azul-amarelo)",
            "descricao": "Correção de cores para dificuldade com azul e amarelo.",
        },
    }

    # ---- acessibilidade ----------------------------------------------------

    @staticmethod
    def modo_do_usuario(usuario):
        modo = getattr(usuario, "acessibilidade_modo", None)
        return modo if modo in AccountService.MODOS else "padrao"

    @staticmethod
    def salvar_modo_acessibilidade(usuario, modo):
        if modo not in AccountService.MODOS:
            raise AccountError("Modo de exibição inválido.")
        usuario.acessibilidade_modo = modo
        db.session.commit()
        return modo

    # ---- senha -------------------------------------------------------------

    @staticmethod
    def alterar_senha(usuario, senha_atual, nova_senha):
        if not usuario.password_hash:
            raise AccountError(
                "Sua conta usa o login do SUAP; a senha é gerenciada por lá."
            )
        if not usuario.check_password(senha_atual):
            raise AccountError("Senha atual incorreta.")
        if senha_atual == nova_senha:
            raise AccountError("A nova senha deve ser diferente da atual.")
        usuario.set_password(nova_senha)
        db.session.commit()

    # ---- exclusão de conta ---------------------------------------------------

    @staticmethod
    def excluir_conta(usuario, senha=None):
        """Apaga a conta de forma permanente. Quem tem senha precisa informá-la."""
        if usuario.password_hash and not usuario.check_password(senha or ""):
            raise AccountError("Senha incorreta.")

        if isinstance(usuario, Student):
            AccountService._excluir_aluno(usuario)
        elif isinstance(usuario, Professor):
            AccountService._excluir_professor(usuario)
        else:
            raise AccountError("Tipo de conta não suportado.")
        db.session.commit()

    @staticmethod
    def _excluir_aluno(student):
        sid = student.id
        tentativas = [row[0] for row in db.session.query(QuizAttempt.id).filter_by(student_id=sid)]
        if tentativas:
            QuizAnswer.query.filter(QuizAnswer.attempt_id.in_(tentativas)).delete(
                synchronize_session=False
            )
        # A ordem importa: tudo que aponta para QuizAttempt sai antes dele.
        for modelo in (
            FirstQuestionScore, FirstQuizCompletion, QuizCompletion, QuizAttempt,
            VideoWatch, TopicCompletion, TeamMembership,
        ):
            modelo.query.filter_by(student_id=sid).delete(synchronize_session=False)
        TeamInvitation.query.filter(
            func.lower(TeamInvitation.email) == student.email.lower()
        ).delete(synchronize_session=False)
        # tarefas, metas, pontos, pomodoros e cronograma saem por cascata.
        db.session.delete(student)

    @staticmethod
    def _excluir_professor(professor):
        pid = professor.id
        team_ids = [row[0] for row in db.session.query(Team.id).filter_by(professor_id=pid)]

        # Materiais: deixam de apontar para o professor e ficam inativos
        # (a regra do banco exige turma e professor juntos ou nenhum dos dois).
        materiais = (
            PhysicsResource.query.filter_by(professor_id=pid)
            .options(defer(PhysicsResource.file_data))
            .all()
        )
        for material in materiais:
            material.teams = []
            material.team = None
            material.team_id = None
            material.professor_id = None
            material.is_active = False

        # Simulados: os restritos a turmas são desativados; os públicos continuam.
        for simulado in Quiz.query.filter_by(professor_id=pid).all():
            tinha_turmas = bool(simulado.teams)
            simulado.teams = []
            if tinha_turmas:
                simulado.is_active = False
            simulado.professor_id = None
        db.session.flush()

        if team_ids:
            db.session.execute(
                physics_resource_teams.delete().where(physics_resource_teams.c.team_id.in_(team_ids))
            )
            db.session.execute(quiz_teams.delete().where(quiz_teams.c.team_id.in_(team_ids)))
            Student.query.filter(Student.team_id.in_(team_ids)).update(
                {Student.team_id: None}, synchronize_session=False
            )
            TeamMembership.query.filter(TeamMembership.team_id.in_(team_ids)).delete(
                synchronize_session=False
            )
            TeamInvitation.query.filter(TeamInvitation.team_id.in_(team_ids)).delete(
                synchronize_session=False
            )
            TeamAnnouncement.query.filter(TeamAnnouncement.team_id.in_(team_ids)).delete(
                synchronize_session=False
            )
        TeamAnnouncement.query.filter_by(professor_id=pid).delete(synchronize_session=False)
        TeamInvitation.query.filter_by(invited_by_id=pid).delete(synchronize_session=False)
        GoogleCourseImport.query.filter_by(professor_id=pid).delete(synchronize_session=False)
        GoogleClassroomConnection.query.filter_by(professor_id=pid).delete(synchronize_session=False)
        if team_ids:
            Team.query.filter(Team.id.in_(team_ids)).delete(synchronize_session=False)

        db.session.delete(professor)