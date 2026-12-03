/* ==================================================
   FileEco Analytics
   Toast Notification Manager
   ================================================== */

(function () {
    "use strict";

    const NOTIFICATION_TYPES = Object.freeze({

        success: {
            title: "Успешно",
            duration: 4000
        },

        info: {
            title: "Информация",
            duration: 5000
        },

        warning: {
            title: "Предупреждение",
            duration: 7000
        },

        error: {
            title: "Ошибка",
            duration: 12000
        }

    });

    const SVG_NS =
        "http://www.w3.org/2000/svg";

    const activeToasts = new WeakMap();

    const reducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    );


    /* ==============================================
       1. Нормализация типа уведомления
       ============================================== */

    function normalizeType(type) {
        if (type === "danger") {
            return "error";
        }

        if (
            Object.prototype.hasOwnProperty.call(
                NOTIFICATION_TYPES,
                type
            )
        ) {
            return type;
        }

        return "info";
    }


    /* ==============================================
       2. Контейнер уведомлений
       ============================================== */

    function getContainer() {
        let container = document.getElementById(
            "toast-container"
        );

        if (!container) {
            container = document.createElement("div");

            container.id = "toast-container";

            container.className = "toast-container";

            container.setAttribute(
                "aria-label",
                "Уведомления"
            );

            document.body.appendChild(container);
        }

        return container;
    }


    /* ==============================================
       3. Создание SVG-иконок
       ============================================== */

    function createIcon(name, size = 20) {
        const svg = document.createElementNS(
            SVG_NS,
            "svg"
        );

        svg.setAttribute("width", String(size));
        svg.setAttribute("height", String(size));

        svg.setAttribute(
            "viewBox",
            "0 0 24 24"
        );

        svg.setAttribute("fill", "none");

        svg.setAttribute(
            "stroke",
            "currentColor"
        );

        svg.setAttribute("stroke-width", "1.75");

        svg.setAttribute(
            "stroke-linecap",
            "round"
        );

        svg.setAttribute(
            "stroke-linejoin",
            "round"
        );

        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("focusable", "false");

        svg.setAttribute("class", "svg-icon");


        function path(value) {
            const element = document.createElementNS(
                SVG_NS,
                "path"
            );

            element.setAttribute("d", value);

            svg.appendChild(element);
        }


        function circle() {
            const element = document.createElementNS(
                SVG_NS,
                "circle"
            );

            element.setAttribute("cx", "12");
            element.setAttribute("cy", "12");
            element.setAttribute("r", "9");

            svg.appendChild(element);
        }


        switch (name) {

            case "success":
                circle();

                path("m8 12 3 3 5-6");

                break;


            case "warning":
                path(
                    "M10.3 4.5a2 2 0 0 1 3.4 0" +
                    "l8 14A2 2 0 0 1 20 21H4" +
                    "a2 2 0 0 1-1.7-2.5Z"
                );

                path("M12 9v4M12 17h.01");

                break;


            case "error":
                circle();

                path("m9 9 6 6m0-6-6 6");

                break;


            case "close":
                path("m6 6 12 12M18 6 6 18");

                break;


            default:
                circle();

                path("M12 11v5M12 8h.01");

        }

        return svg;
    }


    /* ==============================================
       4. Управление таймером
       ============================================== */

    function activateToast(toast) {
        if (activeToasts.has(toast)) {
            return;
        }

        const rawDuration = Number(
            toast.dataset.toastDuration
        );

        const duration =
            Number.isFinite(rawDuration) &&
            rawDuration > 0
                ? Math.min(rawDuration, 60000)
                : 5000;

        const progress = toast.querySelector(
            ".toast-progress"
        );

        const closeButton = toast.querySelector(
            "[data-toast-close]"
        );

        const pauseReasons = new Set();

        let remaining = duration;

        let startedAt = null;

        let timer = null;

        let leaving = false;


        toast.style.setProperty(
            "--toast-duration",
            duration + "ms"
        );


        /*
         * Полоска прогресса запускается вместе
         * с фактическим таймером уведомления.
         */

        if (progress) {
            progress.style.animationPlayState =
                "paused";
        }


        function stopTimer() {
            if (timer !== null) {
                window.clearTimeout(timer);

                timer = null;
            }

            if (startedAt !== null) {
                remaining = Math.max(
                    0,
                    remaining -
                    (
                        performance.now() -
                        startedAt
                    )
                );

                startedAt = null;
            }

            if (progress) {
                progress.style.animationPlayState =
                    "paused";
            }
        }


        function dismiss() {
            if (leaving) {
                return;
            }

            leaving = true;

            stopTimer();

            document.removeEventListener(
                "visibilitychange",
                handleVisibility
            );

            toast.classList.add("is-leaving");


            function removeToast() {
                toast.remove();

                activeToasts.delete(toast);
            }


            if (reducedMotion.matches) {
                removeToast();

                return;
            }

            toast.addEventListener(
                "animationend",
                function (event) {
                    if (
                        event.target === toast &&
                        event.animationName ===
                        "toast-exit"
                    ) {
                        removeToast();
                    }
                }
            );

            /*
             * Резервное удаление на случай,
             * если событие animationend
             * не будет вызвано.
             */

            window.setTimeout(
                removeToast,
                250
            );
        }


        function startTimer() {
            if (
                leaving ||
                timer !== null ||
                pauseReasons.size > 0
            ) {
                return;
            }

            if (remaining <= 0) {
                dismiss();

                return;
            }

            startedAt = performance.now();

            timer = window.setTimeout(
                dismiss,
                remaining
            );

            if (progress) {
                progress.style.animationPlayState =
                    "running";
            }
        }


        function pause(reason) {
            if (leaving) {
                return;
            }

            pauseReasons.add(reason);

            stopTimer();
        }


        function resume(reason) {
            pauseReasons.delete(reason);

            startTimer();
        }


        function handleVisibility() {
            if (document.hidden) {
                pause("hidden");
            } else {
                resume("hidden");
            }
        }


        /* Пауза при наведении курсора */

        toast.addEventListener(
            "mouseenter",
            function () {
                pause("hover");
            }
        );

        toast.addEventListener(
            "mouseleave",
            function () {
                resume("hover");
            }
        );


        /* Пауза при работе с клавиатуры */

        toast.addEventListener(
            "focusin",
            function () {
                pause("focus");
            }
        );

        toast.addEventListener(
            "focusout",
            function (event) {
                if (
                    !event.relatedTarget ||
                    !toast.contains(event.relatedTarget)
                ) {
                    resume("focus");
                }
            }
        );


        /* Ручное закрытие */

        if (closeButton) {
            closeButton.addEventListener(
                "click",
                dismiss
            );
        }


        /*
         * Не скрываем уведомление, пока
         * пользователь находится в другой вкладке.
         */

        document.addEventListener(
            "visibilitychange",
            handleVisibility
        );


        activeToasts.set(toast, {
            dismiss: dismiss
        });


        if (document.hidden) {
            pauseReasons.add("hidden");
        }

        if (toast.matches(":hover")) {
            pauseReasons.add("hover");
        }

        if (toast.contains(document.activeElement)) {
            pauseReasons.add("focus");
        }

        startTimer();
    }


    /* ==============================================
       5. Создание уведомлений из JavaScript
       ============================================== */

    function show(message, type = "info", options = {}) {
        const normalizedType = normalizeType(type);

        const config = NOTIFICATION_TYPES[
            normalizedType
        ];

        const container = getContainer();


        const toast = document.createElement("div");

        toast.className =
            "toast toast-" + normalizedType;

        toast.setAttribute("data-toast", "");

        toast.dataset.toastDuration = String(
            options.duration || config.duration
        );


        const content = document.createElement("div");

        content.className = "toast-content";


        const iconWrapper = document.createElement(
            "div"
        );

        iconWrapper.className = "toast-icon";

        iconWrapper.setAttribute(
            "aria-hidden",
            "true"
        );

        iconWrapper.appendChild(
            createIcon(normalizedType, 21)
        );


        const body = document.createElement("div");

        body.className = "toast-body";

        body.setAttribute(
            "role",
            normalizedType === "error"
                ? "alert"
                : "status"
        );


        const title = document.createElement("div");

        title.className = "toast-title";

        title.textContent =
            options.title || config.title;


        const text = document.createElement("div");

        text.className = "toast-message";

        text.textContent = String(message);


        const closeButton = document.createElement(
            "button"
        );

        closeButton.type = "button";

        closeButton.className =
            "icon-btn toast-close";

        closeButton.setAttribute(
            "data-toast-close",
            ""
        );

        closeButton.setAttribute(
            "aria-label",
            "Закрыть уведомление"
        );

        closeButton.title = "Закрыть уведомление";

        closeButton.appendChild(
            createIcon("close", 17)
        );


        const progressTrack = document.createElement(
            "div"
        );

        progressTrack.className =
            "toast-progress-track";

        progressTrack.setAttribute(
            "aria-hidden",
            "true"
        );


        const progress = document.createElement("div");

        progress.className = "toast-progress";


        body.append(title, text);

        content.append(
            iconWrapper,
            body,
            closeButton
        );

        progressTrack.appendChild(progress);

        toast.append(
            content,
            progressTrack
        );

        container.appendChild(toast);

        activateToast(toast);

        return toast;
    }


    /* ==============================================
       6. Закрытие всех уведомлений
       ============================================== */

    function dismissAll() {
        document.querySelectorAll(
            "[data-toast]"
        ).forEach(function (toast) {
            const controller = activeToasts.get(
                toast
            );

            if (controller) {
                controller.dismiss();
            }
        });
    }


    /* ==============================================
       7. Инициализация серверных уведомлений
       ============================================== */

    function init() {
        document.querySelectorAll(
            "[data-toast]"
        ).forEach(activateToast);
    }


    /* Публичный интерфейс */

    window.FileEcoToast = Object.freeze({

        show: show,

        success: function (message) {
            return show(message, "success");
        },

        info: function (message) {
            return show(message, "info");
        },

        warning: function (message) {
            return show(message, "warning");
        },

        error: function (message) {
            return show(message, "error");
        },

        dismissAll: dismissAll

    });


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