from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from services.api.schemas import Login, Token, User
from services.api.uow import UoWFactory
from shared.errors import ApiError
from shared.time import utc_now

PASSWORD_HASHER = PasswordHasher()
TOKEN_TTL = 3600
ISSUER = "inventory-api"
AUDIENCE = "inventory-clients"


class AuthService:
    def __init__(self, uow: UoWFactory, private_key_file: Path):
        self.uow = uow
        key = load_pem_private_key(private_key_file.read_bytes(), password=None)
        if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
            raise ValueError("A PEM RSA signing key of at least 2048 bits is required")
        self.private_key = key
        self.public_key = key.public_key()
        self.dummy_hash = PASSWORD_HASHER.hash(token_urlsafe(32))
        self.attempts: dict[str, int] = {}
        self.minute = -1
        self.lock = Lock()

    def login(self, body: Login, address: str) -> Token:
        self.limit_attempts(address)
        with self.uow() as uow:
            user = uow.registry.user_by_name(body.username)
            try:
                PASSWORD_HASHER.verify(
                    user.password_hash if user else self.dummy_hash, body.password
                )
            except (VerificationError, InvalidHashError):
                raise ApiError(401, "Неверный логин или пароль.") from None
            if user is None or not user.is_active:
                raise ApiError(401, "Неверный логин или пароль.")
            now = int(utc_now().timestamp())
            token = jwt.encode(
                {
                    "sub": str(user.id),
                    "iss": ISSUER,
                    "aud": AUDIENCE,
                    "iat": now,
                    "exp": now + TOKEN_TTL,
                },
                self.private_key,
                algorithm="RS256",
            )
        return Token(access_token=token, expires_in=TOKEN_TTL)

    def authenticate(self, token: str) -> User:
        try:
            claims = jwt.decode(
                token,
                self.public_key,
                algorithms=["RS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["sub", "iss", "aud", "iat", "exp"]},
            )
            user_id = UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
            raise ApiError(401, "Войдите снова, чтобы продолжить.") from None
        with self.uow() as uow:
            user = uow.registry.user(user_id)
            if user is None or not user.is_active:
                raise ApiError(401, "Войдите снова, чтобы продолжить.")
            return User.model_validate(user)

    def limit_attempts(self, address: str) -> None:
        # shortcut: a process-local limit for the single API worker, share it before scaling out.
        minute = int(monotonic() // 60)
        with self.lock:
            if minute != self.minute:
                self.attempts.clear()
                self.minute = minute
            attempts = self.attempts.get(address, 0)
            if attempts >= 10:
                raise ApiError(
                    503,
                    "Слишком много попыток входа. Повторите через минуту.",
                    retry_after=60,
                )
            self.attempts[address] = attempts + 1
