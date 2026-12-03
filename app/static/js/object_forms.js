/**
 * FileEco Analytics
 * Object form interactions
 */

(() => {
    "use strict";

    function initializeDeleteForm(form) {

        if (!(form instanceof HTMLFormElement)) {
            return;
        }

        if (form.dataset.deleteInitialized === "true") {
            return;
        }

        const checkbox = form.querySelector(
            'input[name="confirm"]'
        );

        const submitButton = form.querySelector(
            "[data-delete-submit]"
        );

        if (!checkbox || !submitButton) {
            return;
        }

        form.dataset.deleteInitialized = "true";

        function updateSubmitState() {

            submitButton.disabled = !checkbox.checked;

        }

        checkbox.addEventListener(
            "change",
            updateSubmitState
        );

        form.addEventListener("submit", (event) => {

            if (!checkbox.checked) {

                event.preventDefault();

                updateSubmitState();

                checkbox.focus();

            }

        });

        updateSubmitState();

    }


    function initialize(root = document) {

        root.querySelectorAll(
            "[data-delete-form]"
        ).forEach(initializeDeleteForm);

    }


    window.FileEcoObjectForms = Object.freeze({

        initialize

    });


    if (document.readyState === "loading") {

        document.addEventListener(
            "DOMContentLoaded",
            () => initialize(),
            { once: true }
        );

    } else {

        initialize();

    }

})();