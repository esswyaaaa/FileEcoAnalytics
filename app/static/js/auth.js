/* ==================================================
   FileEco Analytics
   Authentication Controller
   ================================================== */

(function () {
    "use strict";

    const MIN_PASSWORD_LENGTH = 12;

    const MAX_PASSWORD_LENGTH = 128;


    /* ==============================================
       1. Предварительная оценка пароля
       ============================================== */

    function evaluatePassword(password) {
        const length = Array.from(password).length;

        if (length === 0) {
            return {
                level: 0,
                label: "Не введён"
            };
        }

        if (length < MIN_PASSWORD_LENGTH) {
            return {
                level: 1,
                label: "Слишком короткий"
            };
        }

        if (length > MAX_PASSWORD_LENGTH) {
            return {
                level: 1,
                label: "Слишком длинный"
            };
        }


        /*
         * Простая эвристическая оценка.
         * Она не является криптографической
         * проверкой надёжности пароля.
         */

        const hasLowercase =
            /\p{Ll}/u.test(password);

        const hasUppercase =
            /\p{Lu}/u.test(password);

        const hasNumbers =
            /\p{N}/u.test(password);

        const hasSymbols =
            /[^\p{L}\p{N}\s]/u.test(password);


        const variety = [
            hasLowercase,
            hasUppercase,
            hasNumbers,
            hasSymbols
        ].filter(Boolean).length;


        const uniqueCharacters = new Set(
            Array.from(password)
        ).size;


        const repeatedPattern =
            /^(.{1,4})\1+$/su.test(password);


        if (
            uniqueCharacters < 5 ||
            repeatedPattern
        ) {
            return {
                level: 1,
                label: "Слабый"
            };
        }


        let score = 2;

        if (length >= 16) {
            score += 1;
        }

        if (length >= 20) {
            score += 1;
        }

        if (variety >= 3) {
            score += 1;
        }

        score = Math.min(score, 4);


        const labels = {
            1: "Слабый",
            2: "Базовый",
            3: "Хороший",
            4: "Высокая"
        };


        return {
            level: score,
            label: labels[score]
        };
    }


    /* ==============================================
       2. Индикатор надёжности
       ============================================== */

    function initPasswordStrength() {
        const indicators = document.querySelectorAll(
            "[data-password-strength]"
        );

        indicators.forEach(function (indicator) {
            const fieldId = indicator.getAttribute(
                "data-password-strength"
            );

            const input = document.getElementById(
                fieldId
            );

            const bars = indicator.querySelectorAll(
                ".password-strength-bars span"
            );

            const label = indicator.querySelector(
                "[data-strength-label]"
            );

            if (!input || !label) {
                return;
            }


            function updateStrength() {
                const result = evaluatePassword(
                    input.value
                );

                indicator.dataset.level =
                    String(result.level);

                if (label.textContent.trim() !== result.label) {
                    label.textContent = result.label;
                }

                bars.forEach(function (bar, index) {
                    bar.classList.toggle(
                        "is-filled",
                        index < result.level
                    );
                });
            }


            input.addEventListener(
                "input",
                updateStrength
            );

            input.addEventListener(
                "change",
                updateStrength
            );

            window.addEventListener(
                "pageshow",
                updateStrength
            );

            updateStrength();
        });
    }


    /* ==============================================
       3. Проверка совпадения паролей
       ============================================== */

    function initPasswordMatch() {
        const password = document.getElementById(
            "password"
        );

        const confirmation = document.getElementById(
            "confirm_password"
        );

        const indicator = document.querySelector(
            "[data-password-match]"
        );

        if (
            !password ||
            !confirmation ||
            !indicator
        ) {
            return;
        }

        const message = indicator.querySelector(
            "[data-match-message]"
        );

        if (!message) {
            return;
        }


        function updateMatch() {
            if (confirmation.value.length === 0) {
                indicator.hidden = true;

                indicator.classList.remove(
                    "is-matching",
                    "is-not-matching"
                );

                message.textContent = "";

                return;
            }


            const matching =
                password.value === confirmation.value;


            indicator.hidden = false;

            indicator.classList.toggle(
                "is-matching",
                matching
            );

            indicator.classList.toggle(
                "is-not-matching",
                !matching
            );


            const text = matching
                ? "Пароли совпадают"
                : "Пароли не совпадают";


            if (message.textContent !== text) {
                message.textContent = text;
            }
        }


        [password, confirmation].forEach(
            function (input) {

                input.addEventListener(
                    "input",
                    updateMatch
                );

                input.addEventListener(
                    "change",
                    updateMatch
                );

            }
        );

        window.addEventListener(
            "pageshow",
            updateMatch
        );

        updateMatch();
    }


    /* ==============================================
       4. Инициализация
       ============================================== */

    function init() {
        initPasswordStrength();
        initPasswordMatch();
    }


    if (document.readyState === "loading") {
        document.addEventListener(
            "DOMContentLoaded",
            init,
            { once: true }
        );
    } else {
        init();
    }

})();