from datetime import date, datetime
from io import BytesIO
from math import ceil
from pathlib import Path
from secrets import token_hex, token_urlsafe
import requests
from flask import (
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import func, or_
from app import app, db
from app.forms.login_form import LoginForm
from app.forms.student_form import RegistrationForm
from app.forms.task_form import TaskForm
from app.forms.schedule_form import ScheduleForm
from app.forms.pomodoro_form import PomodoroForm
from app.forms.physics_form import (
    ActionForm,
    PhysicsResourceForm,
    PhysicsTopicContentForm,
    QuizForm,
    QuizQuestionForm,
)
from app.forms.team_form import TeamForm, TeamResourceForm, ActionForm as TeamActionForm
from app.decorators import api_student_required, professor_required, student_required
from app.models.task import Task
from app.models.schedule_item import ScheduleItem
from app.models.student import Student
from app.models.team import Team, TeamMembership, TeamInvitation, TeamAnnouncement
from app.models.student_notification import StudentNotification
from app.models.google_classroom import GoogleClassroomConnection, GoogleCourseImport
from app.models.pomodoro_session import PomodoroSession
from app.models.physics import Quiz, QuizAnswer, QuizAttempt, QuizCompletion, QuizOption, QuizQuestion, PhysicsTopic, PhysicsResource, VideoWatch
from app.models.point_transaction import PointTransaction
from app.services.TaskService import TaskService
from app.services.GoalService import GoalService, GoalError
from app.services.ScheduleService import ScheduleService
from app.services.PointsService import PointsService
from app.services.PomodoroService import PomodoroService, PomodoroError, SessaoJaEncerrada
from app.services.StudentService import StudentService
from app.services.ProfessorService import ProfessorService
from app.services.AuthService import AuthService, SuapAuthError
from app.services.DashboardService import DashboardService, FUSO
from app.services.QuizService import QuizService, QuizError
from app.services.PhysicsService import PhysicsService
from app.services.PhysicsResourceService import PhysicsResourceService, ResourceError
from app.services.TeamService import TeamService
from app.services.GoogleClassroomService import GoogleClassroomService, GoogleClassroomError
from app.services.RankingService import RankingService
from app.timeutils import agora_utc, para_local


@app.before_request
def sincronizar_notificacoes_de_convite():
    if not current_user.is_authenticated or not isinstance(current_user._get_current_object(), Student):
        return
    email = current_user.email.strip().lower()
    invitations = TeamInvitation.query.join(Team).filter(
        func.lower(TeamInvitation.email) == email,
        TeamInvitation.accepted_at.is_(None),
        TeamInvitation.cancelled_at.is_(None),
        Team.archived_at.is_(None),
    ).all()
    created = False
    for invitation in invitations:
        exists = StudentNotification.query.filter_by(
            student_id=current_user.id, invitation_id=invitation.id
        ).first()
        if exists is None:
            db.session.add(StudentNotification(
                student_id=current_user.id, invitation_id=invitation.id,
                created_at=invitation.created_at,
            ))
            created = True
        elif exists.created_at < invitation.created_at:
            exists.created_at = invitation.created_at
            exists.read_at = None
            created = True
    if created:
        db.session.commit()


@app.context_processor
def notificacoes_na_topbar():
    if current_user.is_authenticated and isinstance(current_user._get_current_object(), Student):
        items = StudentNotification.query.filter_by(student_id=current_user.id).order_by(
            StudentNotification.created_at.desc(), StudentNotification.id.desc()
        ).limit(8).all()
        unread_count = StudentNotification.query.filter_by(
            student_id=current_user.id, read_at=None
        ).count()
        return {
            "notificacoes_nao_lidas": unread_count,
            "notificacoes_recentes": items,
            "formulario_notificacao": TeamActionForm(),
        }
    return {"notificacoes_nao_lidas": 0, "notificacoes_recentes": []}


@app.route("/")
def index():
    # visitantes vão direto para o login; quem já entrou vê o painel
    if not current_user.is_authenticated:
        return redirect(url_for("login"))

    usuario = current_user._get_current_object()
    # só alunos têm painel de estudos; professores veem uma mensagem simples
    dados = DashboardService.montar(usuario) if isinstance(usuario, Student) else None
    return render_template("index.html", d=dados)


@app.route("/ranking")
@student_required
def ranking():
    dados = RankingService.dados_da_pagina(current_user.id)
    return render_template("ranking/index.html", **dados)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    formulario = LoginForm()

    if formulario.validate_on_submit():
        email = formulario.email.data

        usuario = StudentService.buscar_por_email(email) or \
            ProfessorService.buscar_por_email(email)

        if usuario is None or not usuario.check_password(formulario.password.data):
            flash("E-mail ou senha inválidos.", "danger")
            return render_template("auth/login.html", formulario=formulario)

        login_user(usuario)
        flash(f"Bem-vindo(a), {usuario.name}!", "success")
        return redirect(url_for("index"))

    return render_template("auth/login.html", formulario=formulario)


@app.route("/login/suap")
def login_suap():
    state = token_urlsafe(32)
    redirect_uri = url_for("login_suap_callback", _external=True)
    session["suap_oauth_state"] = state
    try:
        authorization_url = AuthService.get_authorization_url(redirect_uri, state)
    except RuntimeError:
        flash(
            "O login com o SUAP ainda não foi configurado. Defina "
            "SUAP_CLIENT_ID e SUAP_CLIENT_SECRET no arquivo .env e cadastre "
            "a URL de retorno indicada no README.",
            "warning",
        )
        return redirect(url_for("login"))

    return redirect(authorization_url)


@app.route("/login/suap/callback")
def login_suap_callback():
    state = session.pop("suap_oauth_state", None)

    if state is None or state != request.args.get("state"):
        flash("Sessão de login com o SUAP inválida ou expirada. Tente novamente.", "danger")
        return redirect(url_for("login"))

    if request.args.get("error"):
        flash("Login com o SUAP cancelado.", "warning")
        return redirect(url_for("login"))

    code = request.args.get("code")
    if not code:
        flash("O SUAP não enviou o código de autorização. Tente novamente.", "danger")
        return redirect(url_for("login"))

    try:
        redirect_uri = url_for("login_suap_callback", _external=True)
        dados_suap = AuthService.get_user_data(code, redirect_uri)
    except SuapAuthError as e:
        flash(str(e), "danger")
        return redirect(url_for("login"))

    if dados_suap["tipo_vinculo"] == "Aluno":
        usuario = StudentService.criar_ou_atualizar_via_suap(dados_suap)
    elif dados_suap["tipo_vinculo"] == "Servidor":
        usuario = ProfessorService.criar_ou_atualizar_via_suap(dados_suap)
    else:
        flash(
            f"Vínculo '{dados_suap['tipo_vinculo']}' não é suportado pela plataforma.",
            "danger",
        )
        return redirect(url_for("login"))

    login_user(usuario)
    flash(f"Bem-vindo(a), {usuario.name}!", "success")
    return redirect(url_for("index"))


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Você saiu da plataforma.", "info")
    return redirect(url_for("index"))


@app.route("/student/cadastrar", methods=["GET", "POST"])
def cadastrar_student():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    formulario = RegistrationForm()

    if formulario.validate_on_submit():
        if formulario.perfil.data == "professor":
            usuario = ProfessorService.salvar(formulario)
        else:
            usuario = StudentService.salvar(formulario)
        login_user(usuario)
        flash(f"Cadastro concluído! Bem-vindo(a), {usuario.name}.", "success")
        return redirect(url_for("index"))

    return render_template("student/signin.html", formulario=formulario)


@app.route("/turmas")
@login_required
def turmas():
    usuario = current_user._get_current_object()
    if not isinstance(usuario, Student):
        return redirect(url_for("turmas_professor"))
    memberships = TeamMembership.query.filter_by(
        student_id=usuario.id, left_at=None
    ).order_by(TeamMembership.id.desc()).all()
    invitations = TeamInvitation.query.filter_by(
        email=usuario.email.lower(), accepted_at=None, cancelled_at=None
    ).order_by(TeamInvitation.created_at.desc()).all()
    invitations = [i for i in invitations if i.team.archived_at is None]
    return render_template(
        "teams/student.html", memberships=memberships, invitations=invitations,
        formulario_acao=TeamActionForm(),
    )


@app.route("/turmas/<int:team_id>")
@student_required
def detalhe_turma_estudante(team_id):
    turma = db.session.get(Team, team_id)
    if turma is None or turma.archived_at is not None:
        abort(404)
    vinculo = TeamMembership.query.filter_by(
        team_id=team_id, student_id=current_user.id, left_at=None
    ).first()
    if vinculo is None:
        abort(404)
    avisos = TeamAnnouncement.query.filter_by(team_id=team_id).order_by(
        TeamAnnouncement.created_at.desc()
    ).all()
    materiais = PhysicsResource.query.filter(
        PhysicsResource.is_active.is_(True),
        or_(
            PhysicsResource.teams.any(Team.id == team_id),
            PhysicsResource.team_id == team_id,
        ),
    ).order_by(PhysicsResource.created_at.desc()).all()
    return render_template(
        "teams/student_detail.html", turma=turma, avisos=avisos,
        materiais=materiais, formulario_acao=TeamActionForm(),
    )


@app.route("/professor/turmas", methods=["GET", "POST"])
@professor_required
def turmas_professor():
    from app.models.professor import Professor
    formulario = TeamForm()
    if formulario.validate_on_submit():
        TeamService.criar(current_user.id, formulario.nome.data)
        flash("Turma criada.", "success")
        return redirect(url_for("turmas_professor"))
    turmas_do_professor = TeamService.listar_do_professor(current_user.id)
    return render_template(
        "teams/index.html", turmas=turmas_do_professor, formulario=formulario,
        google_connected=GoogleClassroomConnection.query.filter_by(
            professor_id=current_user.id
        ).first() is not None,
    )


@app.route("/professor/turmas/<int:team_id>")
@professor_required
def detalhe_turma(team_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    if turma is None:
        abort(404)
    vinculos = TeamMembership.query.filter_by(team_id=turma.id, left_at=None).all()
    alunos = [v.student for v in vinculos]
    vinculo_por_aluno = {v.student_id: v for v in vinculos}
    convites = TeamInvitation.query.filter_by(
        team_id=turma.id, accepted_at=None, cancelled_at=None
    ).order_by(TeamInvitation.created_at.desc()).all()
    avisos = TeamAnnouncement.query.filter_by(team_id=turma.id).order_by(
        TeamAnnouncement.created_at.desc()
    ).all()
    return render_template(
        "teams/detail.html", turma=turma, alunos=alunos,
        vinculo_por_aluno=vinculo_por_aluno, convites=convites,
        avisos=avisos, formulario=TeamForm(obj=turma), formulario_acao=TeamActionForm(),
    )


@app.route("/professor/turmas/<int:team_id>/convidar", methods=["POST"])
@professor_required
def convidar_alunos_turma(team_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    formulario = TeamActionForm()
    if turma is None:
        abort(404)
    if formulario.validate_on_submit():
        raw = request.form.get("emails", "")
        emails = [value for line in raw.splitlines() for value in line.replace(";", ",").split(",")]
        try:
            resultado = TeamService.convidar_emails(turma, current_user.id, emails)
        except ValueError as erro:
            flash(str(erro), "warning")
        else:
            partes = []
            if resultado["added"]:
                partes.append(f"{resultado['added']} estudante(s) cadastrado(s) adicionado(s) à turma")
            if resultado["pending"]:
                partes.append(f"{resultado['pending']} convite(s) pendente(s) registrado(s)")
            if resultado["skipped"]:
                partes.append(f"{resultado['skipped']} e-mail(s) já estava(m) vinculado(s) ou convidado(s)")
            flash("; ".join(partes) if partes else "Nenhum e-mail foi informado.", "success")
    return redirect(url_for("detalhe_turma", team_id=turma.id))


@app.route("/professor/turmas/<int:team_id>/sugestoes-estudantes")
@professor_required
def sugestoes_estudantes_turma(team_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    if turma is None:
        abort(404)
    query = (request.args.get("q") or "").strip().lower()
    if len(query) < 2:
        return jsonify(suggestions=[])
    active_ids = [row[0] for row in db.session.query(TeamMembership.student_id).filter_by(
        team_id=turma.id, left_at=None
    ).all()]
    students = (
        Student.query.filter(or_(
            Student.email.ilike(f"%{query}%"),
            Student.name.ilike(f"%{query}%"),
        ))
        .filter(~Student.id.in_(active_ids))
        .order_by(Student.email)
        .limit(8)
        .all()
    )
    return jsonify(suggestions=[{"name": student.name, "email": student.email} for student in students])


@app.route("/professor/turmas/<int:team_id>/avisos", methods=["POST"])
@professor_required
def publicar_aviso_turma(team_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    if turma is None or turma.archived_at is not None:
        abort(404)
    formulario = TeamActionForm()
    title = (request.form.get("title") or "").strip()
    body = (request.form.get("body") or "").strip()
    if formulario.validate_on_submit():
        if not title or len(title) > 160 or not body or len(body) > 5000:
            flash("Informe um título (até 160 caracteres) e um aviso (até 5.000 caracteres).", "warning")
        else:
            aviso = TeamAnnouncement(
                team_id=turma.id, professor_id=current_user.id, title=title, body=body
            )
            db.session.add(aviso)
            db.session.flush()
            student_ids = db.session.query(TeamMembership.student_id).filter_by(
                team_id=turma.id, left_at=None
            ).distinct().all()
            for (student_id,) in student_ids:
                db.session.add(StudentNotification(
                    student_id=student_id, announcement_id=aviso.id
                ))
            db.session.commit()
            flash("Aviso publicado para esta turma.", "success")
    return redirect(url_for("detalhe_turma", team_id=turma.id))


@app.route("/turmas/convites/<int:invitation_id>/aceitar", methods=["POST"])
@student_required
def aceitar_convite_turma(invitation_id):
    convite = TeamInvitation.query.filter_by(
        id=invitation_id, email=current_user.email.lower()
    ).first_or_404()
    formulario = TeamActionForm()
    if formulario.validate_on_submit():
        try:
            TeamService.aceitar_convite(convite, current_user)
        except ValueError as erro:
            flash(str(erro), "warning")
        else:
            notification = StudentNotification.query.filter_by(
                student_id=current_user.id, invitation_id=convite.id
            ).first()
            if notification is not None:
                notification.read_at = agora_utc()
                db.session.commit()
            flash(f"Você entrou na turma {convite.team.nome}.", "success")
    return redirect(url_for("turmas"))


@app.route("/turmas/convites/<int:invitation_id>/recusar", methods=["POST"])
@student_required
def recusar_convite_turma(invitation_id):
    convite = TeamInvitation.query.filter_by(
        id=invitation_id, email=current_user.email.lower(),
        accepted_at=None, cancelled_at=None,
    ).first_or_404()
    formulario = TeamActionForm()
    if formulario.validate_on_submit():
        convite.cancelled_at = agora_utc()
        notification = StudentNotification.query.filter_by(
            student_id=current_user.id, invitation_id=convite.id
        ).first()
        if notification is not None:
            notification.read_at = agora_utc()
        db.session.commit()
        flash("Convite recusado.", "info")
    return redirect(url_for("notificacoes"))


@app.route("/notificacoes")
@student_required
def notificacoes():
    items = StudentNotification.query.filter_by(student_id=current_user.id).order_by(
        StudentNotification.created_at.desc(), StudentNotification.id.desc()
    ).limit(100).all()
    return render_template(
        "notifications/index.html", notifications=items,
        formulario_acao=TeamActionForm(),
    )


@app.route("/notificacoes/<int:notification_id>/ler", methods=["POST"])
@student_required
def ler_notificacao(notification_id):
    notification = StudentNotification.query.filter_by(
        id=notification_id, student_id=current_user.id
    ).first_or_404()
    formulario = TeamActionForm()
    if formulario.validate_on_submit():
        notification.read_at = agora_utc()
        db.session.commit()
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            unread_count = StudentNotification.query.filter_by(
                student_id=current_user.id, read_at=None
            ).count()
            return jsonify(ok=True, unread_count=unread_count)
    if notification.announcement is not None:
        return redirect(url_for("detalhe_turma_estudante", team_id=notification.announcement.team_id))
    return redirect(url_for("notificacoes"))


@app.route("/notificacoes/ler-todas", methods=["POST"])
@student_required
def ler_todas_notificacoes():
    formulario = TeamActionForm()
    if formulario.validate_on_submit():
        StudentNotification.query.filter_by(
            student_id=current_user.id, read_at=None
        ).update({"read_at": agora_utc()}, synchronize_session=False)
        db.session.commit()
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify(ok=True, unread_count=0)
    return redirect(url_for("notificacoes"))


@app.route("/turmas/<int:team_id>/sair", methods=["POST"])
@student_required
def sair_de_turma(team_id):
    formulario = TeamActionForm()
    if formulario.validate_on_submit():
        turma = db.session.get(Team, team_id)
        if turma and TeamService.remover_aluno(turma, current_user):
            flash("Você saiu da turma. O histórico foi preservado.", "success")
    return redirect(url_for("turmas"))


@app.route("/professor/turmas/<int:team_id>/alunos/<int:student_id>/remover", methods=["POST"])
@professor_required
def remover_aluno_turma(team_id, student_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    aluno = db.session.get(Student, student_id)
    formulario = TeamActionForm()
    if turma is None or aluno is None:
        abort(404)
    if formulario.validate_on_submit() and TeamService.remover_aluno(turma, aluno):
        flash("Estudante removido da turma. O histórico foi preservado.", "success")
    return redirect(url_for("detalhe_turma", team_id=team_id))


@app.route("/professor/turmas/<int:team_id>/arquivar", methods=["POST"])
@professor_required
def arquivar_turma(team_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    if turma is None:
        abort(404)
    if TeamActionForm().validate_on_submit():
        TeamService.arquivar(turma)
        flash("Turma arquivada; o histórico foi preservado.", "success")
    return redirect(url_for("turmas_professor"))


@app.route("/professor/turmas/<int:team_id>/materiais", methods=["GET", "POST"])
@professor_required
def materiais_da_turma(team_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    if turma is None or turma.archived_at is not None:
        abort(404)
    formulario = TeamResourceForm()
    topicos = PhysicsService.listar_topicos()
    formulario.topic_id.choices = [(0, "Selecione um tópico")] + [
        (item["topico"].id, item["topico"].title) for item in topicos
    ]
    materiais = PhysicsResource.query.filter(
        PhysicsResource.teams.any(Team.id == turma.id),
        PhysicsResource.professor_id == current_user.id,
    ).order_by(PhysicsResource.created_at.desc()).all()
    if formulario.validate_on_submit():
        try:
            PhysicsResourceService.salvar_publico(
                topic_id=formulario.topic_id.data,
                title=formulario.title.data,
                description=formulario.description.data,
                url=formulario.url.data,
                professor_id=current_user.id,
                team_ids=[turma.id],
            )
        except ResourceError as erro:
            formulario.url.errors.append(str(erro))
        else:
            flash("Material disponibilizado para a turma.", "success")
            return redirect(url_for("materiais_da_turma", team_id=turma.id))
    return render_template(
        "teams/materials.html", turma=turma, formulario=formulario,
        materiais=materiais, material_em_edicao=None,
        formulario_acao=TeamActionForm(),
    )


@app.route("/professor/turmas/<int:team_id>/materiais/<int:resource_id>/editar", methods=["GET", "POST"])
@professor_required
def editar_material_turma(team_id, resource_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    material = db.session.get(PhysicsResource, resource_id)
    if (turma is None or material is None or material.professor_id != current_user.id
            or (turma not in material.teams and material.team_id != turma.id)):
        abort(404)
    formulario = TeamResourceForm(obj=material)
    formulario.topic_id.choices = [
        (item["topico"].id, item["topico"].title) for item in PhysicsService.listar_topicos()
    ]
    materiais = PhysicsResource.query.filter(
        PhysicsResource.teams.any(Team.id == turma.id),
        PhysicsResource.professor_id == current_user.id,
    ).order_by(PhysicsResource.created_at.desc()).all()
    if formulario.validate_on_submit():
        try:
            PhysicsResourceService.salvar_publico(
                topic_id=formulario.topic_id.data, title=formulario.title.data,
                description=formulario.description.data, url=formulario.url.data,
                resource=material, professor_id=current_user.id,
                team_ids=([item.id for item in material.teams] or [turma.id]),
            )
        except ResourceError as erro:
            formulario.url.errors.append(str(erro))
        else:
            flash("Material atualizado.", "success")
            return redirect(url_for("materiais_da_turma", team_id=turma.id))
    return render_template(
        "teams/materials.html", turma=turma, formulario=formulario,
        materiais=materiais, material_em_edicao=material,
        formulario_acao=TeamActionForm(),
    )


@app.route("/professor/turmas/<int:team_id>/materiais/<int:resource_id>/remover", methods=["POST"])
@professor_required
def remover_material_turma(team_id, resource_id):
    turma = TeamService.buscar_do_professor(team_id, current_user.id)
    material = db.session.get(PhysicsResource, resource_id)
    if (turma is None or material is None or material.professor_id != current_user.id
            or (turma not in material.teams and material.team_id != turma.id)):
        abort(404)
    if TeamActionForm().validate_on_submit():
        PhysicsResourceService.remover_da_turma(material, turma)
        flash("Material removido.", "success")
    return redirect(url_for("materiais_da_turma", team_id=turma.id))


@app.route("/professor/google-classroom/conectar")
@professor_required
def conectar_google_classroom():
    state = token_urlsafe(32)
    session["google_classroom_state"] = state
    try:
        authorization_url = GoogleClassroomService.authorization_url(
            url_for("google_classroom_callback", _external=True), state
        )
    except GoogleClassroomError as erro:
        flash(str(erro), "warning")
        return redirect(url_for("turmas_professor"))
    return redirect(authorization_url)


@app.route("/professor/google-classroom/callback")
@professor_required
def google_classroom_callback():
    expected_state = session.pop("google_classroom_state", None)
    if not expected_state or expected_state != request.args.get("state"):
        flash("A conexão com o Google expirou ou não corresponde à solicitação. Tente novamente.", "warning")
        return redirect(url_for("turmas_professor"))
    if request.args.get("error"):
        flash("A conexão com o Google Sala de Aula foi cancelada.", "info")
        return redirect(url_for("turmas_professor"))
    code = request.args.get("code")
    if not code:
        flash("O Google não retornou a autorização. Tente conectar novamente.", "warning")
        return redirect(url_for("turmas_professor"))
    try:
        GoogleClassroomService.conectar(
            current_user.id, code, url_for("google_classroom_callback", _external=True)
        )
    except (GoogleClassroomError, requests.RequestException) as erro:
        flash(str(erro) or "Não foi possível conectar ao Google.", "warning")
        return redirect(url_for("turmas_professor"))
    flash("Conta Google conectada. Escolha uma turma para importar.", "success")
    return redirect(url_for("importar_turmas_google"))


@app.route("/professor/google-classroom/importar")
@professor_required
def importar_turmas_google():
    connection = GoogleClassroomConnection.query.filter_by(professor_id=current_user.id).first()
    if connection is None:
        flash("Conecte sua conta Google para listar as turmas.", "info")
        return redirect(url_for("turmas_professor"))
    try:
        courses = GoogleClassroomService.listar_turmas(connection)
    except GoogleClassroomError as erro:
        flash(str(erro), "warning")
        return redirect(url_for("turmas_professor"))
    imported = {
        item.google_course_id: item
        for item in GoogleCourseImport.query.filter_by(professor_id=current_user.id).all()
    }
    return render_template("teams/google_courses.html", courses=courses, imported=imported)


@app.route("/professor/google-classroom/importar/<course_id>", methods=["GET", "POST"])
@professor_required
def confirmar_importacao_google(course_id):
    connection = GoogleClassroomConnection.query.filter_by(professor_id=current_user.id).first_or_404()
    try:
        course = GoogleClassroomService.buscar_turma(connection, course_id)
        roster = GoogleClassroomService.listar_estudantes(connection, course_id)
    except GoogleClassroomError as erro:
        flash(str(erro), "warning")
        return redirect(url_for("importar_turmas_google"))

    valid_emails = []
    from email_validator import validate_email, EmailNotValidError
    for student in roster:
        email = (student.get("profile", {}).get("emailAddress") or "").strip()
        if not email:
            continue
        try:
            valid_emails.append(validate_email(email, check_deliverability=False).normalized.lower())
        except EmailNotValidError:
            continue

    if request.method == "POST":
        formulario = TeamActionForm()
        if formulario.validate_on_submit():
            existing = GoogleCourseImport.query.filter_by(
                professor_id=current_user.id, google_course_id=course_id
            ).first()
            if existing is not None:
                flash("Esta turma do Google já foi importada.", "info")
                return redirect(url_for("detalhe_turma", team_id=existing.team_id))
            course_name = " ".join(
                part for part in (course.get("name", "Turma importada"), course.get("section", ""))
                if part
            )[:128]
            turma = TeamService.criar(current_user.id, course_name)
            db.session.add(GoogleCourseImport(
                professor_id=current_user.id,
                google_course_id=course_id,
                team_id=turma.id,
            ))
            db.session.commit()
            resultado = TeamService.convidar_emails(turma, current_user.id, valid_emails)
            flash(
                f"Turma importada. {resultado['added']} estudante(s) já cadastrado(s) adicionado(s) e {resultado['pending']} convite(s) pendente(s) registrado(s).",
                "success",
            )
            return redirect(url_for("detalhe_turma", team_id=turma.id))
    return render_template(
        "teams/google_course_preview.html", course=course, roster=roster,
        valid_emails=set(valid_emails), formulario_acao=TeamActionForm(),
    )


# ---------------------------------------------------------------------------
# Física: catálogo de tópicos e conteúdo teórico para alunos e professores
# ---------------------------------------------------------------------------

@app.route("/fisica")
@login_required
def fisica():
    usuario = current_user._get_current_object()
    student_id = usuario.id if isinstance(usuario, Student) else None
    topicos = PhysicsService.listar_topicos(student_id)
    concluidos = sum(1 for item in topicos if item["concluido"])
    return render_template(
        "physics/index.html",
        topicos=topicos,
        total_concluidos=concluidos,
        total_topicos=len(topicos),
    )


@app.route("/fisica/topicos/<slug>")
@login_required
def topico_fisica(slug):
    usuario = current_user._get_current_object()
    student_id = usuario.id if isinstance(usuario, Student) else None
    topico, concluido = PhysicsService.buscar_topico(slug, student_id)
    if topico is None:
        flash("Tópico não encontrado.", "warning")
        return redirect(url_for("fisica"))
    recursos = PhysicsResourceService.recursos_publicos(
        topico.id, student_id if isinstance(usuario, Student) else None
    )
    simulados_query = Quiz.query.filter_by(topic_id=topico.id, is_active=True)
    if isinstance(usuario, Student):
        student_team_ids = db.session.query(TeamMembership.team_id).filter_by(
            student_id=usuario.id, left_at=None
        )
        simulados_query = simulados_query.filter(
            or_(~Quiz.teams.any(), Quiz.teams.any(Team.id.in_(student_team_ids)))
        )
    elif getattr(usuario, "get_id", lambda: "")().startswith("professor:"):
        simulados_query = simulados_query.filter(
            or_(Quiz.professor_id.is_(None), Quiz.professor_id == usuario.id)
        )
    simulados = (
        simulados_query
        .filter(Quiz.questions.any())
        .order_by(Quiz.id.desc())
        .all()
    )
    simulados_concluidos = {
        item.quiz_id for item in QuizCompletion.query.filter_by(student_id=student_id).all()
    } if student_id is not None else set()
    return render_template(
        "physics/topic.html",
        topico=topico,
        concluido=concluido,
        pode_concluir=isinstance(usuario, Student),
        recursos=recursos,
        simulados=simulados,
        simulados_concluidos=simulados_concluidos,
    )


def _pode_ver_material(material, usuario):
    if material.team_id is None and not material.teams:
        return True
    if getattr(usuario, "get_id", lambda: "")().startswith("professor:"):
        return material.professor_id == usuario.id
    if isinstance(usuario, Student):
        memberships = TeamMembership.query.filter_by(student_id=usuario.id, left_at=None).all()
        allowed_ids = {membership.team_id for membership in memberships}
        return material.team_id in allowed_ids or any(team.id in allowed_ids for team in material.teams)
    return False


def _pode_ver_simulado(simulado, usuario):
    if not simulado.teams:
        return True
    if getattr(usuario, "get_id", lambda: "")().startswith("professor:"):
        return simulado.professor_id == usuario.id
    if isinstance(usuario, Student):
        team_ids = {m.team_id for m in TeamMembership.query.filter_by(student_id=usuario.id, left_at=None)}
        return any(team.id in team_ids for team in simulado.teams)
    return False


@app.route("/api/fisica/videos/<int:resource_id>/progresso", methods=["POST"])
@api_student_required
def progresso_video_fisica(resource_id):
    """Conta apenas reprodução contínua plausível e premia uma vez por aluno/vídeo."""
    resource = db.session.get(PhysicsResource, resource_id)
    if (resource is None or not resource.is_active or not resource.youtube_video_id
            or not _pode_ver_material(resource, current_user)):
        return jsonify(ok=False, error="Vídeo não encontrado."), 404
    data = request.get_json(silent=True) or {}
    try:
        position = float(data.get("position"))
        duration = float(data.get("duration"))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="Progresso inválido."), 400
    if duration < 1 or duration > 86400 or position < 0 or position > duration + 2:
        return jsonify(ok=False, error="Progresso inválido."), 400

    agora = agora_utc()
    watch = VideoWatch.query.filter_by(
        student_id=current_user.id, youtube_video_id=resource.youtube_video_id
    ).first()
    if watch is None:
        watch = VideoWatch(student_id=current_user.id, resource_id=resource.id,
                           youtube_video_id=resource.youtube_video_id,
                           last_position=position, duration=duration, last_ping_at=agora)
        db.session.add(watch)
        db.session.commit()
        return jsonify(ok=True, completed=False, watched=0, required=duration * 0.9)
    if watch.completed_at:
        return jsonify(ok=True, completed=True, already_awarded=True,
                       points_total=PointsService.total(current_user.id))

    elapsed = max(0.0, min((agora - watch.last_ping_at).total_seconds(), 8.0))
    advance = position - watch.last_position
    # Saltos, retrocessos e mudanças bruscas de duração não contam como tempo assistido.
    if 0 <= advance <= elapsed * 1.5 + 2 and abs(duration - watch.duration) < max(5, duration * 0.02):
        watch.watched_seconds = min(duration, watch.watched_seconds + min(elapsed, max(0, advance)))
    watch.last_position = position
    watch.last_ping_at = agora
    ended = bool(data.get("ended"))
    required = duration * 0.9
    if ended and position >= duration - 2 and watch.watched_seconds >= required:
        watch.completed_at = agora
        points = 10
        PointsService.conceder(current_user.id, points, PointTransaction.VIDEO_COMPLETE, watch.id)
        db.session.commit()
        return jsonify(ok=True, completed=True, awarded=points,
                       points_total=PointsService.total(current_user.id))
    db.session.commit()
    return jsonify(ok=True, completed=False, watched=round(watch.watched_seconds),
                   required=round(required))


@app.route("/fisica/topicos/<slug>/concluir", methods=["POST"])
@student_required
def concluir_topico_fisica(slug):
    topico = PhysicsTopic.query.filter_by(slug=slug).first()
    if topico is None:
        flash("Tópico não encontrado.", "warning")
        return redirect(url_for("fisica"))
    novo = PhysicsService.concluir_topico(current_user.id, topico.id)
    flash(
        "Tópico concluído! +30 pontos 🎉" if novo else "Este tópico já estava concluído.",
        "success" if novo else "info",
    )
    return redirect(url_for("topico_fisica", slug=slug))


@app.route("/professor/conteudos")
@professor_required
def gerenciar_conteudos():
    return render_template(
        "physics/manage.html",
        topicos=PhysicsService.listar_topicos(),
    )


@app.route("/professor/conteudos/<int:topic_id>/editar", methods=["GET", "POST"])
@professor_required
def editar_conteudo_fisica(topic_id):
    topico = db.session.get(PhysicsTopic, topic_id)
    if topico is None:
        abort(404)

    formulario = PhysicsTopicContentForm(obj=topico)
    if formulario.validate_on_submit():
        topico.summary = formulario.summary.data.strip()
        topico.content = formulario.content.data.strip()
        topico.solved_example = (formulario.solved_example.data or "").strip() or None
        db.session.commit()
        flash("Conteúdo do tópico atualizado.", "success")
        return redirect(url_for("gerenciar_conteudos"))

    return render_template("physics/topic_form.html", topico=topico, formulario=formulario)


def _pagina_materiais_publicos(topico, formulario, material_em_edicao=None):
    return render_template(
        "physics/resources.html",
        topico=topico,
        formulario=formulario,
        material_em_edicao=material_em_edicao,
        formulario_acao=ActionForm(),
        materiais=PhysicsResourceService.listar_para_gerencia(topico.id, current_user.id),
    )


MAX_QUESTION_IMAGE_BYTES = 5 * 1024 * 1024
QUESTION_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


class QuestionImageError(ValueError):
    pass


def _question_image_directory():
    directory = Path(current_app.instance_path) / "question-images"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _save_question_image(upload):
    if upload is None or not upload.filename:
        return None

    data = upload.stream.read(MAX_QUESTION_IMAGE_BYTES + 1)
    if len(data) > MAX_QUESTION_IMAGE_BYTES:
        raise QuestionImageError("Cada imagem deve ter no máximo 5 MB.")

    extension = next(
        (ext for signature, ext in QUESTION_IMAGE_SIGNATURES if data.startswith(signature)),
        None,
    )
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        extension = ".webp"
    if extension is None:
        raise QuestionImageError("Envie uma imagem PNG, JPG, GIF ou WEBP válida.")

    filename = f"{token_hex(16)}{extension}"
    try:
        (_question_image_directory() / filename).write_bytes(data)
    except OSError as erro:
        raise QuestionImageError("Não foi possível salvar a imagem enviada.") from erro
    return filename


def _remove_question_image(filename):
    if filename and Path(filename).name == filename:
        (_question_image_directory() / filename).unlink(missing_ok=True)


@app.route("/fisica/questoes/imagens/<path:filename>")
@login_required
def imagem_questao(filename):
    if Path(filename).name != filename:
        abort(404)
    response = send_from_directory(_question_image_directory(), filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/fisica/materiais/<int:resource_id>/arquivo")
@login_required
def arquivo_material_fisica(resource_id):
    material = db.session.get(PhysicsResource, resource_id)
    if (
        material is None
        or not material.is_active
        or not _pode_ver_material(material, current_user)
        or not material.file_mime_type
        or material.file_data is None
    ):
        abort(404)

    extensao = {
        "application/pdf": "pdf",
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/gif": "gif",
        "image/webp": "webp",
    }.get(material.file_mime_type)
    if extensao is None:
        abort(404)

    response = send_file(
        BytesIO(material.file_data),
        mimetype=material.file_mime_type,
        as_attachment=False,
        download_name=f"material-{material.id}.{extensao}",
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


@app.route(
    "/professor/conteudos/<int:topic_id>/materiais",
    defaults={"resource_id": None},
    methods=["GET", "POST"],
)
@app.route(
    "/professor/conteudos/<int:topic_id>/materiais/<int:resource_id>",
    methods=["GET", "POST"],
)
@professor_required
def gerenciar_materiais_fisica(topic_id, resource_id):
    topico = db.session.get(PhysicsTopic, topic_id)
    if topico is None:
        abort(404)
    material = (
        PhysicsResourceService.buscar_para_gerencia(resource_id, topic_id)
        if resource_id is not None
        else None
    )
    if resource_id is not None and material is None:
        abort(404)
    if material is not None and material.professor_id not in (None, current_user.id):
        abort(404)

    formulario = PhysicsResourceForm(obj=material)
    equipes_ativas = [t for t in TeamService.listar_do_professor(current_user.id) if t.archived_at is None]
    formulario.team_ids.choices = [(t.id, t.nome) for t in equipes_ativas]
    if material is not None and request.method == "GET":
        formulario.team_ids.data = [t.id for t in material.teams]
        if not formulario.team_ids.data and material.team_id:
            formulario.team_ids.data = [material.team_id]
    if formulario.validate_on_submit():
        try:
            PhysicsResourceService.salvar_publico(
                topic_id=topico.id,
                title=formulario.title.data,
                description=formulario.description.data,
                url=formulario.url.data,
                arquivo=formulario.arquivo.data,
                resource=material,
                professor_id=current_user.id,
                team_ids=formulario.team_ids.data,
            )
        except ResourceError as erro:
            if formulario.arquivo.data and formulario.arquivo.data.filename:
                formulario.arquivo.errors.append(str(erro))
            else:
                formulario.url.errors.append(str(erro))
        else:
            flash(
                "Material publicado para as turmas selecionadas." if formulario.team_ids.data
                else "Material publicado para todos os estudantes.", "success"
            )
            return redirect(
                url_for("gerenciar_materiais_fisica", topic_id=topico.id)
            )

    return _pagina_materiais_publicos(topico, formulario, material)


@app.route(
    "/professor/conteudos/<int:topic_id>/materiais/<int:resource_id>/remover",
    methods=["POST"],
)
@professor_required
def remover_material_fisica(topic_id, resource_id):
    topico = db.session.get(PhysicsTopic, topic_id)
    material = PhysicsResourceService.buscar_para_gerencia(resource_id, topic_id)
    formulario = ActionForm()
    if topico is None or material is None:
        abort(404)
    if material.professor_id not in (None, current_user.id):
        abort(404)
    if formulario.validate_on_submit():
        PhysicsResourceService.remover_material(material)
        flash("Material removido da aba de Física.", "success")
    return redirect(url_for("gerenciar_materiais_fisica", topic_id=topic_id))


@app.route("/professor/conteudos/<int:topic_id>/simulados", methods=["GET", "POST"])
@professor_required
def gerenciar_simulados_fisica(topic_id):
    topico = db.session.get(PhysicsTopic, topic_id)
    if topico is None:
        abort(404)
    formulario = QuizForm()
    equipes_ativas = [t for t in TeamService.listar_do_professor(current_user.id) if t.archived_at is None]
    formulario.team_ids.choices = [(t.id, t.nome) for t in equipes_ativas]
    if formulario.validate_on_submit():
        simulado = Quiz(
            topic_id=topico.id,
            title=formulario.title.data.strip(),
            points_per_correct=formulario.points_per_correct.data,
            is_active=formulario.is_active.data,
            professor_id=current_user.id,
            teams=[t for t in equipes_ativas if t.id in formulario.team_ids.data],
        )
        db.session.add(simulado)
        db.session.commit()
        flash("Simulado criado. Agora adicione as questões.", "success")
        return redirect(url_for("editar_simulado_fisica", quiz_id=simulado.id))

    simulados = Quiz.query.filter_by(topic_id=topico.id).order_by(Quiz.id.desc()).all()
    simulados = [q for q in simulados if q.professor_id in (None, current_user.id)]
    return render_template(
        "physics/quizzes.html",
        topico=topico,
        formulario=formulario,
        simulados=simulados,
    )


@app.route("/professor/simulados/<int:quiz_id>", methods=["GET", "POST"])
@professor_required
def editar_simulado_fisica(quiz_id):
    simulado = db.session.get(Quiz, quiz_id)
    if simulado is None or simulado.professor_id not in (None, current_user.id):
        abort(404)
    formulario = QuizForm(obj=simulado)
    equipes_ativas = [t for t in TeamService.listar_do_professor(current_user.id) if t.archived_at is None]
    formulario.team_ids.choices = [(t.id, t.nome) for t in equipes_ativas]
    if request.method == "GET":
        formulario.team_ids.data = [t.id for t in simulado.teams]
    if formulario.validate_on_submit():
        simulado.title = formulario.title.data.strip()
        simulado.points_per_correct = formulario.points_per_correct.data
        simulado.is_active = formulario.is_active.data
        selected = set(formulario.team_ids.data)
        if selected - {t.id for t in equipes_ativas}:
            abort(400)
        simulado.professor_id = current_user.id
        simulado.teams = [t for t in equipes_ativas if t.id in selected]
        db.session.commit()
        flash("Configurações do simulado salvas.", "success")
        return redirect(url_for("editar_simulado_fisica", quiz_id=simulado.id))

    questoes = simulado.questions.order_by(QuizQuestion.position, QuizQuestion.id).all()
    return render_template(
        "physics/quiz_form.html",
        simulado=simulado,
        formulario=formulario,
        questoes=questoes,
    )


@app.route(
    "/professor/simulados/<int:quiz_id>/questoes/nova",
    defaults={"question_id": None},
    methods=["GET", "POST"],
)
@app.route(
    "/professor/simulados/<int:quiz_id>/questoes/<int:question_id>",
    methods=["GET", "POST"],
)
@professor_required
def editar_questao_simulado(quiz_id, question_id):
    simulado = db.session.get(Quiz, quiz_id)
    if simulado is None or simulado.professor_id not in (None, current_user.id):
        abort(404)
    questao = (
        db.session.get(QuizQuestion, question_id)
        if question_id is not None
        else None
    )
    if question_id is not None and (questao is None or questao.quiz_id != simulado.id):
        abort(404)

    formulario = QuizQuestionForm()
    opcoes = (
        questao.options.order_by(QuizOption.position, QuizOption.id).all()
        if questao is not None
        else []
    )
    if request.method == "GET" and questao is not None:
        formulario.prompt.data = questao.prompt
        formulario.explanation.data = questao.explanation
        fields = [
            formulario.option_a,
            formulario.option_b,
            formulario.option_c,
            formulario.option_d,
            formulario.option_e,
        ]
        for field, option in zip(fields, opcoes[:5]):
            field.data = option.text
        correta = next((i + 1 for i, option in enumerate(opcoes[:5]) if option.is_correct), 1)
        formulario.correct_option.data = str(correta)

    if formulario.validate_on_submit():
        fields = [
            formulario.option_a,
            formulario.option_b,
            formulario.option_c,
            formulario.option_d,
            formulario.option_e,
        ]
        image_upload_fields = [
            formulario.prompt_image,
            formulario.option_a_image,
            formulario.option_b_image,
            formulario.option_c_image,
            formulario.option_d_image,
            formulario.option_e_image,
        ]
        correta = int(formulario.correct_option.data or 0)
        alternativa_upload = image_upload_fields[correta] if correta else None
        alternativa_existente = opcoes[correta - 1] if correta <= len(opcoes) and correta else None
        alternativas_sem_conteudo = [
            index
            for index in range(4)
            if not (fields[index].data or "").strip()
            and not (image_upload_fields[index + 1].data and image_upload_fields[index + 1].data.filename)
            and not (index < len(opcoes) and opcoes[index].image_filename)
        ]
        if alternativas_sem_conteudo:
            for index in alternativas_sem_conteudo:
                fields[index].errors.append("Preencha o texto ou envie uma imagem para esta alternativa.")
        elif correta == 0:
            formulario.correct_option.errors.append("Marque a alternativa correta.")
        elif not (fields[correta - 1].data or "").strip() and not (
            alternativa_upload.data and alternativa_upload.data.filename
        ) and not (alternativa_existente and alternativa_existente.image_filename):
            formulario.correct_option.errors.append(
                "Preencha o texto ou envie uma imagem para a alternativa correta."
            )
        elif questao is not None and len(opcoes) >= 5 and not (
            (formulario.option_e.data or "").strip()
            or (formulario.option_e_image.data and formulario.option_e_image.data.filename)
            or opcoes[4].image_filename
        ):
            formulario.option_e.errors.append(
                "Esta questão já possui alternativa E; preencha-a para manter a questão salva."
            )
        else:
            new_images = {}
            for index, field in enumerate(image_upload_fields):
                if not field.data or not field.data.filename:
                    continue
                try:
                    new_images[index] = _save_question_image(field.data)
                except QuestionImageError as erro:
                    field.errors.append(str(erro))

            if any(field.errors for field in image_upload_fields):
                for filename in new_images.values():
                    _remove_question_image(filename)
            else:
                previous_images = [
                    questao.image_filename if questao is not None else None,
                    *(option.image_filename for option in opcoes),
                ]
                quiz_id_for_log = simulado.id
                try:
                    if questao is None:
                        questao = QuizQuestion(
                            quiz_id=simulado.id,
                            prompt=formulario.prompt.data.strip(),
                            explanation=(formulario.explanation.data or "").strip() or None,
                            position=simulado.questions.count() + 1,
                        )
                        db.session.add(questao)
                        db.session.flush()

                    questao.prompt = formulario.prompt.data.strip()
                    questao.explanation = (formulario.explanation.data or "").strip() or None
                    questao.position = questao.position or simulado.questions.count()
                    if 0 in new_images:
                        questao.image_filename = new_images[0]

                    for index, field in enumerate(fields):
                        texto = (field.data or "").strip()
                        tem_imagem = bool(
                            new_images.get(index + 1)
                            or (index < len(opcoes) and opcoes[index].image_filename)
                        )
                        if index == 4 and not texto and not tem_imagem:
                            continue
                        if index < len(opcoes):
                            option = opcoes[index]
                        else:
                            option = QuizOption(question_id=questao.id, position=index + 1)
                            db.session.add(option)
                        option.text = texto
                        option.position = index + 1
                        option.is_correct = correta == index + 1
                        if index + 1 in new_images:
                            option.image_filename = new_images[index + 1]

                    db.session.commit()
                except SQLAlchemyError:
                    db.session.rollback()
                    current_app.logger.exception(
                        "Falha ao salvar questão do simulado %s", quiz_id_for_log
                    )
                    for filename in new_images.values():
                        _remove_question_image(filename)
                    flash("Não foi possível salvar a questão. Tente novamente.", "danger")
                else:
                    current_images = {questao.image_filename}
                    current_images.update(
                        option.image_filename
                        for option in questao.options.all()
                        if option.image_filename
                    )
                    for filename in previous_images:
                        if filename and filename not in current_images:
                            _remove_question_image(filename)
                    flash("Questão salva.", "success")
                    return redirect(url_for("editar_simulado_fisica", quiz_id=simulado.id))

    return render_template(
        "physics/question_form.html",
        simulado=simulado,
        questao=questao,
        formulario=formulario,
        imagens_opcoes=[
            opcoes[index].image_filename if index < len(opcoes) else None
            for index in range(5)
        ],
    )


@app.route("/fisica/simulados/<int:quiz_id>", methods=["GET", "POST"])
@student_required
def responder_simulado(quiz_id):
    simulado = Quiz.query.filter_by(id=quiz_id, is_active=True).first_or_404()
    if not _pode_ver_simulado(simulado, current_user):
        abort(404)
    conclusao = QuizCompletion.query.filter_by(student_id=current_user.id, quiz_id=simulado.id).first()
    if conclusao:
        tentativa = db.session.get(QuizAttempt, conclusao.attempt_id)
        questoes = simulado.questions.order_by(QuizQuestion.position, QuizQuestion.id).all()
        respostas = {
            resposta.question_id: resposta
            for resposta in QuizAnswer.query.filter_by(attempt_id=conclusao.attempt_id).all()
        }
        detalhes_respostas = []
        for questao in questoes:
            resposta = respostas.get(questao.id)
            opcoes = questao.options.order_by(QuizOption.position, QuizOption.id).all()
            marcada = db.session.get(QuizOption, resposta.selected_option_id) if resposta and resposta.selected_option_id else None
            correta = next((opcao for opcao in opcoes if opcao.is_correct), None)
            detalhes_respostas.append({
                "questao": questao,
                "marcada": marcada,
                "correta": correta,
                "explicacao": questao.explanation,
                "acertou": bool(resposta and resposta.is_correct),
            })
        return render_template(
            "physics/quiz_take.html",
            simulado=simulado,
            questoes=questoes,
            formulario_acao=ActionForm(),
            respostas_marcadas={},
            resultado={
                "correct_count": tentativa.correct_count,
                "question_count": tentativa.question_count,
                "points_awarded": conclusao.points_awarded,
            },
            detalhes_respostas=detalhes_respostas,
        )
    questoes = simulado.questions.order_by(QuizQuestion.position, QuizQuestion.id).all()
    if not questoes:
        flash("Este simulado ainda não tem questões.", "warning")
        return redirect(url_for("topico_fisica", slug=simulado.topic.slug))

    formulario_acao = ActionForm()
    respostas_marcadas = {
        questao.id: request.form.get(f"question_{questao.id}")
        for questao in questoes
    } if request.method == "POST" else {}
    if request.method == "POST" and formulario_acao.validate_on_submit():
        faltantes = [
            questao for questao in questoes
            if not respostas_marcadas.get(questao.id)
        ]
        if faltantes:
            flash("Responda a todas as questões antes de enviar.", "warning")
        else:
            try:
                tentativa = QuizService.iniciar_tentativa(current_user.id, simulado.id)
                resultado = QuizService.enviar_respostas(
                    tentativa.id,
                    current_user.id,
                    respostas_marcadas,
                )
            except QuizError as erro:
                flash(str(erro), "warning")
            else:
                detalhes_respostas = []
                for questao in questoes:
                    opcoes = questao.options.order_by(QuizOption.position, QuizOption.id).all()
                    marcada = next(
                        (opcao for opcao in opcoes if str(opcao.id) == respostas_marcadas[questao.id]),
                        None,
                    )
                    correta = next((opcao for opcao in opcoes if opcao.is_correct), None)
                    detalhes_respostas.append({
                        "questao": questao,
                        "marcada": marcada,
                        "correta": correta,
                        "explicacao": questao.explanation,
                        "acertou": bool(marcada and marcada.is_correct),
                    })
                return render_template(
                    "physics/quiz_take.html",
                    simulado=simulado,
                    questoes=questoes,
                    formulario_acao=formulario_acao,
                    respostas_marcadas={},
                    resultado=resultado,
                    detalhes_respostas=detalhes_respostas,
                )

    return render_template(
        "physics/quiz_take.html",
        simulado=simulado,
        questoes=questoes,
        formulario_acao=formulario_acao,
        respostas_marcadas=respostas_marcadas,
        resultado=None,
        detalhes_respostas=[],
    )


# ---------------------------------------------------------------------------
# Tarefas
#   /tarefas               -> página (HTML renderizado pelo Jinja)
#   /api/tarefas/...       -> rotas JSON chamadas via AJAX (fetch) pela página
# ---------------------------------------------------------------------------

def _resposta_tarefa(task, status=200, points_awarded=0):
    """JSON com a tarefa, o card já renderizado (Jinja) e os contadores."""
    return jsonify(
        ok=True,
        task=task.to_dict(),
        html=render_template("tasks/_task_card.html", t=task),
        counts=TaskService.contar(current_user.id),
        points_total=PointsService.total(current_user.id),
        points_awarded=points_awarded,
    ), status


def _erros_do_formulario(formulario):
    erros = {campo: msgs[:1] for campo, msgs in formulario.errors.items()}
    return jsonify(ok=False, errors=erros), 400


def _tarefa_ou_404(task_id):
    return TaskService.buscar(task_id, current_user.id)


def _tarefa_nao_encontrada():
    return jsonify(ok=False, error="Tarefa não encontrada."), 404


@app.route("/tarefas")
@student_required
def tarefas():
    return render_template(
        "tasks/index.html",
        tasks=TaskService.listar(current_user.id),
        counts=TaskService.contar(current_user.id),
        prioridades=Task.PRIORIDADES,
        status_opcoes=Task.STATUS,
    )


@app.route("/api/tarefas", methods=["POST"])
@api_student_required
def api_criar_tarefa():
    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, error="Envie os dados em formato JSON."), 400

    formulario = TaskForm()
    if not formulario.validate():
        return _erros_do_formulario(formulario)

    task = TaskService.criar(current_user.id, formulario)
    return _resposta_tarefa(task, 201)


@app.route("/api/tarefas/<int:task_id>", methods=["PUT"])
@api_student_required
def api_editar_tarefa(task_id):
    task = _tarefa_ou_404(task_id)
    if task is None:
        return _tarefa_nao_encontrada()

    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, error="Envie os dados em formato JSON."), 400

    formulario = TaskForm()
    if not formulario.validate():
        return _erros_do_formulario(formulario)

    TaskService.atualizar(task, formulario)
    return _resposta_tarefa(task)


@app.route("/api/tarefas/<int:task_id>/concluir", methods=["PATCH"])
@api_student_required
def api_alternar_tarefa(task_id):
    task = _tarefa_ou_404(task_id)
    if task is None:
        return _tarefa_nao_encontrada()

    task, points_awarded = TaskService.alternar_conclusao(task)
    return _resposta_tarefa(task, points_awarded=points_awarded)


@app.route("/api/tarefas/<int:task_id>", methods=["DELETE"])
@api_student_required
def api_excluir_tarefa(task_id):
    task = _tarefa_ou_404(task_id)
    if task is None:
        return _tarefa_nao_encontrada()

    TaskService.remover(task)
    return jsonify(ok=True, counts=TaskService.contar(current_user.id))


# ---------------------------------------------------------------------------
# Metas globais
#   /metas                      -> página (HTML renderizado pelo Jinja)
#   /api/metas/<key>/resgatar   -> resgata os degraus atingidos de uma meta
#
# O catálogo de metas é igual para todos os alunos (ver GoalCatalog.py) e o
# progresso é calculado a partir da atividade do aluno na plataforma.
# ---------------------------------------------------------------------------

@app.before_request
def registrar_acesso_diario():
    """Alimenta a meta de presença: no máximo uma escrita por dia por sessão."""
    if request.endpoint in (None, "static") or not current_user.is_authenticated:
        return
    usuario = current_user._get_current_object()
    if not isinstance(usuario, Student):
        return
    hoje = datetime.now(FUSO).date()
    if session.get("ultimo_acesso") == hoje.isoformat():
        return
    GoalService.registrar_acesso(usuario.id, hoje)
    session["ultimo_acesso"] = hoje.isoformat()


def _resposta_metas(points_awarded=0):
    return jsonify(
        ok=True,
        html=render_template("goals/_lista.html", metas=GoalService.listar(current_user.id)),
        counts=GoalService.contar(current_user.id),
        points_total=PointsService.total(current_user.id),
        points_awarded=points_awarded,
    )


@app.route("/metas")
@student_required
def metas():
    return render_template(
        "goals/index.html",
        metas=GoalService.listar(current_user.id),
        counts=GoalService.contar(current_user.id),
    )


@app.route("/api/metas/<key>/resgatar", methods=["POST"])
@api_student_required
def api_resgatar_meta(key):
    try:
        pontos = GoalService.resgatar(current_user.id, key)
    except GoalError as erro:
        return jsonify(ok=False, error=str(erro)), 409
    return _resposta_metas(points_awarded=pontos)


# ---------------------------------------------------------------------------
# Cronograma
#   /cronograma            -> página (HTML renderizado pelo Jinja)
#   /api/cronograma/...    -> rotas JSON chamadas via AJAX (fetch) pela página
#
# Diferente de Tarefas, a resposta da API traz o QUADRO inteiro já
# renderizado (grade da semana + lista por dia), porque adicionar ou mover um
# bloco muda a posição de vários elementos na tela.
# ---------------------------------------------------------------------------

MSG_CONFLITO = "Conflito de horário com outro bloco neste dia."


def _contexto_cronograma():
    itens = ScheduleService.listar(current_user.id)
    return dict(
        total=len(itens),
        por_dia=ScheduleService.agrupar_por_dia(itens),
        dias=ScheduleItem.DIAS,
        horas=range(ScheduleItem.GRADE_INICIO.hour, ScheduleItem.GRADE_FIM.hour),
        altura_hora=ScheduleItem.ALTURA_HORA,
        hoje=date.today().weekday(),
    )


def _resposta_cronograma(item=None, status=200):
    dados = dict(
        ok=True,
        html=render_template("schedule/_board.html", **_contexto_cronograma()),
        counts=ScheduleService.contar(current_user.id),
    )
    if item is not None:
        dados["item"] = item.to_dict()
    return jsonify(dados), status


def _bloco_nao_encontrado():
    return jsonify(ok=False, error="Horário não encontrado."), 404


@app.route("/cronograma")
@student_required
def cronograma():
    return render_template(
        "schedule/index.html",
        cores=ScheduleItem.CORES,
        **_contexto_cronograma(),
    )


@app.route("/api/cronograma", methods=["POST"])
@api_student_required
def api_criar_horario():
    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, error="Envie os dados em formato JSON."), 400

    formulario = ScheduleForm()
    if not formulario.validate():
        return _erros_do_formulario(formulario)
    if ScheduleService.tem_conflito(current_user.id, formulario):
        return jsonify(ok=False, error=MSG_CONFLITO), 409

    item = ScheduleService.criar(current_user.id, formulario)
    return _resposta_cronograma(item, 201)


@app.route("/api/cronograma/<int:item_id>", methods=["PUT"])
@api_student_required
def api_editar_horario(item_id):
    item = ScheduleService.buscar(item_id, current_user.id)
    if item is None:
        return _bloco_nao_encontrado()

    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, error="Envie os dados em formato JSON."), 400

    formulario = ScheduleForm()
    if not formulario.validate():
        return _erros_do_formulario(formulario)
    # ignora o próprio bloco: editar sem mudar o horário não pode dar conflito
    if ScheduleService.tem_conflito(current_user.id, formulario, ignorar_id=item.id):
        return jsonify(ok=False, error=MSG_CONFLITO), 409

    ScheduleService.atualizar(item, formulario)
    return _resposta_cronograma(item)


@app.route("/api/cronograma/<int:item_id>", methods=["DELETE"])
@api_student_required
def api_excluir_horario(item_id):
    item = ScheduleService.buscar(item_id, current_user.id)
    if item is None:
        return _bloco_nao_encontrado()

    ScheduleService.remover(item)
    return _resposta_cronograma()


# ---------------------------------------------------------------------------
# Pontos (mostrados no topo e na barra lateral de todas as telas do aluno)
# ---------------------------------------------------------------------------

@app.context_processor
def injetar_pontos():
    """Deixa a variável `pontos_total` disponível em todos os templates."""
    usuario = current_user._get_current_object() if current_user else None
    if isinstance(usuario, Student):
        return {"pontos_total": PointsService.total(usuario.id), "para_local": para_local}
    return {"pontos_total": 0, "para_local": para_local}


# ---------------------------------------------------------------------------
# Pomodoro
#   /pomodoro                      -> página (o cronômetro roda no navegador)
#   /api/pomodoro/iniciar          -> abre uma sessão de foco no servidor
#   /api/pomodoro/<id>/concluir    -> confere o tempo e dá os pontos
#   /api/pomodoro/<id>/cancelar    -> descarta a sessão (reiniciar / trocar de modo)
# ---------------------------------------------------------------------------

def _sessao_nao_encontrada():
    return jsonify(ok=False, error="Sessão não encontrada."), 404


def _historico_html():
    return render_template(
        "pomodoro/_history.html", sessoes=PomodoroService.ultimas(current_user.id)
    )


@app.route("/pomodoro")
@student_required
def pomodoro():
    return render_template(
        "pomodoro/index.html",
        hoje=PomodoroService.resumo_do_dia(current_user.id),
        sessoes=PomodoroService.ultimas(current_user.id),
        limites=PomodoroSession,
    )


@app.route("/api/pomodoro/ativa", methods=["GET"])
@api_student_required
def api_sessao_ativa_pomodoro():
    sessao = (
        PomodoroSession.query.filter_by(
            student_id=current_user.id, status="em_andamento"
        )
        .order_by(PomodoroSession.started_at.desc(), PomodoroSession.id.desc())
        .first()
    )
    if sessao is None:
        return jsonify(ok=True, active=False)

    agora = agora_utc()
    decorrido = (agora - sessao.started_at).total_seconds()
    if sessao.tempo_completo(agora):
        try:
            pontos = PomodoroService.concluir(sessao, agora=agora)
        except SessaoJaEncerrada:
            return jsonify(ok=True, active=False)
        return jsonify(
            ok=True,
            active=False,
            completed=True,
            points_awarded=pontos,
            points_total=PointsService.total(current_user.id),
            today=PomodoroService.resumo_do_dia(current_user.id),
            history_html=_historico_html(),
        )

    restante = max(1, ceil(sessao.minutes * 60 - decorrido))
    return jsonify(
        ok=True,
        active=True,
        session={"id": sessao.id, "minutes": sessao.minutes},
        remaining_seconds=restante,
    )


@app.route("/api/pomodoro/iniciar", methods=["POST"])
@api_student_required
def api_iniciar_pomodoro():
    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, error="Envie os dados em formato JSON."), 400

    formulario = PomodoroForm()
    if not formulario.validate():
        return _erros_do_formulario(formulario)

    sessao = PomodoroService.iniciar(current_user.id, formulario.minutos)
    return jsonify(ok=True, session=sessao.to_dict()), 201


@app.route("/api/pomodoro/<int:sessao_id>/concluir", methods=["POST"])
@api_student_required
def api_concluir_pomodoro(sessao_id):
    sessao = PomodoroService.buscar(sessao_id, current_user.id)
    if sessao is None:
        return _sessao_nao_encontrada()

    try:
        pontos = PomodoroService.concluir(sessao)
    except SessaoJaEncerrada as erro:
        return jsonify(ok=False, error=str(erro)), 409
    except PomodoroError as erro:
        return jsonify(ok=False, error=str(erro)), 422

    return jsonify(
        ok=True,
        points_awarded=pontos,
        points_total=PointsService.total(current_user.id),
        today=PomodoroService.resumo_do_dia(current_user.id),
        history_html=_historico_html(),
    )


@app.route("/api/pomodoro/<int:sessao_id>/cancelar", methods=["POST"])
@api_student_required
def api_cancelar_pomodoro(sessao_id):
    sessao = PomodoroService.buscar(sessao_id, current_user.id)
    if sessao is None:
        return _sessao_nao_encontrada()

    PomodoroService.cancelar(sessao)
    return jsonify(ok=True)


# ---------------------------------------------------------------------------
# Quizzes: API para servir questões, registrar tentativas e pontuar a primeira
# resposta de cada aluno para cada questão.
# ---------------------------------------------------------------------------

@app.route("/api/quizzes/<int:quiz_id>")
@api_student_required
def api_obter_quiz(quiz_id):
    quiz = Quiz.query.filter_by(id=quiz_id, is_active=True).first()
    if quiz is None or not _pode_ver_simulado(quiz, current_user):
        return jsonify(ok=False, error="Quiz não encontrado."), 404

    questoes = QuizQuestion.query.filter_by(quiz_id=quiz.id).order_by(QuizQuestion.position).all()
    return jsonify(
        ok=True,
        quiz={
            "id": quiz.id,
            "title": quiz.title,
            "points_per_correct": quiz.points_per_correct,
            "topic": {
                "id": quiz.topic.id,
                "title": quiz.topic.title,
                "unit": {"id": quiz.topic.unit.id, "name": quiz.topic.unit.name},
            },
            "questions": [
                {
                    "id": question.id,
                    "prompt": question.prompt,
                    "image_url": url_for("imagem_questao", filename=question.image_filename)
                    if question.image_filename
                    else None,
                    "position": question.position,
                    "options": [
                        {
                            "id": option.id,
                            "text": option.text,
                            "image_url": url_for("imagem_questao", filename=option.image_filename)
                            if option.image_filename
                            else None,
                            "position": option.position,
                        }
                        for option in question.options.all()
                    ],
                }
                for question in questoes
            ],
        },
    )


@app.route("/api/quizzes/<int:quiz_id>/tentativas", methods=["POST"])
@api_student_required
def api_iniciar_tentativa_quiz(quiz_id):
    if not isinstance(request.get_json(silent=True), dict):
        return jsonify(ok=False, error="Envie os dados em formato JSON."), 400
    try:
        tentativa = QuizService.iniciar_tentativa(current_user.id, quiz_id)
    except QuizError as erro:
        return jsonify(ok=False, error=str(erro)), 404
    return jsonify(ok=True, attempt_id=tentativa.id, started_at=tentativa.started_at), 201


@app.route("/api/quizzes/tentativas/<int:attempt_id>/respostas", methods=["POST"])
@api_student_required
def api_enviar_respostas_quiz(attempt_id):
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict) or not isinstance(dados.get("answers"), dict):
        return jsonify(ok=False, error="Envie as respostas em um objeto JSON `answers`."), 400
    try:
        resultado = QuizService.enviar_respostas(
            attempt_id=attempt_id,
            student_id=current_user.id,
            respostas=dados["answers"],
        )
    except QuizError as erro:
        return jsonify(ok=False, error=str(erro)), 422

    resultado["points_total"] = PointsService.total(current_user.id)
    return jsonify(ok=True, result=resultado)
