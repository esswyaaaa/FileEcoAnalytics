"use strict";

document.addEventListener("DOMContentLoaded", () => {

    const charts = document.querySelectorAll(
        ".dstat-histogram"
    );

    charts.forEach((chart) => {

        const panel = chart.closest(
            ".dstat-panel"
        );

        if (!panel) {
            return;
        }

        const output = panel.querySelector(
            "[data-chart-output]"
        );

        const bars = chart.querySelectorAll(
            ".dstat-bar"
        );

        if (!output) {
            return;
        }

        const formatter = new Intl.NumberFormat(
            "ru-RU"
        );

        function showDetails(bar) {

            const label = bar.dataset.chartLabel;

            const count = Number(
                bar.dataset.chartCount || 0
            );

            const size = bar.dataset.chartSize;

            let message =
                `${label}: ${formatter.format(count)} файлов`;

            if (size) {

                message += ` · Общий объём: ${size}`;

            }

            output.textContent = message;

        }

        bars.forEach((bar) => {

            bar.setAttribute(
                "aria-pressed",
                "false"
            );

            bar.addEventListener("mouseenter", () => {

                showDetails(bar);

            });

            bar.addEventListener("focus", () => {

                showDetails(bar);

            });

            bar.addEventListener("click", () => {

                bars.forEach((item) => {

                    item.classList.remove(
                        "is-selected"
                    );

                    item.setAttribute(
                        "aria-pressed",
                        "false"
                    );

                });

                bar.classList.add(
                    "is-selected"
                );

                bar.setAttribute(
                    "aria-pressed",
                    "true"
                );

                showDetails(bar);

            });

        });

    });

});