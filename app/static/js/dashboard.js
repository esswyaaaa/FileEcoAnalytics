/* ==================================================
   FileEco Analytics
   Dashboard Controller
   ================================================== */

(function () {
    "use strict";

    const TIMEZONE = "Europe/Moscow";

    let clockTimer = null;


    /* ==============================================
       1. Московское время
       ============================================== */

    function initClock() {
        const clockElement = document.getElementById(
            "dashboard-clock"
        );

        const dateElement = document.getElementById(
            "dashboard-date"
        );

        if (!clockElement || !dateElement) {
            return;
        }


        const timeFormatter = new Intl.DateTimeFormat(
            "ru-RU",
            {
                timeZone: TIMEZONE,
                hour: "2-digit",
                minute: "2-digit",
                second: "2-digit",
                hourCycle: "h23"
            }
        );


        const dateFormatter = new Intl.DateTimeFormat(
            "ru-RU",
            {
                timeZone: TIMEZONE,
                day: "numeric",
                month: "long",
                year: "numeric"
            }
        );


        function updateClock() {
            const now = new Date();

            clockElement.textContent =
                timeFormatter.format(now);

            clockElement.dateTime =
                now.toISOString();

            const formattedDate =
                dateFormatter.format(now);

            if (
                dateElement.textContent !==
                formattedDate
            ) {
                dateElement.textContent =
                    formattedDate;
            }
        }


        function stopClock() {
            if (clockTimer !== null) {
                window.clearInterval(clockTimer);

                clockTimer = null;
            }
        }


        function startClock() {
            stopClock();

            updateClock();

            if (!document.hidden) {
                clockTimer = window.setInterval(
                    updateClock,
                    1000
                );
            }
        }


        /*
         * Останавливаем обновление часов,
         * когда вкладка неактивна.
         */

        document.addEventListener(
            "visibilitychange",
            function () {
                if (document.hidden) {
                    stopClock();
                } else {
                    startClock();
                }
            }
        );


        window.addEventListener(
            "pagehide",
            stopClock
        );


        window.addEventListener(
            "pageshow",
            startClock
        );


        startClock();
    }


    /* ==============================================
       2. Инициализация
       ============================================== */

    function init() {
        initClock();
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