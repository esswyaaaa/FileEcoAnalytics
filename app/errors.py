
from flask import current_app
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException

from app.extensions import db


ERROR_MESSAGES = {
    400: (
        "Некорректный запрос",
        "Сервер не смог обработать отправленный запрос.",
        "Проверьте введённые данные и повторите операцию."
    ),
    403: (
        "Доступ запрещён",
        "У вас недостаточно прав для выполнения этой операции.",
        "При необходимости обратитесь к администратору системы."
    ),
    404: (
        "Страница не найдена",
        "Запрашиваемая страница не существует или была перемещена.",
        "Проверьте адрес страницы или вернитесь на главную."
    ),
    405: (
        "Недопустимый метод запроса",
        "Выбранный способ выполнения операции не поддерживается.",
        "Вернитесь на главную страницу и повторите операцию."
    ),
    413: (
        "Превышен размер запроса",
        "Размер отправленных данных превышает допустимое ограничение.",
        "Уменьшите объём отправляемых данных и повторите попытку."
    ),
    500: (
        "Внутренняя ошибка сервера",
        "При обработке запроса произошла непредвиденная ошибка.",
        "Повторите попытку позднее. Если проблема сохраняется, "
        "обратитесь к администратору."
    ),
    503: (
        "Сервис временно недоступен",
        "В данный момент система не может выполнить запрос.",
        "Попробуйте повторить операцию позднее."
    )
}


def render_error_page(
    error_code,
    error_title,
    error_message,
    error_recommendation
):
    """Формирование страницы ошибки без загрузки пользователя."""

    template = current_app.jinja_env.get_template(
        "errors/error.html"
    )

    return template.render(
        error_code=error_code,
        error_title=error_title,
        error_message=error_message,
        error_recommendation=error_recommendation
    )


def register_error_handlers(app):
    """Регистрация централизованных обработчиков ошибок."""

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        """Обработка ошибок CSRF-защиты."""

        return render_error_page(
            error_code=400,
            error_title="Ошибка безопасности запроса",
            error_message=(
                "Защитный токен формы отсутствует, "
                "недействителен или срок его действия истёк."
            ),
            error_recommendation=(
                "Вернитесь на нужную страницу, обновите её "
                "и повторите отправку формы."
            )
        ), 400

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        """Обработка стандартных HTTP-ошибок."""

        code = error.code or 500

        title, message, recommendation = ERROR_MESSAGES.get(
            code,
            (
                "Ошибка выполнения запроса",
                "Не удалось выполнить запрошенную операцию.",
                "Повторите попытку или обратитесь к администратору."
            )
        )

        response = error.get_response()

        response.set_data(
            render_error_page(
                error_code=code,
                error_title=title,
                error_message=message,
                error_recommendation=recommendation
            )
        )

        response.content_type = "text/html; charset=utf-8"

        return response

    @app.errorhandler(500)
    def handle_internal_error(error):
        """Обработка внутренних ошибок приложения."""

        try:
            db.session.remove()

        except Exception:
            current_app.logger.exception(
                "Не удалось освободить сессию базы данных."
            )

        title, message, recommendation = ERROR_MESSAGES[500]

        return render_error_page(
            error_code=500,
            error_title=title,
            error_message=message,
            error_recommendation=recommendation
        ), 500
