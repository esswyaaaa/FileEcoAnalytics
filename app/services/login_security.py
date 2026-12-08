
"""Защита авторизации от перебора паролей."""

from collections import deque
from math import ceil
from threading import RLock
from time import monotonic

from flask import current_app, request


class LoginRateLimiter:
    """Потокобезопасный учёт попыток авторизации."""

    def __init__(self):

        self._attempts = {}
        self._lock = RLock()

    def _cleanup(self, now, window):

        expired_keys = []

        for key, attempts in self._attempts.items():

            while (
                attempts
                and now - attempts[0] >= window
            ):
                attempts.popleft()

            if not attempts:
                expired_keys.append(key)

        for key in expired_keys:
            self._attempts.pop(key, None)

    def check_and_record(
        self,
        ip_address,
        username,
        account_limit,
        ip_limit,
        window,
    ):
        """Проверка лимитов и резервирование попытки."""

        with self._lock:

            now = monotonic()

            self._cleanup(now, window)

            account_key = (
                "account",
                ip_address,
                username,
            )

            ip_key = (
                "ip",
                ip_address,
            )

            retry_after = 0

            for key, limit in (
                (account_key, account_limit),
                (ip_key, ip_limit),
            ):

                attempts = self._attempts.get(key)

                if attempts and len(attempts) >= limit:

                    remaining = (
                        window - (now - attempts[0])
                    )

                    retry_after = max(
                        retry_after,
                        ceil(remaining),
                    )

            if retry_after > 0:
                return retry_after, None

            for key in (account_key, ip_key):

                self._attempts.setdefault(
                    key,
                    deque(),
                ).append(now)

            return 0, now

    def clear_success(
        self,
        ip_address,
        username,
        attempt,
    ):
        """Сброс счётчика после успешного входа."""

        if attempt is None:
            return

        with self._lock:

            account_key = (
                "account",
                ip_address,
                username,
            )

            ip_key = (
                "ip",
                ip_address,
            )

            self._attempts.pop(
                account_key,
                None,
            )

            attempts = self._attempts.get(ip_key)

            if attempts:

                try:
                    attempts.remove(attempt)

                except ValueError:
                    pass

                if not attempts:

                    self._attempts.pop(
                        ip_key,
                        None,
                    )


def init_login_security(app):
    """Инициализация защиты авторизации."""

    app.extensions["login_rate_limiter"] = (
        LoginRateLimiter()
    )


def get_client_ip():
    """Получение IP-адреса клиента."""

    return request.remote_addr or "unknown"


def check_login_attempt(username):
    """Проверка возможности выполнения входа."""

    if not current_app.config.get(
        "LOGIN_RATE_LIMIT_ENABLED",
        True,
    ):
        return 0, None

    limiter = current_app.extensions[
        "login_rate_limiter"
    ]

    return limiter.check_and_record(
        ip_address=get_client_ip(),
        username=username,
        account_limit=current_app.config[
            "LOGIN_MAX_FAILED_ATTEMPTS"
        ],
        ip_limit=current_app.config[
            "LOGIN_MAX_IP_ATTEMPTS"
        ],
        window=current_app.config[
            "LOGIN_RATE_LIMIT_WINDOW"
        ],
    )


def clear_login_attempts(username, attempt):
    """Очистка счётчика после успешного входа."""

    limiter = current_app.extensions[
        "login_rate_limiter"
    ]

    limiter.clear_success(
        ip_address=get_client_ip(),
        username=username,
        attempt=attempt,
    )
