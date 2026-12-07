from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Optional, ValidationError


class ChangePasswordForm(FlaskForm):
    senha_atual = PasswordField(
        "Senha atual",
        validators=[DataRequired(message="Informe sua senha atual.")],
    )
    nova_senha = PasswordField(
        "Nova senha",
        validators=[
            DataRequired(message="Informe a nova senha."),
            Length(min=6, message="A senha deve ter pelo menos 6 caracteres."),
        ],
    )
    confirmar_senha = PasswordField(
        "Confirmar nova senha",
        validators=[
            DataRequired(message="Confirme a nova senha."),
            EqualTo("nova_senha", message="As senhas não coincidem."),
        ],
    )
    submit = SubmitField("Alterar senha")


class DeleteAccountForm(FlaskForm):
    senha = PasswordField("Sua senha (se a conta tiver uma)", validators=[Optional()])
    confirmacao = StringField(
        "Digite EXCLUIR para confirmar",
        validators=[DataRequired(message="Digite EXCLUIR para confirmar.")],
    )

    def validate_confirmacao(self, field):
        if (field.data or "").strip().upper() != "EXCLUIR":
            raise ValidationError("Digite exatamente EXCLUIR para confirmar.")