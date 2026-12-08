"use strict";

document.addEventListener("DOMContentLoaded", () => {

    const operationForms = document.querySelectorAll(
        "[data-backup-operation]"
    );

    const resetForms = () => {

        operationForms.forEach((form) => {

            delete form.dataset.submitting;

            form.removeAttribute("aria-busy");

            form.querySelectorAll(
                "[data-original-content]"
            ).forEach((button) => {

                button.innerHTML =
                    button.dataset.originalContent;

                delete button.dataset.originalContent;

                button.disabled = false;

            });

        });

    };

    operationForms.forEach((form) => {

        form.addEventListener("submit", (event) => {

            if (form.dataset.submitting === "true") {

                event.preventDefault();

                return;

            }

            if (!form.checkValidity()) {
                return;
            }

            form.dataset.submitting = "true";

            form.setAttribute("aria-busy", "true");

            const button = event.submitter
                || form.querySelector(
                    'button[type="submit"]'
                );

            if (!button) {
                return;
            }

            button.dataset.originalContent =
                button.innerHTML;

            button.replaceChildren();

            const spinner =
                document.createElement("span");

            spinner.className = "backup-spinner";

            spinner.setAttribute(
                "aria-hidden",
                "true"
            );

            const text =
                document.createElement("span");

            text.textContent = "Выполняется…";

            button.append(spinner, text);

            window.setTimeout(() => {

                button.disabled = true;

            }, 0);

        });

    });

    document.querySelectorAll(
        "[data-copy-value]"
    ).forEach((button) => {

        button.addEventListener("click", async () => {

            const value =
                button.dataset.copyValue;

            if (!value) {
                return;
            }

            try {

                await navigator.clipboard.writeText(
                    value
                );

                const previousTitle = button.title;

                button.title = "Скопировано";

                button.setAttribute(
                    "aria-label",
                    "Скопировано"
                );

                window.setTimeout(() => {

                    button.title = previousTitle;

                    button.setAttribute(
                        "aria-label",
                        previousTitle
                    );

                }, 1800);

            } catch (error) {

                window.prompt(
                    "Скопируйте контрольную сумму:",
                    value
                );

            }

        });

    });

    window.addEventListener("pageshow", (event) => {

        if (event.persisted) {

            resetForms();

        }

    });

});