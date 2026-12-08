(() => {
    "use strict";

    function initializeForms() {

        const forms = document.querySelectorAll(
            "[data-adm-submit]"
        );

        forms.forEach((form) => {

            form.addEventListener("submit", (event) => {

                if (form.dataset.submitting === "true") {

                    event.preventDefault();

                    return;

                }

                form.dataset.submitting = "true";

                form.querySelectorAll(
                    'button[type="submit"]'
                ).forEach((button) => {

                    button.disabled = true;

                    button.setAttribute(
                        "aria-busy",
                        "true"
                    );

                });

            });

        });

    }

    function initializeClipboard() {

        const buttons = document.querySelectorAll(
            "[data-adm-copy]"
        );

        buttons.forEach((button) => {

            button.addEventListener("click", async () => {

                const target = document.getElementById(
                    button.dataset.admCopy
                );

                if (!target) {
                    return;
                }

                const original = button.innerHTML;

                try {

                    await navigator.clipboard.writeText(
                        target.textContent.trim()
                    );

                    button.textContent = "Скопировано";

                } catch {

                    button.textContent = "Не удалось скопировать";

                }

                window.setTimeout(() => {

                    button.innerHTML = original;

                }, 1800);

            });

        });

    }

    function resetForms() {

        document.querySelectorAll(
            "[data-adm-submit]"
        ).forEach((form) => {

            delete form.dataset.submitting;

            form.querySelectorAll(
                'button[type="submit"]'
            ).forEach((button) => {

                button.disabled = false;

                button.removeAttribute("aria-busy");

            });

        });

    }

    function initialize() {

        initializeForms();

        initializeClipboard();

        window.addEventListener(
            "pageshow",
            resetForms
        );

    }

    if (document.readyState === "loading") {

        document.addEventListener(
            "DOMContentLoaded",
            initialize
        );

    } else {

        initialize();

    }

})();