"use strict";

document.addEventListener("DOMContentLoaded", () => {

    const donuts = document.querySelectorAll(
        "[data-eco-donut]"
    );

    donuts.forEach((donut) => {

        const total = Number(donut.dataset.total);

        if (!Number.isFinite(total) || total <= 0) {
            return;
        }

        const values = [
            Number(donut.dataset.remaining),
            Number(donut.dataset.redundant),
            Number(donut.dataset.outdated),
            Number(donut.dataset.overlap)
        ];

        if (
            values.some(
                value => !Number.isFinite(value) || value < 0
            )
        ) {
            return;
        }

        const sum = values.reduce(
            (result, value) => result + value,
            0
        );

        if (sum <= 0) {
            return;
        }

        const colors = [
            "var(--eco-green)",
            "var(--eco-yellow)",
            "var(--eco-blue)",
            "var(--eco-purple)"
        ];

        let start = 0;

        const segments = [];

        values.forEach((value, index) => {

            const end = start + value / sum * 100;

            segments.push(
                `${colors[index]} ${start}% ${end}%`
            );

            start = end;

        });

        donut.style.background = (
            `conic-gradient(${segments.join(", ")})`
        );

    });


    const printButtons = document.querySelectorAll(
        "[data-eco-print]"
    );

    printButtons.forEach((button) => {

        button.addEventListener("click", () => {

            window.print();

        });

    });


    const forms = document.querySelectorAll(
        "[data-eco-submit]"
    );

    forms.forEach((form) => {

        form.addEventListener("submit", (event) => {

            if (form.dataset.submitting === "true") {

                event.preventDefault();

                return;

            }

            form.dataset.submitting = "true";

            const button = form.querySelector(
                'button[type="submit"]'
            );

            if (button) {

                button.disabled = true;

                button.textContent = "Выполняется...";

                button.setAttribute(
                    "aria-busy",
                    "true"
                );

            }

        });

    });


    window.addEventListener("pageshow", (event) => {

        if (event.persisted) {

            window.location.reload();

        }

    });

});