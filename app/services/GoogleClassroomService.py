import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken

from app import db
from app.models.google_classroom import GoogleClassroomConnection


AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_ROOT = "https://classroom.googleapis.com/v1"
SCOPES = (
    "openid email profile "
    "https://www.googleapis.com/auth/classroom.courses.readonly "
    "https://www.googleapis.com/auth/classroom.rosters.readonly "
    "https://www.googleapis.com/auth/classroom.profile.emails"
)


class GoogleClassroomError(ValueError):
    pass


class GoogleClassroomService:
    @staticmethod
    def _credentials():
        client_id = os.getenv("GOOGLE_CLASSROOM_CLIENT_ID", "").strip()
        client_secret = os.getenv("GOOGLE_CLASSROOM_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise GoogleClassroomError(
                "Configure GOOGLE_CLASSROOM_CLIENT_ID e GOOGLE_CLASSROOM_CLIENT_SECRET no arquivo .env."
            )
        return client_id, client_secret

    @staticmethod
    def _cipher():
        key = os.getenv("GOOGLE_TOKEN_ENCRYPTION_KEY", "").strip()
        if not key:
            raise GoogleClassroomError(
                "Configure GOOGLE_TOKEN_ENCRYPTION_KEY no arquivo .env para proteger o acesso Google."
            )
        try:
            return Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as erro:
            raise GoogleClassroomError("A chave GOOGLE_TOKEN_ENCRYPTION_KEY não é válida.") from erro

    @staticmethod
    def authorization_url(redirect_uri, state):
        client_id, _ = GoogleClassroomService._credentials()
        GoogleClassroomService._cipher()
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(params)}"

    @staticmethod
    def conectar(professor_id, code, redirect_uri):
        client_id, client_secret = GoogleClassroomService._credentials()
        response = requests.post(TOKEN_URL, data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }, timeout=20)
        if not response.ok:
            raise GoogleClassroomError("O Google não autorizou a conexão. Tente conectar novamente.")
        payload = response.json()
        if not payload.get("access_token"):
            raise GoogleClassroomError("O Google não retornou uma credencial de acesso.")
        cipher = GoogleClassroomService._cipher()
        connection = GoogleClassroomConnection.query.filter_by(professor_id=professor_id).first()
        if connection is None:
            connection = GoogleClassroomConnection(professor_id=professor_id)
        connection.access_token_encrypted = cipher.encrypt(payload["access_token"].encode()).decode()
        refresh_token = payload.get("refresh_token")
        if refresh_token:
            connection.refresh_token_encrypted = cipher.encrypt(refresh_token.encode()).decode()
        connection.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
            seconds=max(60, int(payload.get("expires_in", 3600)) - 60)
        )
        db.session.add(connection)
        db.session.commit()
        return connection

    @staticmethod
    def _token(connection):
        cipher = GoogleClassroomService._cipher()
        try:
            access_token = cipher.decrypt(connection.access_token_encrypted.encode()).decode()
        except (InvalidToken, ValueError) as erro:
            raise GoogleClassroomError("Não foi possível ler a credencial Google protegida.") from erro
        if connection.expires_at > datetime.utcnow():
            return access_token
        if not connection.refresh_token_encrypted:
            raise GoogleClassroomError("A conexão Google expirou. Conecte a conta novamente.")
        try:
            refresh_token = cipher.decrypt(connection.refresh_token_encrypted.encode()).decode()
        except (InvalidToken, ValueError) as erro:
            raise GoogleClassroomError("Não foi possível ler a credencial Google protegida.") from erro
        client_id, client_secret = GoogleClassroomService._credentials()
        try:
            response = requests.post(TOKEN_URL, data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }, timeout=20)
        except requests.RequestException as erro:
            raise GoogleClassroomError("Não foi possível renovar a conexão Google agora.") from erro
        if not response.ok:
            raise GoogleClassroomError("A conexão Google expirou. Conecte a conta novamente.")
        payload = response.json()
        connection.access_token_encrypted = cipher.encrypt(payload["access_token"].encode()).decode()
        connection.expires_at = datetime.utcnow() + timedelta(
            seconds=max(60, int(payload.get("expires_in", 3600)) - 60)
        )
        db.session.commit()
        return payload["access_token"]

    @staticmethod
    def _get(connection, path, params=None):
        try:
            response = requests.get(
                f"{API_ROOT}/{path.lstrip('/')}",
                params=params or {},
                headers={"Authorization": f"Bearer {GoogleClassroomService._token(connection)}"},
                timeout=20,
            )
        except requests.RequestException as erro:
            raise GoogleClassroomError("Não foi possível acessar o Google Sala de Aula agora.") from erro
        if response.status_code == 401:
            raise GoogleClassroomError("A conexão Google expirou. Conecte a conta novamente.")
        if not response.ok:
            raise GoogleClassroomError("O Google não permitiu consultar essa turma ou lista de estudantes.")
        return response.json()

    @staticmethod
    def listar_turmas(connection):
        courses = []
        token = None
        while True:
            params = {"courseStates": "ACTIVE", "pageSize": 100}
            if token:
                params["pageToken"] = token
            page = GoogleClassroomService._get(connection, "courses", params)
            courses.extend(page.get("courses", []))
            token = page.get("nextPageToken")
            if not token:
                return courses

    @staticmethod
    def buscar_turma(connection, course_id):
        return GoogleClassroomService._get(connection, f"courses/{course_id}")

    @staticmethod
    def listar_estudantes(connection, course_id):
        students = []
        token = None
        while True:
            params = {"pageSize": 100}
            if token:
                params["pageToken"] = token
            page = GoogleClassroomService._get(
                connection, f"courses/{course_id}/students", params
            )
            students.extend(page.get("students", []))
            token = page.get("nextPageToken")
            if not token:
                return students
