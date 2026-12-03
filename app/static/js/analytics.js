/**
 * FileEco Analytics
 * Analytics interactions
 */

(() => {

    "use strict";

    const page = document.querySelector(
        ".analytics-page"
    );

    if (!page) {
        return;
    }


    /* ==============================================
       1. Настройки анимаций
       ============================================== */

    const reducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    );

    const chartSelector = [
        ".analytics-donut-value",
        ".analytics-stacked-bar",
        ".analytics-bar"
    ].join(", ");


    /* ==============================================
       2. Анимация графиков при прокрутке
       ============================================== */

    function initializeChartAnimations() {

        if (
            reducedMotion.matches ||
            typeof IntersectionObserver === "undefined"
        ) {

            return;

        }

        const charts = page.querySelectorAll(
            chartSelector
        );

        if (!charts.length) {

            return;

        }

        const observer = new IntersectionObserver(

            (entries) => {

                entries.forEach((entry) => {

                    if (!entry.isIntersecting) {

                        return;

                    }

                    entry.target.classList.remove(
                        "analytics-chart-waiting"
                    );

                    observer.unobserve(entry.target);

                });

            },

            {
                threshold: 0.1
            }

        );

        charts.forEach((chart) => {

            chart.classList.add(
                "analytics-chart-waiting"
            );

            observer.observe(chart);

        });


        function finishAnimations() {

            observer.disconnect();

            charts.forEach((chart) => {

                chart.classList.remove(
                    "analytics-chart-waiting"
                );

            });

        }


        reducedMotion.addEventListener(
            "change",
            (event) => {

                if (event.matches) {

                    finishAnimations();

                }

            }
        );


        window.addEventListener(
            "pagehide",
            finishAnimations,
            {
                once: true
            }
        );

    }


    /* ==============================================
       3. Инициализация
       ============================================== */

    initializeChartAnimations();

})();